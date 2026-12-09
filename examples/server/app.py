"""웹 서버 연동 예시 (FastAPI).

    pip install fastapi uvicorn
    uvicorn examples.server.app:app --reload
    curl -X POST "http://localhost:8000/reports/monthly-sales?fmt=pdf" \
         -H "Content-Type: application/json" --data @examples/monthly_sales/data.json -o report.pdf
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import Response

from reportkit import Report, ResolveError

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = {
    "monthly-sales": ROOT / "monthly_sales" / "report.yaml",
}
MIME = {
    "pdf": "application/pdf",
    "html": "text/html; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "hwpx": "application/hwp+zip",
}

app = FastAPI(title="reportkit server")
_cache: dict[str, Report] = {}  # 템플릿은 한 번만 로드 (파일을 고치면 서버 재시작)


def get_report(name: str) -> Report:
    if name not in TEMPLATES:
        raise HTTPException(404, f"없는 리포트: {name}")
    if name not in _cache:
        _cache[name] = Report.load(TEMPLATES[name])
    return _cache[name]


@app.post("/reports/{name}")
def render(
    name: str,
    data: dict,
    fmt: str = Query("pdf", pattern="^(" + "|".join(MIME) + ")$"),
    profile: str | None = None,
    off: list[str] = Query(default=[]),
):
    report = get_report(name)
    try:
        body = report.render_bytes(data, fmt, profile=profile, pages={p: False for p in off})
    except ResolveError as e:  # 데이터/템플릿 문제는 400 으로 돌려준다
        raise HTTPException(400, str(e)) from e
    filename = quote(f"{name}.{fmt}")
    return Response(
        body,
        media_type=MIME[fmt],
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )
