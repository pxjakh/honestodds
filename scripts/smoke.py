"""One-command check: data checksums, all tests, then a real server answering real questions."""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "OMP_NUM_THREADS": "1"}
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({})).open  # never leaves this machine


def step(name: str, ok: bool, note: str = "") -> None:
    print(f"[{'pass' if ok else 'FAIL'}] {name} {note}", flush=True)
    if not ok:
        raise SystemExit(1)


def main() -> None:
    start = time.time()
    code = "from honestodds.data import load_panel; p = load_panel(); print(len(p), 'months to', p.index[-1].date())"
    r = subprocess.run([sys.executable, "-c", code], env=ENV, cwd=ROOT, capture_output=True, text=True)
    step("bundled data matches its checksums", r.returncode == 0, r.stdout.strip() or r.stderr[-300:])

    r = subprocess.run([sys.executable, "-m", "pytest"], env=ENV, cwd=ROOT, capture_output=True, text=True)
    step("tests", r.returncode == 0, r.stdout.strip().splitlines()[-1] if r.returncode == 0 else r.stdout[-3000:])

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen([sys.executable, "-m", "honestodds.api", "--port", str(port)], env=ENV, cwd=ROOT,
                              stdout=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(120):
            try:
                page = OPEN(base + "/").read().decode()
                break
            except OSError:
                time.sleep(0.25)
        else:
            step("server starts", False)
        step("server starts and serves the page", "HonestOdds" in page)
        for scenario, want in (("none", "ok"), ("volatility", "held_back"), ("corrupt", "no_number")):
            q = {"as_of": "1999-12", "years": 3, "pot": 24000, "goal": 22000, "mix": 0.6, "limit": 0.1, "scenario": scenario}
            req = urllib.request.Request(base + "/api/odds", json.dumps(q).encode(), {"Content-Type": "application/json"})
            a = json.load(OPEN(req))["after"]
            odds = "none" if a["odds"] is None else f"{a['odds']:.3f}"
            step(f"scenario '{scenario}'", a["status"] == want, f"status {a['status']}, odds {odds}")
    finally:
        server.terminate()
        server.wait(10)
    print(f"All checks passed in {time.time() - start:.0f}s. Run `make reproduce` to recompute the published numbers.")


if __name__ == "__main__":
    main()
