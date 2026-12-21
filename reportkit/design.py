"""Inspect source dependencies and validate one replacement before saving."""

import difflib
import hashlib
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import Report
from .expr import extract_spec_vars
from .inputs import describe_data, parse_data
from .loader import _yaml_sources, expand_template_source, read_yaml, validate_template
from .theme import load_theme


def snapshot(root: Path, sources: dict[Path, bytes]):
    trace = {}
    token = _yaml_sources.set(sources)
    try:
        raw = expand_template_source(read_yaml(root), root, trace=trace)
        tpl = validate_template(raw, root)
        report = Report(tpl, root.parent, load_theme(tpl.theme or "default", root.parent))
    finally:
        _yaml_sources.reset(token)

    def describe(item, parent):
        path = trace.get(id(item), (None, parent))[1]
        result = {
            "file": path.relative_to(root.parent).as_posix()
            if path.is_relative_to(root.parent)
            else str(path),
            "id": item.get("id"),
            "type": item.get("type", "page"),
        }
        children = item.get("items") if item.get("type") == "flex" else item.get("blocks")
        if children:
            result["children"] = [describe(child, path) for child in children]
        return result

    return report, [describe(page, root) for page in raw["pages"]]


def digest(content):
    return hashlib.sha256(content).hexdigest()


def save(target, content, dependencies):
    with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(content)
            stream.close()
            shutil.copymode(target, temp)
            for path, original in dependencies.items():
                if path.read_bytes() != original:
                    raise ValueError(f"Source changed during validation: {path}")
            temp.replace(target)
        finally:
            stream.close()
            temp.unlink(missing_ok=True)


def design(args, data, options):
    root = Path(args.template).resolve()
    sources = {}
    report, outline = snapshot(root, sources)
    editable = {
        path.relative_to(root.parent).as_posix(): path
        for path in sources
        if path.is_relative_to(root.parent) and path.suffix.lower() in {".yaml", ".yml"}
    }
    data_path = Path(args.data).resolve() if args.data and args.data != "-" else None
    if (
        data_path
        and data_path.is_relative_to(root.parent)
        and data_path.suffix.lower() == ".json"
        and data_path not in sources
    ):
        sources[data_path] = data_path.read_bytes()
        data = parse_data(sources[data_path])
        editable[data_path.relative_to(root.parent).as_posix()] = data_path
    if args.cmd == "inspect":
        template = report.template.model_dump(mode="json", by_alias=True, exclude_unset=True)
        return dict(
            outline=outline,
            template=template,
            references=extract_spec_vars(
                template, include_sources=True, reserved=("loop", "i18n", "report", "format", "fmt")
            ),
            data_fields=describe_data(data) if args.data else None,
            formats=report.allowed_formats,
            files={k: digest(sources[v]) for k, v in editable.items()},
        )

    target = editable.get(Path(args.target).as_posix())
    if target is None:
        raise ValueError("Choose a file listed by inspect")
    before = sources[target]
    if digest(before) != args.sha256:
        raise ValueError("Source changed. Run inspect again.")
    if args.set_file:
        from .changes import replace_values

        after = replace_values(before, parse_data(Path(args.set_file).read_bytes()))
    else:
        after = Path(args.candidate).read_bytes()
    candidate = {}
    if target == data_path:
        data = parse_data(after)
    else:
        candidate[target] = after
        report, outline = snapshot(root, candidate)
    checks = []
    for fmt in report.allowed_formats:
        try:
            doc = report.build(data, fmt=fmt, **options)
        except ValueError as exc:
            raise ValueError(f"[{fmt}] {exc}") from exc
        checks.append(dict(format=fmt, pages=[p.id for p in doc.pages], warnings=doc.warnings))
    diff = "".join(
        difflib.unified_diff(
            before.decode().splitlines(True),
            after.decode().splitlines(True),
            fromfile=args.target,
            tofile=args.candidate or args.target,
        )
    )
    if args.write and before != after:
        save(target, after, {**candidate, **sources})
    return dict(
        written=args.write and before != after,
        sha256=digest(after),
        diff=diff,
        outline=outline,
        checks=checks,
    )
