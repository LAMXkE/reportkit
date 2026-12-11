from pathlib import Path
from sys import executable

if Path(executable).stem.lower() == "reportkit-cli":
    from reportkit.cli import main
else:
    from reportkit.desktop import main

raise SystemExit(main())
