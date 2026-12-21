"""Control flow of the one-command pipeline, with every stage replaced by a stub."""

import json

import pytest

import go
from ndaybench.grading.pipeline import grade_run, load_grades
from ndaybench.grading.sample import grader_agreement
from ndaybench.runner import EXIT_CAP, EXIT_DONE, EXIT_INFRA, Runner, RunOptions
from ndaybench.store import RunStore
from tests.conftest import load_config_from_raw


class Stage:
    """Scripted stand-ins for run.py, grade.py and analyze.py."""

    def __init__(
        self,
        monkeypatch,
        tmp_path,
        run_code=EXIT_DONE,
        labelled=40,
        kappa=0.8,
        blockers=(),
        regraded=(),
        reused=0,
        analyze_codes=None,
        outdated=False,
    ):
        self.calls: list[list[str]] = []
        self.labelled = labelled
        self.dir = tmp_path
        (tmp_path / "agreement_abcd1234.json").write_text(json.dumps({"kappa_target_vs_rest": kappa}))
        codes = {"preflight": [0], "fetch": [0], "run": list(run_code) if isinstance(run_code, list) else [run_code]}

        def cli_main(argv):
            self.calls.append(["run.py", *argv])
            queue = codes[argv[0]]
            return queue.pop(0) if len(queue) > 1 else queue[0]

        def grade_main(argv):
            self.calls.append(["grade.py", *argv])
            return 0

        def analyze_main(argv):
            self.calls.append(["analyze.py", *argv])
            return (analyze_codes or {}).get(" ".join(argv[1:]), 0)

        class FakeRunner:
            def __init__(self, *_a, **_k):
                pass

            def reuse_blockers(self, _name):
                return list(blockers)

        class FakeStore:
            def __init__(self, _name):
                self.dir = tmp_path

            grades_path = tmp_path / "grades.jsonl"

            def runs(self):
                return [{"unit_id": f"u{i}", "reused_from": "pilot"} for i in range(reused)] + [{"unit_id": "new"}]

        monkeypatch.setattr(go.cli, "main", cli_main)
        monkeypatch.setattr(go.grade, "main", grade_main)
        monkeypatch.setattr(go.analyze, "main", analyze_main)
        monkeypatch.setattr(go, "Runner", FakeRunner)
        monkeypatch.setattr(go, "RunStore", FakeStore)
        monkeypatch.setattr(go, "load_grades", lambda *_a, **_k: {"u": []})
        monkeypatch.setattr(go, "regraded_units", lambda *_a, **_k: set(regraded))
        monkeypatch.setattr(go, "sample_path", lambda *_a: tmp_path / "human_sample_abcd1234.csv")
        monkeypatch.setattr(go, "labelled_count", lambda *_a: (self.labelled, 81))
        monkeypatch.setattr(go, "sample_is_outdated", lambda *_a: outdated)
        monkeypatch.setattr(go, "build_paper", lambda run: self.calls.append(["paper", run]) or 0)
        (tmp_path / "human_sample_abcd1234.csv").write_text("sample_id\n")

    def names(self):
        return [" ".join(c) for c in self.calls]


def test_full_stage_runs_every_step_in_order_and_reuses_the_pilot(monkeypatch, tmp_path, capsys):
    st = Stage(monkeypatch, tmp_path)
    assert go.main(["full"]) == 0
    assert st.names() == [
        "run.py preflight",
        "run.py fetch --full",
        "run.py run --full --reuse-from pilot",
        "grade.py --full",
        "grade.py --full --second",
        "grade.py --full compare",
        "grade.py --full control",
        "grade.py --full agreement",
        "analyze.py --full",
        "paper full",
    ]
    assert "DONE" in capsys.readouterr().out


def test_pilot_stage_does_not_reuse_and_points_to_the_full_run(monkeypatch, tmp_path, capsys):
    st = Stage(monkeypatch, tmp_path)
    assert go.main(["pilot"]) == 0
    assert "run.py run --pilot" in st.names()
    assert "Next: python go.py full" in capsys.readouterr().out


def test_an_interrupted_run_resumes_by_itself(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(go, "RESUME_WAITS_MINUTES", (1, 1, 1))
    st = Stage(monkeypatch, tmp_path, run_code=[EXIT_INFRA, EXIT_INFRA, EXIT_DONE])
    assert go.main(["full"]) == 0
    assert sum(1 for c in st.names() if c.startswith("run.py run")) == 3
    out = capsys.readouterr().out
    assert "continuing automatically" in out and "DONE" in out
    # it gives up after the last wait, and --no-wait does not wait at all
    st = Stage(monkeypatch, tmp_path, run_code=EXIT_INFRA)
    assert go.main(["full"]) == EXIT_INFRA
    assert sum(1 for c in st.names() if c.startswith("run.py run")) == 4
    st = Stage(monkeypatch, tmp_path, run_code=EXIT_INFRA)
    assert go.main(["full", "--no-wait"]) == EXIT_INFRA
    assert sum(1 for c in st.names() if c.startswith("run.py run")) == 1


@pytest.mark.parametrize(("code", "phrase"), [(EXIT_INFRA, "Nothing is lost"), (EXIT_CAP, "cost cap")])
def test_an_interrupted_run_stops_before_grading(monkeypatch, tmp_path, capsys, code, phrase):
    monkeypatch.setattr(go, "RESUME_WAITS_MINUTES", ())
    st = Stage(monkeypatch, tmp_path, run_code=code)
    assert go.main(["full"]) == code
    assert not any(c.startswith("grade.py") for c in st.names())
    assert phrase in capsys.readouterr().out


def test_too_few_labels_stop_before_agreement(monkeypatch, tmp_path, capsys):
    st = Stage(monkeypatch, tmp_path, labelled=12)
    monkeypatch.setattr(go.sys.stdin, "isatty", lambda: False, raising=False)
    assert go.main(["pilot"]) == 5
    assert "grade.py --pilot agreement" not in st.names()
    assert "12 of 30 required labels" in capsys.readouterr().out


def test_going_on_without_hand_labels_is_explicit_and_announced(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(go.sys.stdin, "isatty", lambda: False, raising=False)
    # without the flag, missing labels stop the stage and name the way out
    st = Stage(monkeypatch, tmp_path, labelled=0)
    assert go.main(["pilot"]) == 5
    assert "--no-human-check" in capsys.readouterr().out
    # with it, labelling and agreement are skipped, the analysis runs, and the gap is stated
    st = Stage(monkeypatch, tmp_path, labelled=0)
    assert go.main(["pilot", "--no-human-check"]) == 0
    names = st.names()
    assert "grade.py --pilot label" not in names and "grade.py --pilot agreement" not in names
    assert names[-2:] == ["analyze.py --pilot", "paper pilot"]
    out = capsys.readouterr().out
    assert "NOT DONE: no hand labels" in out and "DONE: stage 'pilot' is complete" in out
    # labels that exist are still used, flag or not, and a low kappa still blocks
    st = Stage(monkeypatch, tmp_path, labelled=40, kappa=0.41)
    assert go.main(["pilot", "--no-human-check"]) == 6
    assert "grade.py --pilot agreement" in st.names()


def test_low_agreement_blocks_the_analysis(monkeypatch, tmp_path, capsys):
    st = Stage(monkeypatch, tmp_path, kappa=0.41)
    assert go.main(["pilot"]) == 6
    assert "analyze.py --pilot" not in st.names()
    assert "below the registered floor" in capsys.readouterr().out


def test_changed_settings_refuse_silent_rerun_of_the_pilot(monkeypatch, tmp_path, capsys):
    st = Stage(monkeypatch, tmp_path, blockers=("prompts_digest",))
    assert go.main(["full"]) == 4
    assert not any(c.startswith("run.py run") for c in st.names())
    assert "prompts_digest" in capsys.readouterr().out
    # running everything again is the way out, and then nothing is taken over
    st = Stage(monkeypatch, tmp_path, blockers=("prompts_digest",))
    assert go.main(["full", "--no-reuse"]) == 0
    assert "run.py run --full" in st.names()


def test_parallel_is_passed_to_the_runs_and_to_both_graders(monkeypatch, tmp_path):
    st = Stage(monkeypatch, tmp_path)
    assert go.main(["full", "--parallel", "3"]) == 0
    names = st.names()
    assert "run.py run --full --parallel 3 --reuse-from pilot" in names
    assert "grade.py --full --workers 12" in names and "grade.py --full --second --workers 12" in names
    st = Stage(monkeypatch, tmp_path)
    assert go.main(["full"]) == 0  # the default stays the registered one-at-a-time order
    assert not any("--parallel" in c or "--workers" in c for c in st.names())


def test_a_ground_truth_correction_gives_both_reports(monkeypatch, tmp_path):
    st = Stage(monkeypatch, tmp_path, regraded=("unit-1",))
    assert go.main(["pilot"]) == 0
    assert st.names()[-3:] == ["analyze.py --pilot", "analyze.py --pilot --first-grades", "paper pilot"]


def test_reused_pilot_units_give_a_report_without_the_pilot_entries(monkeypatch, tmp_path):
    st = Stage(monkeypatch, tmp_path, reused=3)
    assert go.main(["full"]) == 0
    assert st.names()[-3:] == ["analyze.py --full", "analyze.py --full --without-pilot", "paper full"]
    st = Stage(monkeypatch, tmp_path, reused=3)
    assert go.main(["pilot"]) == 0  # the pilot stage itself never reuses
    assert st.names()[-2:] == ["analyze.py --pilot", "paper pilot"]


@pytest.mark.parametrize(
    ("stage", "kwargs", "failing"),
    [("pilot", {"regraded": ("u",)}, "--first-grades"), ("full", {"reused": 2}, "--without-pilot")],
)
def test_a_failing_extra_report_is_not_reported_as_done(monkeypatch, tmp_path, capsys, stage, kwargs, failing):
    Stage(monkeypatch, tmp_path, analyze_codes={failing: 4}, **kwargs)
    assert go.main([stage]) == 4
    assert "DONE" not in capsys.readouterr().out


def test_the_sample_is_drawn_once_and_then_left_alone(monkeypatch, tmp_path):
    monkeypatch.setattr(go.sys.stdin, "isatty", lambda: False, raising=False)
    # nothing labelled, grades newer than the sample: it is drawn
    st = Stage(monkeypatch, tmp_path, labelled=0, outdated=True)
    assert go.main(["pilot"]) == 5
    assert "grade.py --pilot sample --force" in st.names()
    # nothing labelled yet, but the sample is current: notes typed into it must survive
    st = Stage(monkeypatch, tmp_path, labelled=0, outdated=False)
    assert go.main(["pilot"]) == 5
    assert not any("sample" in c for c in st.names())
    # labels exist: never redrawn, whatever happened to the grades
    st = Stage(monkeypatch, tmp_path, labelled=12, outdated=True)
    assert go.main(["pilot"]) == 5
    assert not any("sample" in c for c in st.names())


def test_a_locked_sample_file_gives_a_message_not_a_traceback(monkeypatch, tmp_path, capsys):
    Stage(monkeypatch, tmp_path)

    def locked(*_a):
        raise PermissionError("human_sample.csv is used by another process")

    monkeypatch.setattr(go, "labelled_count", locked)
    assert go.main(["pilot"]) == 4
    assert "close it" in capsys.readouterr().out


def test_sample_is_outdated_compares_file_times(tmp_path):
    import os

    sample, grades = tmp_path / "sample.csv", tmp_path / "grades.jsonl"
    assert go.sample_is_outdated(sample, grades)  # no sample yet
    sample.write_text("x")
    assert not go.sample_is_outdated(sample, grades)  # nothing graded since
    grades.write_text("y")
    os.utime(sample, (1_000_000, 1_000_000))
    assert go.sample_is_outdated(sample, grades)
    os.utime(grades, (999_999, 999_999))
    assert not go.sample_is_outdated(sample, grades)


def test_grader_to_grader_agreement(synth):
    cfg = synth["cfg"]
    Runner(cfg, RunOptions(profile="pilot", max_runs=16), synth["entries"], synth["decoys"], synth["results"]).run()
    store = RunStore("pilot", synth["results"])
    targets = {t.id: t for t in synth["entries"]}
    raw = json.loads(json.dumps(cfg.raw, default=str))
    raw["grader"]["second_id"] = "fake-grader"
    both = load_config_from_raw(raw, cfg.path)
    with pytest.raises(ValueError, match="no findings graded by both graders"):
        grader_agreement(both, store)
    assert grade_run(both, store, "primary", targets=targets) == 0
    assert grade_run(both, store, "second", targets=targets) == 0
    assert set(load_grades(store, both, "second")) == set(load_grades(store, both, "primary"))
    result = grader_agreement(both, store)
    assert result["raw_agreement_4class"] == 1.0 and result["n"] > 0
    assert (store.dir / "grader_agreement.json").exists()
