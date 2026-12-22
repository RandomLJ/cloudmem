# 换盘与回退 · Changing storage

每个 home 只绑定一个后端。换盘时先将所有客户端上的待发布内容逐一核对并同步，暂停写入，再操作原库。下例从默认库复制到新的本地目录。目标也可改用 [WebDAV](webdav-validation.md) 或实现[存储协议](providers.md)的适配器。

Use a dedicated, empty destination. Pause writers and review pending changes on every client. Sync each client after checking what will be published. The commands below use the default home as the source. For a different source, put its --home argument before copy-to.

~~~sh
cloudmem doctor --check-sync
cloudmem sync --pull-only
cloudmem --home ./next setup --directory ./new-storage
cloudmem copy-to ./next
cloudmem copy-to ./next --apply
cloudmem --home ./next doctor --check-sync
cloudmem --home ./next ui
~~~

要切换到 WebDAV，先创建独立的远端目录，按指南设置环境变量，然后把上面的第三行替换为以下命令。不要同时执行两个初始化命令。

To move to WebDAV, create a dedicated remote collection, set the environment variables in the guide and replace the third line above with this command.

~~~sh
cloudmem --home ./next init --provider webdav --options-file webdav.local.json
~~~

- 默认只预览数量和目标 home，不传输记录。检查目标配置后再加 --apply。实际执行会传输所有已发布版本（含草稿）、Markdown、附件和撤回标记，逐文件回读并核对目标索引。使用私有存储，内容是明文。
- 源库有待发布内容、源索引与后端不一致、目标有其他记录时会停止。复制按记录提交，中途失败可能留下部分文件。保持两边暂停写入，修复问题后对同一个目标重试。
- 看到 verified 后，核对资料，再用原参数卸载旧接入，指定新 home 的绝对路径重新接入。其他设备各自建新 home，接入同一新后端并拉取。旧库保持不变。新库开始写入后，直接切回旧库会看不到新增内容。
- 中国移动云盘目前走[手动快照](china-mobile.md)，不作为 copy-to 的直接目标。可先复制到本地目录库，再按需上传快照。

Preview first. Applying copies all published revisions including drafts, Markdown, attachments and withdrawal markers in plaintext. Each file is read back and the destination index is compared. A failed copy may leave partial data. Keep writers paused and retry the same destination. A target with unrelated records is refused. After verification, inspect the new home and reconnect each client with its absolute path. On other devices create separate homes and pull from the new backend. The original library remains available. New writes do not propagate back to it. China Mobile uses manual snapshots of directory libraries.
