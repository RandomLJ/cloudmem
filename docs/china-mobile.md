# 中国移动云盘 · 手动快照

适用于 0.5.1 起的本地目录库。把多个 Agent 接到同一个本地 CloudMem，由用户单独在终端操作云盘。普通的 CLI、DSH 或 MCP 记忆操作无需移动云盘授权。控制台的「已同步」只表示已写入所配置的后端。如果后端是本地目录，就仍需单独上传快照。

## 授权归属

[中移互联网官方组件 2.0.4](https://skillhub.cn/skills/org-vt43r0t0/cm-cloud-manage) 按宿主编码、profile 和组件身份隔离本地凭据。CloudMem 没有单独的官方应用编码。连接器仅在调用官方组件的子进程中选择其支持的通用身份 `other`，不会把宿主识别为 Codex 或改动系统环境。实际目录由服务端返回，验收时为 `/AI空间/第三方智能体/其他/CloudMem`。

同一设备、同一系统用户和同一 profile 下可复用有效授权。其他使用相同官方组件和通用身份的工具也可能访问该范围。CloudMem 文件夹用于组织数据，不能提供应用级访问隔离。换设备、账号、profile、授权撤销或过期时，可能需要重新登录。不同机器应核实账号和目录一致。

旧版自动识别宿主。升级后如需核对旧凭据，可运行 `cloudmem login mobile --status --host-scope`。不会复制、迁移或撤销原有票据。快照命令始终使用通用身份。若需要名为 CloudMem 的独立授权主体，需另走[移动云盘开放平台接入流程](https://open.yun.139.com/open/index.html#/help-document-new/index?type=STANDARD&id=77)，不能通过修改客户端显示名实现。

## 第一次使用

从源码目录安装。以下示例使用专用本地资料库。每个接入的 Agent 都应指向这个 home 的绝对路径。

~~~sh
python -m pip install ".[mobile]"
cloudmem --home ./my-cloudmem setup
cloudmem --home ./my-cloudmem login mobile
cloudmem --home ./my-cloudmem mobile init
~~~

首次运行会下载并校验固定版本的官方组件。若返回授权链接，在官方页面完成操作后重新执行登录命令。不要分享链接、验证码、访问令牌或整个 home。用 `login mobile --status` 检查本地票据，实际可用性以在线目录查询为准。已有可用凭据时可直接执行 `mobile init`。

如果 CloudMem 文件夹不存在，init 会返回建目录计划。核对 destination、action 后执行以下命令。将 PLAN_ID 替换为本次计划 ID。

~~~sh
cloudmem --home ./my-cloudmem mobile confirm PLAN_ID
~~~

确认后才会执行。计划失效时重新检查云端状态后再生成。不要在脚本里自动确认。需要非默认 profile 时，在登录命令中指定 `--profile NAME`，并对所有后续操作使用 `mobile --profile NAME init` 这样的格式。

## 上传

先在此库中保存需要共享的内容。上传前请核对**整个库**，其中包括历史版本、所有原附件、来源和撤回标记。

~~~sh
cloudmem --home ./my-cloudmem ui
cloudmem --home ./my-cloudmem mobile push ProjectA
cloudmem --home ./my-cloudmem mobile confirm PLAN_ID
~~~

关闭 UI 服务后再在同一个终端执行下一行，或使用另一终端。push 同步本地目录并生成冻结计划。库名限 1–32 位英文字母、数字和下划线，仅用于命名，**不会按主题过滤**。显示 confirmation_required 时数据尚未上传。确认后收到 uploaded 表示平台回执成功。same_name_exists 表示存在同名文件，未重新上传或校验其内容。

## 拉取并合并

在另一设备安装相同版本并完成 setup 和授权。列出可用快照，使用实际的完整文件名替换 FILE_NAME。

~~~sh
cloudmem --home ./other setup
cloudmem --home ./other login mobile
cloudmem --home ./other mobile list
cloudmem --home ./other mobile pull FILE_NAME
cloudmem --home ./other ui
~~~

pull 会校验快照文件名中的 SHA-256 和各附件校验值、合并本地目录、应用撤回标记并保留并发版本。已有同 ID 的不同内容会触发错误。请只选择自己信任的快照，必要时先用空 home 检查内容。多个设备分别改动后，可逐个拉取各端快照，解决冲突后重新上传。没有后台自动轮询。

## 数据边界

- 快照为未加密 ZIP。文件名中的摘要用于校验完整性，不能验证上传者身份。一个快照最多 10,000 项、总内容 512 MiB，单附件最多 100 MiB。
- 只包含索引中的记录和附件字节。接收方重建 Markdown。不会打包配置、SQLite、授权组件、密钥库或旁边未归档的文件。主动归档进库的敏感信息仍会随快照发布。
- 未确认计划的快照保留在 home 下的 mobile-transfers 目录。确认成功后清理本次暂存文件。失败、超时或取消时需核对本地和云端，避免重复执行。
- 删除会在后续快照传播撤回标记。**历史云端 ZIP 仍保存原内容**，需由用户在官方客户端手动清理。授权范围由官方组件决定。
- 仅支持本地 directory 后端。WebDAV 自身可以跨客户端同步，无需再套此快照流程。
