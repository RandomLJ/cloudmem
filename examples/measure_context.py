"""Run against an installed wheel. Optional measurement dependency: tiktoken."""
from pathlib import Path
from tempfile import TemporaryDirectory

import tiktoken

from cloudmem import __version__, memory
from cloudmem.cli import setup_local


def measure():
    encoder = tiktoken.get_encoding("o200k_base")
    print(__version__, "decisions / context characters / tokens")
    with TemporaryDirectory() as folder:
        client = setup_local(Path(folder))
        for i in range(3):
            client.queue(dict(topic="个人偏好", title=str(i), kind="preference",
                              summary=f"偏好{i} " + "请保留重要结论。" * 20, state="confirmed"))
        for i in range(100):
            client.queue(dict(topic="Aurora", title=f"方案{i}", kind="decision",
                              summary=f"第{i}项 " + "采用本地索引，支持离线查找。" * 22,
                              state="confirmed", source="DSH"))
            if i in (0, 9, 99):
                text = memory.turn(client, "继续工作", "Codex", "Aurora")["context"]
                print(i + 1, len(text), len(encoder.encode_ordinary(text)))


if __name__ == "__main__":
    measure()
