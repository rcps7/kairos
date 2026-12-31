# Kairos AI Agent — installer
# Creates a virtual environment and installs all dependencies.
# Developed by RC
# GNU General Public License v3.0 (GPLv3) — see LICENSE

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / "venv"


def _venv_python(venv: Path = VENV, platform: str = None) -> Path:
    """Return the Python executable path inside a venv on any OS."""
    platform = platform or sys.platform
    if platform == "win32":
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


def run(args):
    print(">", " ".join(str(a) for a in args))
    return subprocess.call([str(a) for a in args])


def main():
    print("=" * 60)
    print("  KAIROS - Self-Evolving AI Agent  installer")
    print("=" * 60)

    if sys.version_info < (3, 10):
        print("[ERROR] Python 3.10+ is required.")
        return 1

    python = _venv_python()
    if not python.exists():
        print("Creating virtual environment...")
        if run([sys.executable, "-m", "venv", str(VENV)]) != 0:
            print("[ERROR] Could not create the virtual environment.")
            return 1
        python = _venv_python()
        if not python.exists():
            print("[ERROR] Virtual environment was not created (missing "
                  f"{python}). On Debian/Ubuntu/Mint install python3-venv first.")
            return 1

    print("Upgrading pip...")
    run([python, "-m", "pip", "install", "--upgrade", "pip"])

    print("Installing dependencies (this may take several minutes)...")
    # requirements.lock is generated on Windows and includes Windows-only
    # packages (pywin32/comtypes/pypiwin32); use it only on Windows.
    if sys.platform == "win32" and (ROOT / "requirements.lock").exists():
        req = ROOT / "requirements.lock"
    else:
        req = ROOT / "requirements.txt"
    if run([python, "-m", "pip", "install", "-r", str(req)]) != 0:
        print("[ERROR] Dependency installation failed. See the output above.")
        return 1

    print()
    print("=" * 60)
    print("  Installation complete.")
    if sys.platform == "win32":
        print("  Run 'run.bat' to start Kairos.")
    else:
        print("  Run './run.sh' (or 'python -m kairos.main') to start Kairos.")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
