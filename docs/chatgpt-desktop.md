# ChatGPT 桌面版接入

CloudMem 的本地插件面向新版 ChatGPT 桌面版的 **Work 本地任务**。它也可以在支持本地 MCP 的 Codex 会话中使用。普通 Chat、网页版和仅云端运行的 Work 任务暂未接入这套本地插件。 [ChatGPT Work 与 Codex](https://help.openai.com/en/articles/20001275-chatgpt-work-and-codex)

## 生成和安装插件

在源码目录执行：

~~~powershell
python -m pip install ".[desktop]"
cloudmem chatgpt-plugin --out .\cloudmem-desktop
~~~

生成前需要初始化 CloudMem。已经在 DSH 使用 CloudMem 的用户沿用那套配置。若 DSH 使用独立配置目录，请把同一个 `--home` 放在子命令前：

~~~powershell
cloudmem --home D:\CloudMemProfile chatgpt-plugin --out .\cloudmem-desktop
~~~

生成的目录包含本地插件和 Marketplace 配置，绑定当前 Python 和 CloudMem 资料库的路径，只用于本机。需要使用附件时，生成时添加 `--artifact-directory <已存在的目录>`。

有 Codex CLI 时，可以注册刚生成的 Marketplace：

~~~powershell
codex plugin marketplace add ./cloudmem-desktop
~~~

也可以使用桌面项目的 Marketplace。将 `--out` 指向一个可写的本地项目根目录，然后在桌面打开该项目。生成器会创建 `.agents/plugins/marketplace.json`。如果项目已有 Marketplace 配置，先在独立目录生成插件，再将 `plugins/cloudmem` 目录和生成的条目合并到已有的 Marketplace。

重启新版 ChatGPT 桌面版，在插件目录中选择 **CloudMem Local** 来源，安装 **CloudMem**。在选用本地运行环境的 Work 会话中，用 `@CloudMem` 调用插件。安装与调用选项取决于客户端版本和账号配置。 [本地 Marketplace 说明](https://developers.openai.com/plugins/build/plugins#build-your-own-curated-plugin-list)

## 和 DSH 共用资料

1. 在 DSH 归档并同步一条决定，在桌面 Work 对 CloudMem 说「查一下共享资料库里最新的网关职责」。查询会先拉取共享变更，待上传条目继续留在本机。
2. 在 Work 说「把这条决定归档到 CloudMem，并同步」。随后可在 DSH 问「最新的网关职责是什么？」。
3. 查询默认返回精简的结论和出处。需要核对时，可以继续问上一版或附件。附件只在已配置的目录内归档和下载。
4. 让 Work 删除某条记录时，插件会先召回定位记录 ID，再调用 `forget` 发布删除标记。共享存储中的文件清理取决于配置的适配器是否支持 `remove`。

插件用本地标准输入输出启动 MCP，沿用已配置的存储后端。Work 按用户请求查询及归档。DSH 的回答前检索由 DSH 插件负责。
