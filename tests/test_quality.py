import pandas as pd
import pytest

from gammasimulation.quality import paired_quality_audit


def qc(pre=80, post=75, pre_rejected=0.05, post_rejected=0.1):
    return pd.DataFrame([
        dict(subject="S1", session="one", condition="eyes_closed", state="MW",
             phase=phase, accepted_duration_seconds=duration,
             n_epochs_accepted=int(duration / 2), rejected_fraction=rejected,
             n_channels=32)
        for phase, duration, rejected in (
            ("pre", pre, pre_rejected), ("post", post, post_rejected)
        )
    ])


def test_quality_audit_no_flags_for_balanced_clean_pair():
    result = paired_quality_audit(qc())
    assert len(result) == 1
    assert result.iloc[0].retained_duration_ratio == pytest.approx(75 / 80)
    assert not result.iloc[0].numeric_qc_review_required
    assert result.iloc[0].review_flags == ""


def test_quality_audit_flags_without_automatically_excluding():
    result = paired_quality_audit(qc(pre=80, post=30, post_rejected=0.4))
    flags = set(result.iloc[0].review_flags.split(";"))
    assert flags == {
        "short_retained_duration",
        "imbalanced_retained_duration",
        "high_epoch_rejection",
    }
    assert result.iloc[0].numeric_qc_review_required
    assert result.iloc[0].post_accepted_seconds == 30


def test_quality_audit_rejects_duplicate_phase():
    x = qc()
    x.loc[1, "phase"] = "pre"
    with pytest.raises(ValueError, match="Duplicate"):
        paired_quality_audit(x)
