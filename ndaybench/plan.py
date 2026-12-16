"""Deterministic run plan.

A *unit* is one model call: (target, arm, condition, model, repetition).
Units are grouped into *blocks* that contain every model exactly once for the
same (target, arm, condition, repetition). Blocks are ordered by phase (one
phase per condition, in config order) and shuffled inside a phase with the
configured seed. The model order inside blocks cycles through a shuffled list
of all permutations, so every model occupies every position equally often and
an interrupted run leaves all models with the same amount of data.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import random
from dataclasses import asdict, dataclass

from .config import Config, Profile
from .dataset import Target


@dataclass(frozen=True)
class Unit:
    unit_id: str
    target_id: str
    kind: str
    arm: str
    condition: str
    model_key: str
    rep: int
    phase: int
    block: int
    position: int

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def unit_id(target_id: str, arm: str, condition: str, model_key: str, rep: int) -> str:
    key = f"{target_id}|{arm}|{condition}|{model_key}|{rep}"
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def build_plan(
    cfg: Config,
    profile: Profile,
    entries: list[Target],
    decoys: list[Target],
    model_keys: list[str] | None = None,
    conditions: list[str] | None = None,
) -> list[Unit]:
    models = model_keys or [m.key for m in cfg.models]
    conds = conditions or list(cfg.run["conditions"])
    decoy_conds = set(cfg.run.get("decoy_conditions", ["no_hint"]))
    units: list[Unit] = []
    block_no = 0
    for phase, cond in enumerate(conds):
        rng = random.Random(f"{cfg.seed}:{profile.name}:{cond}")
        cells: list[tuple[Target, str, int]] = []
        for rep in range(profile.repetitions):
            for target in entries:
                cells.extend((target, arm, rep) for arm in target.arms)
            if cond in decoy_conds:
                cells.extend((d, "decoy", rep) for d in decoys)
        cells.sort(key=lambda c: (c[0].id, c[1], c[2]))
        rng.shuffle(cells)
        perms = [list(p) for p in itertools.permutations(sorted(models))]
        rng.shuffle(perms)
        for i, (target, arm, rep) in enumerate(cells):
            order = perms[i % len(perms)]
            for pos, model_key in enumerate(order):
                units.append(
                    Unit(
                        unit_id=unit_id(target.id, arm, cond, model_key, rep),
                        target_id=target.id,
                        kind=target.kind,
                        arm=arm,
                        condition=cond,
                        model_key=model_key,
                        rep=rep,
                        phase=phase,
                        block=block_no,
                        position=pos,
                    )
                )
            block_no += 1
    return units


def plan_digest(units: list[Unit]) -> str:
    blob = json.dumps([u.to_dict() for u in units], sort_keys=True).encode()
    return hashlib.sha256(blob).hexdigest()[:16]


def blocks(units: list[Unit]) -> list[list[Unit]]:
    out: dict[int, list[Unit]] = {}
    for u in units:
        out.setdefault(u.block, []).append(u)
    return [sorted(v, key=lambda u: u.position) for _, v in sorted(out.items())]
