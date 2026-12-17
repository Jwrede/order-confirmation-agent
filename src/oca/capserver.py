"""Start the CAP service (cap/) on a free port with a fresh in-memory database."""

from __future__ import annotations

import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

CAP_DIR = Path(__file__).resolve().parent.parent.parent / "cap"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class CapServer:
    def __init__(self, env: dict | None = None):
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}/odata/v4/confirmation"
        self.env = env or {}
        self.proc: subprocess.Popen | None = None

    def __enter__(self) -> "CapServer":
        cds = CAP_DIR / "node_modules" / ".bin" / "cds-serve"
        if not cds.exists():
            raise RuntimeError(f"{cds} missing: run `npm ci` in {CAP_DIR}")
        self.proc = subprocess.Popen([str(cds)], cwd=CAP_DIR, env={**os.environ, "PORT": str(self.port), **self.env},
                                     stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("CAP server exited: " + (self.proc.stderr.read() or "")[-500:])
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/odata/v4/confirmation/$metadata", timeout=2)
            except urllib.error.HTTPError:  # 401 = up, needs auth
                return self
            except OSError:
                time.sleep(0.2)
                continue
            return self
        self.__exit__()
        raise RuntimeError("CAP server did not start within 60 s")

    def __exit__(self, *exc):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
