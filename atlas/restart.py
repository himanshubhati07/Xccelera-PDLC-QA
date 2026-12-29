"""Restart the Atlas server safely: first look whether any project is busy, and only then restart.

    python atlas/restart.py              restart now if nothing runs; if something runs, say what and stop (nothing is restarted)
    python atlas/restart.py --wait 600   if something runs, wait up to 600 seconds for it to finish, then restart
    python atlas/restart.py --force      restart even if something runs (that work stops; its run record is kept and marked interrupted)

Exit codes: 0 restarted, 1 not restarted because work is running, 2 the server did not come back.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PORT = int(os.environ.get("ATLAS_PORT") or 8910)
BASE = f"http://127.0.0.1:{PORT}"
BUSY = ("running", "paused")


def _get(path, timeout=10):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read() or b"null")


def busy_projects():
    """[(project id, state)] for every project whose work is running or waiting right now. [] when the server is not running at all."""
    try:
        projects = _get("/api/studio/projects")
    except Exception:                                                     # noqa: BLE001  (the server is down: nothing can be busy)
        return []
    out = []
    for p in projects:
        try:
            st = (_get(f"/api/job?id={p['id']}") or {}).get("state")
        except Exception:                                                 # noqa: BLE001
            continue
        if st in BUSY:
            out.append((p["id"], st))
    return out


def server_pids():
    """Process ids listening on the Atlas port."""
    if os.name == "nt":
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout
        return sorted({int(m.group(1)) for m in re.finditer(rf"^\s*TCP\s+\S+:{PORT}\s+\S+\s+LISTENING\s+(\d+)", out, re.M)})
    out = subprocess.run(["lsof", "-ti", f"tcp:{PORT}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
    return sorted({int(x) for x in out.split()})


def stop():
    for pid in server_pids():
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        else:
            os.kill(pid, 15)
    for _ in range(20):
        if not server_pids():
            return
        time.sleep(0.25)


def _spawn_wmi(cmd):
    """Windows: ask Windows itself (WMI) to start the server. A program started this way belongs to no editor, terminal or
    tool, so closing VS Code or ending a Claude session does not close it. No window is shown. False if WMI is not usable."""
    exe = Path(cmd[0])
    quiet = exe.with_name("pythonw.exe")
    line = subprocess.list2cmdline([str(quiet if quiet.exists() else exe)] + cmd[1:])
    ps = ("$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}; "
          "$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine=$env:ATLAS_CMD; CurrentDirectory=$env:ATLAS_DIR; ProcessStartupInformation=$si}; "
          "exit [int]$r.ReturnValue")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "ATLAS_CMD": line, "ATLAS_DIR": str(HERE.parent)})
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _spawn():
    """Start the server so that it outlives this script AND the window or tool that ran it.

    On Windows a terminal or an editor runs its programs inside a “job”; when it closes, every program of that job is
    closed too, including a server started from it. CREATE_BREAKAWAY_FROM_JOB takes the server out of that job. Some jobs
    do not allow that: then the server is started without it (it then lives as long as the window that started it)."""
    args = dict(cwd=str(HERE.parent), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    cmd = [sys.executable, str(HERE / "server.py")]
    if os.name != "nt":
        return subprocess.Popen(cmd, start_new_session=True, **args)
    if _spawn_wmi(cmd):
        return None
    base = 0x00000008 | 0x00000200 | 0x08000000                         # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    try:
        return subprocess.Popen(cmd, creationflags=base | 0x01000000, **args)     # | CREATE_BREAKAWAY_FROM_JOB
    except OSError:
        return subprocess.Popen(cmd, creationflags=base, **args)


def start():
    _spawn()
    for _ in range(60):
        try:
            if _get("/api/health", timeout=3).get("ok"):
                return True
        except Exception:                                                 # noqa: BLE001
            pass
        time.sleep(0.5)
    return False


def main(argv=None):
    ap = argparse.ArgumentParser(description="Restart the Atlas server only when no work is running.")
    ap.add_argument("--wait", type=int, default=0, help="seconds to wait for running work to finish")
    ap.add_argument("--force", action="store_true", help="restart even if work is running (it stops)")
    a = ap.parse_args(argv)
    deadline = time.time() + max(0, a.wait)
    busy = busy_projects()
    while busy and not a.force and time.time() < deadline:
        print("Waiting for: " + ", ".join(f"{p} ({s})" for p, s in busy), flush=True)
        time.sleep(10)
        busy = busy_projects()
    if busy and not a.force:
        print("Not restarted. Work is running: " + ", ".join(f"{p} ({s})" for p, s in busy) + ". Use --wait SECONDS, or --force to stop it.")
        return 1
    if busy:
        print("Forced: this work stops now (its run record is kept): " + ", ".join(p for p, _ in busy))
    stop()
    if not start():
        print(f"The server did not come back on {BASE}. Start it by hand: python atlas/server.py")
        return 2
    print(f"Restarted: {BASE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
