"""Lossless logical units for stored results; no storage or runtime imports."""

from __future__ import annotations

import json
import math
import re
from itertools import chain, islice


def canonical_json(value: object) -> str:
    def validate(item: object) -> None:
        if item is None or type(item) in (str, bool, int):
            return
        if type(item) is float and math.isfinite(item):
            return
        if type(item) is list:
            for child in item:
                validate(child)
            return
        if type(item) is dict and all(type(key) is str for key in item):
            for child in item.values():
                validate(child)
            return
        raise ValueError("Result must contain finite JSON values")

    validate(value)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def result_units(value: object) -> tuple[str, list]:
    canonical_json(value)
    if type(value) is list:
        return "records", value
    if type(value) is str:
        return "paragraphs", [
            part for part in re.findall(r".*?(?:\n[ \t]*\n|\Z)", value, re.DOTALL) if part
        ]
    if type(value) is dict:
        return "entries", [{"key": key, "value": item} for key, item in value.items()]
    return "scalar", [value]


def _prefix_length(count, fits):
    """Largest fitting prefix. Avoid serializing half a large result on each probe."""
    low, high = 0, 1
    while high <= count and fits(high):
        low, high = high, high * 2
    high = min(count, high - 1)
    while low < high:
        middle = (low + high + 1) // 2
        if fits(middle):
            low = middle
        else:
            high = middle - 1
    return low


def result_preview(value, fits, *, total_rows=None, order="来源顺序", priority_fields=()):
    """Fit a structured preview into its caller's actual serialized envelope."""
    kind, units = ("entries", value) if isinstance(value, dict) else result_units(value)
    total = len(units) if total_rows is None else total_rows

    def meta(shown):
        return {"unit_kind": kind, "returned_units": total, "shown_units": shown}

    def field_keys(mapping):
        # Bound preview work on very wide objects. The snapshot retains every key.
        return dict.fromkeys(chain(priority_fields, ("source", "scope", "page", "pagination", "has_more"),
                                   islice(mapping, 128)))

    if kind in {"records", "paragraphs"}:
        def candidate(n):
            data = units[:n] if kind == "records" else "".join(units[:n])
            return data, {**meta(n), "order": order}

        count = _prefix_length(len(units), lambda n: fits(*candidate(n)))
        data, info = candidate(count)
        if kind == "paragraphs" and not count and units:
            info["partial_paragraph"] = True
            length = _prefix_length(len(units[0]), lambda n: fits(units[0][:n], info))
            return units[0][:length], info
        if kind == "records" and not count and units and isinstance(units[0], dict):
            row = units[0]
            sample = {}
            info["partial_record"] = {"index": 0, "fields": sample}
            long_text_key = None
            for key in field_keys(row):
                if key in row:
                    sample[key] = row[key]
                    if not fits(data, info):
                        del sample[key]
                        if long_text_key is None and isinstance(row[key], str):
                            long_text_key = key
            if long_text_key is not None:
                text = row[long_text_key]
                fragment = {"field": long_text_key, "total_chars": len(text), "text": ""}
                info["partial_record"]["fragment"] = fragment

                def fragment_fits(n):
                    fragment["text"] = text[:n]
                    return fits(data, info)

                n = _prefix_length(len(text), fragment_fits)
                if n:
                    fragment["text"] = text[:n]
                else:
                    del info["partial_record"]["fragment"]
        return data, info

    if kind != "entries":
        return (value, meta(1)) if fits(value, meta(1)) else (None, meta(0))

    # Declare the shape of detail collections before spending space on samples.
    # Full scalar fields retain e.g. source pagination flags and business references.
    data, collections = {}, {}
    info = {**meta(0), "collections": collections}
    for key in field_keys(value):
        if key not in value:
            continue
        item = value[key]
        if isinstance(item, (dict, list)):
            collections[key] = {"returned": len(item), "shown": 0}
            data[key] = {} if isinstance(item, dict) else []
        else:
            data[key] = item
        info["shown_units"] = len(data)
        if not fits(data, info):
            del data[key]
            collections.pop(key, None)
            info["shown_units"] = len(data)

    # Divide the free space among represented collections, then fill in source order.
    # Count complete entries only, including for a mapping nested inside the result.
    for index, (key, counts) in enumerate(collections.items()):
        item = value[key]
        entries = list(item.items()) if isinstance(item, dict) else item
        count_left = len(collections) - index

        def sample(n):
            return dict(entries[:n]) if isinstance(item, dict) else entries[:n]

        def sample_fits(n):
            data[key], counts["shown"] = sample(n), n
            reserve = (count_left - 1) * len(canonical_json(data[key]).encode("utf-8"))
            return fits(data, info, reserve)

        length = _prefix_length(len(entries), sample_fits)
        data[key], counts["shown"] = sample(length), length
    return data, info


def result_page(
    value: object,
    metadata: dict,
    *,
    index: int,
    char_offset: int,
    limit: int,
    max_bytes: int,
    cursor_for,
) -> dict:
    """Return full units first; fragment only a unit that cannot fit alone.

    All sizes include the complete JSON response, signed cursor and metadata.
    A fragment's text is a slice of the canonical JSON of one logical unit.
    """
    kind, units = result_units(value)
    if (
        type(index) is not int
        or type(char_offset) is not int
        or min(index, char_offset) < 0
    ):
        raise ValueError("Invalid cursor")
    if index > len(units) or (index == len(units) and char_offset):
        raise ValueError("Invalid cursor")
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("Invalid page limit")

    def build(payload: dict, next_index: int, next_char: int = 0) -> dict:
        more = next_index < len(units)
        return {
            **metadata,
            "unit_kind": kind,
            "total_units": len(units),
            **payload,
            "next_cursor": cursor_for(next_index, next_char) if more else None,
            "has_more": more,
        }

    def fits(page: dict) -> bool:
        return len(canonical_json(page).encode("utf-8")) <= max_bytes

    page = build({"format": "units", "start_unit": index, "units": []}, index)
    if char_offset == 0:
        for end in range(index + 1, min(index + limit, len(units)) + 1):
            candidate = build(
                {"format": "units", "start_unit": index, "units": units[index:end]}, end
            )
            if not fits(candidate):
                break
            page = candidate
        if page["units"] or index == len(units):
            if not fits(page):
                raise ValueError("Result response budget exhausted")
            return page

    text = canonical_json(units[index])
    if char_offset >= len(text):
        raise ValueError("Invalid cursor")
    low, high = 1, min(2048, len(text) - char_offset)
    best = None
    while low <= high:
        length = (low + high) // 2
        end = char_offset + length
        candidate = build(
            {
                "format": "unit_fragment",
                "unit_index": index,
                "start_char": char_offset,
                "end_char": end,
                "total_chars": len(text),
                "text": text[char_offset:end],
            },
            index + 1 if end == len(text) else index,
            0 if end == len(text) else end,
        )
        if fits(candidate):
            best, low = candidate, length + 1
        else:
            high = length - 1
    if best is None:
        raise ValueError("Result response budget exhausted")
    return best
