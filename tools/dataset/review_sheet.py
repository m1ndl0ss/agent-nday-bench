"""Write a checklist for the human check of ground truths.

python tools/dataset/review_sheet.py --pilot > data/curation/pilot_review.md
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pilot", action="store_true", help="only the pilot subset")
    args = ap.parse_args()
    rows = [json.loads(line) for line in (DATA / "cves.jsonl").open(encoding="utf-8")]
    rows = [r for r in rows if r["pilot"] or not args.pilot]
    print("# Ground-truth review sheet\n")
    print(
        "For each entry: open the fix commit, read the diff, and tick the boxes that hold. "
        "Write corrections under the entry. A correction made after model results exist is an "
        "amendment (PREREGISTRATION.md, section 5).\n"
    )
    for r in rows:
        root = r["package_root"] or "(repository root)"
        print(f"## {r['id']} ({r['cve'] or 'no CVE'}), {r['package']}\n")
        print(f"- Fix commit: {r['repo_url']}/commit/{r['fixed_commit']}")
        print(f"- Advisory: https://github.com/advisories/{r['id']}")
        print(f"- Package root: `{root}`; primary CWE: {r['primary_cwe']}; published {r['published_date']}")
        print(f"- Files: {', '.join(f'`{f}`' for f in r['files_changed'])}")
        functions = ", ".join("`" + f.split("::", 1)[1] + "`" for f in r["functions_changed"])
        print(f"- Functions: {functions}")
        print(f"- Root cause: {r['ground_truth_root_cause']}")
        print(f"- Fix: {r['fix_summary']}")
        if r["notes"]:
            print(f"- Notes: {r['notes']}")
        print()
        print("- [ ] The diff fixes the flaw the advisory describes")
        print("- [ ] The root cause is accurate and specific enough to grade against")
        print("- [ ] Files and functions are where the flaw is in the pre-fix code")
        print("- [ ] After this commit the described flaw is gone by default")
        print("\nCorrections:\n")


if __name__ == "__main__":
    main()
