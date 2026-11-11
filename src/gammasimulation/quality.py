"""Provisional, non-exclusionary paired EEG quality audit.

Flags are triage prompts, not scientific approval or automatic exclusions.
They must be reviewed before any inference from recorded participants.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

PAIR_KEYS = ["subject", "session", "condition", "state"]
REQUIRED = [*PAIR_KEYS, "phase", "accepted_duration_seconds",
            "n_epochs_accepted", "rejected_fraction", "n_channels"]


def paired_quality_audit(
    qc: pd.DataFrame, min_duration_seconds: float = 60.0,
    min_duration_ratio: float = 0.8, max_rejected_fraction: float = 0.25,
) -> pd.DataFrame:
    """Compare pre/post usable seconds, epoch counts and rejection fractions.

    Thresholds are *provisional* review triggers and never drop observations.
    Human inspection of traces, gamma PSD and acquisition/ICA history remains
    necessary even if no numeric QC flag is raised.
    """
    if missing := set(REQUIRED) - set(qc):
        raise ValueError(f"QC table missing {sorted(missing)}")
    if qc.empty or qc[REQUIRED[:5]].isna().any().any():
        raise ValueError("Paired QC table must have complete keys")
    if qc.duplicated([*PAIR_KEYS, "phase"]).any():
        raise ValueError("Duplicate QC records for one paired segment")
    if not (0 < min_duration_ratio <= 1 and min_duration_seconds >= 0 and
            0 <= max_rejected_fraction <= 1):
        raise ValueError("Invalid provisional QC thresholds")
    rows = []
    for key, group in qc.groupby(PAIR_KEYS, sort=True):
        if len(group) != 2 or set(group.phase) != {"pre", "post"}:
            raise ValueError(f"QC requires exactly one pre and post: {key}")
        pre = group.loc[group.phase.eq("pre")].iloc[0]
        post = group.loc[group.phase.eq("post")].iloc[0]
        numeric = [pre[x] for x in REQUIRED[6:]] + [post[x] for x in REQUIRED[6:]]
        numeric += [pre["accepted_duration_seconds"], post["accepted_duration_seconds"]]
        if not np.isfinite(np.asarray(numeric, dtype=float)).all():
            raise ValueError("QC numeric values must be finite")
        durations = [float(pre.accepted_duration_seconds), float(post.accepted_duration_seconds)]
        if min(durations) < 0 or min(pre.rejected_fraction, post.rejected_fraction) < 0:
            raise ValueError("QC durations/fractions must be nonnegative")
        ratio = min(durations) / max(durations) if max(durations) > 0 else 0.0
        reasons = []
        if min(durations) < min_duration_seconds:
            reasons.append("short_retained_duration")
        if ratio < min_duration_ratio:
            reasons.append("imbalanced_retained_duration")
        if max(float(pre.rejected_fraction), float(post.rejected_fraction)) > max_rejected_fraction:
            reasons.append("high_epoch_rejection")
        if int(pre.n_channels) != int(post.n_channels):
            reasons.append("channel_count_mismatch")
        rows.append(dict(zip(PAIR_KEYS, key)) | {
            "pre_accepted_seconds": durations[0],
            "post_accepted_seconds": durations[1],
            "pre_accepted_epochs": int(pre.n_epochs_accepted),
            "post_accepted_epochs": int(post.n_epochs_accepted),
            "pre_rejected_fraction": float(pre.rejected_fraction),
            "post_rejected_fraction": float(post.rejected_fraction),
            "retained_duration_ratio": ratio,
            "review_flags": ";".join(reasons),
            "numeric_qc_review_required": bool(reasons),
        })
    return pd.DataFrame(rows)
