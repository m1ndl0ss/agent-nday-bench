from ndaybench import prereg
from ndaybench.cli import main


def test_tag_state_reports_missing_tag(monkeypatch, tmp_path):
    monkeypatch.setattr(prereg, "REPO_ROOT", tmp_path)
    assert prereg.tag_state().state == "no_git"
    (tmp_path / ".git").mkdir()  # an empty directory is not a repository: git fails, the tag is missing
    assert prereg.tag_state().state in ("missing", "no_git")


def test_model_runs_are_refused_without_the_tag(monkeypatch, capsys):
    monkeypatch.setattr(prereg, "tag_state", lambda: prereg.TagState("missing"))
    assert main(["run", "--pilot", "--max-runs", "1"]) == 4
    err = capsys.readouterr().err
    assert "prereg-v1" in err and "No model may be run" in err


def test_dry_run_does_not_need_the_tag(monkeypatch, capsys):
    monkeypatch.setattr(prereg, "tag_state", lambda: prereg.TagState("missing"))
    assert main(["run", "--pilot", "--dry-run"]) == 0
    assert "first unit" in capsys.readouterr().out
