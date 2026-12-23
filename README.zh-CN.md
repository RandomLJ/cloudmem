# CloudMem

**换一个 Agent，接着上次的决定继续做。** [English](README.md)

CloudMem 是给 Agent 用的本地记忆库。Agent 可直接在终端读写，也可以通过 MCP 接入。需要查看版本、附件或处理冲突时，再打开 Web UI。

## 安装和接入

[正式版 v0.6.0](https://github.com/RandomLJ/cloudmem/releases/tag/v0.6.0) 使用 `[desktop]` 安装 MCP 依赖。下文介绍 **main 开发版** 的新命令。使用 Python 3.10+，在独立虚拟环境中执行。

~~~sh
python -m pip install "cloudmem @ https://github.com/RandomLJ/cloudmem/archive/refs/heads/main.zip"
cloudmem setup
cloudmem doctor
~~~

CLI 和 Web UI 只依赖 Python 标准库。Agent 有终端权限时，直接调用 `cloudmem` 即可。需要 Skill 时，用 `cloudmem agent-plugin --cli-only --out .agents/skills/cloudmem` 在指定目录生成 `SKILL.md`，不需要 MCP。

**接入 MCP** 时，将上述安装命令中的 `cloudmem @` 改为 `cloudmem[mcp] @`。以下以 Cursor 为例，可以把 `cursor` 换成 `antigravity` 或 `gemini`，也可以指定多个客户端。

~~~sh
cloudmem agent-install cursor --dry-run
cloudmem agent-install cursor
cloudmem agent-status cursor --verify
~~~

默认只读。加 `--writable` 会开放保存、同步与删除。验证命令检查所选配置并用当前 Python 启动只读 MCP 服务，重启客户端后再确认工具可用。移除时用原参数执行 `agent-uninstall`。详见[接入说明](docs/agents.md)和[换盘与回退](docs/migration.md)。

一个 Agent 定下发布窗口，另一个拿到编号、时间和出处后写回验收结果。两边都改了同一条决定？你能在浏览器里对照版本、确认最终内容，再同步给其他客户端。

![CloudMem 演示库中的排期冲突](docs/dashboard.png)

## 先花一分钟试一下

从解压后的源码根目录执行，使用 Python 3.10 或更高版本。演示不需要安装依赖、登录或接入模型。

~~~sh
python -m cloudmem ui --demo
~~~

打开「待处理冲突」，选中一期节目，点击「处理冲突」，输入最终时间并保存。检查「全部版本」里的历史，再打开「文件」下载原件。演示库数据为虚构示例，按 Ctrl+C 停止后清空。无图形界面可运行 `python examples/demo.py`。

## 使用自己的资料库

首次使用默认建立 `~/.cloudmem`，已有配置会复用。使用自定义库时，在子命令前加 `--home <资料库路径>`。

### 按需打开 Web UI 和升级

~~~sh
cloudmem ui
cloudmem ui --status
cloudmem ui --stop
cloudmem update --check
~~~

`cloudmem ui` 会启动后台服务并打开浏览器。关闭终端后可继续使用，再运行一次会重新打开同一个服务。仅在本机访问，完整链接可以控制资料库，请勿分享。演示库和 `cloudmem ui --foreground` 保持前台运行。0.6.0 只有前台模式。

在独立虚拟环境中运行 `cloudmem update` 安装最新正式版。Agent 可以先检查版本，再执行 `cloudmem update --to X.Y.Z` 限定本次批准的版本。系统 Python 和源码环境仅检查。0.6.0 第一次升级需手动安装新版，沿用原 home。详见[升级、备份与恢复](docs/upgrading.md)。

### 从当前源码快速记录（尚未发布）

在源码目录执行，首次直接记录文本会自动建库。已有资料库沿用原配置。

~~~sh
python -m cloudmem remember "周五晚八点发布第一期" --topic Aurora --title "上线时间"
python -m cloudmem recall "上线时间"
python -m cloudmem ui
~~~

只写 `remember "内容"` 也可以。默认主题为「随记」，标题取首行前 40 字，正文最多 440 字。用 `--attach ./brief.md` 附上文件，最多五个，可重复传参。用 `recall brief.md` 或 `recall brief` 查找关联记录。命令行参数可能保留在终端历史里，私密内容建议在本地界面输入。

保存的内容在本机标为已确认，等待同步。修改已有决定时加 `--replace-current` 并指定原主题和标题，只有唯一的当前确认版本才会自动关联。脚本可以继续用 `--file` 或管道传入 JSON，原有默认状态不变。

- 按 `/` 聚焦搜索，用空格组合关键词，例如 `Aurora 八点`。也能直接粘贴记录 ID。处理冲突时可选用已有内容，修改后按 Ctrl 或 ⌘ 加 Enter 保存。
- 点击「复制交接内容」可带上来源、时间和记录 ID，附件只复制文件名。「复制冲突版本」会同时列出各方内容并标注尚未裁决。
- 「刷新」只重读本地索引。「仅拉取」会应用共享记录和删除标记，保留本地待发布队列。「同步资料库」先发布全部待处理记录和删除标记，再拉取远端变化。同步失败后检查网络和待发布数，可再次同步。

### 资料库与权限

- 新建与修订保存在本机。修订生成新版本，旧附件保留在旧版。新记录的主题和标题相同时，多个有效确认版本会被标为冲突。
- 用 `cloudmem --home ./work setup --directory ./shared-work` 单独初始化工作库。再用 `cloudmem --home ./work ui` 打开。更换空间要同时更换 home 和后端存储目录。主题只用于分类。
- `python -m pip install ".[mcp]"` 后运行 `cloudmem mcp-config` 生成只读工具配置。需要允许 Agent 写入、同步和删除时才加 `--writable`。直接运行旧的 `cloudmem mcp` 仍为可写模式。详见[接入与验证](docs/agents.md)和[数据边界](SECURITY.md)。

## Agent 与存储

| 接入对象 | 当前能力 |
| --- | --- |
| **ChatGPT 桌面版（Work 本地任务）** | 提供本地 MCP 插件，可查询、归档和同步，与 DSH 共用资料库。已验证本地 MCP 链路，桌面安装仍需在实际账号上验证。[接入说明](docs/chatgpt-desktop.md) |
| **DeepSeek Harness（DSH）** | 原生插件面向 0.2.2-rc.5 与 0.3.0-rc.2 的 V4 会话，可在回答前检索历史，并把明确决定和指定目录内的交付物归档到个人资料库；同时提供原生工具供模型按需查询、保存、同步和删除。 |
| **Antigravity 与开放技能客户端** | 支持 `cloudmem agent-plugin` 生成标准 `mcp_config.json` + `SKILL.md` 插件目录（默认只读，加 `--writable` 开启写入），也可直接通过终端调用 CLI 完成跨会话回忆、冲突裁决与遗忘。[操作步骤](docs/agents.md) |
| **Cursor、Gemini CLI** | 一条命令添加用户级 MCP 配置。配置读写已测试，真实客户端会话待验证。 |
| **其他智能体框架** | 可接入同一套 CLI 或 stdio MCP。何时查记忆、何时归档，由该框架的集成决定。 |
| **ChatGPT 普通 Chat、网页版和云端 Work** | 暂未接入这套本地插件。 |
| **本地目录、WebDAV** | 内置后端。每个客户端使用独立索引，多个客户端也可以配置同一 WebDAV 目录共享资料。 |
| **中国移动云盘** | 本地目录库可手动上传、列出和合并快照。已完成真实云端往返，上传需确认。[移动云盘接入说明](docs/china-mobile.md) |

## 架构

每台机器运行自己的 CloudMem。**本地查询走 SQLite，跨设备共享通过存储后端完成。** 插件命中的短摘要会直接进入当前模型请求。Markdown、版本记录和附件原件留在共享存储，可以独立于智能体查看。CloudMem 无需部署自己的服务端。

~~~mermaid
flowchart TB
    subgraph A["设备 A"]
        D["DSH 插件、桌面本地 MCP 或 CLI"] --> P["Python 核心"]
        P <--> I["本地 SQLite"]
    end
    P <-->|"发布归档、拉取变更"| S["用户的共享存储"]
    S <-->|"同步"| B["设备 B 的 CloudMem"]
~~~

| 层 | 技术选型和职责 |
| --- | --- |
| **智能体接入** | DSH 用 JavaScript 会话钩子在回答前注入命中的资料。ChatGPT 桌面 Work 用本地 stdio MCP 按需查询、归档和同步。两端调用同一个 Python 核心。 |
| **归档与检索** | Python 3.10+，核心依赖标准库。SQLite 保存本地索引、状态和待上传队列。检索按关键词和中文片段匹配。 |
| **共享资料** | Markdown 保存可读说明，附件保留原格式，变更记录包含版本引用。同步会先发布说明和附件，再发布变更记录。接收端只下载缺失的记录，附件按需打开。 |
| **云盘适配** | Python 入口点或本地命令适配器，至少实现 `publish`、`changes` 和 `fetch`；实现可选的 `remove` 后，删除记忆时还能清理共享存储中的文件。更换网盘时，智能体插件和归档逻辑可以继续复用。[适配器开发文档](docs/providers.md) |

## 安装与接入

### ChatGPT 桌面 Work

在源码目录运行 `python -m pip install ".[mcp]"`。初始化资料库后，运行 `cloudmem chatgpt-plugin --out ./cloudmem-desktop`，将生成的 Marketplace 添加到桌面并安装 CloudMem。DSH 已使用独立配置时，生成插件也应选择同一个 `--home`。[完整安装与共用步骤](docs/chatgpt-desktop.md)

### DeepSeek Harness（DSH）

需要 Python 3.10 或更高版本。先启动一次 DSH 桌面版，让它生成 `web` profile。在 CloudMem 源码目录运行以下命令。已有资料库可跳过 `init`。使用独立资料库时，在 `init` 和 `dsh-install` 前使用相同的全局 `--home`。

~~~powershell
python -m pip install '.[dsh]'
python -m cloudmem init --directory D:\CloudMemWiki
python -m cloudmem dsh-install --profile web
python -m cloudmem doctor
~~~

完成后从原来的入口重启 DSH。DSH 使用自定义配置目录时，可给 `dsh-install` 指定 `--dsh-home`。需要归档产出时可加 `--artifact-directory <已存在的目录>`，插件会归档 DSH 自带写文件工具生成的受支持文件。

临时验证或 headless 集成可以继续用 `python -m cloudmem dsh-patch --out cloudmem.dsh.json` 生成 overlay，再通过 DSH CLI 传入 `--patch`。Windows 桌面版若未把 `dsh` 加入 PATH，可在桌面安装目录的 `resources\runtime\cli\bin` 找到 `dsh.cmd`。

需要从 profile 移除 CloudMem 时运行 `cloudmem dsh-uninstall --profile desktop`（默认 profile 为 `web`）。该命令只移除 CloudMem 的配置条目，不会删除本地资料库或共享存储中的资料。

- 「关于网关职责，最终决定由网关做鉴权和转发」「确认决定：网关只做鉴权」「记住：网关只做鉴权」可以直接归档。「关于网关职责，更正决定：业务授权归下游」会在存在唯一同名有效决定时关联上一版。
- 「上次网关职责怎么定的？」「还记得网关职责吗？」优先查询本地索引，默认返回一条相关记录和出处。
- 「上一版网关职责为什么改？」同时返回明确关联的上一版。缺少版本关联时会提示。问附件时先返回文件名，打开时才下载原件。
- 「最新的网关职责是什么？」在查询前只读刷新共享资料。共享存储暂时无法访问时，使用缓存并标注刷新状态。
- DSH 运行日志会显示本机保存、发布和失败状态。`cloudmem doctor` 检查资料库与插件文件路径，DSH 的 `--dump-config` 可核对当前 profile 是否包含 `cloudmem`。

插件同时注册四个 DSH 原生工具：`cloudmem_recall`、`cloudmem_remember`、`cloudmem_forget` 和 `cloudmem_sync`。用户明确要求查询、保存、删除或同步时，模型可以直接调用。`cloudmem_remember` 默认以 `confirmed` 保存并同步待发布记录，附件只能来自配置的附件目录。`cloudmem_forget` 删除指定记录并同步删除标记，不能撤销。当前 profile 没有 `tools` 服务时，插件会继续使用自动检索和自动归档，不注册原生工具。

同一主题出现多个当前确认版本时，召回结果会带有 `conflict: true` 和 `conflict_count`。用户确认后，模型可以在 `cloudmem_remember` 的 `supersedes` 中传入这些记录 ID，一次明确替换多个冲突版本。

2026-12-15 在 DSH 0.3.0-rc.2 的 headless profile 上验证了插件加载、自动检索注入、自动归档和四种原生工具注册；在 desktop profile 的真实会话中验证了模型调用 `cloudmem_remember`、`cloudmem_recall` 和 `cloudmem_sync`（包括本地归档与共享目录发布）。删除链路通过自动化测试和 headless 工具注册覆盖。

### 登录中国移动云盘

~~~powershell
python -m pip install ".[mobile]"
cloudmem login mobile
~~~

连接器使用官方组件的“其他”身份。同一设备上使用同一资料库的 Agent 不必各自登录。执行 `cloudmem mobile init` 申请建目录，`cloudmem mobile push MyLibrary` 申请上传整个库，两者都需要核对写入计划。用 `cloudmem mobile list` 和 `cloudmem mobile pull FILE_NAME` 选择并合并快照。普通 sync 不会上传到移动云盘。[移动云盘接入说明](docs/china-mobile.md)

### 在两台机器上共享

先在 WebDAV 服务上创建一个专用目录，再准备 `webdav.local.json`：

~~~json
{
  "url": "https://dav.example.org/remote.php/dav/files/your-account/CloudMem/",
  "username_env": "CLOUDMEM_DAV_USER",
  "password_env": "CLOUDMEM_DAV_PASSWORD"
}
~~~

将账号和应用密码配置为本机环境变量。两台机器用同一个云端目录，各自运行：

~~~powershell
cloudmem init --provider webdav --options-file webdav.local.json
cloudmem sync
~~~

配置共享后端后，运行 `cloudmem doctor --check-sync` 可以做一次只读检查，查看当前后端、远端已发布记录和待拉取数量。结果为 `empty_or_missing` 表示目前没有可见的变更记录，需要区分新库和目录配置。

使用真实 WebDAV 服务做双客户端验收时，按 [WebDAV 验证指南](docs/webdav-validation.md) 在独立目录和独立 CloudMem home 中先验证，再切换日常使用的资料库。

本地状态默认在 `~/.cloudmem`。如果该目录已经绑定本地后端，可用 `cloudmem --home <新目录> init ...` 建一个独立配置，并在生成 DSH 配置及后续同步时沿用同一个 `--home`。

### 从命令行归档和打开文件

创建 UTF-8 文件 `note.json`：

~~~json
{
  "topic": "产品架构",
  "title": "网关职责",
  "summary": "已决定将业务授权交给领域服务处理，网关保留鉴权和路由。",
  "state": "confirmed",
  "source": "架构讨论"
}
~~~

~~~powershell
cloudmem remember --file note.json
cloudmem sync
cloudmem recall '上次网关职责怎么定的'
cloudmem recall '上一版网关职责为什么改' --history
cloudmem sync --pull-only
cloudmem open RECORD_ID
cloudmem status
~~~

要同时保存原件，可给 JSON 加上 `"files": ["./diagram.svg"]`，然后用 `cloudmem open RECORD_ID --attachment diagram.svg --out ./downloaded.svg` 下载。状态支持 `draft`、`confirmed`、`verified` 和 `artifact`。可用 `previous` 引用上一版的记录 ID。

如果同一主题存在多个当前确认版本，召回结果会带有 `conflict` 标记。在归档 JSON 中加上 `"supersedes": ["记录ID", "记录ID"]` 后重新归档，可以明确替换多个冲突版本。

### 删除一条记忆

~~~powershell
cloudmem forget RECORD_ID
cloudmem sync
~~~

`forget` 会立即从本机索引移除记录，并生成一条删除标记。其他客户端同步后也会停止召回这条记录。删除标记可能包含文件名和主题，下载缓存、备份与模型历史需要自行管理。内置的 `directory`、`webdav` 和 `command` 适配器在支持 `remove` 时会一并删除共享目录中的 Markdown、附件和原变更记录；如果第三方适配器没有实现 `remove`，记录会从召回中隐藏，但共享存储中的文件仍会保留。删除不可撤销；删除当前版本后，如果它关联了上一版，上一版可能重新成为当前版本。相同内容被删除后，需要修改摘要或标题才能重新保存。

删除标记使用 0.3.0 引入的变更格式；共用同一资料库的其他客户端需要升级到 0.3.0 或更高版本。旧版本客户端遇到删除标记可能无法完成同步。

参阅[贡献指南](CONTRIBUTING.md)、[测试记录](docs/validation.md)与 [MIT 许可证](LICENSE)。
