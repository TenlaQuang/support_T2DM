@echo off & "%~dp0.venv\Scripts\python.exe" -x "%~f0" %* & exit /b
r"""
One-command local launcher for Diabetes AI Self-Management Platform.
Usage (in PowerShell or CMD):  .\dev.bat
Press Ctrl+C once to cleanly stop both Backend (8001) and Frontend (5173).
"""

import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND_DIR = ROOT / "backend"
FRONTEND_DIR = ROOT / "frontend"
PYTHON_EXE = ROOT / ".venv" / "Scripts" / "python.exe"

BACKEND_URL = "http://127.0.0.1:8001/api/v1/health"
FRONTEND_URL = "http://localhost:5173"


def stream_output(proc: subprocess.Popen, prefix: str) -> None:
    if proc.stdout is None:
        return
    try:
        for line in iter(proc.stdout.readline, ""):
            if not line:
                break
            sys.stdout.write(f"[{prefix}] {line}")
            sys.stdout.flush()
    except Exception:
        pass


def kill_tree(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass


def wait_and_open_browser(stop_event: threading.Event) -> None:
    be_ok = False
    fe_ok = False
    for _ in range(45):
        if stop_event.is_set():
            return
        if not be_ok:
            try:
                with urllib.request.urlopen(BACKEND_URL, timeout=1.5) as r:
                    be_ok = r.status == 200
            except Exception:
                pass
        if not fe_ok:
            try:
                with urllib.request.urlopen(FRONTEND_URL, timeout=1.5) as r:
                    fe_ok = r.status == 200
            except Exception:
                pass
        if be_ok and fe_ok:
            print(f"\n>>> SAN SANG! Mo trinh duyet tai: {FRONTEND_URL}")
            print(f">>> API Docs (Swagger):          http://127.0.0.1:8001/docs")
            print(">>> Nhan Ctrl+C trong terminal nay de tat ca Backend va Frontend.\n")
            sys.stdout.flush()
            if "--no-browser" not in sys.argv:
                webbrowser.open(FRONTEND_URL)
            return
        time.sleep(1.0)


def main() -> int:
    if "--check" in sys.argv:
        print(f"OK: ROOT={ROOT} | PYTHON={PYTHON_EXE.exists()} | FE={FRONTEND_DIR.exists()}")
        return 0

    if not PYTHON_EXE.exists():
        print(f"[ERR] Khong tim thay {PYTHON_EXE}")
        return 1

    print("============================================================")
    print("  Diabetes Care AI — Dang khoi dong Backend & Frontend...")
    print("============================================================")
    sys.stdout.flush()

    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"

    be_proc: subprocess.Popen | None = None
    fe_proc: subprocess.Popen | None = None
    stop_event = threading.Event()

    try:
        be_proc = subprocess.Popen(
            [
                str(PYTHON_EXE),
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8001",
                "--reload",
            ],
            cwd=str(BACKEND_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )

        fe_proc = subprocess.Popen(
            ["npm.cmd", "run", "dev"],
            cwd=str(FRONTEND_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )

        t_be = threading.Thread(target=stream_output, args=(be_proc, "BE"), daemon=True)
        t_fe = threading.Thread(target=stream_output, args=(fe_proc, "FE"), daemon=True)
        t_open = threading.Thread(target=wait_and_open_browser, args=(stop_event,), daemon=True)
        t_be.start()
        t_fe.start()
        t_open.start()

        while True:
            if be_proc.poll() is not None:
                print(f"\n[BE] Da dung (exit code {be_proc.returncode}). Dang tat Frontend...")
                break
            if fe_proc.poll() is not None:
                print(f"\n[FE] Da dung (exit code {fe_proc.returncode}). Dang tat Backend...")
                break
            time.sleep(0.4)

    except KeyboardInterrupt:
        print("\n>>> Dang tat ca Backend va Frontend...")
    finally:
        stop_event.set()
        kill_tree(fe_proc)
        kill_tree(be_proc)
        print(">>> Da tat sach ca 2 server.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
