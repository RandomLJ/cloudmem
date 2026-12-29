# CloudMem

[![Tests](https://github.com/RandomLJ/cloudmem/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/RandomLJ/cloudmem/actions/workflows/tests.yml) · [最新版本](https://github.com/RandomLJ/cloudmem/releases/latest) · Python 3.10+ · [MIT](LICENSE)

**AI 可以换，记忆跟你走。** 在一个 AI 里记下项目决定，换个助手就能查到当时的约定。原文、版本和文件保存在本机，你可以随时检查、修改和删除。

[免安装交互演示](https://randomlj.github.io/cloudmem/?zh) · [立即安装](#安装-cloudmem) · [观看 60 秒实测](https://randomlj.github.io/cloudmem/?zh#video) · [English](README.md)

[![交互模拟：在 DeepSeek Harness 里记下重试时间，在 Antigravity 新对话里找回](docs/handoff-zh.gif)](https://randomlj.github.io/cloudmem/?zh)

**试试说「继续工作，处理计费问题」。** 在一个有 12 条记忆的测试项目中，最近做的是导出和通知，CloudMem 1.2.0 仍找回了计费的两项决定和两项待办。分三次点名任务，命中从 1.1.0 的 5/12 提高到 12/12，注入的 Token 总数减少约 13%。只说「继续工作」仍只带入 5 条。[真实助手测试、复现方法与限制](docs/validation.md)

**两个助手把同一份排期改成了不同日期，听谁的？** 一个改到周六，一个改到周日。同步后，CloudMem 把两个答案都列出来。你确认周日晚九点上线后，另一端一旦同步了这个决定，旧表单就无法覆盖它。[已收录于 Awesome Agent Memory](https://github.com/tfatykhov/awesome-agent-memory/pull/79)。

<details>
<summary>用 Python 3.10+ 离线复现冲突</summary>

在源码根目录运行 `python examples/demo.py`。[示例](examples/demo.py)在同一台电脑上创建两个临时资料库和一个共享目录，无需模型、账号或额外依赖。想亲手确认排期，可以[打开演示库](#先试一下)。

</details>

## 安装 CloudMem

支持 Codex、Claude Code、Cursor、Gemini CLI、Antigravity 和 DeepSeek Harness。首次试用只需一台电脑。本地 SQLite 明文存储，调取的内容可能发给当前模型。请先用虚构数据体验。

下载 [install.py](https://github.com/RandomLJ/cloudmem/releases/latest/download/install.py)，使用 Python 3.10 或更高版本运行。

```sh
python install.py --dashboard
```

安装器会校验安装包，创建独立环境并安装 MCP 和 DSH 依赖。终端会列出完整的命令路径。若未激活环境，请用该路径替换下文的 `cloudmem`。[其他安装方式与 AI 代安装提示词](docs/install.md)。

1. 在「AI 助手」里选择一个助手，检查权限并确认。重启助手。
2. 对它说「用 CloudMem 记住，周六 9:40 到场」。
3. 新开对话或换一个已接入的助手，问「查 CloudMem，我几点到？」核对答案 **9:40** 和记录原文。

[动手补一个测试](examples/agent-handoff/README.md#中文练习) · [反馈试用体验](https://github.com/RandomLJ/cloudmem/issues/new?template=first-handoff.md)

<details>
<summary>从源码安装及各助手接入方式</summary>

在 Python 3.10+ 虚拟环境里执行 `python -m pip install ".[mcp,dsh]"`，然后运行 `cloudmem ui`。也可用 `cloudmem connect --dry-run` 预览接入计划。

| 使用方式 | 安装参数 | 能力 |
| --- | --- | --- |
| 命令行、本机网页、Codex | `.` | 核心只用标准库，Codex 通过 CLI Skill 操作 |
| DeepSeek Harness | `".[dsh]"` | DSH 插件处理每轮输入 |
| Antigravity、Claude Code | `".[mcp]"` | 可写 MCP 工具和对话钩子 |
| Cursor、Gemini CLI | `".[mcp]"` | 可写 MCP 工具，另为 Cursor 写入规则 |

就绪卡片检查本机配置、数据库读写和检索。客户端是否加载、模型是否调用工具仍取决于实际会话。其他接入方式见 [ChatGPT 桌面插件](docs/chatgpt-desktop.md) 和 [Agent 指南](docs/agents.md)。

</details>

## 先试一下

从源码目录执行 `python -m cloudmem ui --demo` 即可打开临时演示库，无需安装依赖或接入 AI。试着处理两个版本的排期冲突，再去「全部版本」查看历史。按 Ctrl+C 退出后清空演示数据。

![演示库中对照两个排期方案](docs/dashboard.png)

## 日常使用

自动钩子每次带入的记忆和偏好合计最多 1,600 个 JSON 字符。重复进展在本地归纳，较早的普通草稿会退出常规自动召回。要核对细节，可以点名查询或打开管理页查看原文。[召回规则](docs/agents.md#automatic-recall)

- 运行 `cloudmem ui` 查看或修订记忆、搜索文件、处理冲突。链接仅供本机使用，运行 `cloudmem ui --stop` 停止后台服务。
- 新库默认在本机保存自动提炼的草稿。模型可能漏记，重要内容也可以直接记录。正文最多 1000 字，可重复使用 `--attach` 添加最多五个文件。
- 用 `cloudmem pause` 暂停自动记忆和自动同步，用 `cloudmem resume` 恢复。显式工具仍可用。

```sh
cloudmem remember "周六十点开场，志愿者提前二十分钟到场" --topic Aurora --title "活动排期"
cloudmem recall "活动排期"
```

## 需要跨设备时

在每台设备上运行 `cloudmem connect --directory "云盘同步目录"`，选择同一个专用共享目录。授权后，默认本机库已有的非私密历史和附件也会发布。每台设备保留独立的本机索引，请勿直接同步 `~/.cloudmem`。云盘客户端负责实际传输。运行 `cloudmem sync --pull-only` 只拉取，`cloudmem sync` 会先发布待同步内容。

- 对支持对话钩子的客户端说「这个项目不要同步」，后续按该项目主题保存的记录会留在本机。已经共享的副本仍然存在。
- 「这次聊天不要记录」会让整个资料库的自动记忆静音两小时，说「恢复记录」可提前解除。不同客户端无法可靠共享同一个会话标识。长时间处理敏感内容请使用 `cloudmem pause`。
- 资料库是明文的，召回内容可进入当前模型上下文。凭证过滤可能遗漏，尤其是附件。不同保密范围请分开使用 `--home` 和存储目录。详见[数据边界](SECURITY.md)。

[WebDAV](docs/webdav-validation.md) · [中国移动云盘快照](docs/china-mobile.md) · [迁移](docs/migration.md) · [升级与恢复](docs/upgrading.md) · [贡献指南](CONTRIBUTING.md)
