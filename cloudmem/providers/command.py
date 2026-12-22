import json
import subprocess

from ..files import json_bytes
from ..storage import CHANGE_ID, key_parts


def create(options):
    command = options.get('argv')
    if not isinstance(command, list) or not command or not all(isinstance(item, str) and item for item in command):
        raise ValueError('command 需要非空 argv 参数数组')
    return CommandDrive(command)


class CommandDrive:
    """Optional direct provider adapter, launched locally without a shell."""

    def __init__(self, command):
        self.command = command

    def request(self, action, **values):
        completed = subprocess.run(self.command, input=json_bytes({"action": action, **values}),
                                   capture_output=True, timeout=120, check=False)
        if completed.returncode:
            raise OSError(f"云盘适配器执行 {action} 失败")
        response = json.loads(completed.stdout)
        if not isinstance(response, dict) or response.get("ok") is not True:
            raise OSError(f"云盘适配器未确认 {action}")
        return response

    def publish(self, key, path):
        key_parts(key)
        self.request("publish", key=key, path=str(path))

    def changes(self):
        ids = self.request("changes")["ids"]
        return sorted(set(value for value in ids if isinstance(value, str) and CHANGE_ID.fullmatch(value)))

    def fetch(self, key, target):
        key_parts(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        self.request("fetch", key=key, path=str(target))

    def remove(self, key):
        key_parts(key)
        self.request("remove", key=key)

