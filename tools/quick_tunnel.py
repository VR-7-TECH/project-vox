"""Manage one opt-in Windows Quick Tunnel. Never echo cloudflared's logs or inherit secrets."""

import os
import re
import subprocess
import sys
import threading
from concurrent.futures import Future
from contextlib import contextmanager
from pathlib import Path

ORIGIN = re.compile(r"https://(?=[a-z0-9-]{1,63}\.)[a-z0-9]+(?:-[a-z0-9]+)*\.trycloudflare\.com")
STARTUP_SECONDS = 30


def _installation():
    if sys.platform != "win32":
        raise ValueError("Use the private laptop launcher on Windows.")
    home = Path(os.getenv("USERPROFILE", ""))
    if not home.is_absolute():
        raise ValueError("Open PowerShell in your Windows user account and try again.")
    # Include the two legacy search directories recognized by cloudflared.
    for folder in (".cloudflared", ".cloudflare-warp", "cloudflare-warp"):
        for filename in ("config.yml", "config.yaml"):
            if (home / folder / filename).exists():
                raise ValueError("Use a Windows profile without an existing cloudflared config.")
    for key in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = Path(os.getenv(key, ""))
        if not base.is_absolute() or base.drive.startswith("\\\\") or ".." in base.parts:
            continue
        folder = "ProjectVox" if key == "LOCALAPPDATA" else "cloudflared"
        exe = base / folder / "cloudflared.exe"
        if exe.is_file() and exe.resolve(strict=True) == exe:
            return exe
    raise ValueError(
        r"Install the official cloudflared MSI or place cloudflared.exe in %LOCALAPPDATA%\ProjectVox."
    )


def _drain(pipe, result):
    """Keep draining the merged output after the banner without retaining the log."""
    try:
        with pipe:
            for line in pipe:
                if result.done():
                    continue
                row = re.search(r"(?:^|\s)INF\s+\|\s+(\S+)\s+\|\s*$", line)
                if row and ORIGIN.fullmatch(row[1]):
                    result.set_result(row[1])
    except (OSError, ValueError):
        pass
    finally:
        if not result.done():
            result.set_result(None)


def _stop(child):
    try:
        if child.poll() is None:
            child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("Check Task Manager and stop the pilot cloudflared process now.") from None


@contextmanager
def quick_tunnel(port):
    """Yield the exact temporary origin and process for an already reserved loopback port."""
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Use the reserved voice port.")
    try:
        exe = _installation()
        keys = ("SystemRoot", "USERPROFILE", "TEMP", "TMP")
        child = subprocess.Popen(
            [str(exe), "tunnel", "--url", f"http://127.0.0.1:{port}"],
            cwd=str(exe.parent),
            env={key: os.environ[key] for key in keys if key in os.environ},
            shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, RuntimeError):
        raise ValueError("Check the official cloudflared installation and file access.") from None
    reader = None
    try:
        try:
            result = Future()
            reader = threading.Thread(target=_drain, args=(child.stdout, result), daemon=True)
            reader.start()
            origin = result.result(timeout=STARTUP_SECONDS)
            running = child.poll() is None
        except (OSError, RuntimeError):
            raise ValueError("Tunnel startup failed. Check the connection and retry.") from None
        if not origin or not running:
            raise ValueError("No active Quick Tunnel. Check cloudflared and network access.")
        yield origin, child
    finally:
        _stop(child)
        if reader is not None and reader.ident is not None:
            reader.join(timeout=1)
        else:
            child.stdout.close()
