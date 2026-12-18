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


def _tagged_repo(tmp_path, text):
    import subprocess

    def git(*args):
        cmd = ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args]
        subprocess.run(cmd, check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "PREREGISTRATION.md").write_text(text, encoding="utf-8", newline="\n")
    git("add", "PREREGISTRATION.md")
    git("commit", "-q", "-m", "Freeze pre-registration v1")
    git("tag", prereg.TAG)


REGISTERED = "# Plan\n\nH1: stronger models find more.\n\n## 10. Amendments\n\nNone.\n"


def test_registered_text_may_only_grow_below_the_amendments_heading(monkeypatch, tmp_path):
    _tagged_repo(tmp_path, REGISTERED)
    monkeypatch.setattr(prereg, "REPO_ROOT", tmp_path)
    path = tmp_path / "PREREGISTRATION.md"
    state = prereg.amendment_state()
    assert state.state == "ok" and state.titles == []
    assert prereg.gate_message(prereg.TagState("ok", "c"), state) is None

    # a registered file changed and nothing was recorded: refused
    changed = prereg.TagState("ok", "c", ["data/cves.jsonl"])
    assert "no amendment" in prereg.gate_message(changed, state)

    # an amendment below the heading covers it; Windows line endings are not a change
    amended = REGISTERED.replace("None.\n", "### Amendment 1 (2026-12-18): corrected ground truths\n\nText.\n")
    path.write_text(amended.replace("\n", "\r\n"), encoding="utf-8", newline="")
    state = prereg.amendment_state()
    assert state.state == "ok" and state.titles == ["Amendment 1 (2026-12-18): corrected ground truths"]
    assert prereg.gate_message(changed, state) is None

    # a byte-order mark added by an editor is not an edit either
    path.write_text("\ufeff" + amended, encoding="utf-8", newline="\n")
    assert prereg.amendment_state().state == "ok"

    # editing the registered text itself is refused, amendment or not
    path.write_text(amended.replace("find more", "find fewer"), encoding="utf-8", newline="\n")
    state = prereg.amendment_state()
    assert state.state == "text_edited"
    assert "registered text" in prereg.gate_message(changed, state)


def test_a_check_that_cannot_be_made_is_a_refusal_not_a_pass(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(prereg, "REPO_ROOT", tmp_path)  # no repository here: git cannot show the tagged file
    state = prereg.amendment_state()
    assert state.state == "unknown"
    assert "Cannot compare" in prereg.gate_message(prereg.TagState("ok", "c"), state)
    monkeypatch.setattr(prereg, "tag_state", lambda: prereg.TagState("ok", "c"))
    assert main(["run", "--pilot", "--max-runs", "1"]) == 4
    assert "Cannot compare" in capsys.readouterr().err


def test_model_runs_are_refused_when_the_registered_text_was_edited(monkeypatch, capsys):
    monkeypatch.setattr(prereg, "tag_state", lambda: prereg.TagState("ok", "c", ["PREREGISTRATION.md"]))
    monkeypatch.setattr(prereg, "amendment_state", lambda: prereg.AmendmentState("text_edited"))
    assert main(["run", "--pilot", "--max-runs", "1"]) == 4
    assert "Restore it" in capsys.readouterr().err


def test_this_checkout_has_untouched_registered_text():
    state = prereg.amendment_state()
    if state.state == "unknown":  # no tag in this clone (for example a fresh clone without tags)
        return
    assert state.state == "ok"
    assert prereg.gate_message(prereg.tag_state(), state) is None
