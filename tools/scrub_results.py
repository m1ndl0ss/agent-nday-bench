"""Remove local paths from raw result files before publishing them.

python tools/scrub_results.py pilot

Older raw records stored the full path of the `claude` executable in their
`command` field (for example C:\\Users\\<name>\\...\\claude.CMD). This rewrites
those entries to the bare file name. It does not touch model output; it only
reports files that still mention your home directory so you can look at them.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:[\\/]|[\\/])")


def base_name(arg: str) -> str:
    """File name of an absolute Windows or POSIX path; other arguments unchanged."""
    return re.split(r"[\\/]", arg)[-1] if _ABSOLUTE.match(arg) else arg


def scrub(raw_dir: Path, home: str) -> tuple[int, list[str]]:
    changed = 0
    mentions: list[str] = []
    needles = {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}
    for path in sorted(raw_dir.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        cleaned = [base_name(str(c)) for c in data.get("command", [])]
        if cleaned != data.get("command"):
            data["command"] = cleaned
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
            changed += 1
        text = path.read_text(encoding="utf-8")
        if any(n and n in text for n in needles):
            mentions.append(path.name)
    return changed, mentions


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", help="run name, e.g. pilot or full")
    args = ap.parse_args()
    raw_dir = ROOT / "results" / "raw" / args.run
    changed, mentions = scrub(raw_dir, str(Path.home()))
    print(f"{raw_dir}: rewrote the command field in {changed} file(s)")
    if mentions:
        print(f"{len(mentions)} file(s) still mention your home directory, e.g. {', '.join(mentions[:5])}")
    else:
        print("no file mentions your home directory")


if __name__ == "__main__":
    main()
