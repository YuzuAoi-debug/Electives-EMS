import subprocess
import sys
from pathlib import Path

VENV_PYTHON = Path(__file__).resolve().parent / ".venv" / "Scripts" / "python.exe"

if __name__ == "__main__":
    try:
        import uvicorn
    except ImportError:
        if VENV_PYTHON.exists() and Path(sys.executable).resolve() != VENV_PYTHON.resolve():
            raise SystemExit(subprocess.call([str(VENV_PYTHON), *sys.argv]))
        raise

    cmd = sys.argv[1] if len(sys.argv) > 1 else "runserver"
    if cmd == "runserver":
        uvicorn.run(
            "app.main:app",
            host="127.0.0.1",
            port=8000,
            reload=True,
            reload_dirs=["app", "public"],
        )
    else:
        print(f"Unknown command: {cmd}. Usage: py main.py runserver")
        sys.exit(1)
