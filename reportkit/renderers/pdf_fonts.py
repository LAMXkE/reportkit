"""PDF(ReportLab) 한글 글꼴 찾기/등록.

ReportLab 은 TrueType 윤곽선(.ttf, 또는 .ttc 중 TrueType)만 임베드할 수 있다.
Noto Sans CJK 처럼 CFF 기반 .otf/.ttc 는 쓸 수 없으므로 Linux 서버에는 나눔 글꼴을 권장:

    Debian/Ubuntu : apt install fonts-nanum
    RHEL/Rocky    : dnf install google-nanum-fonts  (또는 NanumGothic.ttf 를 직접 복사)

찾는 순서
    1. 테마 fonts.pdf_regular / fonts.pdf_bold
    2. 환경변수 REPORTKIT_PDF_FONT / REPORTKIT_PDF_FONT_BOLD
    3. reportkit/fonts/ 폴더의 *.ttf (배포 이미지에 글꼴을 같이 넣을 때)
    4. 잘 알려진 시스템 경로 (나눔, Noto Sans KR TTF, 맑은 고딕 등)
    5. fc-list 로 한글을 지원하는 .ttf 검색
    6. 다 없으면 ReportLab 내장 CID 글꼴(HYGothic) - 임베드되지 않아 뷰어에 따라 깨질 수 있음
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from reportlab.lib.fonts import addMapping
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFError, TTFont

PACKAGE_FONTS = Path(__file__).resolve().parent.parent / "fonts"

KNOWN: list[tuple[str, str | None]] = [
    (
        "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
        "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    ),
    ("/usr/share/fonts/nanum/NanumGothic.ttf", "/usr/share/fonts/nanum/NanumGothicBold.ttf"),
    ("/usr/share/fonts/google-nanum/NanumGothic.ttf", "/usr/share/fonts/google-nanum/NanumGothicBold.ttf"),
    (
        "/usr/share/fonts/truetype/nanum/NanumBarunGothic.ttf",
        "/usr/share/fonts/truetype/nanum/NanumBarunGothicBold.ttf",
    ),
    (
        "/usr/share/fonts/truetype/noto/NotoSansKR-Regular.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansKR-Bold.ttf",
    ),
    ("/usr/local/share/fonts/NanumGothic.ttf", "/usr/local/share/fonts/NanumGothicBold.ttf"),
    ("C:/Windows/Fonts/malgun.ttf", "C:/Windows/Fonts/malgunbd.ttf"),
    ("/Library/Fonts/NanumGothic.ttf", "/Library/Fonts/NanumGothicBold.ttf"),
]


@dataclass(frozen=True)
class PdfFonts:
    regular: str
    bold: str
    embedded: bool
    source: str


def _try_register(name: str, path: str | None) -> bool:
    if not path or not Path(path).is_file():
        return False
    try:
        pdfmetrics.registerFont(TTFont(name, path))
        return True
    except (TTFError, Exception):  # noqa: BLE001 - CFF 기반 등 사용 불가 글꼴은 건너뛴다
        return False


def _package_pair() -> tuple[str | None, str | None]:
    if not PACKAGE_FONTS.is_dir():
        return None, None
    ttfs = sorted(PACKAGE_FONTS.glob("*.ttf"))
    reg = next((p for p in ttfs if "bold" not in p.name.lower()), None)
    bold = next((p for p in ttfs if "bold" in p.name.lower()), None)
    return (str(reg) if reg else None, str(bold) if bold else None)


def _fc_list_pair() -> tuple[str | None, str | None]:
    if not shutil.which("fc-list"):
        return None, None
    try:
        out = subprocess.run(
            ["fc-list", ":lang=ko", "file", "style"], capture_output=True, text=True, timeout=10
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None, None
    reg = bold = None
    for line in out.splitlines():
        path, _, style = line.partition(":")
        if not path.lower().endswith(".ttf"):
            continue
        if "bold" in style.lower() and bold is None:
            bold = path.strip()
        elif "regular" in style.lower() or not style.strip():
            reg = reg or path.strip()
    return reg, bold


@lru_cache(maxsize=8)
def register_fonts(theme_regular: str | None = None, theme_bold: str | None = None) -> PdfFonts:
    candidates: list[tuple[str, str | None, str | None]] = [
        ("theme", theme_regular, theme_bold),
        ("env", os.environ.get("REPORTKIT_PDF_FONT"), os.environ.get("REPORTKIT_PDF_FONT_BOLD")),
        ("package", *_package_pair()),
        *[("system", r, b) for r, b in KNOWN],
        ("fc-list", *_fc_list_pair()),
    ]
    for i, (source, reg, bold) in enumerate(candidates):
        reg_name, bold_name = f"RK-Regular-{i}", f"RK-Bold-{i}"
        if not _try_register(reg_name, reg):
            continue
        if not _try_register(bold_name, bold):
            bold_name = reg_name  # 굵은 글꼴이 없으면 보통 글꼴 사용
        for bold_flag, italic_flag, name in (
            (0, 0, reg_name),
            (1, 0, bold_name),
            (0, 1, reg_name),
            (1, 1, bold_name),
        ):
            addMapping(reg_name, bold_flag, italic_flag, name)
        return PdfFonts(reg_name, bold_name, True, f"{source}: {reg}")

    pdfmetrics.registerFont(UnicodeCIDFont("HYGothic-Medium"))
    for b, it in ((0, 0), (1, 0), (0, 1), (1, 1)):
        addMapping("HYGothic-Medium", b, it, "HYGothic-Medium")
    return PdfFonts("HYGothic-Medium", "HYGothic-Medium", False, "builtin CID (임베드 안 됨)")
