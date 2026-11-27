"""
Developer tasks, run with invoke from the repo root:

    uv run python -m invoke --list       every task
    uv run python -m invoke dev-all      the API (:8000) and the website (:8050) together; Ctrl+C stops both

Commands go through `python -m`, because Windows Application Control blocks the .exe launchers in .venv/Scripts.
"""

import socket
import subprocess
import sys
import time

from invoke import task

API_PORT = 8000
WEB_PORT = 8050


def _api_command(reload: bool = True) -> list[str]:
    command = [sys.executable, "-m", "uvicorn", "backend.main:app", "--port", str(API_PORT)]
    return command + ["--reload", "--reload-dir", "backend", "--reload-dir", "src"] if reload else command


def _web_command() -> list[str]:
    return [sys.executable, "frontend/src/app.py"]


@task
def api(c):
    """The API alone, reloading on code changes: http://localhost:8000/docs"""
    subprocess.run(_api_command(), check=False)


@task
def web(c):
    """The website alone (needs the API running): http://localhost:8050"""
    subprocess.run(_web_command(), check=False)


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        return probe.connect_ex(("127.0.0.1", port)) == 0


@task
def dev_all(c):
    """The API and the website together; Ctrl+C stops both."""
    busy = [port for port in (API_PORT, WEB_PORT) if _port_in_use(port)]
    if busy:
        # on Windows a taken port shows up as the unhelpful "WinError 10013"
        ports = " and ".join(str(port) for port in busy)
        sys.exit(f"Port {ports} is already in use, probably an earlier dev-all still running. Find it with:\n  Get-NetTCPConnection -LocalPort {busy[0]} -State Listen | Select-Object OwningProcess")
    processes = [subprocess.Popen(_api_command()), subprocess.Popen(_web_command())]
    print(f"\nAPI      http://localhost:{API_PORT}/docs\nWebsite  http://localhost:{WEB_PORT}\n")
    try:
        while all(process.poll() is None for process in processes):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes:
            process.terminate()


@task
def test(c):
    """Run the test suite."""
    c.run(f"{sys.executable} -m pytest -q")


@task
def collect(c):
    """Run the daily collector once (US 500 bars, sentiment, option quotes, VIX and the free series)."""
    c.run(f"{sys.executable} -m fxdesk.functions.collector")


@task
def panel(c):
    """Run this week's panel backfill (stops at the allowance reserve; run weekly until complete)."""
    c.run(f"{sys.executable} -m fxdesk.functions.panel_backfill")
