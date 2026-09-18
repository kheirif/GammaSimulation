"""Paired session summaries, aggregated to independent subjects before inference."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

CONTRAST = ["condition", "state", "channel", "feature"]
PAIR = ["subject", "session", *CONTRAST]


def benjamini_hochberg(values):
    """Adjust finite p-values only, preserving missing tests as missing."""
    p = np.asarray(values, dtype=float)
    q = np.full(p.shape, np.nan)
    valid = np.flatnonzero(np.isfinite(p))
    order = valid[np.argsort(p[valid])]
    if len(order):
        ranked = p[order] * len(order) / np.arange(1, len(order) + 1)
        q[order] = np.minimum(1, np.minimum.accumulate(ranked[::-1])[::-1])
    return q


def paired_comparisons(features: pd.DataFrame):
    """Return session pairs, subject pairs, and tests; positive delta means post-pre.

    Every input row is a recording-level channel/feature summary. Repeated sessions
    receive equal weight within each participant, never independent-subject weight.
    FDR families cover all reported condition/state/channel/feature contrasts, once
    for t tests and once for the Wilcoxon sensitivity analysis.
    """
    required = [*PAIR, "phase", "value"]
    missing = set(required) - set(features)
    if missing:
        raise ValueError(f"Missing feature columns: {sorted(missing)}")
    frame = features[required].copy()
    if frame.empty or frame[[*PAIR, "phase"]].isna().any().any():
        raise ValueError("Feature keys must be populated and table must be nonempty")
    if not set(frame.phase).issubset({"pre", "post"}):
        raise ValueError("phase must be pre or post")
    if frame.duplicated([*PAIR, "phase"]).any():
        raise ValueError("Duplicate recording summaries for a paired session")
    paired = frame.pivot(index=PAIR, columns="phase", values="value")
    if not {"pre", "post"}.issubset(paired.columns):
        raise ValueError("Both pre and post recordings are required")
    counts = frame.groupby(PAIR, dropna=False).size()
    if (counts != 2).any():
        raise ValueError("Each subject/session/condition/state/channel/feature needs both phases")
    paired = paired.reset_index()
    paired.columns.name = None
    paired["complete"] = np.isfinite(paired.pre) & np.isfinite(paired.post)
    paired["delta"] = paired.post - paired.pre
    valid = paired.loc[paired.complete]
    subjects = valid.groupby(["subject", *CONTRAST], as_index=False).agg(
        pre=("pre", "mean"), post=("post", "mean"), n_sessions=("session", "size")
    )
    subjects["delta"] = subjects.post - subjects.pre
    rows = []
    for keys, all_pairs in paired.groupby(CONTRAST, sort=True):
        group = subjects
        for key, value in zip(CONTRAST, keys):
            group = group[group[key] == value]
        d = group.delta.to_numpy(dtype=float)
        n = len(d)
        row = dict(zip(CONTRAST, keys))
        row.update(n_subjects=n, n_sessions_complete=int(all_pairs.complete.sum()),
                   n_sessions_excluded=int((~all_pairs.complete).sum()),
                   pre_mean=float(group.pre.mean()), post_mean=float(group.post.mean()),
                   mean_delta=float(np.mean(d)) if n else np.nan,
                   median_delta=float(np.median(d)) if n else np.nan,
                   ci95_low=np.nan, ci95_high=np.nan, cohen_dz=np.nan,
                   t_stat=np.nan, p_t=np.nan, p_wilcoxon=np.nan,
                   status="descriptive_only_fewer_than_2_subjects")
        if n >= 2:
            sd = float(np.std(d, ddof=1))
            if sd > 0:
                se = sd / np.sqrt(n)
                critical = stats.t.ppf(0.975, n - 1)
                row.update(ci95_low=row["mean_delta"] - critical * se,
                           ci95_high=row["mean_delta"] + critical * se,
                           cohen_dz=row["mean_delta"] / sd,
                           t_stat=row["mean_delta"] / se,
                           p_t=float(2 * stats.t.sf(abs(row["mean_delta"] / se), n-1)),
                           status="exploratory_subject_level")
            else:
                row["status"] = "constant_differences_t_test_undefined"
            row["p_wilcoxon"] = 1.0 if np.all(d == 0) else float(
                stats.wilcoxon(d, alternative="two-sided", method="auto").pvalue)
        rows.append(row)
    results = pd.DataFrame(rows)
    for method in ("t", "wilcoxon"):
        results[f"q_{method}_bh"] = benjamini_hochberg(results[f"p_{method}"])
    return paired, subjects, results
