# Install CloudMem 1.0.0

English · [简体中文](#简体中文)

## English

### What you get

`install.py` is a self-contained Python 3.10+ standard-library installer. It does not need Git, a clone of this repository, or an activated environment.

- Downloads the exact `cloudmem-1.0.0-py3-none-any.whl` asset from the GitHub release `v1.0.0` (`RandomLJ/cloudmem`).
- Reads the expected SHA-256 digest from the GitHub release API and refuses to install if the downloaded wheel does not match it.
- Installs `[mcp,dsh]` by default into a dedicated, user-owned virtual environment. Use `--core` for the core package only.
- Makes no global changes: no system-wide Python packages, no PATH edits, no registry edits, and no changes to other environments.
- Never pipes remote code into a shell or interpreter. The wheel is downloaded to a temporary file, checked, and installed locally with pip.
- Is safe to rerun: an installer-managed environment is verified and reused when complete, and an existing directory created elsewhere is never overwritten.
- Supports paths containing spaces.

### Download the installer once, then run it

Download `install.py` to a local file and run that file. Do not pipe downloads into a shell or Python interpreter.

macOS or Linux:

```sh
curl -fsSL -o install.py https://raw.githubusercontent.com/RandomLJ/cloudmem/v1.0.0/install.py
python3 install.py
```

Windows PowerShell:

```powershell
Invoke-WebRequest -Uri https://raw.githubusercontent.com/RandomLJ/cloudmem/v1.0.0/install.py -OutFile install.py
py -3 install.py
```

You can read `install.py` before running it. If you already have the file from another trusted source, run it directly with Python 3.10 or newer.

### Preview first

`--dry-run` prints the release source, target environment, extras, pip requirement, and post-install plan without making network requests or changing files, environments, or client settings.

```sh
python3 install.py --dry-run
python3 install.py --dry-run --core
python3 install.py --dry-run --wheel "./downloads/cloudmem-1.0.0-py3-none-any.whl"
```

To preview a custom environment path with spaces:

```sh
python3 install.py --dry-run --venv "./My CloudMem Env"
```

### Options

| Option | Purpose |
| --- | --- |
| `--wheel PATH` | Install a reviewed local CloudMem 1.0.0 wheel instead of downloading from GitHub. The wheel must be a valid zip with CloudMem 1.0.0 metadata; its SHA-256 is computed and shown. |
| `--venv DIR` | Choose the dedicated virtual environment directory. Paths with spaces are supported. |
| `--core` | Install only the core package, without the default `[mcp,dsh]` extras. |
| `--dry-run` | Show the plan without downloading, creating, or changing anything. |
| `--connect` | Opt in to starting the interactive client-connection flow after installation. CloudMem still shows its own plan and requires explicit consent. |
| `--dashboard` (alias `--ui`) | Launch the local CloudMem dashboard after installation. |
| `--version` | Print the installer version. |
| `-h`, `--help` | Show help. |

### Default environment location

| Platform | Default dedicated environment |
| --- | --- |
| Windows | `%LOCALAPPDATA%\CloudMem\venv` |
| macOS | `~/Library/Application Support/CloudMem/venv` |
| Linux | `${XDG_DATA_HOME:-~/.local/share}/cloudmem/venv` |

Use `--venv` to put it somewhere else. The target must be absent, empty, or an environment previously created by this installer. The installer records ownership in a `.cloudmem-installer.json` marker inside that environment. A non-empty directory without the marker is refused rather than modified or deleted.

### Install examples

```sh
python3 install.py
python3 install.py --core
python3 install.py --venv "/path with spaces/CloudMem Env"
python3 install.py --wheel "./downloads/cloudmem-1.0.0-py3-none-any.whl"
```

Windows PowerShell:

```powershell
py -3 install.py
py -3 install.py --core
py -3 install.py --venv "$env:LOCALAPPDATA\CloudMem Test\venv"
py -3 install.py --wheel ".\downloads\cloudmem-1.0.0-py3-none-any.whl"
```

With `--core`, the installer runs pip with only the core requirement. Without it, pip installs the wheel with the `mcp` and `dsh` extras and their dependencies inside the dedicated environment. Dependencies are fetched by pip from the package index configured for that environment.

### Local wheel

For an offline or mirrored install, download the wheel file yourself, review it, and pass it with `--wheel`:

```text
https://github.com/RandomLJ/cloudmem/releases/download/v1.0.0/cloudmem-1.0.0-py3-none-any.whl
```

For a local wheel, the installer does not contact GitHub. It verifies that the file is a wheel containing CloudMem 1.0.0 metadata, prints its SHA-256, and installs only that file. Only use a wheel you trust or obtained from the official release.

### Connect clients and open the dashboard (optional)

Client configuration is strictly opt-in.

- The installer never supplies a pre-authorization override to `cloudmem connect`.
- In an interactive terminal, the installer offers client connection with a prompt that defaults to **No**. If you accept, CloudMem prints the exact configuration plan and asks for its own explicit consent before writing anything.
- `--connect` opts in to starting that interactive flow; it does not bypass CloudMem's consent prompt. In a non-interactive session it only prints the command to run later.
- The dashboard is launched only if you accept the installer prompt (default **No**) or pass `--dashboard` / `--ui`.

```sh
python3 install.py --connect
python3 install.py --connect --dashboard
```

The executable path is printed at the end of installation. It is:

- macOS and Linux: `<venv>/bin/cloudmem`
- Windows: `<venv>\Scripts\cloudmem.exe`

### Convenient terminal commands

macOS or Linux (the assignment below uses the Linux default path; replace it with the path printed by the installer if you use another location):

```sh
CLOUDMEM="$HOME/.local/share/cloudmem/venv/bin/cloudmem"
"$CLOUDMEM" --version
"$CLOUDMEM" doctor
"$CLOUDMEM" connect --dry-run
"$CLOUDMEM" connect
"$CLOUDMEM" ui
```

If the path contains spaces, the quoted `"$CLOUDMEM"` form still works:

```sh
CLOUDMEM="/path with spaces/CloudMem Env/bin/cloudmem"
"$CLOUDMEM" doctor
```

Windows PowerShell:

```powershell
$CloudMem = "$env:LOCALAPPDATA\CloudMem\venv\Scripts\cloudmem.exe"
& $CloudMem --version
& $CloudMem doctor
& $CloudMem connect --dry-run
& $CloudMem connect
& $CloudMem ui
```

For a custom Windows path with spaces:

```powershell
$CloudMem = "D:\Apps\CloudMem Env\Scripts\cloudmem.exe"
& $CloudMem doctor
```

You can also activate the environment for the current terminal only. This does not change system or user-wide settings.

macOS or Linux:

```sh
source "/path with spaces/CloudMem Env/bin/activate"
cloudmem --version
```

Windows PowerShell:

```powershell
& "D:\Apps\CloudMem Env\Scripts\Activate.ps1"
cloudmem --version
```

### Rerunning and removal

Rerunning the same command is safe. If the environment is complete and already has CloudMem 1.0.0 plus the requested extras, the installer verifies it and skips downloading and reinstalling. If the environment is missing there, it resumes in place. Changing from `--core` to the default extras adds the extras without removing existing packages; using `--core` later keeps already-installed extras.

No PATH entry or global package was created. To remove the installation, stop any CloudMem dashboard service you started, then remove only the dedicated environment directory printed by the installer. Client configuration written by an approved `cloudmem connect` run is separate and can be reviewed or removed with CloudMem's client configuration commands.

### Troubleshooting

- **GitHub API fails or is rate-limited:** download `cloudmem-1.0.0-py3-none-any.whl` from the official release and rerun with `--wheel PATH`.
- **Digest mismatch:** installation stops and nothing is installed. Do not bypass the check; retry the download or use a verified local wheel.
- **Target already exists:** choose a new `--venv` path. The installer refuses to modify environments it did not create.
- **Virtual environment creation fails:** make sure Python 3.10+ includes `venv` and `ensurepip` (on some Linux distributions this is a separate `python3-venv` package), then rerun the same command.
- **Client configuration needs attention:** run the printed `cloudmem connect --dry-run` command, then `cloudmem connect` and review the plan before confirming.

### Copyable prompt for delegating the install to an AI assistant

Copy the text below when asking an AI assistant with terminal access to install CloudMem for you:

```text
Please install CloudMem 1.0.0 on this machine from the official repository RandomLJ/cloudmem, following these rules:

1. Obtain the official installer install.py by downloading it to a local file (release tag v1.0.0) or using the local copy I provide. Review it if needed. Never pipe remote code into a shell or Python interpreter.
2. Run `python install.py --dry-run` first and show me the plan. Wait for my go-ahead before changing anything.
3. Do not clone the repository. Do not use or modify system/global Python, PATH, or other virtual environments. Install into the installer's dedicated per-user virtual environment, or into a new --venv path if I specify one.
4. Install the default [mcp,dsh] extras unless I ask for --core. Paths with spaces must remain correctly quoted.
5. Never overwrite an existing environment or directory that was not created by this installer. If the target is occupied, stop and ask me for a new path.
6. Verify the downloaded wheel digest through the release metadata; never bypass a digest mismatch. If GitHub is unavailable, ask me for a reviewed local wheel and use --wheel.
7. Do not write AI client configuration unless I explicitly approve CloudMem's connection plan. Never supply a non-interactive consent override to cloudmem connect. Do not launch the dashboard unless I ask.
8. When finished, report the executable path and the exact commands to check the version, run doctor, connect clients, and open the dashboard. Do not touch my real libraries or profiles without my consent.
```

## 简体中文

### 安装内容

`install.py` 是一个仅依赖 Python 3.10+ 标准库的独立安装脚本，不需要 Git、克隆仓库或预先激活虚拟环境。

- 从 GitHub 正式版 `v1.0.0`（仓库 `RandomLJ/cloudmem`）下载精确的 `cloudmem-1.0.0-py3-none-any.whl`。
- 通过 GitHub Release API 读取该文件的 SHA-256 摘要，下载文件不匹配时拒绝安装。
- 默认把 `[mcp,dsh]` 安装到独立的用户级虚拟环境；加 `--core` 只安装核心包。
- 不做全局改动：不修改系统 Python、PATH 或注册表，也不覆盖其他环境。
- 不把远程代码通过管道交给 Shell 或解释器执行。wheel 先下载到临时文件，校验后再由 pip 本地安装。
- 可安全重复运行：安装器创建的环境完整时直接校验复用；不是安装器创建的非空目录一律不覆盖。
- 支持包含空格的路径。

### 先下载脚本，再本地运行

请先把 `install.py` 下载到本地文件再运行，不要把下载内容直接通过管道交给 Shell 或 Python。

macOS 或 Linux：

```sh
curl -fsSL -o install.py https://raw.githubusercontent.com/RandomLJ/cloudmem/v1.0.0/install.py
python3 install.py
```

Windows PowerShell：

```powershell
Invoke-WebRequest -Uri https://raw.githubusercontent.com/RandomLJ/cloudmem/v1.0.0/install.py -OutFile install.py
py -3 install.py
```

运行前可以先阅读 `install.py`。如果你已经从其他可信来源取得该文件，直接用 Python 3.10 或更高版本运行即可。

### 先预览

`--dry-run` 只打印下载来源、目标环境、额外依赖、pip 安装要求和安装后计划；不会发起网络请求，也不会创建或修改任何文件、环境或客户端配置。

```sh
python3 install.py --dry-run
python3 install.py --dry-run --core
python3 install.py --dry-run --wheel "./downloads/cloudmem-1.0.0-py3-none-any.whl"
```

预览带空格的自定义环境路径：

```sh
python3 install.py --dry-run --venv "./My CloudMem Env"
```

### 选项

| 选项 | 用途 |
| --- | --- |
| `--wheel PATH` | 使用已审阅的本地 CloudMem 1.0.0 wheel，不访问 GitHub 下载。脚本会检查 wheel 元数据是否为 CloudMem 1.0.0，并计算、显示 SHA-256。 |
| `--venv DIR` | 指定独立虚拟环境目录，支持带空格的路径。 |
| `--core` | 只安装核心包，不安装默认的 `[mcp,dsh]`。 |
| `--dry-run` | 只显示计划，不下载、不创建、不修改。 |
| `--connect` | 选择在安装后进入交互式客户端接入流程；CloudMem 仍会展示变更计划并要求你明确确认。 |
| `--dashboard`（别名 `--ui`） | 安装后启动本地 CloudMem 仪表板。 |
| `--version` | 显示安装器版本。 |
| `-h`、`--help` | 显示帮助。 |

### 默认环境位置

| 平台 | 默认独立环境 |
| --- | --- |
| Windows | `%LOCALAPPDATA%\CloudMem\venv` |
| macOS | `~/Library/Application Support/CloudMem/venv` |
| Linux | `${XDG_DATA_HOME:-~/.local/share}/cloudmem/venv` |

可以用 `--venv` 改到其他位置。目标目录必须不存在、为空，或由本安装器之前创建。安装器会在自己创建的环境里写入 `.cloudmem-installer.json` 归属标记；没有该标记的非空目录会被拒绝，而不是被覆盖或删除。

### 安装示例

```sh
python3 install.py
python3 install.py --core
python3 install.py --venv "/path with spaces/CloudMem Env"
python3 install.py --wheel "./downloads/cloudmem-1.0.0-py3-none-any.whl"
```

Windows PowerShell：

```powershell
py -3 install.py
py -3 install.py --core
py -3 install.py --venv "$env:LOCALAPPDATA\CloudMem Test\venv"
py -3 install.py --wheel ".\downloads\cloudmem-1.0.0-py3-none-any.whl"
```

使用 `--core` 时只安装核心包；默认情况下 pip 会把 wheel 连同 `mcp`、`dsh` 额外依赖一起安装到这个独立环境。依赖由 pip 从该环境配置的软件包索引获取。

### 本地 wheel

离线或使用镜像时，可以自行下载并审阅 wheel，再用 `--wheel` 指定：

```text
https://github.com/RandomLJ/cloudmem/releases/download/v1.0.0/cloudmem-1.0.0-py3-none-any.whl
```

指定本地 wheel 时安装器不会访问 GitHub；它会确认文件是包含 CloudMem 1.0.0 元数据的 wheel，显示 SHA-256，并只安装该文件。请只使用可信或来自官方发布页的文件。

### 接入客户端与打开仪表板（可选）

客户端配置必须由你主动选择：

- 安装器不会向 `cloudmem connect` 传入任何跳过确认的参数。
- 在交互式终端中，安装器会询问是否接入客户端，默认是**否**。如果你同意，CloudMem 会列出具体配置计划，并在写入前再次要求你明确确认。
- `--connect` 表示选择进入该交互流程，不会跳过 CloudMem 的确认。非交互终端下只会打印以后可运行的命令。
- 只有你接受安装器询问（默认**否**）或显式传入 `--dashboard` / `--ui` 时才会启动仪表板。

```sh
python3 install.py --connect
python3 install.py --connect --dashboard
```

安装结束时会打印可执行文件路径：

- macOS / Linux：`<venv>/bin/cloudmem`
- Windows：`<venv>\Scripts\cloudmem.exe`

### 常用终端命令

macOS 或 Linux（以下使用 Linux 默认路径；其他位置请替换为安装器打印的路径）：

```sh
CLOUDMEM="$HOME/.local/share/cloudmem/venv/bin/cloudmem"
"$CLOUDMEM" --version
"$CLOUDMEM" doctor
"$CLOUDMEM" connect --dry-run
"$CLOUDMEM" connect
"$CLOUDMEM" ui
```

路径带空格时，带引号的 `"$CLOUDMEM"` 仍然有效：

```sh
CLOUDMEM="/path with spaces/CloudMem Env/bin/cloudmem"
"$CLOUDMEM" doctor
```

Windows PowerShell：

```powershell
$CloudMem = "$env:LOCALAPPDATA\CloudMem\venv\Scripts\cloudmem.exe"
& $CloudMem --version
& $CloudMem doctor
& $CloudMem connect --dry-run
& $CloudMem connect
& $CloudMem ui
```

自定义带空格的 Windows 路径：

```powershell
$CloudMem = "D:\Apps\CloudMem Env\Scripts\cloudmem.exe"
& $CloudMem doctor
```

也可以只在当前终端激活该环境，这不会改动系统或用户级设置。

macOS 或 Linux：

```sh
source "/path with spaces/CloudMem Env/bin/activate"
cloudmem --version
```

Windows PowerShell：

```powershell
& "D:\Apps\CloudMem Env\Scripts\Activate.ps1"
cloudmem --version
```

### 重复运行与移除

重复运行同一命令是安全的。如果环境中已经完整安装了 CloudMem 1.0.0 及所需额外依赖，安装器会校验后跳过下载和重装；如果环境由安装器创建但安装未完成，会原地继续。先装 `--core` 再运行默认安装会补装额外依赖且保留已有包；之后再使用 `--core` 不会卸载已安装的额外依赖。

安装器没有添加 PATH 项或全局包。卸载时，先停止你启动过的 CloudMem 仪表板服务，再只删除安装器打印的独立环境目录。由你确认过的 `cloudmem connect` 写入的客户端配置是独立的，可以用 CloudMem 的客户端配置命令检查或移除。

### 常见问题

- **GitHub API 无法访问或触发限流：** 从官方发布页手动下载 `cloudmem-1.0.0-py3-none-any.whl`，改用 `--wheel PATH`。
- **摘要不匹配：** 安装会停止，不会安装任何内容。不要绕过校验；请重新下载，或改用已验证的本地 wheel。
- **目标目录已存在：** 换一个新的 `--venv` 路径。安装器不会修改不是自己创建的环境。
- **创建虚拟环境失败：** 确认 Python 3.10+ 带 `venv` 和 `ensurepip`（部分 Linux 发行版需另装 `python3-venv`），然后重新运行同一命令。
- **客户端配置需要处理：** 先运行安装器打印的 `cloudmem connect --dry-run`，再运行 `cloudmem connect`，审阅计划后确认。

### 可复制给 AI 助手的安装提示词

需要让有终端权限的 AI 助手代为安装时，复制下面的内容：

```text
请从官方仓库 RandomLJ/cloudmem 为我安装 CloudMem 1.0.0，并遵守以下规则：

1. 先把官方安装脚本 install.py（正式版标签 v1.0.0）下载到本地文件，或使用我提供的本地副本；如有需要先审阅。绝不把远程代码通过管道交给 Shell 或 Python 解释器执行。
2. 先运行 `python install.py --dry-run` 并把计划给我看；在我明确同意前不要做任何改动。
3. 不要克隆仓库，不要使用或修改系统/全局 Python、PATH 或其他虚拟环境。请安装到安装器默认的独立用户虚拟环境；如果我指定路径，则使用新的 --venv 路径。
4. 除非我要求 --core，否则安装默认的 [mcp,dsh] 额外依赖。所有带空格的路径必须正确加引号。
5. 绝不覆盖不是该安装器创建的环境或目录。如果目标已被占用，请停下来向我确认新的路径。
6. 通过正式版发布元数据校验 wheel 摘要；绝不绕过摘要不匹配。如果 GitHub 无法访问，请向我索取已审阅的本地 wheel 并使用 --wheel。
7. 未经我明确同意，不要写入 AI 客户端配置，也不要跳过 cloudmem connect 的交互确认。未经我要求不要启动仪表板。
8. 完成后请告诉我可执行文件路径，以及检查版本、运行 doctor、接入客户端和打开仪表板的准确命令。未经我同意不要触碰我的真实资料库或配置。
```
