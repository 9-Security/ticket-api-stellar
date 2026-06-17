"""Matplotlib charts for Darktrace monthly report."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
import numpy as np

C_PRIMARY = "#29333A"
C_RED = "#D83127"
C_AMBER = "#F5A623"
C_GREEN = "#4CAF50"
C_GRAY = "#7F7F7F"
C_YELLOW = "#E8C547"

MODEL_COLORS = {"Critical": C_RED, "Suspicious": C_AMBER, "Informational": C_YELLOW}
AI_COLORS = {"Critical": C_RED, "Suspicious": C_AMBER}
INV_COLORS = {"Positive": C_AMBER, "Negative": C_GREEN}


def setup_cjk_font() -> None:
    for p in (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "C:/Windows/Fonts/msjh.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ):
        if os.path.exists(p):
            try:
                fm.fontManager.addfont(p)
            except Exception:
                pass
    plt.rcParams["font.family"] = [
        "Noto Sans CJK JP",
        "Microsoft JhengHei",
        "PingFang TC",
        "DejaVu Sans",
    ]
    plt.rcParams["axes.unicode_minus"] = False


def _donut(ax, categories: dict[str, int], order: tuple[str, ...], colors: dict[str, str], center_label: str) -> None:
    total = sum(categories.get(k, 0) for k in order)
    sizes = [categories.get(k, 0) for k in order]
    cols = [colors[k] for k in order]
    labels = [f"{k} ({categories.get(k, 0):,})" for k in order]
    if total > 0:
        wedges, _ = ax.pie(
            sizes,
            colors=cols,
            startangle=90,
            counterclock=False,
            wedgeprops=dict(width=0.42, edgecolor="white", linewidth=2),
        )
        ax.legend(wedges, labels, loc="lower center", bbox_to_anchor=(0.5, -0.16), fontsize=8, frameon=False)
        ax.text(0, 0.08, f"{total:,}", ha="center", va="center", fontsize=18, color=C_PRIMARY, weight="bold")
        ax.text(0, -0.12, center_label, ha="center", va="center", fontsize=9, color=C_GRAY)
    else:
        ax.axis("off")
        ax.text(0.5, 0.5, "無資料", ha="center", va="center", fontsize=12, color=C_GRAY)


def make_model_alerts_panel(stats: dict[str, Any], out_path: Path) -> None:
    setup_cjk_font()
    categories = stats.get("categories") or {}
    by_score = stats.get("by_score") or {}
    order = ("Critical", "Suspicious", "Informational")
    buckets = [
        "0-10", "11-20", "21-30", "31-40", "41-50",
        "51-60", "61-70", "71-80", "81-90", "91-100",
    ]

    fig, (ax_cat, ax_score) = plt.subplots(1, 2, figsize=(14.5, 5.2))
    fig.patch.set_facecolor("white")
    _donut(ax_cat, categories, order, MODEL_COLORS, "Model Alerts")
    ax_cat.set_title("Incidents by Category", fontsize=12, color=C_PRIMARY, weight="bold", pad=10)

    x = np.arange(len(buckets))
    width = 0.24
    offsets = [-width, 0.0, width]
    max_val = 0
    for b in buckets:
        for name in order:
            max_val = max(max_val, (by_score.get(b) or {}).get(name, 0))
    for idx, name in enumerate(order):
        vals = [(by_score.get(b) or {}).get(name, 0) for b in buckets]
        bars = ax_score.bar(x + offsets[idx], vals, width, label=name, color=MODEL_COLORS[name])
        for bar, val in zip(bars, vals):
            if val > 0:
                ax_score.text(bar.get_x() + bar.get_width() / 2, bar.get_height(), str(val), ha="center", va="bottom", fontsize=7)
    ax_score.set_xticks(x)
    ax_score.set_xticklabels(buckets, fontsize=8)
    ax_score.set_xlabel("Threat Score", fontsize=10)
    ax_score.set_ylabel("Number of Model Alerts", fontsize=10)
    ax_score.set_title("Model Alerts by Score", fontsize=12, color=C_PRIMARY, weight="bold", pad=10)
    ax_score.legend(loc="upper right", fontsize=8, frameon=False)
    ax_score.set_ylim(0, max(10, max_val * 1.15) if max_val else 10)
    ax_score.grid(axis="y", linestyle="--", alpha=0.25)

    fig.suptitle("事件等級類別及事件分數統計", fontsize=14, color=C_PRIMARY, weight="bold", y=1.02)
    plt.tight_layout(rect=[0, 0, 1, 0.96])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out_path, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close()


def make_ai_investigation_panel(
    ai_stats: dict[str, Any],
    inv_stats: dict[str, Any],
    out_path: Path,
) -> None:
    setup_cjk_font()
    fig, (ax_ai, ax_inv) = plt.subplots(1, 2, figsize=(12, 5))
    fig.patch.set_facecolor("white")

    _donut(ax_ai, ai_stats.get("categories") or {}, ("Critical", "Suspicious"), AI_COLORS, "Incidents")
    ax_ai.set_title("Incidents by Category", fontsize=12, color=C_PRIMARY, weight="bold", pad=10)

    _donut(ax_inv, inv_stats.get("categories") or {}, ("Positive", "Negative"), INV_COLORS, "Investigations")
    ax_inv.set_title("Investigations by Incidents", fontsize=12, color=C_PRIMARY, weight="bold", pad=10)

    fig.suptitle("AI 事件等級類別及調查成果類別統計", fontsize=14, color=C_PRIMARY, weight="bold", y=1.02)
    plt.tight_layout(rect=[0, 0, 1, 0.96])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out_path, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close()


def make_kpi_chart(kpis: list[tuple], out_path: Path) -> None:
    setup_cjk_font()
    from matplotlib.patches import FancyBboxPatch

    n = len(kpis)
    fig, axes = plt.subplots(1, n, figsize=(3.4 * n, 3.6))
    fig.patch.set_facecolor("white")
    if n == 1:
        axes = [axes]
    for i, ax in enumerate(axes):
        label, cur, prev, good_down = kpis[i][:4]
        subtitle = kpis[i][4] if len(kpis[i]) > 4 else ""
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.axis("off")
        ax.add_patch(FancyBboxPatch((0.02, 0.04), 0.96, 0.92, boxstyle="round,pad=0.02,rounding_size=0.05", linewidth=1.2, edgecolor="#BFBFBF", facecolor="#F8F9FA"))
        ax.add_patch(FancyBboxPatch((0.02, 0.90), 0.96, 0.06, boxstyle="round,pad=0.0,rounding_size=0.02", linewidth=0, facecolor="#F37021"))
        ax.text(0.5, 0.78, label, ha="center", va="center", fontsize=9, color=C_PRIMARY, weight="bold")
        main = f"{cur:,}" if isinstance(cur, int) else str(cur)
        ax.text(0.5, 0.48, main, ha="center", va="center", fontsize=22, color=C_PRIMARY, weight="bold")
        if subtitle:
            ax.text(0.5, 0.22, subtitle, ha="center", va="center", fontsize=7, color=C_GRAY)
    plt.suptitle("關鍵營運指標 Key Performance Indicators", fontsize=13, color=C_PRIMARY, weight="bold", y=1.02)
    plt.tight_layout(rect=[0, 0, 1, 0.94])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out_path, dpi=200, bbox_inches="tight", facecolor="white")
    plt.close()
