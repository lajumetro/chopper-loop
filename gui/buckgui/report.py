"""Report-ready figures from firmware captures (matplotlib, light background)."""
from __future__ import annotations

from .analysis import step_metrics

S1, S2, S3 = "#257de0", "#f47230", "#00b894"      # validated categorical slots (light theme)
INK, MUTED, GRID = "#17181a", "#55575a", "#e2e2dd"


def _style(ax):
    ax.grid(True, color=GRID, linewidth=0.8)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#cbcbc5")
    ax.tick_params(colors=MUTED, labelsize=8)
    ax.yaxis.label.set_color(INK)


def capture_figure(cap, path, ref=None, title=None):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    t = cap.t_ms
    fig, axes = plt.subplots(3, 1, figsize=(8.6, 6.4), sharex=True,
                             gridspec_kw={"height_ratios": [1.5, 1.1, 0.8]})
    av, ai, ad = axes
    vr = [v if v > 0 else float("nan") for v in cap.vr]
    av.plot(t, vr, color=MUTED, linewidth=1, linestyle=(0, (5, 4)), label="Setpoint")
    if ref is not None:
        av.plot(ref.t_ms, ref.vo, color=S3, linewidth=1.6, label="Reference (%s)" % (ref.label or "other capture"))
    av.plot(t, cap.vo, color=S1, linewidth=1.8, label="Vo")
    av.set_ylabel("Voltage (V)")
    ai.plot(t, cap.ipk, color=S2, linewidth=1, label="Peak per tick")
    ai.plot(t, cap.ia, color=S1, linewidth=1.6, label="Average")
    ai.set_ylabel("Current (A)")
    ad.plot(t, [d * 100 for d in cap.duty], color=S1, linewidth=1.6, label="Duty")
    ad.set_ylabel("Duty (%)")
    ad.set_xlabel("Time relative to trigger (ms)")
    for ax in axes:
        _style(ax)
        ax.axvline(0, color=MUTED, linewidth=0.8, linestyle=(0, (2, 3)))
        ax.legend(loc="upper right", fontsize=8, frameon=False, labelcolor=INK)
    h = cap.header
    head = title or "Capture %s  ·  %d samples @ %.0f Hz" % (cap.reason, len(cap), cap.hz)
    sub = "Kpv %s A/V, Kpi %s, Kii %s  ·  ILIM %s A  ·  PWM %s Hz" % (
        h.get("kpv", "?"), h.get("kpi", "?"), h.get("kii", "?"), h.get("ilim", "?"), h.get("freq", "?"))
    fig.suptitle(head, x=0.01, ha="left", fontsize=11, color=INK, fontweight="bold")
    fig.text(0.01, 0.935, sub, fontsize=8, color=MUTED)
    m = step_metrics(cap) if cap.reason != "FAULT" else None
    if m is not None:
        txt = "  ·  ".join("%s %s" % r for r in m.rows()[3:8])
        fig.text(0.01, 0.01, txt, fontsize=8, color=INK)
    fig.tight_layout(rect=(0, 0.03, 1, 0.93))
    fig.savefig(path, dpi=160)
    plt.close(fig)
