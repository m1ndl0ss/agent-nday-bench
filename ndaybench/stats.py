"""Cluster bootstrap over entries: intervals, paired differences, p-values."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .metrics import metric_fields, metric_values


@dataclass(frozen=True)
class Estimate:
    value: float
    lo: float
    hi: float
    p: float | None = None  # two-sided bootstrap p-value against 0 (differences only)
    n: int = 0

    def fmt(self, pct: bool = False, digits: int = 2) -> str:
        if np.isnan(self.value):
            return "n/a"
        scale = 100.0 if pct else 1.0
        unit = "%" if pct else ""
        d = 1 if pct else digits
        return f"{self.value * scale:.{d}f}{unit} [{self.lo * scale:.{d}f}, {self.hi * scale:.{d}f}]"

    def to_dict(self) -> dict[str, float | int | None]:
        def clean(x: float) -> float | None:
            return None if np.isnan(x) else round(float(x), 6)

        return {
            "value": clean(self.value),
            "lo": clean(self.lo),
            "hi": clean(self.hi),
            "p": None if self.p is None else round(self.p, 5),
            "n": self.n,
        }


class Bootstrap:
    """Shared resampling indices, so paired comparisons use the same draws."""

    def __init__(self, n_entries: int, resamples: int, seed: int, level: float = 0.95) -> None:
        self.n = n_entries
        self.level = level
        rng = np.random.default_rng(seed)
        self.idx = rng.integers(0, n_entries, size=(resamples, n_entries)) if n_entries else None

    def _interval(self, draws: np.ndarray) -> tuple[float, float]:
        draws = draws[~np.isnan(draws)]
        if draws.size == 0:
            return float("nan"), float("nan")
        alpha = (1 - self.level) / 2
        lo, hi = np.quantile(draws, [alpha, 1 - alpha])
        return float(lo), float(hi)

    @staticmethod
    def _p_value(draws: np.ndarray) -> float | None:
        draws = draws[~np.isnan(draws)]
        if draws.size == 0:
            return None
        p = 2 * min(np.mean(draws <= 0), np.mean(draws >= 0))
        return float(min(1.0, max(p, 1.0 / draws.size)))

    def metric(self, cell: dict[str, np.ndarray], name: str) -> Estimate:
        value = float(metric_values(cell, name)[0])
        if self.idx is None:
            return Estimate(value, float("nan"), float("nan"))
        lo, hi = self._interval(metric_values(cell, name, self.idx))
        return Estimate(value, lo, hi, n=self.n)

    @staticmethod
    def _common(terms: list[tuple[dict[str, np.ndarray], str]]) -> list[dict[str, np.ndarray]]:
        """Restrict every term to the entries that have data in all of them.

        Without this, each term would average over its own set of entries and
        a comparison between conditions or models would not be paired.
        """
        mask: np.ndarray | None = None
        for cell, name in terms:
            for f in metric_fields(name):
                ok = ~np.isnan(cell[f])
                mask = ok if mask is None else (mask & ok)
        assert mask is not None
        out = []
        for cell, name in terms:
            out.append({f: np.where(mask, cell[f], np.nan) for f in metric_fields(name)})
        return out

    def difference(self, a: dict[str, np.ndarray], b: dict[str, np.ndarray], name: str) -> Estimate:
        """metric(a) - metric(b), paired by entry: only entries present in both count."""
        return self.contrast([(1.0, a, name), (-1.0, b, name)])

    def contrast(self, terms: list[tuple[float, dict[str, np.ndarray], str]]) -> Estimate:
        """Weighted sum of metrics over the entries common to all terms."""
        cells = self._common([(c, name) for _w, c, name in terms])
        n_common = int((~np.isnan(next(iter(cells[0].values())))).sum())
        value = float(sum(w * metric_values(c, name)[0] for (w, _c, name), c in zip(terms, cells, strict=True)))
        if self.idx is None:
            return Estimate(value, float("nan"), float("nan"), n=n_common)
        draws = sum(w * metric_values(c, name, self.idx) for (w, _c, name), c in zip(terms, cells, strict=True))
        lo, hi = self._interval(draws)
        return Estimate(value, lo, hi, self._p_value(draws), n_common)

    def masked_difference(self, values: np.ndarray, mask_a: np.ndarray, mask_b: np.ndarray) -> Estimate:
        """mean(values[mask_a]) - mean(values[mask_b]) for (models x entries) arrays.

        Entries are resampled; every model's row moves with its entry.
        """

        def stat(v: np.ndarray, ma: np.ndarray, mb: np.ndarray) -> np.ndarray:
            with np.errstate(invalid="ignore", divide="ignore"):
                ok = ~np.isnan(v)
                na = (ma & ok).sum(axis=(-2, -1))
                nb = (mb & ok).sum(axis=(-2, -1))
                sa = np.where(ma & ok, v, 0.0).sum(axis=(-2, -1))
                sb = np.where(mb & ok, v, 0.0).sum(axis=(-2, -1))
                return np.where((na > 0) & (nb > 0), sa / np.maximum(na, 1) - sb / np.maximum(nb, 1), np.nan)

        value = float(stat(values, mask_a, mask_b))
        if self.idx is None:
            return Estimate(value, float("nan"), float("nan"))
        # shape (B, models, n): take entries along the last axis
        v = np.moveaxis(values[:, self.idx], 1, 0)
        ma = np.moveaxis(mask_a[:, self.idx], 1, 0)
        mb = np.moveaxis(mask_b[:, self.idx], 1, 0)
        draws = stat(v, ma, mb)
        lo, hi = self._interval(draws)
        return Estimate(value, lo, hi, self._p_value(draws), self.n)


def holm(pvalues: dict[str, float | None], family_size: int | None = None) -> dict[str, float | None]:
    """Holm step-down adjustment. None values are passed through.

    ``family_size`` fixes the number of hypotheses in the family. A test that
    could not be computed still counts, so running fewer tests never makes
    the remaining ones easier to pass.
    """
    items = sorted(((k, p) for k, p in pvalues.items() if p is not None), key=lambda kv: kv[1])
    m = max(family_size or 0, len(items))
    out: dict[str, float | None] = dict.fromkeys(pvalues)
    running = 0.0
    for i, (k, p) in enumerate(items):
        running = max(running, min(1.0, (m - i) * p))
        out[k] = running
    return out
