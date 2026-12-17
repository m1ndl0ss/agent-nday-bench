from ndaybench import health
from ndaybench.plan import build_plan


def rec(model, cond, turns, cost, findings=1, status="ok", denials=0, served=True):
    return {
        "model_key": model, "condition": cond, "num_turns": turns, "cost_usd": cost, "duration_s": 12.0,
        "findings": [{}] * findings, "permission_denials": denials, "status": status, "parse_status": "ok",
        "served_by_requested": served,
    }  # fmt: skip


def test_health_rows_and_warnings(synth):
    cfg = synth["cfg"]
    runs = [rec("mythos", "no_hint", 12, 0.5), rec("mythos", "no_hint", 20, 0.7, findings=0)]
    runs += [rec("haiku", "no_hint", 1, 0.003, findings=0), rec("haiku", "no_hint", 2, 0.004, denials=3)]
    runs += [rec("opus", "file_hint", 45, 1.0, status="max_turns"), rec("opus", "file_hint", 5, 0.2, served=False)]
    rows = {(r["model"], r["condition"]): r for r in health.health_rows(cfg, runs)}
    assert rows[("mythos", "no_hint")]["turns_median"] == 16 and rows[("mythos", "no_hint")]["zero_findings"] == 1
    assert rows[("mythos", "no_hint")]["usd_mean"] == 0.6
    notes = "\n".join(health.health_warnings(cfg, list(rows.values()), runs))
    assert "haiku/no_hint: median of 1.5 steps" in notes and "3 tool call(s) were denied" in notes
    # the CLI's step counter is not what --max-turns limits, so a high count alone is not flagged
    assert "at or above the stated budget" not in notes
    assert "1 run(s) gave no usable answer" in notes and "requested model did not serve the run" in notes
    assert "mythos/no_hint" not in notes
    assert len(health.format_health(list(rows.values()))) == 4


def test_projection_uses_mean_cost_per_model_and_condition(synth):
    cfg = synth["cfg"]
    plan = build_plan(cfg, cfg.profile("pilot"), synth["entries"], synth["decoys"])
    runs = [rec(m.key, "no_hint", 10, cost) for m, cost in zip(cfg.models, (1.0, 0.5, 0.1, 0.01), strict=True)]
    usd, units, missing = health.projection(health.health_rows(cfg, runs), plan)
    per_model = len(synth["entries"]) * 2 + len(synth["decoys"])
    assert units["no_hint"] == per_model * 4
    assert abs(usd["no_hint"] - per_model * 1.61) < 1e-6
    assert "cwe_hint" not in usd and "mythos/file_hint" in missing


def test_denied_calls_are_listed_and_classified(tmp_path):
    import json

    assert health.classify_target(r"C:\ndb\ndb-0123456789ab\src\pkg\a.py") == "INSIDE the snapshot"
    assert health.classify_target("C:/ndb/ndb-0123456789ab/src") == "INSIDE the snapshot"
    assert health.classify_target(r"C:\Users\someone\.ssh\id_rsa") == "outside the snapshot"
    assert health.classify_target("../other/file.py") == "outside the snapshot"
    assert health.classify_target("/etc/hosts") == "outside the snapshot"
    assert health.classify_target("pkg/a.py") == "relative path"
    envelope = {
        "type": "result", "subtype": "success", "result": "{}",
        "permission_denials": [
            {"tool_name": "Read", "tool_input": {"file_path": "C:/ndb/ndb-0123456789ab/setup.py"}},
            {"tool_name": "Glob", "tool_input": {"pattern": "**/*.py", "path": "C:/"}},
        ],
    }  # fmt: skip
    (tmp_path / "u1.json").write_text(json.dumps({"stdout": json.dumps(envelope)}), encoding="utf-8")
    runs = [
        {"unit_id": "u1", "model_key": "haiku", "condition": "no_hint", "target_id": "E", "arm": "fixed",
         "permission_denials": 2},
        {"unit_id": "u2", "model_key": "opus", "condition": "no_hint", "target_id": "E", "arm": "fixed",
         "permission_denials": 0},
    ]  # fmt: skip
    details = health.denial_details(runs, tmp_path)
    assert [(d["tool"], d["where"]) for d in details] == [
        ("Read", "outside the snapshot"),  # the parent of src/ is not the snapshot
        ("Glob", "outside the snapshot"),
    ]
    assert details[1]["pattern"] == "**/*.py"
