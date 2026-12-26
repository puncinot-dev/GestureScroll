"""Guided recording of hand movements for GestureScroll (runs only in the project's .venv)."""
import ctypes
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
if Path(sys.prefix).resolve() != VENV.resolve():
    pyw = VENV / "Scripts" / "pythonw.exe"
    if pyw.exists():
        subprocess.Popen([str(pyw), str(Path(__file__).resolve()), *sys.argv[1:]], cwd=str(ROOT))
    else:
        ctypes.windll.user32.MessageBoxW(None, "Ambiente .venv mancante.", "GestureScroll", 0x10)
    sys.exit(0)
sys.path.insert(0, str(ROOT))
from gesturescroll.recorder import main  # noqa: E402

main()
