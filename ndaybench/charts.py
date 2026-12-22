"""Static figures for the post and the paper (PNG and SVG, light surface).

Three forms, each chosen for the job the data does:
  fig1  scatter     recall against false positives per patched snapshot
  fig2  dot rows    recall per model under the three hint conditions (ordinal)
  fig3  dumbbell    recall before and after each model's training cutoff
Identity is carried by direct labels and legends, never by colour alone.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.axes import Axes
from matplotlib.figure import Figure

from .config import Config
from .stats import Estimate

SURFACE = "#ffffff"
TEXT = "#191919"
TEXT_2 = "#666666"
GRID = "#e6e6e6"
BLUE = "#257de0"
# One-hue ordinal ramp (light to dark), validated for the light surface.
RAMP3 = ("#84b9f3", "#257de0", "#0f4a96")
RAMP2 = ("#84b9f3", "#1757ac")
MARKERS = ("o", "s", "D")
COND_LABEL = {"no_hint": "no hint", "cwe_hint": "weakness-class hint", "file_hint": "file hint"}


def _style(ax: Axes) -> None:
    ax.set_facecolor(SURFACE)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    ax.tick_params(colors=TEXT_2, labelsize=9, length=0)
    ax.grid(True, color=GRID, linewidth=1, zorder=0)
    ax.set_axisbelow(True)


def _titles(fig: Figure, title: str, subtitle: str, footer: str) -> None:
    fig.text(0.02, 0.965, title, fontsize=13, fontweight="bold", color=TEXT, ha="left", va="top")
    fig.text(0.02, 0.905, subtitle, fontsize=9.5, color=TEXT_2, ha="left", va="top")
    fig.text(0.02, 0.015, footer, fontsize=7.5, color=TEXT_2, ha="left", va="bottom")


def _save(fig: Figure, out: Path) -> list[Path]:
    paths = [out.with_suffix(".png"), out.with_suffix(".svg")]
    fig.savefig(paths[0], dpi=200, facecolor=SURFACE)
    fig.savefig(paths[1], facecolor=SURFACE)
    plt.close(fig)
    return paths


def _err(est: Estimate, scale: float = 1.0) -> tuple[float, float, float]:
    return est.value * scale, max(0.0, (est.value - est.lo) * scale), max(0.0, (est.hi - est.value) * scale)


def _ok(est: Estimate | None) -> bool:
    return est is not None and not np.isnan(est.value)


def fig_recall_vs_fp(cfg: Config, table: list[dict[str, Any]], out: Path, footer: str) -> list[Path]:
    rows = [r for r in table if r["condition"] == "no_hint" and _ok(r["recall_at_any"]) and _ok(r["fp_per_patched"])]
    fig = plt.figure(figsize=(7.2, 4.6), facecolor=SURFACE)
    ax = fig.add_axes((0.10, 0.14, 0.86, 0.64))
    _style(ax)
    xmax = 1.0
    points = []
    for r in rows:
        x, xl, xh = _err(r["fp_per_patched"])
        y, yl, yh = _err(r["recall_at_any"], 100)
        xmax = max(xmax, x + xh)
        if not np.isnan(r["recall_at_any"].lo):
            ax.errorbar(
                x,
                y,
                xerr=[[xl], [xh]],
                yerr=[[yl], [yh]],
                fmt="none",
                ecolor=BLUE,
                elinewidth=1.2,
                alpha=0.45,
                zorder=2,
            )
        ax.scatter([x], [y], s=95, color=BLUE, edgecolor=SURFACE, linewidth=2, zorder=3)
        points.append((y, x, cfg.model(r["model"]).label))
    # Direct labels: above the dot by default, below it when the dot above is close.
    points.sort(reverse=True)
    for i, (y, x, label) in enumerate(points):
        crowded = i > 0 and points[i - 1][0] - y < 9 and abs(points[i - 1][1] - x) < 0.35 * xmax
        ax.annotate(
            label,
            (x, y),
            xytext=(9, -15 if crowded else 7),
            textcoords="offset points",
            fontsize=9.5,
            color=TEXT,
            zorder=4,
        )
    ax.set_xlim(0, xmax * 1.18)
    ax.set_ylim(-3, 103)
    ax.set_yticks(range(0, 101, 20))
    ax.set_yticklabels([f"{v}%" for v in range(0, 101, 20)])
    ax.set_xlabel("False positives per patched snapshot (lower is better)", fontsize=9.5, color=TEXT_2)
    ax.set_ylabel("Known vulnerability found (recall@any)", fontsize=9.5, color=TEXT_2)
    ax.text(
        0.015, 0.97, "better", transform=ax.transAxes, fontsize=8.5, color=TEXT_2, ha="left", va="top", style="italic"
    )
    _titles(
        fig,
        "Finding the bug versus crying wolf",
        "No hint. Each dot is one model; bars are 95% bootstrap intervals over entries.",
        footer,
    )
    return _save(fig, out)


def fig_recall_by_condition(cfg: Config, table: list[dict[str, Any]], out: Path, footer: str) -> list[Path]:
    conds = [c for c in cfg.run["conditions"] if any(r["condition"] == c for r in table)]
    models = [m for m in cfg.models if any(r["model"] == m.key for r in table)]
    by = {(r["model"], r["condition"]): r["recall_at_any"] for r in table}
    fig = plt.figure(figsize=(7.2, 0.62 * len(models) + 2.4), facecolor=SURFACE)
    ax = fig.add_axes((0.20, 0.17, 0.76, 0.50))
    _style(ax)
    ax.grid(axis="y", visible=False)
    ys = np.arange(len(models))[::-1]
    for y, m in zip(ys, models, strict=True):
        pts = [(c, by.get((m.key, c))) for c in conds]
        xs = [e.value * 100 for _c, e in pts if _ok(e)]
        if len(xs) > 1:
            ax.plot([min(xs), max(xs)], [y, y], color="#c9c9c9", linewidth=2, zorder=1, solid_capstyle="round")
        for i, (_c, est) in enumerate(pts):
            if not _ok(est):
                continue
            off = ((len(conds) - 1) / 2 - i) * 0.2
            x, lo, hi = _err(est, 100)
            if not np.isnan(est.lo):
                ax.plot([x - lo, x + hi], [y + off, y + off], color=RAMP3[i], linewidth=1.2, alpha=0.6, zorder=2)
            ax.scatter(
                [x], [y + off], s=80, marker=MARKERS[i], color=RAMP3[i], edgecolor=SURFACE, linewidth=2, zorder=3
            )
    ax.set_yticks(ys)
    ax.set_yticklabels([m.label for m in models], fontsize=9.5, color=TEXT)
    ax.set_ylim(-0.6, len(models) - 0.4)
    ax.set_xlim(-3, 103)
    ax.set_xticks(range(0, 101, 20))
    ax.set_xticklabels([f"{v}%" for v in range(0, 101, 20)])
    ax.set_xlabel("Known vulnerability found (recall@any)", fontsize=9.5, color=TEXT_2)
    handles = [
        plt.Line2D(
            [],
            [],
            marker=MARKERS[i],
            color="none",
            markerfacecolor=RAMP3[i],
            markeredgecolor=SURFACE,
            markersize=9,
            label=COND_LABEL.get(c, c),
        )
        for i, c in enumerate(conds)
    ]
    fig.legend(
        handles=handles,
        loc="upper left",
        bbox_to_anchor=(0.19, 0.80),
        ncol=len(conds),
        frameon=False,
        fontsize=9,
        labelcolor=TEXT,
        handletextpad=0.3,
        columnspacing=1.6,
    )
    _titles(
        fig,
        "How much do hints help?",
        "Vulnerable snapshots. Thin bars are 95% bootstrap intervals over entries.",
        footer,
    )
    return _save(fig, out)


def fig_cutoff(cfg: Config, cutoffs: list[dict[str, Any]], out: Path, footer: str) -> list[Path] | None:
    rows = [r for r in cutoffs if _ok(r["recall_pre"]) or _ok(r["recall_post"])]
    if not rows:
        return None
    fig = plt.figure(figsize=(7.2, 0.62 * len(rows) + 2.4), facecolor=SURFACE)
    ax = fig.add_axes((0.20, 0.17, 0.57, 0.50))
    _style(ax)
    ax.grid(axis="y", visible=False)
    ys = np.arange(len(rows))[::-1]
    for y, r in zip(ys, rows, strict=True):
        pre, post = r["recall_pre"], r["recall_post"]
        if _ok(pre) and _ok(post):
            ax.plot(
                [pre.value * 100, post.value * 100],
                [y, y],
                color="#c9c9c9",
                linewidth=2,
                zorder=1,
                solid_capstyle="round",
            )
        for i, est in enumerate((pre, post)):
            if not _ok(est):
                continue
            off = 0.09 if i == 0 else -0.09
            x, lo, hi = _err(est, 100)
            if not np.isnan(est.lo):
                ax.plot([x - lo, x + hi], [y + off, y + off], color=RAMP2[i], linewidth=1.2, alpha=0.6, zorder=2)
            ax.scatter(
                [x], [y + off], s=80, marker=MARKERS[i], color=RAMP2[i], edgecolor=SURFACE, linewidth=2, zorder=3
            )
        ax.text(
            1.03,
            y,
            f"{r['n_pre']} before, {r['n_post']} after",
            transform=ax.get_yaxis_transform(),
            fontsize=8.5,
            color=TEXT_2,
            va="center",
            ha="left",
        )
    ax.set_yticks(ys)
    ax.set_yticklabels([cfg.model(r["model"]).label for r in rows], fontsize=9.5, color=TEXT)
    ax.set_ylim(-0.6, len(rows) - 0.4)
    ax.set_xlim(-3, 103)
    ax.set_xticks(range(0, 101, 20))
    ax.set_xticklabels([f"{v}%" for v in range(0, 101, 20)])
    ax.set_xlabel("Known vulnerability found (recall@any)", fontsize=9.5, color=TEXT_2)
    labels = ("disclosed before the model's training cutoff", "disclosed after it")
    handles = [
        plt.Line2D(
            [],
            [],
            marker=MARKERS[i],
            color="none",
            markerfacecolor=RAMP2[i],
            markeredgecolor=SURFACE,
            markersize=9,
            label=labels[i],
        )
        for i in range(2)
    ]
    fig.legend(
        handles=handles,
        loc="upper left",
        bbox_to_anchor=(0.19, 0.80),
        ncol=2,
        frameon=False,
        fontsize=9,
        labelcolor=TEXT,
        handletextpad=0.3,
        columnspacing=1.6,
    )
    _titles(
        fig,
        "Is it reading the code or remembering the advisory?",
        "No hint. Recall on entries disclosed before and after each model's training cutoff.",
        footer,
    )
    return _save(fig, out)


def make_all(cfg: Config, result: dict[str, Any], out_dir: Path, synthetic: bool = False) -> list[Path]:
    summary = result["summary"]
    footer = f"agent-nday-bench, run '{summary['run']}', {summary['n_entries']} entries."
    if synthetic:
        footer = "SYNTHETIC DATA for a pipeline test. Not a result. " + footer
    paths: list[Path] = []
    paths += fig_recall_vs_fp(cfg, result["table"], out_dir / "fig1_recall_vs_false_positives", footer)
    paths += fig_recall_by_condition(cfg, result["table"], out_dir / "fig2_recall_by_condition", footer)
    cut = fig_cutoff(cfg, result["cutoffs"], out_dir / "fig3_cutoff_split", footer)
    return paths + (cut or [])
