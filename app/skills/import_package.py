"""Read one declarative Skill upload into bounded text resources, without extracting a ZIP."""

from __future__ import annotations

import io
import stat
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import PurePosixPath

from .contracts import SkillManifest, SkillPackageError
from .frontmatter import SkillDocument, parse_skill_document
from .manifest import parse_manifest
from .resources import (
    AGGREGATE_LIMIT,
    MANIFEST_LIMIT,
    RESOURCE_LIMIT,
    validate_resource_path,
)

UPLOAD_LIMIT = AGGREGATE_LIMIT + MANIFEST_LIMIT
_TEXT = {".md", ".txt", ".json", ".csv"}


@dataclass(frozen=True)
class ImportedSkill:
    document: SkillDocument
    manifest: SkillManifest | None
    files: dict[str, str]


def invalid(detail):
    return SkillPackageError("invalid_skill_import", detail)


def _members(data):
    entries = {}
    seen = {}
    size = 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if len(archive.infolist()) > 128:
            raise invalid("包内条目超过上限")
        for item in archive.infolist():
            name = (
                item.orig_filename.removesuffix("/")
                if item.is_dir()
                else item.orig_filename
            )
            parts = validate_resource_path(name)
            mode = stat.S_IFMT(item.external_attr >> 16)
            if mode not in (0, stat.S_IFREG, stat.S_IFDIR) or item.flag_bits & 1:
                raise invalid("仅支持未加密的普通文本文件和目录")
            for depth in range(1, len(parts) + 1):
                part = "/".join(parts[:depth])
                is_dir = depth < len(parts) or item.is_dir()
                key = part.casefold()
                if key in seen and (seen[key] != (part, is_dir) or not is_dir):
                    raise invalid("包内文件名重复或与目录冲突")
                seen[key] = part, is_dir
            if item.is_dir():
                continue
            size += item.file_size
            if (
                item.file_size > RESOURCE_LIMIT
                or size > AGGREGATE_LIMIT
                or len(entries) >= 64
            ):
                raise invalid("包内文件数量或文本大小超过上限")
            if item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise invalid("不支持该 ZIP 压缩方式")
            entries[name] = archive.read(item).decode("utf-8-sig")
    roots = [name for name in entries if name.rsplit("/", 1)[-1] == "SKILL.md"]
    if len(roots) != 1 or roots[0].count("/") > 1:
        raise invalid("请选择只包含一个 SKILL.md 的技能包")
    prefix = roots[0].removesuffix("SKILL.md")
    if prefix and any(
        path != prefix[:-1] and not path.startswith(prefix) for path, _ in seen.values()
    ):
        raise invalid("压缩包包含技能目录以外的文件")
    return {key.removeprefix(prefix): value for key, value in entries.items()}


def read_upload(filename: str, data: bytes) -> ImportedSkill:
    suffix = PurePosixPath(filename).suffix.lower()
    if not data or len(data) > UPLOAD_LIMIT:
        raise invalid("上传为空或超过大小上限")
    try:
        if suffix == ".md" and len(data) <= RESOURCE_LIMIT:
            files = {"SKILL.md": data.decode("utf-8-sig")}
        elif suffix == ".zip":
            files = _members(data)
        else:
            raise invalid("请选择 SKILL.md 或单个技能 ZIP")
    except (UnicodeError, zipfile.BadZipFile, zlib.error, EOFError) as exc:
        raise invalid("无法读取 UTF-8 文本或完整 ZIP") from exc
    for path, text in files.items():
        if path not in ("SKILL.md", "manifest.json") and not (
            path.startswith(("references/", "assets/", "scenarios/"))
            and PurePosixPath(path).suffix.lower() in _TEXT
        ):
            raise invalid("技能包仅接受说明、清单及文本参考资料")
        if "\x00" in text:
            raise invalid("文件包含非文本内容")
    document = parse_skill_document(files["SKILL.md"])
    validate_resource_path(document.name)
    manifest = None
    if "manifest.json" in files:
        if len(files["manifest.json"].encode()) > MANIFEST_LIMIT:
            raise invalid("执行清单超过大小上限")
        manifest = parse_manifest(files["manifest.json"], document=document)
        if manifest.skill_id != document.name or manifest.status != "published":
            raise invalid("执行清单与技能标识不一致或版本未发布")
        if any(resource.path not in files for resource in manifest.resources):
            raise invalid("执行清单声明的资源缺失")
    return ImportedSkill(document, manifest, files)
