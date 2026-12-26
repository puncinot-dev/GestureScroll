"""Double-click to start GestureScroll (no console window).

Runs only inside the project's own .venv, where mediapipe is pinned to the
version verified to make no network connections. Anywhere else it refuses.
"""
import ctypes
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
VENV_PYW = VENV / "Scripts" / "pythonw.exe"

if Path(sys.prefix).resolve() != VENV.resolve():
    if VENV_PYW.exists():
        subprocess.Popen([str(VENV_PYW), str(Path(__file__).resolve()), *sys.argv[1:]], cwd=str(ROOT))
    else:
        ctypes.windll.user32.MessageBoxW(
            None, "The .venv folder is missing: GestureScroll only runs inside its own, offline-verified environment.\n"
                  "See the installation section of the README.", "GestureScroll", 0x10)
    sys.exit(0)

sys.path.insert(0, str(ROOT))
from gesturescroll.app import main  # noqa: E402

main()
