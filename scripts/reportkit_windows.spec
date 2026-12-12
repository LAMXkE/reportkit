from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules, copy_metadata

root = Path(SPECPATH).parent
a = Analysis(
    [str(root / "scripts" / "windows_entry.py")],
    pathex=[str(root)],
    datas=(collect_data_files("reportkit") + collect_data_files("hwpx") + copy_metadata("python-hwpx")
           + collect_data_files("pypdfium2") + collect_data_files("pypdfium2_raw")),
    binaries=collect_dynamic_libs("pypdfium2_raw"),
    hiddenimports=["matplotlib.backends.backend_svg", *collect_submodules("reportkit.renderers")],
    excludes=["playwright", "pytest", "IPython", "pandas", "scipy"],
)
pyz = PYZ(a.pure)
editor = EXE(pyz, a.scripts, [], exclude_binaries=True, name="ReportKit", console=False, upx=False)
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name="reportkit-cli", console=True, upx=False)
collection = COLLECT(editor, cli, a.binaries, a.datas, name="ReportKit", upx=False)
