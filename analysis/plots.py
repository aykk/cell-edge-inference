#!/usr/bin/env python3
import argparse
import csv
import json
import os
import random
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

MODELS = ["qwen2.5:0.5b", "qwen2.5:1.5b", "qwen2.5:3b"]
LABELS = {"qwen2.5:0.5b": "0.5B", "qwen2.5:1.5b": "1.5B", "qwen2.5:3b": "3B"}
# categorical slots 1-3 of the validated palette, fixed order, never cycled
COLORS = {"qwen2.5:0.5b": "#2a78d6", "qwen2.5:1.5b": "#eb6834", "qwen2.5:3b": "#1baf7a"}
MARKERS = {"qwen2.5:0.5b": "o", "qwen2.5:1.5b": "s", "qwen2.5:3b": "^"}
DASHES = {"qwen2.5:0.5b": (None, None), "qwen2.5:1.5b": (5, 2), "qwen2.5:3b": (1.5, 1.5)}
SURFACE, INK, INK2, MUTED = "#fcfcfb", "#0b0b0b", "#52514e", "#8a8a85"

plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "font.size": 9, "axes.titlesize": 10, "axes.labelsize": 9,
    "text.color": INK, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.edgecolor": MUTED, "axes.linewidth": 0.8, "axes.spines.top": False, "axes.spines.right": False,
    "grid.color": "#e5e5e0", "grid.linewidth": 0.8, "xtick.direction": "out", "ytick.direction": "out",
    "legend.frameon": False, "lines.linewidth": 2, "lines.markersize": 5,
})


def pct(xs, q):
    s = sorted(xs)
    if not s:
        return float("nan")
    k = (len(s) - 1) * q
    lo = int(k)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def boot_ci(xs, q, reps=2000, seed=0):
    if len(xs) < 5:
        return float("nan"), float("nan")
    rng = random.Random(seed)
    est = sorted(pct([rng.choice(xs) for _ in xs], q) for _ in range(reps))
    return est[int(0.025 * reps)], est[int(0.975 * reps) - 1]


def load(run_dir):
    plan = {c["cell"]: c for c in json.load(open(os.path.join(run_dir, "plan.json")))["cells"]}
    cells = defaultdict(list)
    with open(os.path.join(run_dir, "requests.csv")) as f:
        for r in csv.DictReader(f):
            if r["warmup"] == "1":
                continue
            c = plan[r["condition"].split(".")[0]]
            if c["sentinel"]:
                cells[("sentinel", r["condition"].split(".")[0])].append(r)
            else:
                cells[(c["path"], c["model"], c["prompt"], c["loss"], c["delay"])].append(r)
    return cells


def ttft(rows):
    return [float(r["ttft_ms"]) for r in rows if r["ok"] == "1" and r["ttft_ms"]]


def axis_style(ax, xs, xlabels, xlabel, ylabel, title):
    ax.set_xticks(range(len(xs)))
    ax.set_xticklabels(xlabels)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.set_title(title, loc="left", color=INK)
    ax.grid(axis="y")
    ax.set_axisbelow(True)


def stagger(ax, points, gap_frac=0.06):
    lo, hi = ax.get_ylim()
    if ax.get_yscale() == "log":
        import math
        span = math.log10(hi) - math.log10(lo)
        pos = lambda v: (math.log10(v) - math.log10(lo)) / span
        inv = lambda f: 10 ** (math.log10(lo) + f * span)
    else:
        pos = lambda v: (v - lo) / (hi - lo)
        inv = lambda f: lo + f * (hi - lo)
    out = []
    for label, y in sorted(points, key=lambda t: t[1]):
        f = pos(y)
        if out and f - out[-1][1] < gap_frac:
            f = out[-1][1] + gap_frac
        out.append((label, f))
    return [(label, inv(f)) for label, f in out]


def series_plot(ax, cells, path, prompt, xkey, xs):
    ends = []
    for m in MODELS:
        ys, los, his = [], [], []
        for x in xs:
            key = (path, m, prompt, x, 0) if xkey == "loss" else (path, m, prompt, 0, x)
            vals = ttft(cells.get(key, []))
            p = pct(vals, 0.95)
            lo, hi = boot_ci(vals, 0.95)
            ys.append(p)
            los.append(lo)
            his.append(hi)
        px = list(range(len(xs)))
        ax.errorbar(px, ys, yerr=[[max(0, y - l) for y, l in zip(ys, los)],
                                  [max(0, h - y) for y, h in zip(ys, his)]],
                    color=COLORS[m], marker=MARKERS[m], dashes=DASHES[m], elinewidth=1,
                    capsize=2.5, capthick=1, markeredgecolor=SURFACE, markeredgewidth=0.8,
                    label=LABELS[m], zorder=3)
        ends.append((LABELS[m], ys[-1]))
    return ends


def end_labels(ax, ends, x):
    lo, hi = ax.get_ylim()
    ys = [y for _, y in ends]
    # labels that would have to be dragged off their own lines say less than the legend does
    if (max(ys) - min(ys)) / (hi - lo) < 0.08:
        return
    # direct labels carry identity where the line color alone is too light
    for label, y in stagger(ax, ends, gap_frac=0.08):
        ax.annotate(label, (x, y), textcoords="offset points",
                    xytext=(7, 0), color=INK2, fontsize=8, va="center")


def fig_headline(cells, out):
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.1), sharey=True)
    xs = [0, 0.5, 1, 2, 5, 10, 20]
    for ax, prompt in zip(axes, ["short", "long"]):
        ends = series_plot(ax, cells, "ran", prompt, "loss", xs)
        axis_style(ax, xs, [str(x) for x in xs], "packet loss each way (%)",
                   "p95 time to first token (ms)" if prompt == "short" else "",
                   f"{prompt} prompt")
        ax.set_yscale("log")
        ax.set_yticks([50, 100, 200, 500, 1000, 2000, 5000, 10000])
        ax.set_yticklabels(["50", "100", "200", "500", "1k", "2k", "5k", "10k"])
        ax.set_ylim(45, 16000)
        ax.set_xlim(-0.3, len(xs) - 0.05)
        end_labels(ax, ends, len(xs) - 1)
    axes[0].legend(loc="upper left", ncols=3, handlelength=2.4)
    fig.suptitle("Beyond 1% packet loss, the slowest requests wait seconds instead of milliseconds",
                 x=0.005, ha="left", fontsize=11, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    save(fig, out, "loss_vs_p95_ttft")


def fig_delay(cells, out):
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.1), sharey=True)
    xs = [0, 20, 50, 100, 200]
    for ax, prompt in zip(axes, ["short", "long"]):
        ends = series_plot(ax, cells, "ran", prompt, "delay", xs)
        axis_style(ax, xs, [str(x) for x in xs], "added delay each way (ms)",
                   "p95 time to first token (ms)" if prompt == "short" else "",
                   f"{prompt} prompt")
        ax.set_ylim(0, 2600)
        ax.set_xlim(-0.3, len(xs) - 0.05)
        end_labels(ax, ends, len(xs) - 1)
    axes[0].legend(loc="upper left", ncols=3, handlelength=2.4)
    fig.suptitle("Added delay costs two round trips before the first token",
                 x=0.005, ha="left", fontsize=11, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    save(fig, out, "delay_vs_p95_ttft")


def fig_failures(cells, out):
    xs = [0, 0.5, 1, 2, 5, 10, 20]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.1))
    for m in MODELS:
        slow, fail = [], []
        for x in xs:
            rows = cells.get(("ran", m, "long", x, 0), []) + cells.get(("ran", m, "short", x, 0), [])
            ok = [r for r in rows if r["ok"] == "1"]
            over = [r for r in ok if float(r["ttft_ms"] or 0) > 1000]
            slow.append(100 * len(over) / len(rows) if rows else float("nan"))
            fail.append(100 * (len(rows) - len(ok)) / len(rows) if rows else float("nan"))
        px = range(len(xs))
        for ax, ys in zip(axes, [fail, slow]):
            ax.plot(px, ys, color=COLORS[m], marker=MARKERS[m], dashes=DASHES[m],
                    markeredgecolor=SURFACE, markeredgewidth=0.8, label=LABELS[m], zorder=3)
    axis_style(axes[0], xs, [str(x) for x in xs], "packet loss each way (%)",
               "requests that failed (%)", "hard failures")
    axis_style(axes[1], xs, [str(x) for x in xs], "packet loss each way (%)",
               "requests over 1 s (%)", "first token later than 1 s")
    axes[0].set_ylim(-0.4, 10)
    axes[1].legend(loc="upper left", ncols=3, handlelength=2.4)
    fig.suptitle("Requests rarely fail outright; they wait", x=0.005, ha="left", fontsize=11, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    save(fig, out, "failures_vs_loss")


def fig_distribution(cells, out):
    levels = [0, 1, 5, 20]
    ramp = ["#c6dcf5", "#7fb0e6", "#3d84d8", "#1b4f8f"]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.1), sharey=True)
    for ax, m in zip(axes, ["qwen2.5:0.5b", "qwen2.5:3b"]):
        for shade, lv in zip(ramp, levels):
            vals = sorted(ttft(cells.get(("ran", m, "long", lv, 0), [])))
            if not vals:
                continue
            ys = [(i + 1) / len(vals) for i in range(len(vals))]
            ax.step(vals, ys, where="post", color=shade, label=f"{lv}% loss", zorder=3)
        ax.axvline(1000, color=MUTED, linewidth=0.8, dashes=(3, 3), zorder=1)
        ax.text(1000, 1.04, "1 s TCP retry", color=INK2, fontsize=8, ha="center")
        ax.set_xscale("log")
        ax.set_xlim(40, 60000)
        ax.set_xticks([100, 1000, 10000])
        ax.set_xticklabels(["100", "1k", "10k"])
        ax.set_ylim(0, 1.06)
        ax.set_xlabel("time to first token (ms)")
        ax.set_title(f"{LABELS[m]} model, long prompt", loc="left", color=INK)
        ax.grid(axis="y")
        ax.set_axisbelow(True)
    axes[0].set_ylabel("share of requests at or below")
    axes[1].legend(loc="lower right", handlelength=2.4, labelspacing=0.3)
    fig.suptitle("Loss does not shift the distribution, it adds a one-second step to it",
                 x=0.005, ha="left", fontsize=11, color=INK)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    save(fig, out, "ttft_distribution")


def fig_sentinel(cells, out):
    keys = sorted(k for k in cells if k[0] == "sentinel")
    t0 = min(float(r["wall_start"]) for k in keys for r in cells[k])
    xs = [(min(float(r["wall_start"]) for r in cells[k]) - t0) / 60 for k in keys]
    ys = [pct(ttft(cells[k]), 0.5) for k in keys]
    fig, ax = plt.subplots(figsize=(4.6, 2.8))
    ax.plot(xs, ys, color=COLORS[MODELS[0]], marker="o", markeredgecolor=SURFACE, markeredgewidth=0.8, zorder=3)
    ax.set_ylim(0, max(ys) * 1.4)
    ax.set_xlabel("minutes into the run")
    ax.set_ylabel("p50 time to first token (ms)")
    ax.set_title("Baseline check, repeated every 10 cells", loc="left", color=INK)
    ax.grid(axis="y")
    ax.set_axisbelow(True)
    fig.tight_layout()
    save(fig, out, "baseline_stability")


def save(fig, out, name):
    for ext in ("png", "pdf"):
        fig.savefig(os.path.join(out, f"{name}.{ext}"), dpi=200, bbox_inches="tight")
    plt.close(fig)
    print(f"{name}.png {name}.pdf")


def write_table(cells, out):
    with open(os.path.join(out, "summary.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["path", "model", "prompt", "loss_pct", "delay_ms", "n", "fail_pct",
                    "ttft_p50_ms", "ttft_p95_ms", "ttft_p95_lo", "ttft_p95_hi", "ttft_p99_ms",
                    "total_p50_ms", "tokens_p50"])
        for k in sorted(c for c in cells if c[0] != "sentinel"):
            rows = cells[k]
            ok = [r for r in rows if r["ok"] == "1"]
            t = ttft(rows)
            lo, hi = boot_ci(t, 0.95)
            w.writerow([*k, len(rows), round(100 * (len(rows) - len(ok)) / len(rows), 2),
                        round(pct(t, 0.5), 1), round(pct(t, 0.95), 1), round(lo, 1), round(hi, 1),
                        round(pct(t, 0.99), 1),
                        round(pct([float(r["total_ms"]) for r in ok if r["total_ms"]], 0.5), 1),
                        round(pct([float(r["tokens"]) for r in ok], 0.5), 1)])
    print("summary.csv")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="data/m6-sweep")
    ap.add_argument("--out", default="results")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    cells = load(args.run)
    fig_headline(cells, args.out)
    fig_delay(cells, args.out)
    fig_failures(cells, args.out)
    fig_distribution(cells, args.out)
    fig_sentinel(cells, args.out)
    write_table(cells, args.out)


if __name__ == "__main__":
    main()
