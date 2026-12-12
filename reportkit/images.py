"""이미지 입력/가공 공통 모듈.

이미지 소스로 받을 수 있는 것
    - 파일 경로 (템플릿 폴더 기준 상대 경로 또는 절대 경로)
    - data URI           "data:image/png;base64,iVBOR..."
    - 순수 base64 문자열  (JSON 데이터로 이미지를 넘길 때)
    - bytes

모든 포맷이 같은 결과를 내도록 투명도(opacity)와 맞춤(fit)은 여기서 PIL 로 미리 처리한다.
PNG/JPEG 가 아닌 이미지(WebP, GIF, BMP 등)는 PNG 로 변환한다. SVG 는 지원하지 않는다.
"""

from __future__ import annotations

import base64
import binascii
import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PIL import Image

Fit = Literal["cover", "contain", "stretch"]

_DATA_URI = re.compile(r"^data:(?P<mime>[\w/+.-]+)?(?:;[\w=-]+)*;base64,(?P<data>.+)$", re.S)


class ImageError(ValueError):
    pass


@dataclass(frozen=True)
class ImageData:
    data: bytes
    mime: str
    width: int
    height: int

    @property
    def aspect(self) -> float:
        return self.width / self.height

    def stream(self) -> io.BytesIO:
        return io.BytesIO(self.data)

    def data_uri(self) -> str:
        return f"data:{self.mime};base64,{base64.b64encode(self.data).decode()}"


def _normalize(raw: bytes, label: str) -> ImageData:
    if raw.lstrip()[:5] in (b"<?xml", b"<svg ") or b"<svg" in raw[:200]:
        raise ImageError(f"SVG 이미지는 지원하지 않습니다 (PNG/JPEG 로 변환해서 넣어 주세요): {label}")
    try:
        im = Image.open(io.BytesIO(raw))
        im.load()
    except Exception as e:  # noqa: BLE001
        raise ImageError(f"이미지를 읽을 수 없습니다: {label} ({e})") from e
    fmt = (im.format or "").upper()
    if fmt in ("PNG", "JPEG"):
        return ImageData(raw, f"image/{fmt.lower()}", im.width, im.height)
    return _encode(im)


def _encode(im: Image.Image) -> ImageData:
    if im.mode not in ("RGB", "RGBA", "L", "LA"):
        im = im.convert("RGBA")
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return ImageData(buf.getvalue(), "image/png", im.width, im.height)


def load_image(src: str | bytes | Path, base_dir: Path) -> ImageData:
    if isinstance(src, bytes):
        return _normalize(src, "<bytes>")
    if isinstance(src, Path):
        src = str(src)
    s = src.strip()

    m = _DATA_URI.match(s)
    if m:
        try:
            return _normalize(base64.b64decode(m.group("data")), "data URI")
        except binascii.Error as e:
            raise ImageError(f"data URI base64 디코딩 실패: {e}") from e

    path = Path(s)
    if len(s) < 1024 and ("/" in s or "\\" in s or "." in s[-6:]):
        if not path.is_absolute():
            path = base_dir / path
        if path.is_file():
            return _normalize(path.read_bytes(), str(path))
        raise ImageError(f"이미지 파일 없음: {path}")

    # 경로처럼 보이지 않는 긴 문자열은 base64 로 간주
    try:
        return _normalize(base64.b64decode(s, validate=True), "base64")
    except (binascii.Error, ValueError) as e:
        raise ImageError(f"이미지 소스를 해석할 수 없습니다: {s[:60]}...") from e


def limit_height(width: float, height: float, available: float) -> tuple[float, float]:
    """Shrink an indivisible graphic proportionally to fit a fresh page."""
    if available <= 0:
        raise ValueError("그림을 넣을 본문 공간이 없습니다. 용지 여백과 캡션 길이를 확인하세요.")
    if height > available:
        return width * available / height, available
    return width, height


def with_opacity(img: ImageData, opacity: float) -> ImageData:
    """투명도를 픽셀에 미리 적용 (PDF/DOCX/PPTX 모두 같은 결과)."""
    if opacity >= 0.999:
        return img
    im = Image.open(img.stream()).convert("RGBA")
    alpha = im.getchannel("A").point(lambda a: int(a * opacity))
    im.putalpha(alpha)
    return _encode(im)


def solid(color: str, width: int = 8, height: int = 8) -> ImageData:
    """단색 이미지. 색 배경을 이미지로만 넣을 수 있는 곳(DOCX 머리글 밴드 등)에서 사용."""
    return _encode(Image.new("RGB", (width, height), color))


@dataclass(frozen=True)
class Placement:
    """박스 안에서 이미지를 놓을 위치(박스 기준 상대 좌표, 단위는 박스와 동일)."""

    image: ImageData
    x: float
    y: float
    w: float
    h: float


def fit_image(img: ImageData, box_w: float, box_h: float, fit: Fit = "cover", dpi: int = 200) -> Placement:
    """박스(인치)에 이미지를 맞춘다.

    cover   : 박스를 꽉 채우고 넘치는 부분은 잘라낸다 (배경용)
    contain : 비율 유지, 박스 안에 전부 보이게 가운데 정렬
    stretch : 비율 무시하고 박스에 맞춤
    """
    if fit == "stretch":
        return Placement(img, 0, 0, box_w, box_h)
    box_aspect = box_w / box_h
    if fit == "contain":
        if img.aspect > box_aspect:
            w, h = box_w, box_w / img.aspect
        else:
            w, h = box_h * img.aspect, box_h
        return Placement(img, (box_w - w) / 2, (box_h - h) / 2, w, h)

    # cover: 비율이 다르면 가운데를 기준으로 잘라낸 새 이미지를 만든다
    if abs(img.aspect - box_aspect) < 0.01:
        return Placement(img, 0, 0, box_w, box_h)
    im = Image.open(img.stream())
    if img.aspect > box_aspect:  # 이미지가 더 넓음 → 좌우 자르기
        new_w = int(img.height * box_aspect)
        left = (img.width - new_w) // 2
        im = im.crop((left, 0, left + new_w, img.height))
    else:
        new_h = int(img.width / box_aspect)
        top = (img.height - new_h) // 2
        im = im.crop((0, top, img.width, top + new_h))
    # 지나치게 큰 이미지는 출력 해상도에 맞춰 축소 (파일 크기 절약)
    max_px = (int(box_w * dpi), int(box_h * dpi))
    if im.width > max_px[0] * 1.2:
        im = im.resize(max_px, Image.LANCZOS)
    if img.mime == "image/jpeg" and im.mode == "RGB":
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=88)
        cropped = ImageData(buf.getvalue(), "image/jpeg", im.width, im.height)
    else:
        cropped = _encode(im)
    return Placement(cropped, 0, 0, box_w, box_h)
