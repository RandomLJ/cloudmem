import argparse
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

from . import __version__
from .core import CloudMem, wants_refresh
from .files import atomic_write, json_bytes, read_json
from .storage import normalize_config, load_drive, available_drives


def _bind(home, config):
    config = normalize_config(config)
    drive = load_drive(config)
    path = home / "config.json"
    if path.exists():
        if normalize_config(read_json(path)) != config:
            raise ValueError("此配置目录已绑定其他后端，请使用新的 --home")
    elif (home / "index.db").exists():
        raise ValueError("已有索引但缺少 config.json，请恢复原配置或使用新的 --home")
    else:
        atomic_write(path, json_bytes(config))
    return CloudMem(home, drive), config["provider"]


def initialize(home, config):
    client, provider = _bind(home, config)
    return {"status": "ready", "provider": provider, "home": str(client.home)}


def setup_local(home, directory=None):
    if directory is None and (home / "config.json").is_file():
        return CloudMem(home)
    client, _ = _bind(home, {"directory": str((directory or home / "library").resolve())})
    return client


def _read_stdin_bytes(message, timeout=0.3):
    if sys.stdin is None or sys.stdin.isatty():
        raise ValueError(message)
    if timeout is not None:
        if os.name == "nt":
            import ctypes
            import msvcrt

            kernel32 = ctypes.windll.kernel32
            handle = msvcrt.get_osfhandle(sys.stdin.fileno())
            file_type = kernel32.GetFileType(ctypes.c_void_p(handle))
            if file_type == 2:  # FILE_TYPE_CHAR
                raise ValueError(message)
            if file_type == 3:  # FILE_TYPE_PIPE
                avail = ctypes.c_ulong(0)
                deadline = time.monotonic() + timeout
                while True:
                    ok = kernel32.PeekNamedPipe(
                        ctypes.c_void_p(handle), None, 0, None, ctypes.byref(avail), None,
                    )
                    if not ok:
                        return b""
                    if avail.value > 0:
                        break
                    if time.monotonic() >= deadline:
                        raise ValueError(message)
                    time.sleep(0.02)
        else:
            import select

            ready, _, _ = select.select([sys.stdin], [], [], timeout)
            if not ready:
                raise ValueError(message)
    return sys.stdin.buffer.read()


def _read_candidate(args):
    if args.text is not None:
        if args.replace_current and not args.title:
            raise ValueError("更正记录时请用 --title 指定原标题")
        text = args.text.strip()
        if not text:
            raise ValueError("记忆内容不能为空")
        title = args.title if args.title is not None else text.splitlines()[0][:40]
        return {"topic": "随记" if args.topic is None else args.topic, "title": title,
                "summary": text, "state": "confirmed", "source": "CLI", "files": args.attach}
    if args.topic is not None or args.title is not None or args.attach:
        raise ValueError("--topic、--title 和 --attach 仅用于直接输入文本，JSON 请在对象内指定字段")
    if args.file:
        return read_json(args.file)
    hint = '请直接输入 remember "内容"，或使用 --file 或管道传入归档 JSON'
    raw = _read_stdin_bytes(hint)
    if not raw.strip():
        raise ValueError(hint)
    return json.loads(raw)


def _configure_clients(args):
    from .agent_plugin import CLIENT_CONFIGS, configure_agent, mcp_available

    install = args.action == "agent-install"
    available = mcp_available()
    home = args.home.resolve()

    def apply(preview):
        results = {}
        for name in dict.fromkeys(args.client):
            try:
                results[name] = configure_agent(
                    Path.home() / CLIENT_CONFIGS[name], home, writable=args.writable,
                    artifact_directory=args.artifact_directory, remove=not install, preview=preview)
            except (OSError, ValueError) as error:
                raise ValueError(f"{name} 配置失败，{error}") from error
        return results

    # Catch conflicts in any target before creating a library or changing another client.
    results = apply(True)
    if not args.dry_run:
        if install:
            if not available:
                raise ValueError(f'MCP 依赖未安装。请在当前环境运行 "{sys.executable}" -m pip install "mcp>=1.26,<2"')
            setup_local(home)
        results = apply(False)
    result = next(iter(results.values())) if len(results) == 1 else {"clients": results}
    result.update(home=str(home), python=sys.executable, mcp_available=available)
    if install and not available:
        result["next_argv"] = [sys.executable, "-m", "pip", "install", "mcp>=1.26,<2"]
    elif install and not args.dry_run:
        selected = list(results) if len(results) == 1 else []
        result["next_argv"] = [sys.executable, "-m", "cloudmem", "--home", str(home),
                               "agent-status", *selected, "--verify"]
    return result


def _doctor(home, check_sync):
    from .agent_plugin import mcp_available
    from .updates import installation

    home = home.resolve()
    plugin = Path(__file__).with_name("dsh-plugin.mjs").resolve()
    report = dict(version=__version__, home=str(home), python=sys.executable, mcp_available=mcp_available(),
                  installation=installation(), dsh_plugin=str(plugin), plugin_available=plugin.is_file())
    if not (home / "config.json").exists() and not (home / "index.db").exists():
        return {**report, "status": "uninitialized", "next_argv": ["cloudmem", "--home", str(home), "setup"]}
    client = CloudMem(home)
    report.update(client.status(), status="ready", provider=normalize_config(read_json(home / "config.json"))["provider"])
    if check_sync:
        report["shared_store"] = client.inspect_shared_store()
    return report


def main():
    from .agent_plugin import CLIENT_CONFIGS

    parser = argparse.ArgumentParser(prog="cloudmem", description="CloudMem 个人记忆库",
                                     epilog='快速开始 cloudmem setup → cloudmem remember "内容" → cloudmem recall "关键词"')
    parser.add_argument("--version", action="version", version=f"CloudMem {__version__}")
    parser.add_argument("--home", type=Path, default=Path(os.environ.get("CLOUDMEM_HOME", Path.home() / ".cloudmem")))
    sub = parser.add_subparsers(dest="action", required=True)
    setup = sub.add_parser("setup", help="初始化独立资料库，已有配置保持不变")
    setup.add_argument("--directory", type=Path)
    ui = sub.add_parser("ui", help="在本机打开记忆管理界面")
    ui.add_argument("--port", type=int, default=0)
    ui.add_argument("--no-browser", action="store_true", help="不打开浏览器，输出私密访问链接")
    mode = ui.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="前台使用临时演示库")
    mode.add_argument("--foreground", action="store_true", help="在当前终端运行，Ctrl+C 退出")
    mode.add_argument("--status", action="store_true", help="查看后台服务状态")
    mode.add_argument("--stop", action="store_true", help="停止此资料库的后台服务")
    mode.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    upgrade = sub.add_parser("update", help="检查并安装 GitHub 正式版")
    target = upgrade.add_mutually_exclusive_group()
    target.add_argument("--to", metavar="VERSION", help="仅在最新正式版仍为该版本时安装")
    target.add_argument("--check", action="store_true", help="只检查，不安装")
    mcp_config = sub.add_parser("mcp-config", help="输出 MCP stdio 客户端配置")
    agent_plugin = sub.add_parser("agent-plugin", help="生成开放规范的 Agent 插件目录（MCP + SKILL.md，兼容 Antigravity 等）")
    agent_plugin.add_argument("--out", type=Path, required=True)
    agent_plugin.add_argument("--cli-only", action="store_true", help="仅在输出目录生成 CLI 版 SKILL.md，无需 MCP")
    agent_status = sub.add_parser("agent-status", help="检查 MCP 依赖、资料库与客户端配置")
    agent_status.add_argument("client", nargs="?", choices=CLIENT_CONFIGS)
    agent_status.add_argument("--verify", action="store_true", help="通过当前 Python 启动只读 MCP 并验证工具列表")
    agent_commands = [mcp_config, agent_plugin]
    for action, label in (("agent-install", "添加"), ("agent-uninstall", "移除")):
        agent = sub.add_parser(action, help=label + "一个或多个客户端的用户级 MCP 配置")
        agent.add_argument("client", nargs="+", choices=CLIENT_CONFIGS)
        agent.add_argument("--dry-run", action="store_true", help="只检查配置和依赖，不建库或写文件")
        agent_commands.append(agent)
    for command in agent_commands:
        command.add_argument("--writable", action="store_true", help="显式允许保存、同步及删除，默认只读")
        command.add_argument("--artifact-directory", type=Path)
    copy = sub.add_parser("copy-to", help="预览跨后端复制，保留原库和原配置")
    copy.add_argument("destination", type=Path, help="已初始化的新资料库 home")
    copy.add_argument("--apply", action="store_true", help="复制所有已发布版本、附件和撤回标记")
    init = sub.add_parser("init")
    init.add_argument("--provider")
    alternatives = init.add_mutually_exclusive_group()
    alternatives.add_argument("--directory", type=Path)
    alternatives.add_argument("--command", nargs=argparse.REMAINDER)
    alternatives.add_argument("--options-file", type=Path)
    sub.add_parser("providers")
    login = sub.add_parser("login", help="打开中国移动云盘官方个人授权流程")
    login.add_argument("provider", choices=["mobile"])
    login.add_argument("--skill-root", type=Path, help="使用已有的官方授权组件目录")
    login.add_argument("--profile")
    login.add_argument("--host-scope", action="store_true", help="兼容旧版，按宿主身份检查或登录")
    mobile = sub.add_parser("mobile", help="通过官方其他身份手动传输本地目录库的快照")
    mobile.add_argument("--profile")
    actions = mobile.add_subparsers(dest="operation", required=True)
    actions.add_parser("init", help="查询或申请创建 CloudMem 目录")
    actions.add_parser("list", help="查看可用快照")
    actions.add_parser("push", help="生成上传计划，不会直接上传").add_argument("library")
    actions.add_parser("pull", help="下载指定快照并合并，包含撤回记录").add_argument("filename")
    actions.add_parser("confirm", help="确认并执行指定写计划").add_argument("plan_id")
    login.add_argument("--status", action="store_true", help="只检查本机授权凭据状态")
    dsh = sub.add_parser("dsh-patch", help="输出 DSH 插件配置")
    dsh.add_argument("--artifact-directory", type=Path)
    dsh.add_argument("--out", type=Path)
    dsh_install = sub.add_parser("dsh-install", help="向 DSH profile 注册 CloudMem")
    dsh_install.add_argument("--artifact-directory", type=Path)
    dsh_uninstall = sub.add_parser("dsh-uninstall", help="从 DSH profile 移除 CloudMem 配置")
    for command in (dsh_install, dsh_uninstall):
        command.add_argument("--dsh-home", type=Path, default=Path(os.environ.get("DSH_HOME", Path.home() / ".dsh")))
        command.add_argument("--profile", default="web")
    desktop = sub.add_parser("chatgpt-plugin", help="生成 ChatGPT 桌面本地插件目录")
    desktop.add_argument("--out", type=Path, required=True)
    desktop.add_argument("--artifact-directory", type=Path)
    mcp = sub.add_parser("mcp", help="通过 stdio 提供 CloudMem 工具")
    mcp.add_argument("--read-only", action="store_true")
    mcp.add_argument("--artifact-directory", type=Path)
    remember = sub.add_parser("remember", help="直接记录文本，或从文件、管道接收归档 JSON")
    inputs = remember.add_mutually_exclusive_group()
    inputs.add_argument("text", nargs="?", help="保存为本地已确认记录，最多 440 字")
    inputs.add_argument("--file", type=Path, help="归档 JSON 文件")
    remember.add_argument("--topic", help="文本的主题，默认随记")
    remember.add_argument("--title", help="文本的标题，默认取首行前 40 字")
    remember.add_argument("--attach", action="append", default=[], help="文本的附件路径，可重复，最多五个")
    remember.add_argument("--replace-current", action="store_true",
                          help="将明确更正关联到唯一同名的已确认决定")
    forget = sub.add_parser("forget", help="删除一条归档并发布删除标记")
    forget.add_argument("id")
    forget.add_argument("--source")
    doctor = sub.add_parser("doctor", help="检查当前资料库、本地索引和 DSH 插件文件")
    doctor.add_argument("--check-sync", action="store_true", help="只读检查共享存储的变更目录")
    sub.add_parser("status", help="查看记录数和待发布变更")
    listed = sub.add_parser("list", help="列出当前生效记录与主题概览")
    listed.add_argument("--topic", help="按主题筛选")
    listed.add_argument("--limit", type=int, default=20)
    listed.add_argument("--all", action="store_true", help="包含已被替换的历史版本")
    sync = sub.add_parser("sync", help="发布所有待同步变更并拉取共享记录")
    sync.add_argument("--max-age", type=int, default=0)
    sync.add_argument("--pull-only", action="store_true", help="只拉取共享记录，保留待上传队列")
    recall = sub.add_parser("recall", help="按关键词检索记录（未传参数时从管道读取查询词）")
    recall.add_argument("query", nargs="?", help="查询词；若想浏览全部当前记录请使用 cloudmem list")
    recall.add_argument("--auto", action="store_true")
    recall.add_argument("--local", action="store_true")
    recall.add_argument("--refresh", action="store_true", help="查询前强制拉取共享记录")
    recall.add_argument("--history", action="store_true", help="带上关联的上一版")
    recall.add_argument("--limit", type=int, help="最多返回几组匹配记录（1–10，默认显式查询为 3，--auto 为 1）")
    opened = sub.add_parser("open", help="按记录 ID 查看原文或下载附件")
    opened.add_argument("id")
    opened.add_argument("--attachment")
    opened.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "ui":
            from .service import manage
            value = manage(args.home.resolve(), args)
            if value is None:
                return
        elif args.action == "update":
            from .updates import upgrade
            value = upgrade(args.home.resolve(), check=args.check, expected=args.to)
        elif args.action == "setup":
            setup_local(args.home, args.directory)
            home = str(args.home.resolve())
            value = {"home": home, "status": "ready", "next_argv": ["cloudmem", "--home", home, "doctor"]}
        elif args.action == "doctor":
            value = _doctor(args.home, args.check_sync)
        elif args.action == "agent-status":
            from .agent_plugin import agent_status
            value = agent_status(args.home, args.client, verify=args.verify)
        elif args.action in {"agent-install", "agent-uninstall"}:
            value = _configure_clients(args)
        elif args.action == "copy-to":
            from .transfer import copy_library

            value = copy_library(CloudMem(args.home), CloudMem(args.destination), apply=args.apply)
        elif args.action == "mcp-config":
            from .agent_plugin import mcp_entry

            value = mcp_entry(args.home, writable=args.writable, artifact_directory=args.artifact_directory)
        elif args.action == "agent-plugin":
            from .agent_plugin import create_agent_plugin

            value = create_agent_plugin(args.out, args.home, writable=args.writable, cli_only=args.cli_only,
                                        artifact_directory=args.artifact_directory)
        elif args.action == "init":
            if args.directory:
                if args.provider not in (None, "directory"):
                    raise ValueError("--directory 只能搭配 directory")
                config = {"directory": str(args.directory.resolve())}
            elif args.command:
                if args.provider not in (None, "command"):
                    raise ValueError("--command 只能搭配 command")
                config = {"command": args.command}
            elif args.provider and args.options_file:
                config = {"provider": args.provider, "options": read_json(args.options_file)}
            else:
                raise ValueError("指定 --directory、--command 或 --provider 和 --options-file")
            value = initialize(args.home, config)
        elif args.action == "providers":
            value = available_drives()
        elif args.action == "mobile":
            from .mobile_auth import require_mobile_dependencies
            from .mobile_release import ensure_mobile_release
            from .mobile_sync import Mobile

            require_mobile_dependencies()
            connector = Mobile(ensure_mobile_release(args.home), args.home, args.profile)
            if args.operation == "confirm":
                value = connector.confirm(args.plan_id)
            else:
                client = CloudMem(args.home) if args.operation in {"push", "pull"} else None
                value = connector.transfer(args.operation, client, getattr(args, "library", None),
                                           getattr(args, "filename", None))
        elif args.action == "login":
            from .mobile_auth import mobile_login, mobile_status, require_mobile_dependencies
            from .mobile_release import cached_mobile_release, ensure_mobile_release

            if args.status:
                skill_root = args.skill_root or cached_mobile_release(args.home)
                value = mobile_status(skill_root, args.profile, host_scope=args.host_scope)
            else:
                if args.skill_root is None:
                    require_mobile_dependencies()
                skill_root = args.skill_root or ensure_mobile_release(args.home)
                value = mobile_login(skill_root, args.profile, host_scope=args.host_scope)
        elif args.action == "chatgpt-plugin":
            from .desktop_plugin import create_marketplace

            value = create_marketplace(args.out, args.home, args.artifact_directory)
        elif args.action == "mcp":
            from .mcp_server import create_server

            create_server(args.home, args.artifact_directory, read_only=args.read_only).run(transport="stdio")
            return
        elif args.action == "dsh-uninstall":
            from .dsh_install import uninstall_patch

            value = uninstall_patch(args.dsh_home, args.profile)
        elif args.action in {"dsh-patch", "dsh-install"}:
            plugin = Path(__file__).with_name("dsh-plugin.mjs").resolve().as_uri()
            config = {"home": str(args.home.resolve()), "python": sys.executable}
            if args.artifact_directory:
                config["artifactDirectory"] = str(args.artifact_directory.resolve())
            value = [{"insert": [{"id": "cloudmem", "name": plugin, "config": config}]}]
            if args.action == "dsh-install":
                from .dsh_install import install_patch

                CloudMem(args.home)
                value = install_patch(args.dsh_home, args.profile, value)
            elif args.out:
                atomic_write(args.out, json_bytes(value) + b"\n")
                value = {"patch": str(args.out.resolve())}
        elif args.action == "remember":
            candidate = _read_candidate(args)
            client = setup_local(args.home) if args.text is not None else CloudMem(args.home)
            value = client.queue(candidate, replace_current=args.replace_current)
        else:
            client = CloudMem(args.home)
            if args.action == "list":
                value = client.list_records(topic=args.topic, include_history=args.all, limit=args.limit)
            elif args.action == "sync":
                value = client.sync(args.max_age, pull_only=args.pull_only)
            elif args.action == "status":
                value = client.status()
            elif args.action == "recall":
                hint = "未收到查询词；请直接传入查询参数，或使用 cloudmem list 查看现有记录"
                query = args.query if args.query is not None else _read_stdin_bytes(hint).decode("utf-8")
                if not query.strip():
                    raise ValueError(hint)
                limit = args.limit if args.limit is not None else (1 if args.auto else 3)
                value = client.lookup(
                    query, automatic=args.auto,
                    refresh=args.refresh or (not args.local and wants_refresh(query)),
                    include_history=args.history, compact=args.auto, limit=limit,
                )
            elif args.action == "forget":
                value = client.forget(args.id, args.source or "CLI")
            else:
                value = client.open(args.id, args.attachment, args.out)
        sys.stdout.buffer.write(json_bytes(value) + b"\n")
    except (OSError, ValueError, TypeError, KeyError, ImportError, sqlite3.Error, subprocess.SubprocessError) as error:
        sys.stderr.buffer.write((str(error) + "\n").encode("utf-8"))
        sys.exit(1)


if __name__ == "__main__":
    main()
