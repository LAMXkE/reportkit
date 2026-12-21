"""Build and test the Windows x64 portable bundle."""

from __future__ import annotations

import argparse
import platform
import struct
import sys
from hashlib import file_digest
from importlib.metadata import distribution
from pathlib import Path
from shutil import copyfile, make_archive
from subprocess import run
from tempfile import TemporaryDirectory

from packaging.requirements import Requirement

from reportkit import FORMATS, __version__

ROOT = Path(__file__).resolve().parents[1]


def copy_notices(package: Path) -> None:
    notices = package / "Licenses"
    notices.mkdir(exist_ok=True)
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.is_file():
        copyfile(python_license, notices / "Python.txt")
    pending = [Requirement(req) for req in distribution("reportkit").requires or ()]
    pending.append(Requirement("pyinstaller"))
    seen = set()
    while pending:
        req = pending.pop()
        key = req.name.lower()
        if key in seen or (req.marker and not req.marker.evaluate({"extra": ""})):
            continue
        seen.add(key)
        metadata = distribution(req.name)
        if key != "pyinstaller":
            pending.extend(Requirement(child) for child in metadata.requires or ())
        for item in metadata.files or ():
            if ".dist-info" not in item.as_posix() or not item.name.lower().startswith(("license", "copying", "notice")):
                continue
            source = metadata.locate_file(item)
            if source.is_file():
                dest = notices / req.name / item.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                copyfile(source, dest)


def validate_bundle(package: Path, work: Path) -> None:
    cli = str(package / "reportkit-cli.exe")
    source = ROOT / "examples" / "block_catalog"
    run([cli, "init", str(work / "starter")], cwd=work, check=True)
    output = work / "sample"
    run([cli, "render", str(source / "report.yaml"), "-d", str(source / "data.json"),
         "-f", "all", "-n", "bundle-check", "-o", str(output)], cwd=work, check=True)
    for fmt in FORMATS:
        path = output / f"bundle-check.{fmt}"
        if not path.is_file() or not path.stat().st_size:
            raise RuntimeError(f"빌드한 실행 파일이 {fmt} 출력을 생성하지 못했습니다.")


def main() -> None:
    parser = argparse.ArgumentParser(description="ReportKit Windows x64 ZIP 만들기")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    if sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"} or struct.calcsize("P") != 8:
        parser.error("Windows x64 Python으로 실행하세요.")

    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    stem = f"ReportKit-{__version__}-windows-x64"
    with TemporaryDirectory(prefix="reportkit-build-", dir=out) as temporary:
        work = Path(temporary)
        run(
            [
                sys.executable, "-m", "PyInstaller", "--workpath", str(work / "work"),
                "--distpath", str(work / "dist"), str(ROOT / "scripts" / "reportkit_windows.spec"),
            ],
            cwd=ROOT,
            check=True,
        )
        package = work / "dist" / "ReportKit"
        validate_bundle(package, work)
        copyfile(ROOT / "docs" / "12-windows.md", package / "README.md")
        copy_notices(package)
        archive = Path(make_archive(str(work / stem), "zip", package.parent, package.name))
        target = archive.replace(out / archive.name)
    with target.open("rb") as source:
        digest = file_digest(source, "sha256").hexdigest()
    target.with_suffix(".zip.sha256").write_text(f"{digest}  {target.name}\n", encoding="ascii")
    print(target)


if __name__ == "__main__":
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    main()
