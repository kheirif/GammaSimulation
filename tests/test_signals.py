"""Numerical calibration and failure-mode tests using synthetic, non-patient data."""

import json

import mne
import numpy as np
import pytest
from scipy import signal

from gammasimulation.signals import (
    _analyze_raw,
    _band_integral,
    _channel_features,
    _settings,
    analyze_edf,
    inspect_edf,
    select_eeg_channels,
)


def _raw(amplitude_uv=10.0, seconds=20, sfreq=250):
    time = np.arange(seconds * sfreq) / sfreq
    volts = amplitude_uv * 1e-6 * np.sin(2 * np.pi * 40 * time)
    return mne.io.RawArray(
        np.array([volts, -volts]),
        mne.create_info(["C3", "C4"], sfreq, "eeg"),
        verbose=False,
    )


def test_power_units_and_40_hz_peak():
    sfreq = 250
    time = np.arange(500) / sfreq
    data_uv = 10 * np.sin(2 * np.pi * 40 * time)
    frequencies, psd = signal.welch(data_uv, fs=sfreq, nperseg=500, window="hann")
    features = _channel_features(data_uv, sfreq, frequencies, psd, [])
    assert features["gamma_40_power_uv2"] == pytest.approx(50, rel=1e-6)
    assert features["gamma_40_peak_hz"] == 40
    assert features["gamma_40_relative_power"] == pytest.approx(1)
    assert features["rms_uv"] == pytest.approx(10 / np.sqrt(2))
    assert features["hjorth_activity_uv2"] == pytest.approx(50)


def test_edf_roundtrip_and_increased_gamma(tmp_path):
    results = []
    for label, amplitude in [("pre", 10), ("post", 20)]:
        edf = tmp_path / f"{label}.edf"
        mne.export.export_raw(edf, _raw(amplitude), fmt="edf", overwrite=True, verbose=False)
        header = inspect_edf(edf)
        assert header["sfreq_hz"] == 250
        assert header["duration_seconds"] == 20
        assert set(header["physical_units"].values()) == {"µV"}
        assert "subject_info" not in header
        assert "meas_date" not in header
        output = tmp_path / label
        features = analyze_edf(edf, output, {"reference": "none", "line_frequency_hz": 60})
        results.append(features.query("channel == 'C3' and feature == 'gamma_40_power_uv2'").iloc[0].value)
        assert features.n_epochs.min() == 8
        assert (output / "qc.json").exists()
        assert (output / "psd.png").exists()
        assert (output / "epoch_rejection.png").exists()
    assert results[0] == pytest.approx(50, rel=0.04)
    assert results[1] / results[0] == pytest.approx(4, rel=0.01)


def test_line_band_integrals_do_not_bridge_exclusions():
    frequencies = np.arange(0, 125.5, 0.5)
    flat_psd = np.ones_like(frequencies)
    assert _band_integral(frequencies, flat_psd, 30, 80, [(58, 62)]) == pytest.approx(46)
    assert _band_integral(frequencies, flat_psd, 1, 80, [(58, 62)]) == pytest.approx(75)
    huge_line = np.zeros_like(frequencies)
    huge_line[frequencies == 60] = 1e9
    assert _band_integral(frequencies, huge_line, 30, 80, [(58, 62)]) == 0
    assert np.isnan(_band_integral(frequencies, flat_psd, 30, 130))


def test_raw_artifact_flat_and_annotation_rejection(tmp_path):
    raw = _raw()
    raw.set_annotations(mne.Annotations([4.0], [2.0], ["BAD_movement"]))
    # Identical artifact is removed by average reference, so checking only the
    # rereferenced signal would incorrectly retain this epoch.
    raw._data[:, int(8.5 * 250)] += 300e-6
    raw._data[0, 12 * 250 : 14 * 250] = 0
    _analyze_raw(raw, tmp_path, {"trim_seconds": 0, "reference": "average"})
    qc = json.loads((tmp_path / "qc.json").read_text())
    reasons = {row["epoch"]: row["reasons"] for row in qc["epochs"]}
    assert "BAD_movement" in reasons[2]
    assert "amplitude:C3" in reasons[4]
    assert "flat:C3" in reasons[6]
    assert qc["n_epochs_rejected"] >= 3


def test_guard_against_truncated_gamma_and_bad_settings():
    with pytest.raises(ValueError, match="Nyquist"):
        _settings(None, 128)
    with pytest.raises(ValueError, match="gamma"):
        _settings({"lowpass_hz": 45}, 250)
    with pytest.raises(ValueError, match="never guessed"):
        _settings({"line_frequency_hz": 55}, 250)
    with pytest.raises(ValueError, match="Unknown signal"):
        _settings({"typo": True}, 250)


def test_unknown_physical_units_block_analysis(tmp_path):
    raw = _raw()
    raw._orig_units = {"C3": "unknown", "C4": "µV"}
    with pytest.raises(ValueError, match="physical units"):
        _analyze_raw(raw, tmp_path, None)


def test_all_flat_signals_save_qc_without_results(tmp_path):
    raw = _raw(0)
    with pytest.raises(ValueError, match="No usable epochs"):
        _analyze_raw(raw, tmp_path, None)
    qc = json.loads((tmp_path / "qc.json").read_text())
    assert qc["n_epochs_accepted"] == 0
    assert (tmp_path / "features.csv").read_text().strip() == "channel,feature,value,n_epochs"


def test_embedded_nan_prefilters_and_annotation_header(tmp_path):
    edf = tmp_path / "unknown_filters.edf"
    mne.export.export_raw(edf, _raw(), fmt="edf", overwrite=True, verbose=False)
    baseline = inspect_edf(edf)
    # EDF+ annotation signal has no acquisition filters; it must not mark
    # otherwise known EEG filters as unknown.
    assert "EDF Annotations" in baseline["edf_signal_labels"]
    assert not baseline["acquisition_prefilter_unknown"]
    assert "EDF Annotations" not in baseline["acquisition_filters_by_channel"]
    assert baseline["acquisition_filters_by_channel"]["C3"]["lowpass_hz"] == 125
    content = bytearray(edf.read_bytes())
    n_signals = int(content[252:256])
    start = 256 + 136 * n_signals
    unknown = "LP:   NaN Hz; HP:   NaN Hz; Notch: NaN".ljust(80).encode("ascii")
    # Patch synthetic EEG fields only; leave the annotation signal unchanged.
    content[start : start + 160] = unknown * 2
    edf.write_bytes(content)
    header = inspect_edf(edf)
    assert header["acquisition_prefilter_unknown"]
    assert header["warnings"]
    assert header["acquisition_filters_by_channel"]["C3"] == {
        "highpass_hz": None, "lowpass_hz": None, "notch_hz": None,
    }


def test_shared_channel_selection_excludes_auxiliary_and_bad_channels():
    names = ["C3", "C4", "Pz", "EOG1", "ECG", "Accelerometer"]
    types = ["eeg"] * 5 + ["misc"]
    assert select_eeg_channels(names, types) == ["C3", "C4", "Pz"]
    assert select_eeg_channels(names, types, {"reference": "none", "bad_channels": ["Pz"]}, marked_bads=["C4"]) == ["C3"]
    assert select_eeg_channels(names, types, {"eeg_channels": ["Pz", "C3"]}) == ["Pz", "C3"]
    with pytest.raises(ValueError, match="average reference"):
        select_eeg_channels(names, types, {"eeg_channels": ["C3"]})


@pytest.mark.parametrize("key", ["eeg_channels", "bad_channels"])
def test_duplicate_channel_config_rejected(key):
    with pytest.raises(ValueError, match="Duplicate"):
        select_eeg_channels(["C3", "C4"], ["eeg", "eeg"], {key: ["C3", "C3"]})
