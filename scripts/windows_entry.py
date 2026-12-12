from pathlib import Path
from sys import argv, executable

if argv[1:2] == ["--office-preview-worker"]:
    from reportkit.office_preview import main
elif Path(executable).stem.lower() == "reportkit-cli":
    from reportkit.cli import main
else:
    from reportkit.desktop import main

raise SystemExit(main())
