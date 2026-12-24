# CloudMem

**换个 AI，接着上次的工作。**

[English](README.md) · [接入指南](docs/agents.md) · [测试记录](docs/validation.md) · [MIT](LICENSE)

CloudMem 把项目进展、决定、经验、个人偏好和交付文件放在本机。比如你在一个 AI 里定好活动排期，换另一个 AI 打开同一项目，问「上次定在几点？接下来还要通知谁？」它就可以查找之前保存的记录。

## 安装 CloudMem 1.0

下载 [install.py](https://github.com/RandomLJ/cloudmem/releases/download/v1.0.0/install.py)，使用 Python 3.10 或更高版本运行。

```sh
python install.py --dashboard
```

安装器会校验安装包，创建独立环境并安装 MCP 和 DSH 依赖。终端会列出完整的命令路径。若未激活环境，请用该路径替换下文的 `cloudmem`。[其他安装方式与 AI 代安装提示词](docs/install.md)。

1. 打开「AI 助手」，选择要接入的客户端，检查文件路径和权限后确认。重启客户端并新建对话。
2. 对第一个 AI 说「请用 CloudMem 记住，周六上午十点开场，工作人员提前二十分钟到场」。
3. 用另一个已接入的 AI 打开同一项目，问「查一下 CloudMem，工作人员几点到场？」预期答案是 **上午 9:40**。回到「AI 助手」查看最近读写时间，打开项目查看原文、对照版本或复制交接内容。

从源码安装时，在 Python 3.10+ 虚拟环境里执行 `python -m pip install ".[mcp,dsh]"`，然后运行 `cloudmem ui`。也可用 `cloudmem connect --dry-run` 预览接入计划。

| 使用方式 | 安装参数 | 能力 |
| --- | --- | --- |
| 命令行、本机网页、Codex | `.` | 核心只用标准库，Codex 通过 CLI Skill 操作 |
| DeepSeek Harness | `".[dsh]"` | DSH 插件处理每轮输入 |
| Antigravity、Claude Code | `".[mcp]"` | 可写 MCP 工具和对话钩子 |
| Cursor、Gemini CLI | `".[mcp]"` | 可写 MCP 工具，另为 Cursor 写入规则 |

就绪卡片检查本机配置、数据库读写和检索。客户端是否加载、模型是否调用工具仍取决于实际会话。其他接入方式见 [ChatGPT 桌面插件](docs/chatgpt-desktop.md) 和 [Agent 指南](docs/agents.md)。

## 先试一下

从源码目录执行 `python -m cloudmem ui --demo` 即可打开临时演示库，无需安装依赖或接入 AI。试着处理两个版本的排期冲突，再去「全部版本」查看历史。按 Ctrl+C 退出后清空演示数据。

![演示库中对照两个排期方案](docs/dashboard.png)

## 日常使用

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
