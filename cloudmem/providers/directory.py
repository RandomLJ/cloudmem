from pathlib import Path

from ..files import atomic_write
from ..storage import CHANGE_ID, key_parts


def create(options):
    root = options.get('root')
    if not isinstance(root, str) or not root:
        raise ValueError('directory 需要 root 路径')
    return DirectoryDrive(Path(root))


class DirectoryDrive:
    def __init__(self, root):
        self.root = root.resolve()

    def path(self, key):
        path = self.root.joinpath(*key_parts(key)).resolve()
        if not path.is_relative_to(self.root):
            raise ValueError("网盘文件超出根目录")
        return path

    def publish(self, key, path):
        atomic_write(self.path(key), path, immutable=True)

    def changes(self):
        folder = self.path("_changes")
        folder.mkdir(parents=True, exist_ok=True)
        return sorted(path.stem for path in folder.glob("*.json") if CHANGE_ID.fullmatch(path.stem))

    def fetch(self, key, target):
        atomic_write(target, self.path(key))

    def remove(self, key):
        try:
            self.path(key).unlink()
        except FileNotFoundError:
            pass

