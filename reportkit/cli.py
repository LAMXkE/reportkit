"""명령줄 도구.

reportkit render report.yaml -d data.json -f pdf,pptx -o out/ --off appendix --profile executive
reportkit pages  report.yaml -d data.json          # 어떤 페이지가 나오는지 미리 보기
reportkit edit   report.yaml -d data.json          # 브라우저 편집기
reportkit validate report.yaml
reportkit init my-report                         # 새 리포트 폴더 만들기
reportkit schema -o schemas/                     # 에디터 자동완성용 JSON Schema
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from .inputs import parse_data
from . import FORMATS, Report, ResolveError, TemplateError


def _page_overrides(args: argparse.Namespace) -> dict[str, bool]:
    conflict = set(args.on or []) & set(args.off or [])
    if conflict:
        raise ValueError("--on과 --off에 동시에 지정한 페이지: " + ", ".join(sorted(conflict)))
    out: dict[str, bool] = {}
    for pid in args.on or []:
        out[pid] = True
    for pid in args.off or []:
        out[pid] = False
    return out


def _load_data(path: str | None) -> dict:
    if not path:
        return {}
    if path == "-":
        return parse_data(sys.stdin.read())
    return parse_data(Path(path).read_bytes())


def main(argv: list[str] | None = None) -> int:
    # Redirected Windows streams use the system code page, including in frozen builds.
    if sys.platform == "win32" and argv is None:
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure") and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="backslashreplace")

    ap = argparse.ArgumentParser(prog="reportkit", description="YAML 템플릿 + JSON 데이터 리포트 생성기")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser, *, theme=True) -> None:
        p.add_argument("template", help="리포트 템플릿 YAML")
        p.add_argument("-d", "--data", help="데이터 JSON 파일 ('-' 이면 표준입력)")
        p.add_argument("--lang", help="번역 언어 코드 (기본 report.lang)")
        p.add_argument("--profile", help="템플릿에 정의된 페이지 프로필")
        p.add_argument("--on", action="append", metavar="PAGE_ID", help="페이지 강제 출력 (여러 번 가능)")
        p.add_argument("--off", action="append", metavar="PAGE_ID", help="페이지 제외 (여러 번 가능)")
        if theme:
            p.add_argument("--theme", help="테마 이름 또는 YAML 경로 (템플릿 설정 무시)")
        p.add_argument("--strict", action="store_true", help="없는 데이터나 번역 키를 참조하면 오류")

    r = sub.add_parser("render", help="리포트 생성")
    common(r)
    r.add_argument(
        "-f",
        "--format",
        action="append",
        help=f"쉼표로 구분하거나 반복 지정 ({','.join(FORMATS)}, all). "
        "생략하면 템플릿 formats, 그것도 없으면 html",
    )
    r.add_argument("-o", "--out", default="out", help="출력 폴더")
    r.add_argument("-n", "--name", help="출력 파일 이름 (확장자 제외)")
    r.add_argument("--pdf-engine", choices=["reportlab", "chrome"], help="PDF 엔진 (기본 reportlab)")

    pg = sub.add_parser("pages", help="출력될 페이지 목록 보기")
    common(pg)
    pg.add_argument("-f", "--format", help="이 포맷에서 나올 페이지 보기 (formats 제한 반영)")

    v = sub.add_parser("validate", help="템플릿 검증만")
    common(v)
    v.add_argument("-f", "--format", help="출력 전 검사할 포맷 (all은 허용 형식 전체)")
    catalog = sub.add_parser("tools", help="페이지 설계·분석·검토 명령과 블록 목록")
    catalog.add_argument("--json", action="store_true")
    analyze = sub.add_parser("analyze", help="데이터를 적용한 페이지별 배치와 내용 분석")
    common(analyze)
    analyze.add_argument("-f", "--format", required=True, choices=FORMATS)
    analyze.add_argument("--page", help="출력 페이지 ID 또는 반복 원본 ID")
    analyze.add_argument("--json", action="store_true")

    inspect = sub.add_parser("inspect", help="Show the expanded design and source hashes")
    inspect.add_argument("template")
    inspect.add_argument("-d", "--data", help="JSON 입력 구조 조회")
    patch = sub.add_parser("patch", help="YAML 또는 JSON 변경안 검사 및 저장")
    common(patch, theme=False)
    patch.set_defaults(strict=True)
    patch.add_argument("--target", required=True, help="Relative file from inspect")
    patch.add_argument("--sha256", required=True, help="Original file hash from inspect")
    changes = patch.add_mutually_exclusive_group(required=True)
    changes.add_argument("--candidate", help="Complete replacement file")
    changes.add_argument("--set-file", help="JSON object mapping paths to replacement scalar values")
    patch.add_argument("--write", action="store_true", help="Save after successful checks")
    for command in (v, pg, r, inspect, patch):
        command.add_argument("--json", action="store_true", help="자동화용 JSON 결과 출력")

    ini = sub.add_parser("init", help="새 리포트 폴더 만들기 (시작 템플릿 + 샘플 데이터 + 스키마)")
    ini.add_argument("directory")
    ini.add_argument("--json", action="store_true")

    sc = sub.add_parser("schema", help="에디터 자동완성용 JSON Schema 파일 생성")
    sc.add_argument("--json", action="store_true")
    sc.add_argument("-o", "--out", default="schemas", help="출력 폴더 (기본 schemas)")

    proof = sub.add_parser("proof", help="출력 파일의 인쇄 페이지를 PNG로 저장")
    proof.add_argument("file")
    proof.add_argument("-o", "--out", default="proof")
    proof.add_argument("--page", type=int, action="append", help="1부터 시작하는 실제 쪽 번호 (기본 전체)")
    proof.add_argument("--json", action="store_true")

    ed = sub.add_parser("edit", help="브라우저에서 템플릿을 편집하고 미리 보기")
    ed.add_argument("template", nargs="?", help="기존 템플릿 YAML (생략하면 새 보고서)")
    ed.add_argument("-d", "--data", help="데이터 JSON 파일 (기본: 템플릿 옆 data.json)")
    ed.add_argument("--port", type=int, default=0, help="로컬 포트 (기본: 자동 선택)")
    ed.add_argument("--no-browser", action="store_true", help="브라우저를 자동으로 열지 않음")

    tokens = sys.argv[1:] if argv is None else argv
    try:
        args = ap.parse_args(tokens)
    except SystemExit as exc:
        if exc.code != 2 or "--json" not in tokens:
            raise
        print(
            json.dumps(
                {
                    "ok": False,
                    "command": tokens[0],
                    "error": {
                        "type": "ArgumentError",
                        "message": "명령 인자를 확인하세요. 자세한 내용은 stderr를 참조하세요.",
                    },
                }
            )
        )
        return 2
    machine = getattr(args, "json", False) or args.cmd in ("inspect", "patch", "analyze", "tools")

    def emit(**fields):
        print(json.dumps({"command": args.cmd, **fields}, ensure_ascii=True))

    try:
        if args.cmd == "tools":
            from .schema import Page

            schema = Page.model_json_schema(by_alias=True)
            blocks = schema["properties"]["blocks"]["items"]["discriminator"]["mapping"]
            emit(
                ok=True,
                workflow={
                    "design": ["init", "schema", "inspect", "edit"],
                    "review": ["validate", "pages", "analyze"],
                    "revise": ["patch", "render", "proof"],
                },
                commands={name: parser.format_usage().strip() for name, parser in sub.choices.items()},
                blocks=list(blocks),
                page_fields=list(schema["properties"]),
                formats=FORMATS,
            )
            return 0
        if args.cmd == "init":
            target = Path(args.directory)
            result = _init(target, machine)
            if machine:
                emit(ok=True, template=str(target / "report.yaml"), data=str(target / "data.json"))
            return result
        if args.cmd == "schema":
            from .schema_export import write_schemas

            paths = list(write_schemas(args.out))
            if machine:
                emit(ok=True, files=list(map(str, paths)))
                return 0
            for p in paths:
                print(f"schema -> {p}")
            return 0
        if args.cmd == "proof":
            from .proof import export_pages

            result = export_pages(Path(args.file), Path(args.out), args.page)
            if machine:
                emit(ok=True, **result)
            else:
                for number, path in result["files"].items():
                    print(f"{number} -> {path}")
            return 0
        if args.cmd == "edit":
            from .editor import serve_editor

            serve_editor(args.template, args.data, port=args.port, open_browser=not args.no_browser)
            return 0

        if args.cmd == "inspect":
            from .design import design

            emit(ok=True, **design(args, _load_data(args.data), {}))
            return 0
        data = _load_data(args.data)
        kw = {
            "lang": args.lang,
            "profile": args.profile,
            "pages": _page_overrides(args),
            "strict": args.strict,
        }

        if args.cmd == "patch":
            from .design import design

            emit(ok=True, **design(args, data, kw))
            return 0

        rep = Report.load(args.template, theme=args.theme)
        if args.cmd == "analyze":
            from .analysis import analyze_pages

            doc = rep.build(data, fmt=args.format, **kw)
            emit(ok=True, format=args.format, **analyze_pages(doc, rep.page_ids(), args.page))
            return 0
        if args.cmd == "validate":
            checks = []
            if args.data or args.strict or args.format or args.profile or args.lang or kw["pages"]:
                for fmt in rep.allowed_formats if args.format in (None, "all") else [args.format]:
                    doc = rep.build(data, fmt=fmt, **kw)
                    checks.append(
                        {"format": fmt, "pages": [p.id for p in doc.pages], "warnings": doc.warnings}
                    )
            if machine:
                emit(
                    ok=True,
                    pages=rep.page_ids(),
                    formats=rep.allowed_formats,
                    profiles=list(rep.template.profiles),
                    checks=checks,
                )
            else:
                print(f"OK: 페이지 {len(rep.page_ids())}개 ({', '.join(rep.page_ids())})")
                print(f"    출력 포맷: {', '.join(rep.allowed_formats)}")
                for check in checks:
                    print(f"    {check['format']}: {len(check['pages'])}개")
                    for warning in check["warnings"]:
                        print(f"경고: {warning}", file=sys.stderr)
            return 0
        if args.cmd == "pages":
            doc = rep.build(data, fmt=args.format, **kw)
            if machine:
                emit(
                    ok=True,
                    format=args.format,
                    pages=[{"id": p.id, "source": p.source_id} for p in doc.pages],
                    warnings=doc.warnings,
                )
                return 0
            produced = {p.source_id for p in doc.pages}
            for pid in rep.page_ids():
                mark = "●" if pid in produced else "○"
                n = sum(1 for p in doc.pages if p.source_id == pid)
                print(f"  {mark} {pid}" + (f"  x{n}" if n > 1 else ""))
            for w in doc.warnings:
                print(f"  경고: {w}", file=sys.stderr)
            return 0

        requested = []
        for group in args.format or []:
            for fmt in group.lower().split(","):
                fmt = fmt.strip()
                if fmt == "all":
                    requested.extend(rep.allowed_formats)
                elif fmt:
                    requested.append(fmt)
        formats = requested if args.format is not None else None
        opts = {"pdf_engine": args.pdf_engine} if args.pdf_engine else None
        results = rep.render(data, formats=formats, out_dir=args.out, name=args.name, options=opts, **kw)
        if machine:
            emit(ok=True, files={fmt: str(path) for fmt, path in results.items()}, warnings=rep.last_warnings)
            return 0
        for fmt, path in results.items():
            print(f"{fmt:5s} -> {path}")
        for w in rep.last_warnings or []:
            print(f"경고: {w}", file=sys.stderr)
        return 0
    except (TemplateError, ResolveError, OSError, ValueError, RuntimeError) as e:
        if machine:
            from pydantic import ValidationError

            error = {"type": type(e).__name__, "message": str(e)}
            cause = e.__cause__ if isinstance(e, TemplateError) else e
            if isinstance(cause, ValidationError):
                error["issues"] = cause.errors(include_input=False, include_context=False, include_url=False)
            if isinstance(e, json.JSONDecodeError):
                error.update(line=e.lineno, column=e.colno)
            emit(ok=False, error=error)
        else:
            print(f"오류: {e}", file=sys.stderr)
        return 2


def _init(target: Path, machine: bool = False) -> int:
    from .schema_export import write_schemas

    if target.exists() and any(target.iterdir()):
        raise ValueError(f"폴더가 비어 있지 않습니다: {target}")
    starter = Path(__file__).parent / "starter"
    shutil.copytree(starter, target, dirs_exist_ok=True)
    write_schemas(target / "schemas")
    if machine:
        return 0
    print(f"만들었습니다: {target}")
    print("  report.yaml        리포트 정의 (페이지 순서, 머리글/바닥글, 테마)")
    print("  pages/summary.yaml 페이지 하나")
    print("  data.json          샘플 데이터")
    print("  schemas/           에디터 자동완성용 스키마")
    print(
        f"다음: reportkit render {target / 'report.yaml'} -d {target / 'data.json'} -f all -o {target / 'out'}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
