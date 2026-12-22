"""Register the CloudMem entry in an existing DSH profile."""

import json
from pathlib import Path
import re

from .files import atomic_write


def _profile_patch_path(dsh_home, profile):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", profile):
        raise ValueError("无效的 DSH profile 名称")
    folder = Path(dsh_home).resolve() / "profiles" / profile
    if not (folder / "cordis.yml").is_file():
        raise ValueError("找不到 DSH profile，请先启动该 profile 或指定 --dsh-home")
    return folder / "cordis.patch.yml"


def install_patch(dsh_home, profile, patch):
    try:
        import yaml
    except ImportError as error:
        raise ValueError("桌面持久安装需要 python -m pip install .[dsh]") from error

    target = _profile_patch_path(dsh_home, profile)
    original = target.read_bytes().decode("utf-8") if target.exists() else ""
    payload = json.dumps(patch[0], ensure_ascii=False)
    try:
        root = yaml.compose(original)
    except yaml.YAMLError as error:
        raise ValueError("无法解析现有 DSH patch，未写入配置") from error
    if root is not None and not isinstance(root, yaml.SequenceNode):
        raise ValueError("现有 DSH patch 不是配置列表")

    for entry in root.value if root else ():
        if not isinstance(entry, yaml.MappingNode):
            continue
        for key, value in entry.value:
            if key.value != "insert" or not isinstance(value, yaml.SequenceNode):
                continue
            for child in value.value:
                if not isinstance(child, yaml.MappingNode):
                    continue
                if not any(k.value == "id" and v.value == "cloudmem" for k, v in child.value):
                    continue
                old = original[entry.start_mark.index:entry.end_mark.index]
                try:
                    unchanged = yaml.safe_load(old) == patch[0]
                except yaml.YAMLError:
                    unchanged = False
                if unchanged:
                    return {"status": "installed", "patch": str(target)}
                if old.startswith('{"insert": [') and old.rstrip().endswith("}"):
                    # Our entries use one JSON mapping, preserving surrounding YAML and comments.
                    candidate = original[:entry.start_mark.index] + payload + original[entry.end_mark.index:]
                    return save_patch(target, candidate, yaml)
                raise ValueError("现有 profile 已包含手动配置的 cloudmem，请通过该条目更新")

    tokens = list(yaml.scan(original))
    endings = [token.start_mark.index for token in tokens if isinstance(token, yaml.DocumentEndToken)]
    end = endings[0] if endings else len(original)
    if root and root.flow_style:
        end = root.end_mark.index - 1
        preceding = next(token for token in reversed(tokens) if token.end_mark.index <= end)
        comma = "," if root.value and not isinstance(preceding, yaml.FlowEntryToken) else ""
        candidate = original[:end] + comma + "\n" + payload + "\n" + original[end:]
    else:
        prefix = original[:end]
        newline = "" if not prefix or prefix.endswith(("\n", "\ufeff")) else "\n"
        indent = " " * root.start_mark.column if root else ""
        candidate = prefix + newline + indent + "- " + payload + "\n" + original[end:]
    return save_patch(target, candidate, yaml)


def uninstall_patch(dsh_home, profile):
    try:
        import yaml
    except ImportError as error:
        raise ValueError("移除 DSH 配置需要 python -m pip install .[dsh]") from error

    target = _profile_patch_path(dsh_home, profile)
    if not target.exists():
        return {"status": "not_installed", "patch": str(target)}
    original = target.read_bytes().decode("utf-8")
    try:
        root = yaml.compose(original)
    except yaml.YAMLError as error:
        raise ValueError("无法解析现有 DSH patch，未写入配置") from error
    if root is not None and not isinstance(root, yaml.SequenceNode):
        raise ValueError("现有 DSH patch 不是配置列表")

    targets = []
    for entry in root.value if root else ():
        if not isinstance(entry, yaml.MappingNode):
            continue
        for key, value in entry.value:
            if key.value != "insert" or not isinstance(value, yaml.SequenceNode):
                continue
            if not any(isinstance(child, yaml.MappingNode)
                       and any(k.value == "id" and v.value == "cloudmem" for k, v in child.value)
                       for child in value.value):
                continue
            if len(entry.value) != 1 or len(value.value) != 1:
                raise ValueError("cloudmem 条目与其他配置混在一起，请手动移除")
            targets.append(entry)
            break
    if not targets:
        return {"status": "not_installed", "patch": str(target)}

    candidate = original
    for entry in sorted(targets, key=lambda item: item.start_mark.index, reverse=True):
        start, end = entry.start_mark.index, entry.end_mark.index
        line_start = candidate.rfind("\n", 0, start) + 1
        line_end = candidate.find("\n", end)
        line_end = len(candidate) if line_end == -1 else line_end
        before = candidate[line_start:start].strip()
        after = candidate[end:line_end].strip()
        if before not in ("", "-") or after:
            raise ValueError("cloudmem 条目所在行还包含其他内容，请手动移除")
        start, end = line_start, min(line_end + 1, len(candidate))
        candidate = candidate[:start] + candidate[end:]
    if not candidate.strip():
        candidate = "[]\n"
    elif not candidate.endswith("\n"):
        candidate += "\n"
    return save_patch(target, candidate, yaml) | {"status": "removed"}


def save_patch(target, content, yaml):
    try:
        yaml.compose(content)
    except yaml.YAMLError as error:
        raise ValueError("合并后的 DSH patch 无法解析，未写入配置") from error
    atomic_write(target, content.encode("utf-8"))
    return {"status": "installed", "patch": str(target)}
