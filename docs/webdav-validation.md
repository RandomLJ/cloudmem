# WebDAV 真实验证指南

目标：用一个真实的 WebDAV 服务和两个独立的 CloudMem home 验证跨客户端同步、附件读取和删除传播。请使用独立目录和独立客户端。

## 1. 准备服务

1. 选一个可用的 WebDAV 服务（如 Nextcloud、坚果云、InfiniCLOUD，或单位/家庭的 NAS）。确认 WebDAV 已启用，并且客户端能通过 HTTPS 访问。
2. 在服务里新建一个**专用空目录**，例如 `CloudMemTest`。把它的 WebDAV URL 记下来，末尾保留 `/`，例如：

   ```text
   https://dav.example.org/remote.php/dav/files/your-account/CloudMemTest/
   ```

3. 准备 WebDAV 用户名和应用密码（不是登录密码）。不同服务的叫法可能是“应用密码”“授权密码”或“WebDAV 密码”。

> CloudMem 当前要求 HTTPS；`http://localhost`、`http://127.0.0.1` 和 `http://[::1]` 例外，仅用于本机测试。自签名证书不会被自动信任。

## 2. 把凭据放进环境变量

密码不要发到对话里，也不要写进仓库。推荐在 PowerShell 中写入当前用户的用户级环境变量：

```powershell
[Environment]::SetEnvironmentVariable('CLOUDMEM_DAV_USER', '你的 WebDAV 用户名', 'User')
[Environment]::SetEnvironmentVariable('CLOUDMEM_DAV_PASSWORD', '你的应用密码', 'User')
```

写入后，**新开的 PowerShell 才能读到它们**。如果希望 DSH 里的代理也能直接运行验证，需要重启一次 DSH 桌面应用；如果不重启，也可以在那个新 PowerShell 里手动执行第 4 步的命令。

如果只做一次性验证，也可以只在当前 PowerShell 会话里设置：

```powershell
$env:CLOUDMEM_DAV_USER = '你的 WebDAV 用户名'
$env:CLOUDMEM_DAV_PASSWORD = '你的应用密码'
```

## 3. 创建只含配置的 JSON 文件

在仓库外新建一个文件，例如 `D:\CloudMemWebDavTest\webdav.local.json`：

```json
{
  "url": "https://dav.example.org/remote.php/dav/files/your-account/CloudMemTest/",
  "username_env": "CLOUDMEM_DAV_USER",
  "password_env": "CLOUDMEM_DAV_PASSWORD"
}
```

这个文件只保存 URL 和两个环境变量名称，不保存密码。`url` 使用第 1 步记下的地址。

## 4. 初始化并与两个客户端验收

用独立目录作为两个客户端的数据 home，避免影响日常资料库：

```powershell
cloudmem providers

cloudmem --home D:\CloudMemWebDavTest\client-a init `
  --provider webdav `
  --options-file D:\CloudMemWebDavTest\webdav.local.json

cloudmem --home D:\CloudMemWebDavTest\client-b init `
  --provider webdav `
  --options-file D:\CloudMemWebDavTest\webdav.local.json

cloudmem --home D:\CloudMemWebDavTest\client-a doctor --check-sync
```

创建 `D:\CloudMemWebDavTest\note.json`（UTF-8）：

```json
{
  "topic": "网关职责",
  "title": "网关职责",
  "summary": "网关负责鉴权和路由。",
  "state": "confirmed",
  "source": "WebDAV 验收"
}
```

然后在 `client-a` 写入这条记录并同步：

```powershell
cloudmem --home D:\CloudMemWebDavTest\client-a remember --file D:\CloudMemWebDavTest\note.json
cloudmem --home D:\CloudMemWebDavTest\client-a sync
cloudmem --home D:\CloudMemWebDavTest\client-b sync
cloudmem --home D:\CloudMemWebDavTest\client-b recall '上次网关职责怎么定的'
```

后续检查：

- `client-a` 的附件上传后，`client-b` 能按内容哈希下载；
- `client-a` 执行 `forget` 后，`client-b` 同步时停止召回并尝试清理远端文件；
- 远端路径包含中文和空格时，发布、拉取和删除都正常。

注意：`doctor --check-sync` 只读检查 `_changes` 目录，不主动创建远端目录。首次执行 `sync` 时才会创建并发布内容。如果返回 `empty_or_missing`，而两个客户端都还没执行过 `sync`，这是正常现象。

## 5. 安全与收尾

- 验证期间只使用专用目录 `CloudMemTest`，不要把它和现有 `D:\CloudMemWiki` 混用。
- 验证完成后可以删除两个测试 home 和远端测试目录，并清除环境变量：

  ```powershell
  [Environment]::SetEnvironmentVariable('CLOUDMEM_DAV_USER', $null, 'User')
  [Environment]::SetEnvironmentVariable('CLOUDMEM_DAV_PASSWORD', $null, 'User')
  ```

- 要把日常资料库切换到 WebDAV 是另一个步骤：需要用一个**全新的** CloudMem home 初始化 WebDAV，再把 DSH 插件配置指向它。不要直接在 `C:\Users\Example\.cloudmem` 上更换后端，当前实现会拒绝一个已绑定其他后端的配置目录。
