# CLI 安装与升级 · Installation and upgrades

首次使用请先看 [1.0 安装指南](install.md)。下文的命令需要激活对应环境，或使用安装器输出的完整命令路径。

## 选择安装方式

- 只使用终端或 Web UI 时，Python 3.10+ 即可。在独立虚拟环境、源码目录内执行 `python -m pip install .`。
- 需要 MCP 时，执行 `python -m pip install ".[mcp]"`。旧的 `[desktop]` 仅作为 MCP 依赖别名保留。DSH 原生插件使用 `.[dsh]`。
- 安装后可先运行 `cloudmem doctor`，它会显示当前解释器、安装类型、MCP 依赖及所选 home。尚未建库时会返回 `uninitialized` 和下一步命令。通过 `cloudmem setup` 初始化，已有配置会沿用。
- 如需使用单独的工作库，在所有子命令前使用同一 `--home` 绝对路径。不要把资料库放进软件安装目录。若看似空白，先核对路径，不要重新绑定存储。

## 从 0.6.0 升级

1. 在原环境运行 `cloudmem doctor`，记录 Python、home 和待同步数量。暂停写入并按 Ctrl+C 停止旧的前台服务，无需为了升级发布待同步内容。
2. 在原环境执行 `python -m pip install --upgrade ./下载的文件.whl`，用实际文件名替换示例。也可以在新版源码目录中运行 `python -m pip install --upgrade ".[mcp]"`。保留原有可选依赖。
3. 核对 `cloudmem --version`、`cloudmem doctor`、历史、附件和待同步数量。首次升级旧索引会先备份再增加索引，共享记录格式不变。
4. MCP 用户运行 `cloudmem agent-status --verify`，重新启动客户端。升级不会改写原有接入配置。更换解释器或资料库路径时需要重新接入。

## 后续更新

~~~sh
cloudmem update --check
cloudmem update
~~~

检查只读取 GitHub 正式版信息。独立虚拟环境支持原地更新。Agent 可从检查结果读取 `latest` 和 `sha256`，取得用户授权后运行 `cloudmem update --to X.Y.Z`，其中版本号必须与检查过的最新正式版相同。版本发生变化会停止，不支持借此降级。

有新版本时，检查结果中的 `next_argv` 给出适用的升级命令。pipx、uv tool 及系统 Python 由各自的安装工具管理。如果最初使用固定版本的 URL，请在原工具中更新该 URL。源码和可编辑安装需更新原仓库，CloudMem 不会替换工作区。升级前暂停使用同一安装的其他库和 Agent，更新完成后重启这些客户端。

## 按需打开 Web UI

`cloudmem ui` 打开或复用当前 home 的后台服务。关闭浏览器或终端不影响服务运行。使用 `cloudmem ui --status` 查看，`cloudmem ui --stop` 停止。`--no-browser` 会输出带密钥的私密链接。`--foreground` 和 `--demo` 保持前台运行。

默认不自动检查版本。独立虚拟环境可以在设置中选择在新后台服务启动时自动检查和更新，网络不可用时继续使用本地版本。普通记忆读写不会触发更新。手动更新时若后台服务来自另一套安装，先停止它，再用目标环境执行更新。

## 备份与恢复

升级前为当前库备份本机配置、SQLite 索引和待同步目录，保存在 `<home>/backups/`。其他库在各自首次需要迁移时备份。备份为明文，可能包含已撤回内容及私有配置。请自行保护和清理。共享目录、WebDAV、远端快照和凭据需单独备份。

本地索引迁移在 SQLite 事务中完成，遇到未知的新格式会拒绝打开。更新会在独立进程用索引副本检查新程序和界面资源，替换后再检查一次。检查失败会尝试还原原程序。断电、进程被强制结束或磁盘故障时可能需要手动恢复。

恢复前暂停全部写入并复制当前 home 留底。将同一次备份复制到空的新 home，使用匹配的程序版本和 `--home` 检查恢复结果。配置仍指向原存储，在确认待发布记录、删除标记和其他设备的后续变动之前，不要同步。不要在同一时间用原库和恢复副本写入。

## Operating notes

Use the same interpreter and home for all integrations. In a dedicated virtual environment use `cloudmem update --check` and review the release. Use `cloudmem update --to X.Y.Z` to guard against a release change between review and installation. On 0.6.0 first install a newer wheel manually. Keep package-manager installations and editable checkouts under their original tools.

CloudMem trusts the project's GitHub release metadata and compares the wheel against the SHA-256 digest from that source. There is no separate publisher signature. Local backups include plaintext configuration, index and pending files. Back up shared storage separately. For recovery, pause writers, preserve the current home, copy a backup to an empty home and verify it offline before syncing.
