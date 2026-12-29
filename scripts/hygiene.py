"""Pre-upload check: secrets, env files, big files, leftover notes, author name, and any extra words to forbid.

python scripts/hygiene.py --forbid word1 word2
"""

import argparse
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {".git", ".venv", "__pycache__", ".pytest_cache", "node_modules"}
SECRET = re.compile(r"(AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9_-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY)")
NOTES = re.compile(r"\b(" + "|".join(["TO" + "DO", "FIX" + "ME", "XX" + "X"]) + r")\b")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--forbid", nargs="*", default=[])
    words = [w.lower() for w in ap.parse_args().forbid]
    files = [p for p in ROOT.rglob("*") if p.is_file() and not SKIP & set(p.relative_to(ROOT).parts)]
    bad = []
    for p in files:
        name = str(p.relative_to(ROOT))
        if p.name.startswith(".env"):
            bad.append(f"{name}: environment file")
        if p.stat().st_size > 50_000_000:
            bad.append(f"{name}: over 50 MB")
        data = p.read_bytes()
        text = data.decode("utf-8", "ignore")
        if b"\0" not in data[:4096]:
            for label, rx in (("possible secret", SECRET), ("leftover note", NOTES)):
                bad += [f"{name}: {label}" for _ in rx.finditer(text)]
        bad += [f"{name}: contains '{w}'" for w in words if w in text.lower() or w in name.lower()]
    if (ROOT / ".git").exists():
        log = subprocess.run(["git", "log", "--all", "--format=%an <%ae> %cn <%ce> %B"], cwd=ROOT, capture_output=True, text=True).stdout
        bad += [f"git history: contains '{w}'" for w in words if w in log.lower()]
    for f in ("LICENSE", "README.md", "pyproject.toml"):
        if "Palash Jakhotia" not in (ROOT / f).read_text():
            bad.append(f"{f}: author name missing")
    print("\n".join(bad) if bad else f"clean: {len(files)} files, {sum(p.stat().st_size for p in files) / 1e6:.1f} MB")
    raise SystemExit(bool(bad))


if __name__ == "__main__":
    main()
