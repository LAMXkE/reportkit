"""명령줄 도구.

reportkit render report.yaml -d data.json -f pdf,pptx -o out/ --off appendix --profile executive
reportkit pages  report.yaml -d data.json          # 어떤 페이지가 나오는지 미리 보기
reportkit validate report.yaml
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import FORMATS, Report, ResolveError, TemplateError


def _page_overrides(args: argparse.Namespace) -> dict[str, bool]:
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
        return json.load(sys.stdin)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="reportkit", description="YAML 템플릿 + JSON 데이터 리포트 생성기")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("template", help="리포트 템플릿 YAML")
        p.add_argument("-d", "--data", help="데이터 JSON 파일 ('-' 이면 표준입력)")
        p.add_argument("--profile", help="템플릿에 정의된 페이지 프로필")
        p.add_argument("--on", action="append", metavar="PAGE_ID", help="페이지 강제 출력 (여러 번 가능)")
        p.add_argument("--off", action="append", metavar="PAGE_ID", help="페이지 제외 (여러 번 가능)")
        p.add_argument("--theme", help="테마 이름 또는 YAML 경로 (템플릿 설정 무시)")
        p.add_argument("--strict", action="store_true", help="데이터에 없는 값을 참조하면 오류")

    r = sub.add_parser("render", help="리포트 생성")
    common(r)
    r.add_argument("-f", "--format", default="html", help=f"쉼표로 구분 ({','.join(FORMATS)}, all)")
    r.add_argument("-o", "--out", default="out", help="출력 폴더")
    r.add_argument("-n", "--name", help="출력 파일 이름 (확장자 제외)")
    r.add_argument("--pdf-engine", choices=["reportlab", "chrome"], help="PDF 엔진 (기본 reportlab)")

    pg = sub.add_parser("pages", help="출력될 페이지 목록 보기")
    common(pg)

    v = sub.add_parser("validate", help="템플릿 검증만")
    v.add_argument("template")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "validate":
            rep = Report.load(args.template)
            print(f"OK: 페이지 {len(rep.page_ids())}개 ({', '.join(rep.page_ids())})")
            return 0

        rep = Report.load(args.template, theme=args.theme)
        data = _load_data(args.data)
        kw = dict(profile=args.profile, pages=_page_overrides(args), strict=args.strict)

        if args.cmd == "pages":
            doc = rep.build(data, **kw)
            produced = {p.source_id for p in doc.pages}
            for pid in rep.page_ids():
                mark = "●" if pid in produced else "○"
                n = sum(1 for p in doc.pages if p.source_id == pid)
                print(f"  {mark} {pid}" + (f"  x{n}" if n > 1 else ""))
            for w in doc.warnings:
                print(f"  경고: {w}", file=sys.stderr)
            return 0

        formats = (
            FORMATS if args.format == "all" else [f.strip() for f in args.format.split(",") if f.strip()]
        )
        opts = {"pdf_engine": args.pdf_engine} if args.pdf_engine else None
        results = rep.render(data, formats=formats, out_dir=args.out, name=args.name, options=opts, **kw)
        for fmt, path in results.items():
            print(f"{fmt:5s} -> {path}")
        for w in rep.last_warnings or []:
            print(f"경고: {w}", file=sys.stderr)
        return 0
    except (TemplateError, ResolveError, FileNotFoundError, ValueError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
