# Desktop and upgrades · 桌面版与升级

These instructions cover the 0.7 development branch. The public 0.6.0 release runs its UI in the foreground and has no self-updater.

## 从 0.6.0 第一次升级

1. 运行 `cloudmem doctor`，确认版本、Python 路径、资料库路径和待同步数量。自定义库要沿用原有的 `--home` 绝对路径。先停用正在写入的客户端，旧版终端按 Ctrl+C 退出。无需为了升级发布待同步内容。
2. 使用新版 Windows MSI 安装本地界面，或在原虚拟环境内运行 `python -m pip install --upgrade ./下载的文件.whl`，把文件名换成实际路径。需要延续现有 Agent 接入时，使用原虚拟环境、相同的可选依赖和相同的库路径。安装包和原来的 Python 是两个独立环境。
3. 桌面快捷方式默认打开 `~/.cloudmem` 或环境变量 `CLOUDMEM_HOME` 指定的库。已有独立工作库请在原命令中保留 `--home`。不要把资料库放进软件安装目录。若资料库看似空白，先核对路径，不要重新绑定存储。
4. 打开原库，核对历史、附件和待同步数量，重启 Agent。升级不会改写 Agent 配置。Python 路径变更时请重新接入。第一次升级会为旧索引创建备份并增加索引，不修改共享文件格式。

## 日常使用

| 操作 | 入口 |
| --- | --- |
| 打开或重新打开 | Windows 桌面或开始菜单的 CloudMem、系统托盘、`cloudmem ui` |
| 管理本机服务 | 设置与更新、`cloudmem ui --status`、`cloudmem ui --stop` |
| 检查并安装 | 设置与更新 → 检查更新 → 更新并重新启动，或 `cloudmem update` |
| 只检查 | `cloudmem update --check` |
| 登录 Windows 后自动启动 | 带托盘的桌面安装或独立虚拟环境在设置中开启。卸载前关闭此选项并退出服务 |
| 在终端运行 | `cloudmem ui --foreground` 或 `cloudmem ui --demo`，Ctrl+C 退出 |

Windows 的 MSI 是当前用户安装，包含运行界面所需的 Python 和托盘依赖。macOS 的开发构建需将应用拖到本地可写的 Applications 目录后运行。桌面构建面向本地资料库管理，MCP、DSH 配置工具和移动云盘的可选依赖仍按接入文档安装到 Agent 使用的 Python 环境。Windows 虚拟环境可安装 `.[tray]` 增加托盘。其他平台使用网页里的停止按钮。

默认不自动检查版本，不注册登录启动。开启自动更新后，每次启动新的后台服务时，CloudMem 会尝试从 GitHub 安装最新正式版。离线时继续使用原版本。手动更新前暂停使用同一安装的其他资料库和 Agent，更新后重新打开它们。仅更新当前安装的 CloudMem 核心。Python、系统依赖和桌面运行时的更新仍需安装相应软件包。源码、可编辑安装和系统 Python 只支持检查。运行 `cloudmem --version` 查看实际版本。

## 备份与恢复

升级前为当前库备份本机配置、SQLite 索引和待同步目录，保存在 `<home>/backups/`。其他库在各自首次需要迁移时备份。备份为明文，可能包含已撤回内容及私有配置。请自行保护和清理。共享目录、WebDAV、远端快照和凭据需单独备份。

本地索引迁移在 SQLite 事务中完成，遇到未知的新格式会拒绝打开。更新会在独立进程用索引副本检查新程序和界面资源，替换后再检查一次。检查失败会尝试还原原程序。断电、进程被强制结束或磁盘故障时可能需要手动恢复。

恢复前暂停全部写入并复制当前 home 留底。将同一次备份复制到空的新 home，使用匹配的程序版本和 `--home` 检查恢复结果。配置仍指向原存储，在确认待发布记录、删除标记和其他设备的后续变动之前，不要同步。不要在同一时间用原库和恢复副本写入。

## Operating notes

Keep the same Python environment for existing agent integrations. On 0.6.0 first upgrade manually with the new wheel or desktop installer. For later versions use **设置与更新** or `cloudmem update`. Use `--check` to inspect the release without installing it. Close writers first. Start and stop the background dashboard with `cloudmem ui` and `cloudmem ui --stop`. Foreground and demo sessions still use Ctrl+C.

Updates trust the project's GitHub release metadata and compare the wheel against its SHA-256 digest. There is no separate publisher signature. The updater handles the pure Python application in a desktop install or a virtual environment. Keep the runtime and extras up to date separately. Backups under the selected home's `backups` folder contain plaintext local state and the outbox. Back up shared storage separately. For recovery, pause writers, preserve the current home, copy a backup to an empty home and verify it offline before syncing.
