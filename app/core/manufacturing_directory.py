"""Resolve manufacturing names from a deployment-owned, read-only directory."""

from __future__ import annotations

import json
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

from .manufacturing_terms import PROCESS_ALIASES

_SETTING = "FAB_MANUFACTURING_DIRECTORY"
_DEMO_PATH = (
    Path(__file__).resolve().parents[1] / "demo_data" / "manufacturing_directory.json"
)
_CODE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_TOKEN = re.compile(
    r"(?<![a-z0-9_.-])[a-z0-9][a-z0-9_.-]{0,63}(?![a-z0-9_.-])", re.IGNORECASE
)
_OBJECT_CODE = re.compile(
    r"(?:机台|设备|产品|型号)(?:编号|代码|ID)?[\s：:#]*$", re.IGNORECASE
)
_LIST_SEPARATOR = re.compile(r"\s*(?:和|与|以及|、|，|,|及|\band\b)\s*", re.IGNORECASE)
_KEYWORDS = {
    "id",
    "alarm",
    "alarms",
    "cpk",
    "e10",
    "mes",
    "oee",
    "pm",
    "sop",
    "wip",
    "lot",
    "yield",
}
_LOT = re.compile(r"(?:l\d{4,}-\d+|lot[-_]?[a-z0-9-]+|lca_[a-z0-9]+)", re.IGNORECASE)


def directory_mode():
    setting = os.getenv(_SETTING)
    if setting is None or not setting.strip():
        return (
            "demo"
            if os.getenv("FAB_EMPLOYEE_LOGIN_MODE", "").lower() == "local_mock"
            else "off"
        )
    return setting.strip()


@dataclass(frozen=True)
class Asset:
    kind: str
    id: str
    process: str
    department: str


@dataclass(frozen=True)
class Mentions:
    equipment: tuple[Asset, ...]
    products: tuple[Asset, ...]
    processes: tuple[str, ...]
    registered_processes: tuple[str, ...]
    unresolved: tuple[str, ...]


def _name_pattern(name):
    literal = re.escape(name)
    if name.isascii():
        literal = r"(?<![a-z0-9_.-])" + literal + r"(?![a-z0-9_.-])"
    return re.compile(literal, re.IGNORECASE)


def _match(text, name):
    return _name_pattern(name).search(text) if name.isascii() else name.casefold() in text


class ManufacturingDirectory:
    def __init__(self, document, *, demo=False):
        self.demo = demo
        self.names = {}
        self.entries = {}
        self.entry_names = {}
        if (
            not isinstance(document, dict)
            or type(document.get("schema_version")) is not int
            or document["schema_version"] != 1
        ):
            raise ValueError("invalid manufacturing directory")
        for kind, group in (
            ("process", "processes"),
            ("equipment", "equipment"),
            ("product", "products"),
        ):
            rows = document.get(group)
            if not isinstance(rows, list):
                raise TypeError("invalid directory list")
            for row in rows:
                name, department = row["id"], row.get("department", "")
                process = row.get("process", "") if kind != "process" else name
                aliases = row.get("aliases", [])
                if (
                    not isinstance(name, str)
                    or not _CODE.fullmatch(name)
                    or not isinstance(process, str)
                    or (process and not _CODE.fullmatch(process))
                    or (kind == "equipment" and not process)
                    or not isinstance(department, str)
                    or (department and not _CODE.fullmatch(department))
                    or not isinstance(aliases, list)
                    or not all(
                        isinstance(a, str) and 0 < len(a.strip()) <= 80 for a in aliases
                    )
                ):
                    raise ValueError("invalid manufacturing entry")
                asset = Asset(kind, name, process.upper(), department.upper())
                key = (kind, name.casefold())
                self.entries.setdefault(key, set()).add(asset)
                for alias in (name, *aliases):
                    normalized = alias.strip().casefold()
                    self.names.setdefault(normalized, set()).add(key)
                    self.entry_names.setdefault(key, {})[normalized] = None

        self.phrases = tuple(name for name in self.names if not _CODE.fullmatch(name))

    @contextmanager
    def activate(self):
        """Bind an explicitly supplied catalog for an embedded or offline execution."""
        token = _bound.set(self)
        try:
            yield self
        finally:
            _bound.reset(token)

    def aliases(self, kind, name):
        key = (kind, name.casefold())
        return tuple(
            alias for alias in self.entry_names.get(key, ()) if self.lookup(alias, kind)
        )

    def process_terms(self, step):
        terms = []
        for alias in PROCESS_ALIASES.get(step, ()):
            asset = self.lookup(alias, "process")
            if alias.casefold() not in self.names or asset and asset.id.upper() == step:
                terms.append(alias)
        return tuple(
            dict.fromkeys((*terms, *self.aliases("process", step), step.lower()))
        )

    def without_process_names(self, text: str, steps: tuple[str, ...]) -> str:
        """Exclude recognized process names only when scoring the requested task."""
        terms = {term for step in steps for term in self.process_terms(step) if term in text}
        for term in sorted(terms, key=lambda value: (-len(value), value)):
            text = _name_pattern(term).sub(" ", text)
        return text

    def lookup(self, text, kind=None):
        keys = self.names.get(text.casefold(), ())
        if len(keys) != 1:
            return None
        key = next(iter(keys))
        if len(self.entries[key]) != 1 or self.names[key[1]] != {key}:
            return None
        asset = next(iter(self.entries[key]))
        if kind and asset.kind != kind:
            return None
        if asset.kind != "process" and asset.process:
            process = self.lookup(asset.process, "process")
            if process and process.id.upper() != asset.process:
                return replace(asset, process=process.id.upper())
        return asset

    def department(self, asset):
        if asset is None:
            return None
        step = self.lookup(asset.process, "process") if asset.process else None
        if asset.process and step is None:
            return None
        if (
            step
            and asset.department
            and step.department
            and asset.department != step.department
        ):
            return None
        return asset.department or (step.department if step else None) or None

    def recognize(self, text, *, check_unknown=True):
        text = re.sub(
            r"(?<![a-z0-9_.-])[a-z][a-z0-9_-]*\s*(?=部门)", "", text.casefold()
        )
        equipment, products, processes, unknown = [], [], [], []
        consumed = set()
        matches = list(_TOKEN.finditer(text))
        tokens = [match[0].rstrip(".") for match in matches]
        codes = (token for token in tokens if token in self.names)
        for alias in dict.fromkeys(
            (*codes, *(name for name in self.phrases if _match(text, name)))
        ):
            consumed.add(alias)
            asset = self.lookup(alias)
            if asset is None:
                unknown.append(alias.upper())
            elif asset.kind == "process":
                processes.append(asset.id.upper())
            elif asset.kind == "equipment":
                equipment.append(asset)
            else:
                products.append(asset)
        registered = tuple(
            dict.fromkeys((*processes, *(asset.process for asset in equipment)))
        )
        # General vocabulary can identify a topic; authorization uses only registered_processes.
        for step, aliases in PROCESS_ALIASES.items():
            if any(
                alias.casefold() not in self.names and _match(text, alias.casefold())
                for alias in (step, *aliases)
            ):
                processes.append(step)
        result = Mentions(
            tuple(dict.fromkeys(equipment)),
            tuple(dict.fromkeys(products)),
            tuple(dict.fromkeys((*processes, *(a.process for a in equipment)))),
            registered,
            tuple(dict.fromkeys(unknown)),
        )
        if not check_unknown:
            return result
        for match, word in zip(matches, tokens):
            if word in consumed or word in _KEYWORDS or _LOT.fullmatch(word):
                continue
            if any(
                _match(word, term)
                for step in processes
                for term in (step, *PROCESS_ALIASES.get(step, ()))
            ):
                continue
            has_letter = any(c.isalpha() for c in word)
            is_identifier = has_letter and any(c.isdigit() for c in word)
            if not has_letter:
                continue
            if is_identifier:
                unknown.append(word.upper())
                continue
            # Up to 80 characters per alias. Bound lookaround even on long uploaded text.
            prefix = text[max(0, match.start() - 100) : match.start()]
            suffix = text[match.end() : match.end() + 100]
            before = _LIST_SEPARATOR.split(prefix)
            after = _LIST_SEPARATOR.split(suffix, maxsplit=1)
            listed = (
                len(before) > 1
                and not before[-1]
                and any(before[-2].endswith(alias) for alias in consumed)
                or len(after) > 1
                and not after[0]
                and any(after[1].startswith(alias) for alias in consumed)
            )
            if listed or _OBJECT_CODE.search(prefix):
                unknown.append(word.upper())
        return replace(result, unresolved=tuple(dict.fromkeys(unknown)))


_bound = ContextVar("manufacturing_directory", default=None)
_EMPTY = ManufacturingDirectory(
    {"schema_version": 1, "processes": [], "equipment": [], "products": []}
)


@lru_cache(maxsize=8)
def _load(path, identity, demo):
    return ManufacturingDirectory(
        json.loads(path.read_text(encoding="utf-8")), demo=demo
    )


def manufacturing_directory():
    bound = _bound.get()
    if bound is not None:
        return bound
    mode = directory_mode()
    if mode == "off":
        return _EMPTY
    path = _DEMO_PATH if mode == "demo" else Path(mode)
    try:
        if not path.is_absolute():
            return _EMPTY
        info = path.stat()
        return _load(
            path,
            (info.st_ino, info.st_ctime_ns, info.st_mtime_ns, info.st_size),
            mode == "demo",
        )
    except (OSError, UnicodeError, ValueError, KeyError, TypeError, AttributeError):
        return _EMPTY


def process_query_terms(text: str) -> tuple[str, ...]:
    directory = manufacturing_directory()
    return tuple(
        dict.fromkeys(
            term
            for step in directory.recognize(text, check_unknown=False).processes
            for term in directory.process_terms(step)
        )
    )
