"""Read-only previews of the actual exported file, one page at a time."""

from __future__ import annotations

import base64
import os
import secrets
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

APPS = {"docx": "Word", "pptx": "PowerPoint", "xlsx": "Excel", "hwpx": "한글"}
_pdf_lock = Lock()  # PDFium is not thread-safe, even across different documents.


def _libreoffice() -> str:
    for name in ("soffice", "libreoffice"):
        if exe := shutil.which(name):
            return exe
    if sys.platform == "win32":
        for key in ("ProgramFiles", "ProgramFiles(x86)"):
            if folder := os.environ.get(key):
                path = Path(folder) / "LibreOffice/program/soffice.exe"
                if path.is_file():
                    return str(path)
    elif sys.platform == "darwin":
        path = Path("/Applications/LibreOffice.app/Contents/MacOS/soffice")
        if path.is_file():
            return str(path)
    raise RuntimeError("LibreOffice를 찾을 수 없습니다.")


def _convert(source: Path, native: bool) -> bytes:
    folder = source.parent
    if native:
        worker = (
            ["--office-preview-worker"]
            if getattr(sys, "frozen", False)
            else [str(Path(__file__).with_name("office_preview.py"))]
        )
        command = [sys.executable, *worker, str(source)]
    else:
        command = [
            _libreoffice(),
            "-env:UserInstallation=" + (folder / "profile").as_uri(),
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            str(folder),
            str(source),
        ]
    subprocess.run(
        command,
        check=True,
        timeout=60,
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    pdf = source.with_suffix(".pdf").read_bytes()
    if not pdf.startswith(b"%PDF-"):
        raise ValueError("PDF 변환 실패")
    return pdf


def print_pdf(fmt: str, original: bytes) -> tuple[str, bytes]:
    app = APPS[fmt]
    engines = [True] if sys.platform == "win32" else []
    if fmt != "hwpx":
        engines.append(False)
    timeout = False
    for native in engines:
        try:
            with TemporaryDirectory(prefix="reportkit-proof-", ignore_cleanup_errors=True) as name:
                source = Path(name).resolve() / f"source.{fmt}"
                source.write_bytes(original)
                return (app if native else "LibreOffice"), _convert(source, native)
        except subprocess.TimeoutExpired:
            timeout = True
        except (subprocess.SubprocessError, OSError, RuntimeError, ValueError):
            continue
    if timeout:
        raise RuntimeError(
            "인쇄 변환이 60초 안에 끝나지 않았습니다. 문서 앱에 확인 창이 열려 있는지 확인하세요."
        )
    requirement = "Windows용 한글(HWPX 지원)" if fmt == "hwpx" else f"Windows용 {app} 또는 LibreOffice"
    raise RuntimeError(f"인쇄 변환에 실패했습니다. {requirement} 설치와 실행 권한을 확인하세요.")


@dataclass
class Proof:
    original: bytes
    filename: str
    token: str = field(default_factory=lambda: secrets.token_urlsafe(18))
    pdf: bytes = b""

    def prepare(self) -> dict:
        fmt = Path(self.filename).suffix[1:]
        result = {"token": self.token, "filename": self.filename}
        if fmt == "html":
            return {**result, "engine": "HTML", "markup": self.original.decode("utf-8")}
        try:
            if fmt == "pdf":
                engine, self.pdf = "PDF", self.original
            else:
                engine, self.pdf = print_pdf(fmt, self.original)
            import pypdfium2 as pdfium

            with _pdf_lock, pdfium.PdfDocument(self.pdf) as doc:
                count = len(doc)
            if not count:
                raise RuntimeError("출력할 페이지가 없습니다.")
            return {**result, "engine": engine, "count": count}
        except ImportError:
            return {**result, "warning": "PDF 표시를 위해 pypdfium2를 설치하세요."}
        except (RuntimeError, ValueError, OSError) as exc:
            return {**result, "warning": str(exc)}

    def page(self, number: int) -> dict:
        encoded = base64.b64encode(self.png(number)).decode("ascii")
        return {"image": "data:image/png;base64," + encoded}

    def png(self, number: int) -> bytes:
        import pypdfium2 as pdfium

        with _pdf_lock, pdfium.PdfDocument(self.pdf) as doc:
            if not 1 <= number <= len(doc):
                raise ValueError("잘못된 페이지 번호입니다.")
            page = doc[number - 1]
            scale = min(2.5, 3200 / max(page.get_size()))
            bitmap = page.render(scale=scale)
            out = BytesIO()
            bitmap.to_pil().save(out, format="PNG")
            return out.getvalue()


def export_pages(source: Path, out: Path, pages: list[int] | None) -> dict:
    fmt = source.suffix[1:].lower()
    if fmt not in APPS and fmt != "pdf":
        raise ValueError("PDF, DOCX, PPTX, XLSX 또는 HWPX 파일이 필요합니다.")
    proof = Proof(source.read_bytes(), f"source.{fmt}")
    info = proof.prepare()
    if "warning" in info:
        raise ValueError(info["warning"])
    count = info["count"]
    selected = dict.fromkeys(pages or range(1, count + 1))
    if any(n < 1 or n > count for n in selected):
        raise ValueError(f"쪽 번호 범위는 1~{count}입니다.")
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for n in selected:
        path = out / f"{source.name}.{n:04d}.png"
        path.write_bytes(proof.png(n))
        files[n] = str(path)
    return {"engine": info["engine"], "count": count, "files": files}
