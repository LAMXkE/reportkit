"""Windows launcher for the ReportKit editor."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import tkinter as tk
import webbrowser
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from tkinter import filedialog, messagebox, ttk

from . import __version__
from .editor import Editor, editor_server


def _browser_executable() -> Path | None:
    browsers = (
        ("msedge.exe", Path("Microsoft/Edge/Application")),
        ("chrome.exe", Path("Google/Chrome/Application")),
    )
    for executable, relative in browsers:
        if found := shutil.which(executable):
            return Path(found)
        for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            if directory := os.environ.get(variable):
                path = Path(directory) / relative / executable
                if path.is_file():
                    return path
    return None


class Launcher:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.server = None
        self.browser = None
        self.profile = None
        self.data = None
        self.url = ""

        root.title(f"ReportKit {__version__}")
        root.minsize(420, 245)
        root.protocol("WM_DELETE_WINDOW", self.close)
        body = ttk.Frame(root, padding=24)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="ReportKit", font=("Malgun Gothic", 20, "bold")).pack(anchor="w")
        ttk.Label(body, text="보고서 템플릿을 열거나 새 보고서를 만드세요.").pack(anchor="w", pady=(4, 16))
        actions = ttk.Frame(body)
        actions.pack(fill="x")
        self.open_button = ttk.Button(actions, text="템플릿 열기…", command=self.open_template)
        self.new_button = ttk.Button(actions, text="새 보고서…", command=self.new_report)
        self.open_button.pack(side="left", fill="x", expand=True, padx=(0, 5), ipady=3)
        self.new_button.pack(side="left", fill="x", expand=True, padx=(5, 0), ipady=3)

        data_choices = ttk.Frame(body)
        data_choices.pack(fill="x", pady=(12, 3))
        self.data_button = ttk.Button(data_choices, text="데이터 JSON 선택…", command=self.pick_data)
        self.data_button.pack(side="left")
        self.clear_button = ttk.Button(data_choices, text="기본 데이터", command=self.clear_data)
        self.clear_button.pack(side="left", padx=(6, 0))
        self.status = tk.StringVar()
        ttk.Label(body, textvariable=self.status, wraplength=380).pack(anchor="w", pady=(12, 0))
        self.clear_data()

    def _control_state(self, active: bool) -> None:
        disabled = "disabled" if active else "normal"
        for button in (self.open_button, self.new_button, self.data_button, self.clear_button):
            button.configure(state=disabled)

    def pick_data(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("JSON", "*.json")])
        if path:
            self.data = Path(path)
            self.status.set(path)

    def clear_data(self) -> None:
        self.data = None
        self.status.set("템플릿 옆의 data.json을 기본으로 사용합니다.")

    def open_template(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("YAML 템플릿", ("*.yaml", "*.yml"))])
        if path:
            self.start(Path(path))

    def new_report(self) -> None:
        directory = filedialog.askdirectory(parent=self.root, title="새 보고서를 저장할 폴더")
        if directory:
            self.start(None, Path(directory))

    def start(self, template: Path | None, directory: Path | None = None) -> None:
        try:
            editor = Editor(template, self.data, directory=directory)
            self.server, self.url = editor_server(editor)
        except (ValueError, OSError, TypeError) as exc:
            messagebox.showerror("보고서를 열 수 없습니다", str(exc), parent=self.root)
            return

        Thread(target=self.server.serve_forever, daemon=True).start()
        self._control_state(active=True)
        self.status.set(f"편집기 실행 중\n{self.url}")
        if executable := _browser_executable():
            try:
                self.profile = TemporaryDirectory(prefix="reportkit-window-", ignore_cleanup_errors=True)
                self.browser = subprocess.Popen([
                    str(executable), f"--app={self.url}", f"--user-data-dir={self.profile.name}",
                    "--no-first-run", "--no-default-browser-check", "--disable-background-mode",
                ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                if self.profile:
                    self.profile.cleanup()
                    self.profile = None
            else:
                self.root.withdraw()
                self.root.after(300, self._check_window)
                return
        webbrowser.open(self.url)

    def _check_window(self) -> None:
        if self.browser.poll() is None:
            self.root.after(300, self._check_window)
            return
        self.browser = None
        self._stop_editor()
        self.root.deiconify()
        self._control_state(active=False)
        self.status.set(str(self.data) if self.data else "템플릿 옆의 data.json을 기본으로 사용합니다.")

    def _stop_editor(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
        if self.profile:
            self.profile.cleanup()
            self.profile = None

    def close(self) -> None:
        self._stop_editor()
        self.root.destroy()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ReportKit")
    parser.add_argument("template", nargs="?", type=Path, help="열 YAML 템플릿")
    parser.add_argument("-d", "--data", type=Path, help="데이터 JSON")
    args = parser.parse_args(argv)
    root = tk.Tk()
    launcher = Launcher(root)
    if args.data:
        launcher.data = args.data.resolve()
        launcher.status.set(str(launcher.data))
    if args.template:
        root.after_idle(lambda: launcher.start(args.template))
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
