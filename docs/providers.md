# 存储适配器开发说明

CloudMem 核心维护 SQLite 索引、待发布队列、记录格式和版本关系。存储适配器接管授权、文件命名映射、网络请求和分页。安装另一家提供方的适配器无需修改核心或 DSH 插件。

## 在 Python 包中实现适配器

从 `cloudmem.storage` 引用 `Drive` 协议。作为普通 Python 包分发，并在该包的 `pyproject.toml` 中注册入口：

~~~toml
[project.entry-points."cloudmem.drives"]
example = "my_cloudmem_drive:build_drive"
~~~

~~~python
from pathlib import Path

from cloudmem.storage import Drive


class ExampleDrive:
    def publish(self, key: str, path: Path) -> None:
        ...  # 使用提供方的原子创建操作

    def changes(self) -> list[str]:
        ...  # 完整枚举已经提交的记录 ID

    def fetch(self, key: str, target: Path) -> None:
        ...  # 下载到调用方指定的本地路径

    def remove(self, key: str) -> None:
        ...  # 可选：删除文件；文件不存在时也应成功


def build_drive(options: dict) -> Drive:
    # 在这里读取非敏感配置。授权凭证由适配器自己的凭据存储获取。
    return ExampleDrive()
~~~

适配器装在 CloudMem 所用的 Python 环境后，可运行 `cloudmem providers` 查看，再用 `cloudmem init --provider example --options-file example.local.json` 配置。入口点会执行该适配器的代码，应当按正常 Python 依赖对待。

## 三个方法的约定

| 方法 | 实现要求 |
|---|---|
| `publish(key, path)` | 将文件发布到当前资料库根目录下的相对路径。读取方看到时文件必须完整。同路径同内容的重试应成功，内容不同时应报冲突。 |
| `changes()` | 枚举 `_changes` 下完整发布的 JSON 记录，返回 24 位小写十六进制文件 ID。适配器负责完成分页，零条变更返回空列表。 |
| `fetch(key, target)` | 下载指定文件到本地目标。失败时抛出错误，避免成功返回半截文件，避免把凭证拼进错误。 |
| `remove(key)`（可选） | 删除已有文件，对不存在的文件返回成功。没有实现时，删除的记忆会在各客户端隐藏，但共享存储中的文件仍会保留。 |

路径以斜杠分隔，允许中文。适配器应以配置的资料库目录为边界。可以复用 `cloudmem.storage.key_parts` 检查路径。先发布附件和说明，再发布 `_changes/<id>.json`。每个客户端独立追加记录，失败后使用相同的文件键重试。存储提供方的授权和确认要求由适配器遵守。

删除记录时，CloudMem 先发布一条 `kind: "tombstone"` 的变更记录，再尝试用 `remove` 清理目标记录的变更文件、说明和附件。其他客户端拉取删除标记后会删除本地副本并尝试同样的清理。若适配器不能保证重试安全，可以让 `remove` 抛出错误；删除标记仍会保留，召回不会回退。

## 其他语言的适配器

使用 `cloudmem init --command 可执行文件 参数...` 配置本地命令。每次请求为标准输入上的 UTF-8 JSON。发布和下载使用 `action`、`key`、`path` 字段，成功回 `{"ok":true}`。`{"action":"changes"}` 回 `{"ok":true,"ids":["记录ID"]}`。删除使用 `{"action":"remove","key":"..."}`，文件不存在时也返回成功。命令的标准输出只保留这份 JSON。凭证由适配器自己的安全存储或环境变量提供。

## 接入验证

- 两个独立本地索引可以读写同一远端目录。A 发布之后，B 只拉缺失的记录。
- 同一归档可重试，重复下载使用缓存。任一附件上传失败时，远端变更记录尚未发布。
- 已存在的文件内容不同时会报告冲突。账号失效、目录无权限和分页中途失败会明确报错。
- 一个客户端删除后，另一个客户端的同步会停止召回该记录；支持 `remove` 的后端会同时清理共享文件。
