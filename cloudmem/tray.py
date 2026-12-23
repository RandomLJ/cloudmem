"""Optional Windows shell integration. No startup entry without explicit opt-in."""

import os
from pathlib import Path
import subprocess
import sys
from threading import Thread
import webbrowser


def startup(home, enabled=None):
    if os.name != "nt":
        return None
    import winreg
    from .service import runtime
    from .updates import supported

    python = Path(sys.executable).with_name("pythonw.exe")
    if not python.exists() or not supported():
        return None
    name = "CloudMem-" + runtime(home).stem
    command = subprocess.list2cmdline([str(python), "-m", "cloudmem", "--home", str(home), "ui", "--no-browser"])
    key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    access = winreg.KEY_READ | (winreg.KEY_SET_VALUE if enabled is not None else 0)
    try:
        reg = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, access)
    except FileNotFoundError:
        if not enabled:
            return False
        reg = winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, access)
    with reg:
        try:
            current = winreg.QueryValueEx(reg, name)[0]
        except FileNotFoundError:
            current = None
        if enabled is None:
            return current == command
        if current and current != command:
            raise ValueError("另一个安装已为此资料库设置自动启动，请从原安装关闭")
        if enabled:
            winreg.SetValueEx(reg, name, 0, winreg.REG_SZ, command)
        elif current:
            winreg.DeleteValue(reg, name)
        return enabled


def icon_image():
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (64, 64))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, 63, 63), 15, "#103a35")
    draw.arc((10, 10, 54, 54), 45, 315, "#8de2bd", 7)
    draw.ellipse((26, 26, 38, 38), fill="white")
    return image


def attach(server, url):
    if os.name != "nt":
        return
    try:
        import pystray
    except ImportError:
        return
    image = icon_image()

    def sync():
        try:
            result = server.client.sync()
            icon.notify("同步完成" if result["status"] == "synced" else "正在同步")
        except Exception:
            icon.notify("同步失败，请打开资料库查看")

    item = pystray.MenuItem
    menu = pystray.Menu(
        item("打开记忆库", lambda: webbrowser.open(url), default=True),
        item("立即同步", lambda: Thread(target=sync).start()),
        item("设置与更新", lambda: webbrowser.open(url + ":settings")),
        pystray.Menu.SEPARATOR, item("退出 CloudMem", lambda: server.shutdown()))
    icon = pystray.Icon("CloudMem", image, "CloudMem · " + server.client.home.name[:40], menu)
    icon.run_detached()
    return icon
