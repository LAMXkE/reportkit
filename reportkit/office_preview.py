"""Run local Windows print conversion in a short-lived worker process."""

import sys
from pathlib import Path


def convert(source: Path, target: Path) -> None:
    from win32com.client import DispatchEx

    src, dst = str(source), str(target)
    match source.suffix:
        case ".docx":
            word = DispatchEx("Word.Application")
            try:
                word.AutomationSecurity = 3
                word.DisplayAlerts = 0
                doc = word.Documents.Open(src, False, True, False)
                try:
                    doc.ExportAsFixedFormat(dst, 17)
                finally:
                    doc.Close(False)
            finally:
                word.Quit(False)
        case ".xlsx":
            excel = DispatchEx("Excel.Application")
            try:
                excel.AutomationSecurity = 3
                excel.DisplayAlerts = False
                book = excel.Workbooks.Open(src, 0, True)
                try:
                    book.ExportAsFixedFormat(0, dst)
                finally:
                    book.Close(False)
            finally:
                excel.Quit()
        case ".pptx":
            # PowerPoint may reuse an interactive session. Only close our own deck.
            app = DispatchEx("PowerPoint.Application")
            deck = app.Presentations.Open(src, -1, 0, 0)
            try:
                deck.SaveAs(dst, 32)
            finally:
                deck.Close()
        case ".hwpx":
            hwp = DispatchEx("HWPFrame.HwpObject")
            try:
                if not hwp.Open(src, "HWPX", "readonly:true"):
                    raise RuntimeError("HWPX open failed")
                if not hwp.SaveAs(dst, "PDF", ""):
                    raise RuntimeError("HWPX PDF export failed")
            finally:
                hwp.Quit()
        case _:
            raise ValueError(source.suffix)


def main() -> None:
    path = Path(sys.argv[-1]).resolve()
    if (
        path.stem != "source"
        or not path.parent.name.startswith("reportkit-proof-")
        or path.with_suffix(".pdf").exists()
    ):
        raise ValueError("Expected a temporary preview file")
    convert(path, path.with_suffix(".pdf"))


if __name__ == "__main__":
    main()
