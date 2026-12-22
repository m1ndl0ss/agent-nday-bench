import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "scrub_results", Path(__file__).resolve().parents[1] / "tools" / "scrub_results.py"
)
scrub_results = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scrub_results)


def test_scrub_rewrites_executable_paths_and_reports_leftovers(tmp_path):
    home = r"C:\Users\someone"
    cmd = [home + r"\AppData\Roaming\npm\claude.CMD", "-p", "--model", "m", "--tools", "Read,Grep,Glob"]
    (tmp_path / "a.json").write_text(json.dumps({"command": cmd, "stdout": "{}"}), encoding="utf-8")
    (tmp_path / "b.json").write_text(
        json.dumps({"command": ["claude", "-p"], "stdout": "read C:/Users/someone/x"}), encoding="utf-8"
    )
    changed, mentions = scrub_results.scrub(tmp_path, home)
    assert changed == 1 and mentions == ["b.json"]
    assert json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))["command"][0] == "claude.CMD"
    assert scrub_results.scrub(tmp_path, home) == (0, ["b.json"])  # idempotent
    assert scrub_results.base_name("/usr/local/bin/claude") == "claude"
    assert scrub_results.base_name("Read,Grep,Glob") == "Read,Grep,Glob"
