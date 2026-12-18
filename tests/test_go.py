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

    def __init__(self, monkeypatch, tmp_path, run_code=EXIT_DONE, labelled=40, kappa=0.8, blockers=()):
        self.calls: list[list[str]] = []
        self.labelled = labelled
        self.dir = tmp_path
        (tmp_path / "agreement_abcd1234.json").write_text(json.dumps({"kappa_target_vs_rest": kappa}))
        codes = {"preflight": 0, "fetch": 0, "run": run_code}

        def cli_main(argv):
            self.calls.append(["run.py", *argv])
            return codes[argv[0]]

        def grade_main(argv):
            self.calls.append(["grade.py", *argv])
            return 0

        def analyze_main(argv):
            self.calls.append(["analyze.py", *argv])
            return 0

        class FakeRunner:
            def __init__(self, *_a, **_k):
                pass

            def reuse_blockers(self, _name):
                return list(blockers)

        class FakeStore:
            def __init__(self, _name):
                self.dir = tmp_path

        monkeypatch.setattr(go.cli, "main", cli_main)
        monkeypatch.setattr(go.grade, "main", grade_main)
        monkeypatch.setattr(go.analyze, "main", analyze_main)
        monkeypatch.setattr(go, "Runner", FakeRunner)
        monkeypatch.setattr(go, "RunStore", FakeStore)
        monkeypatch.setattr(go, "load_grades", lambda *_a, **_k: {"u": []})
        monkeypatch.setattr(go, "sample_path", lambda *_a: tmp_path / "human_sample_abcd1234.csv")
        monkeypatch.setattr(go, "labelled_count", lambda *_a: (self.labelled, 81))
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
        "grade.py --full agreement",
        "analyze.py --full",
    ]
    assert "DONE" in capsys.readouterr().out


def test_pilot_stage_does_not_reuse_and_points_to_the_full_run(monkeypatch, tmp_path, capsys):
    st = Stage(monkeypatch, tmp_path)
    assert go.main(["pilot"]) == 0
    assert "run.py run --pilot" in st.names()
    assert "Next: python go.py full" in capsys.readouterr().out


@pytest.mark.parametrize(("code", "phrase"), [(EXIT_INFRA, "Nothing is lost"), (EXIT_CAP, "cost cap")])
def test_an_interrupted_run_stops_before_grading(monkeypatch, tmp_path, capsys, code, phrase):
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


def test_low_agreement_blocks_the_analysis(monkeypatch, tmp_path, capsys):
    st = Stage(monkeypatch, tmp_path, kappa=0.41)
    assert go.main(["pilot"]) == 6
    assert "analyze.py --pilot" not in st.names()
    assert "below the registered floor" in capsys.readouterr().out


def test_changed_settings_refuse_silent_rerun_of_the_pilot(monkeypatch, tmp_path, capsys):
    st = Stage(monkeypatch, tmp_path, blockers=("dataset_digest",))
    assert go.main(["full"]) == 4
    assert not any(c.startswith("run.py run") for c in st.names())
    assert "dataset_digest" in capsys.readouterr().out
    st = Stage(monkeypatch, tmp_path, blockers=("dataset_digest",))
    assert go.main(["full", "--no-reuse"]) == 0
    assert "run.py run --full" in st.names()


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
