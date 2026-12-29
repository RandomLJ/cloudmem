"""Local project names. Published records keep their original identity and paths."""

from pathlib import Path
import re

from .files import atomic_write, component, exclusive_lock, json_bytes, read_json


def aliases(home):
    path = Path(home) / "project-aliases.json"
    if path.is_symlink():
        raise ValueError("项目别名不能是符号链接")
    data = read_json(path) if path.exists() else {}
    if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str)
                                             and component(k) == k and component(v) == v
                                             for k, v in data.items()):
        raise ValueError("项目别名格式错误")
    return data


def names(home, topics):
    # Prefer mixed-case spelling, independent of read order.
    mapping = {}
    for name in sorted(set(topics), key=lambda s: (s.islower(), s.isupper(), s)):
        mapping.setdefault(name.casefold(), name)
    for source, target in aliases(home).items():
        mapping[source.casefold()] = mapping[target.casefold()] = target
    return mapping


def resolve(mapping, name, *, incoming=False, content=""):
    key = name.strip().casefold()
    if key in mapping and not (incoming and key == "随记" and content):
        return mapping[key]
    if incoming:
        # Only strip a clearly delimited work category from a known project.
        stem = re.sub(r"[\s:：/·—-]+(?:产品方向|项目进展|工作进展|阶段成果|待办事项|技术决策|"
                      r"next steps|project progress|product direction)$", "", key)
        if stem != key and stem in mapping:
            return mapping[stem]
        # Infer only for unscoped notes or generic work labels, never override
        # an explicit project on the strength of a passing mention.
        if key in {"随记", "产品方向", "阶段成果", "待办事项", "工作进展", "项目进展", "技术决策"}:
            matched = {target for word, target in mapping.items()
                       if len(word) >= 2 and target not in ("随记", "个人偏好")
                       and re.search(r"(?<![a-z0-9_-])" + re.escape(word) + r"(?![a-z0-9_-])",
                                     content.casefold())}
            if len(matched) == 1:
                return matched.pop()
    return name


def workspace(cwd):
    folder = Path(cwd)
    if folder.is_absolute():
        for parent in (folder, *folder.parents):
            if (parent / ".git").exists():
                return component(parent.name, 72)
    return component(folder.name, 72)


def change(client, source, target=None):
    from .core import project_in_list, read_privacy

    with exclusive_lock(client.home / "project-aliases.lock") as acquired:
        if not acquired:
            raise ValueError("项目正在更新，请重试")
        data = aliases(client.home)
        topics = {n["topic"] for n in client.indexed_notes().values() if n["current"]}
        if not isinstance(source, str):
            raise ValueError("无效项目")
        if target is None:
            if source not in data:
                raise ValueError("别名已变化，请刷新")
            del data[source]
        else:
            if (not isinstance(target, str) or source not in topics or target not in topics
                    or source.casefold() == target.casefold() or source in data.values()
                    or {source, target} & {"个人偏好", "随记"}):
                raise ValueError("请选择两个不同的现有项目，已有别名的主项目需先解除归并")
            privacy = read_privacy(client.home)
            for key in ("local_only_projects", "excluded_projects"):
                if project_in_list(source, privacy[key]) != project_in_list(target, privacy[key]):
                    raise ValueError("两个项目的隐私设置不同，未归并")
            data[source] = target
        atomic_write(client.home / "project-aliases.json", json_bytes(data))
        return data
