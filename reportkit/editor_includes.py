"""Track the YAML entries used to build an editable list."""

from dataclasses import dataclass
from pathlib import Path

from .loader import IncludeTrace, expand_template_source, merge_include_override


@dataclass(eq=False)
class Include:
    entry: dict
    items: list[dict]


type Origin = tuple[Include, int] | None


def expand_list(entries: list, path: Path, *, trace: IncludeTrace | None = None) -> tuple[list[dict], list[Origin]]:
    items = []
    origins = []
    for entry in entries:
        if isinstance(entry, dict) and "include" in entry:
            expanded = expand_template_source([entry], path, trace=trace)
            group = Include(entry, expanded)
            items.extend(expanded)
            origins.extend((group, index) for index in range(len(expanded)))
        else:
            items.append(expand_template_source(entry, path, trace=trace))
            origins.append(None)
    return items, origins


def retain_includes(items: list[dict], origins: list[Origin]) -> list[dict]:
    """Write complete list includes and single-item overrides back as references."""
    result = []
    offset = 0
    while offset < len(items):
        item, origin = items[offset], origins[offset]
        if origin is not None:
            group, index = origin
            count = len(group.items)
            if count == 1 and group.items[0].keys() <= item.keys():
                original = group.items[0]
                overrides = {key: value for key, value in item.items() if key not in original or value != original[key]}
                if merge_include_override(original, overrides) == item:
                    result.append({**group.entry, **overrides})
                    offset += 1
                    continue
            if (
                index == 0
                and origins[offset:offset + count] == [(group, i) for i in range(count)]
                and items[offset:offset + count] == group.items
            ):
                result.append(group.entry)
                offset += count
                continue
        result.append(item)
        offset += 1
    return result


def include_name(origin: Origin) -> str | None:
    return origin[0].entry["include"] if origin is not None else None
