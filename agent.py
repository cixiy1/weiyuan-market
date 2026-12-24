"""Local JSON lines client. No third-party dependencies."""

import json
import socket
import sys
from pathlib import Path


def call(request, path=None):
    path = (
        path or Path(__file__).resolve().parent / "runtime" / ".vntrader" / "agent.sock"
    )
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(5)
        s.connect(str(path))
        s.sendall(json.dumps(request, ensure_ascii=False).encode() + b"\n")
        with s.makefile("rb") as f:
            return json.loads(f.readline())


if __name__ == "__main__":
    result = call(json.loads(sys.argv[1]) if len(sys.argv) > 1 else {"op": "snapshot"})
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["ok"] else 1)
