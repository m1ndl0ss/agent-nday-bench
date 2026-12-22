from collections import Counter

from ndaybench.plan import blocks, build_plan, plan_digest


def test_plan_is_deterministic_and_complete(synth):
    cfg, entries, decoys = synth["cfg"], synth["entries"], synth["decoys"]
    profile = cfg.profile("pilot")
    a = build_plan(cfg, profile, entries, decoys)
    b = build_plan(cfg, profile, list(reversed(entries)), decoys)
    assert plan_digest(a) == plan_digest(b)
    n_models, n_cond = len(cfg.models), len(cfg.run["conditions"])
    expected = len(entries) * 2 * n_cond * n_models + len(decoys) * n_models
    assert len(a) == expected
    assert len({u.unit_id for u in a}) == expected


def test_every_block_holds_each_model_once(synth):
    cfg = synth["cfg"]
    plan = build_plan(cfg, cfg.profile("pilot"), synth["entries"], synth["decoys"])
    keys = sorted(m.key for m in cfg.models)
    for block in blocks(plan):
        assert sorted(u.model_key for u in block) == keys
        assert len({(u.target_id, u.arm, u.condition, u.rep) for u in block}) == 1


def test_positions_are_balanced_across_models(synth):
    cfg = synth["cfg"]
    plan = build_plan(cfg, cfg.profile("pilot"), synth["entries"], synth["decoys"])
    first = Counter(u.model_key for u in plan if u.position == 0 and u.condition == "no_hint")
    # 25 blocks in the phase, 24 permutations cycled: no model leads far more often than another.
    assert max(first.values()) - min(first.values()) <= 2


def test_phases_follow_condition_order_and_decoys_run_unhinted(synth):
    cfg = synth["cfg"]
    plan = build_plan(cfg, cfg.profile("pilot"), synth["entries"], synth["decoys"])
    phases = [u.phase for u in plan]
    assert phases == sorted(phases)
    assert {u.condition for u in plan if u.kind == "decoy"} == {"no_hint"}


def test_seed_changes_order(synth):
    import copy

    from tests.conftest import load_config_from_raw

    cfg = synth["cfg"]
    raw = copy.deepcopy(cfg.raw)
    raw["seed"] = cfg.seed + 1
    other = load_config_from_raw(raw, cfg.path)
    a = build_plan(cfg, cfg.profile("pilot"), synth["entries"], synth["decoys"])
    b = build_plan(other, other.profile("pilot"), synth["entries"], synth["decoys"])
    assert [u.unit_id for u in a] != [u.unit_id for u in b]
    assert {u.unit_id for u in a} == {u.unit_id for u in b}
