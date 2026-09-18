"""EDF inspection, conservative epoch QC, and reproducible EEG features.

All amplitude calculations explicitly convert MNE's SI volts to microvolts.
Feature tables contain one median per channel/recording; epochs are not subjects.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import mne
import numpy as np
import pandas as pd
from scipy import signal
from scipy.integrate import trapezoid


DEFAULT_CONFIG: dict[str, Any] = {
    "highpass_hz": 1.0,
    "lowpass_hz": 80.0,
    "line_frequency_hz": None,
    "epoch_seconds": 2.0,
    "reject_uv": 150.0,
    "flat_uv": 0.5,
    "reference": "average",
    "bad_channels": [],
    "eeg_channels": None,
    "trim_seconds": 2.0,
}

BANDS = {
    "delta": (1.0, 4.0),
    "theta": (4.0, 8.0),
    "alpha": (8.0, 13.0),
    "beta": (13.0, 30.0),
    "gamma_low": (30.0, 45.0),
    "gamma_high": (55.0, 80.0),
    "gamma": (30.0, 80.0),
    "gamma_40": (38.0, 42.0),
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _finite(value: Any) -> float | None:
    try:
        return float(value) if np.isfinite(float(value)) else None
    except (ValueError, TypeError):
        return None


def _prefilter_fields(value: str) -> dict[str, float | None]:
    """Parse finite Hz values; absent, NaN and unrecognized fields stay unknown."""
    result = {}
    for field, label in [("highpass_hz", r"HP|high[ -]?pass"), ("lowpass_hz", r"LP|low[ -]?pass"), ("notch_hz", "notch")]:
        match = re.search(rf"\b(?:{label})\s*[:=]?\s*([^\s;]+)", value, flags=re.IGNORECASE)
        token = re.sub("Hz$", "", match.group(1), flags=re.IGNORECASE) if match else None
        parsed = _finite(token)
        result[field] = parsed if parsed is not None and parsed >= 0 else None
    return result


def select_eeg_channels(
    names: list[str], types: list[str], config: dict[str, Any] | None = None,
    marked_bads: list[str] | tuple[str, ...] = (),
) -> list[str]:
    """Shared header/analysis channel selection, preserving configured order.

    Explicit eeg_channels overrides auxiliary-prefix/type inference. Both explicit
    and inferred selections exclude configured bad_channels and existing bad marks.
    """
    settings = {**DEFAULT_CONFIG, **(config or {})}
    if len(names) != len(types) or len(names) != len(set(names)):
        raise ValueError("Channel names must be unique and match the channel-type list")
    for key in ("bad_channels", "eeg_channels"):
        selected = settings[key]
        if key == "eeg_channels" and selected is None:
            continue
        if not isinstance(selected, list) or not all(isinstance(name, str) for name in selected):
            raise ValueError(f"{key} must be a list of exact channel names")
        if len(selected) != len(set(selected)):
            raise ValueError(f"Duplicate channel names in {key}")
        if missing := set(selected) - set(names):
            raise ValueError(f"Unknown channels in {key}: {sorted(missing)}")
    if missing := set(marked_bads) - set(names):
        raise ValueError(f"Unknown marked bad channels: {sorted(missing)}")
    if settings["reference"] not in ("average", "none", None):
        raise ValueError("reference must be 'average' or 'none'")
    requested = settings["eeg_channels"]
    if requested is None:
        # EDF readers commonly label every signal EEG. An explicit selection is
        # preferred after header review, especially for unfamiliar auxiliary names.
        auxiliary = ("EOG", "ECG", "EKG", "EMG", "RESP", "PULSE", "STATUS", "STIM", "TRIGGER", "PHOTIC")
        requested = [name for name, kind in zip(names, types) if kind == "eeg" and not name.strip().upper().startswith(auxiliary)]
    excluded = set(settings["bad_channels"]) | set(marked_bads)
    channels = [name for name in requested if name not in excluded]
    if not channels or (settings["reference"] == "average" and len(channels) < 2):
        raise ValueError("Select usable EEG channels; average reference requires at least two")
    return channels


def inspect_edf(path: str | Path) -> dict[str, Any]:
    """Read an EDF header without disclosing patient/date fields or loading signals."""
    path = Path(path)
    raw = mne.io.read_raw_edf(path, preload=False, verbose="ERROR")
    # MNE currently exposes original EDF physical units only through _orig_units.
    units = {name: str(unit) for name, unit in getattr(raw, "_orig_units", {}).items()}
    # MNE can substitute 0/Nyquist when the hardware-prefilter field says NaN.
    # Retain the actual prefilter strings and per-signal rates to expose that.
    with path.open("rb") as stream:
        fixed = stream.read(256)
        n_signals = int(fixed[252:256])
        record_seconds = float(fixed[244:252])
        label_bytes = stream.read(16 * n_signals)
        stream.seek(256 + 136 * n_signals)
        prefilter_bytes = stream.read(80 * n_signals)
        samples_bytes = stream.read(8 * n_signals)
    prefilters = [prefilter_bytes[i * 80 : (i + 1) * 80].decode("latin-1").strip() for i in range(n_signals)]
    signal_labels = [label_bytes[i * 16 : (i + 1) * 16].decode("latin-1").strip() for i in range(n_signals)]
    native_rates = [int(samples_bytes[i * 8 : (i + 1) * 8]) / record_seconds for i in range(n_signals)]
    warnings = []
    if not units:
        warnings.append("Original physical units unavailable; verify EDF calibration before analysis.")
    if any(unit not in {"µV", "μV", "uV", "mV", "V", "nV"} for unit in units.values()):
        warnings.append("Some physical units are unrecognized/non-voltage; verify channel types and calibration.")
    acquisition_filters = {
        name: _prefilter_fields(value)
        for name, value in zip(signal_labels, prefilters)
        if name.casefold() not in {"edf annotations", "bdf annotations"}
    }
    unknown_prefilter = any(
        values["highpass_hz"] is None or values["lowpass_hz"] is None
        for values in acquisition_filters.values()
    )
    if unknown_prefilter:
        warnings.append("Some acquisition high/low-pass fields are unknown or nonfinite; verify hardware bandwidth before interpreting gamma.")
    result = {
        "sha256": _sha256(path),
        "file_bytes": path.stat().st_size,
        "n_channels": len(raw.ch_names),
        "channel_names": raw.ch_names,
        "channel_types": raw.get_channel_types(),
        "marked_bad_channels": list(raw.info["bads"]),
        "sfreq_hz": float(raw.info["sfreq"]),
        "n_samples": int(raw.n_times),
        "duration_seconds": float(raw.n_times / raw.info["sfreq"]),
        "physical_units": units,
        "mne_data_units": "V for voltage channels",
        "reader_highpass_hz": _finite(raw.info.get("highpass")),
        "reader_lowpass_hz": _finite(raw.info.get("lowpass")),
        "edf_prefilter_strings": prefilters,
        "edf_signal_labels": signal_labels,
        "edf_native_sampling_rates_hz": native_rates,
        "acquisition_filters_by_channel": acquisition_filters,
        "acquisition_prefilter_unknown": unknown_prefilter,
        "annotation_count": len(raw.annotations),
        "warnings": warnings,
    }
    raw.close()
    return result


def _settings(config: dict[str, Any] | None, sfreq: float) -> dict[str, Any]:
    supplied = config or {}
    unknown = set(supplied) - set(DEFAULT_CONFIG)
    if unknown:
        raise ValueError(f"Unknown signal configuration keys: {sorted(unknown)}")
    settings = {**DEFAULT_CONFIG, **supplied}
    numeric = ["highpass_hz", "lowpass_hz", "epoch_seconds", "reject_uv", "flat_uv", "trim_seconds"]
    for key in numeric:
        if not np.isfinite(settings[key]):
            raise ValueError(f"{key} must be finite")
    if not 0 < settings["highpass_hz"] <= 1:
        raise ValueError("highpass_hz must be >0 and ≤1 Hz to support the defined 1–80 Hz features")
    if not 80 <= settings["lowpass_hz"] < sfreq / 2:
        raise ValueError("Complete gamma features require lowpass_hz ≥80 and <Nyquist; sampling must exceed 160 Hz")
    if settings["line_frequency_hz"] not in (None, 50, 60):
        raise ValueError("line_frequency_hz must be explicitly 50, 60, or null; it is never guessed")
    if settings["epoch_seconds"] < 2:
        raise ValueError("epoch_seconds must be ≥2 for adequate 40 Hz frequency resolution")
    if settings["trim_seconds"] < 0:
        raise ValueError("trim_seconds must be nonnegative")
    if not 0 <= settings["flat_uv"] < settings["reject_uv"]:
        raise ValueError("Require 0 ≤ flat_uv < reject_uv")
    if settings["reference"] not in ("average", "none", None):
        raise ValueError("reference must be 'average' or 'none'")
    if not isinstance(settings["bad_channels"], list):
        raise ValueError("bad_channels must be a list of exact channel names")
    if settings["eeg_channels"] is not None and not isinstance(settings["eeg_channels"], list):
        raise ValueError("eeg_channels must be null or a list of exact channel names")
    return settings


def _line_exclusions(settings: dict[str, Any]) -> list[tuple[float, float]]:
    frequency = settings["line_frequency_hz"]
    if frequency is None:
        return []
    return [(float(f - 2), float(f + 2)) for f in np.arange(frequency, 81, frequency)]


def _band_integral(
    frequencies: np.ndarray,
    psd: np.ndarray,
    low: float,
    high: float,
    exclusions: list[tuple[float, float]] | None = None,
) -> float:
    """Integrate separate retained intervals, never bridging an excluded line band."""
    if low < frequencies[0] or high > frequencies[-1] or high <= low:
        return float("nan")
    intervals = [(low, high)]
    for left, right in exclusions or []:
        retained = []
        for start, end in intervals:
            if right <= start or left >= end:
                retained.append((start, end))
            else:
                if start < left:
                    retained.append((start, left))
                if right < end:
                    retained.append((right, end))
        intervals = retained
    power = 0.0
    for start, end in intervals:
        interior = frequencies[(frequencies > start) & (frequencies < end)]
        grid = np.r_[start, interior, end]
        values = np.interp(grid, frequencies, psd)
        power += float(trapezoid(values, grid))
    return power


def _channel_features(
    data_uv: np.ndarray, sfreq: float, frequencies: np.ndarray, psd: np.ndarray,
    exclusions: list[tuple[float, float]],
) -> dict[str, float]:
    total = _band_integral(frequencies, psd, 1.0, 80.0, exclusions)
    values: dict[str, float] = {"total_power_uv2": total}
    for name, (low, high) in BANDS.items():
        power = _band_integral(frequencies, psd, low, high, exclusions)
        values[f"{name}_power_uv2"] = power
        values[f"{name}_relative_power"] = power / total if total > 0 else np.nan
        values[f"{name}_log10_power_uv2"] = np.log10(power) if power > 0 else np.nan
    center_density = values["gamma_40_power_uv2"] / 4.0
    # 33–37 and 43–47 Hz flank densities leave a gap around the center band.
    flank_density = (
        _band_integral(frequencies, psd, 33, 37, exclusions)
        + _band_integral(frequencies, psd, 43, 47, exclusions)
    ) / 8.0
    values["gamma_40_snr_db"] = (
        10 * np.log10(center_density / flank_density)
        if center_density > 0 and flank_density > 0 else np.nan
    )
    search = (frequencies >= 35) & (frequencies <= 45)
    values["gamma_40_peak_hz"] = float(frequencies[search][np.argmax(psd[search])])
    derivative = np.diff(data_uv) * sfreq
    second = np.diff(derivative) * sfreq
    variance = float(np.var(data_uv))
    derivative_variance = float(np.var(derivative))
    mobility = np.sqrt(derivative_variance / variance) if variance > 0 else np.nan
    complexity = (
        np.sqrt(np.var(second) / derivative_variance) / mobility
        if derivative_variance > 0 and mobility > 0 else np.nan
    )
    values.update({
        "rms_uv": float(np.sqrt(np.mean(data_uv**2))),
        "std_uv": float(np.std(data_uv, ddof=0)),
        "peak_to_peak_uv": float(np.ptp(data_uv)),
        "line_length_uv_per_s": float(np.sum(np.abs(np.diff(data_uv))) / ((len(data_uv) - 1) / sfreq)),
        "hjorth_activity_uv2": variance,
        "hjorth_mobility_per_s": float(mobility),
        "hjorth_complexity": float(complexity),
    })
    return values


def _plot_outputs(
    out: Path, raw_uv: np.ndarray, channel_names: list[str], sfreq: float,
    frequencies: np.ndarray | None, psds: np.ndarray | None,
    epoch_qc: list[dict[str, Any]], settings: dict[str, Any],
) -> None:
    count = min(8, len(channel_names))
    samples = min(raw_uv.shape[1], int(10 * sfreq))
    worst = np.argsort(np.nan_to_num(np.ptp(raw_uv, axis=1), nan=np.inf))[::-1]
    shown = list(range(min(4, count)))
    shown += [int(i) for i in worst if i not in shown][: count - len(shown)]
    fig, axes = plt.subplots(count, 1, figsize=(11, max(3, count * 1.1)), sharex=True, squeeze=False)
    for i, ax in zip(shown, axes[:, 0]):
        ax.plot(np.arange(samples) / sfreq, raw_uv[i, :samples], lw=0.6)
        ax.set_ylabel(f"{channel_names[i]}\nµV", rotation=0, labelpad=25, fontsize=8)
    axes[-1, 0].set_xlabel("Seconds from requested segment start (original reference)")
    axes[0, 0].set_title("Original signal: first 10 seconds; includes channels with largest raw range")
    fig.tight_layout()
    fig.savefig(out / "raw_trace.png", dpi=150)
    plt.close(fig)
    raw_frequencies, raw_psds = signal.welch(raw_uv, fs=sfreq, window="hann", nperseg=int(round(2 * sfreq)), noverlap=int(round(sfreq)), axis=-1)
    pd.DataFrame([
        {"channel": channel, "frequency_hz": float(f), "power_uv2_per_hz": float(power)}
        for channel, spectrum in zip(channel_names, raw_psds)
        for f, power in zip(raw_frequencies, spectrum) if 1 <= f <= 100
    ]).to_csv(out / "raw_psd.csv", index=False)
    fig, ax = plt.subplots(figsize=(10, 5))
    valid = (raw_frequencies >= 1) & (raw_frequencies <= 100)
    for i in shown:
        ax.semilogy(raw_frequencies[valid], np.maximum(raw_psds[i, valid], np.finfo(float).tiny), lw=0.9, label=channel_names[i])
    ax.axvline(40, color="red", ls="--", lw=1)
    ax.set(xlabel="Frequency (Hz)", ylabel="Raw PSD (µV²/Hz)", title="Raw whole-segment PSD, original reference; includes artifacts")
    ax.legend(fontsize=8, ncol=4)
    fig.tight_layout()
    fig.savefig(out / "raw_psd.png", dpi=150)
    plt.close(fig)
    if frequencies is not None and psds is not None:
        fig, ax = plt.subplots(figsize=(10, 5))
        valid = (frequencies >= 1) & (frequencies <= 80)
        for name, psd in zip(channel_names, psds):
            ax.semilogy(frequencies[valid], np.maximum(psd[valid], np.finfo(float).tiny), alpha=0.45, lw=0.8, label=name)
        ax.axvspan(30, 45, color="orange", alpha=0.12, label="Low gamma")
        ax.axvspan(55, 80, color="purple", alpha=0.08, label="High gamma")
        ax.axvline(40, color="red", ls="--", lw=1, label="40 Hz")
        for left, right in _line_exclusions(settings):
            ax.axvspan(left, right, color="gray", alpha=0.35)
        ax.set(xlabel="Frequency (Hz)", ylabel="Mean accepted-epoch PSD (µV²/Hz)", title="PSD after preprocessing; shaded gray bands excluded from power integrals")
        if len(channel_names) <= 8:
            ax.legend(fontsize=7, ncol=3)
        fig.tight_layout()
        fig.savefig(out / "psd.png", dpi=150)
        plt.close(fig)
    fig, ax = plt.subplots(figsize=(10, 3))
    starts = [row["start_s"] for row in epoch_qc]
    amplitudes = [row["raw_max_peak_to_peak_uv"] or 0 for row in epoch_qc]
    colors = ["#cc4b4b" if row["reasons"] else "#2b8c69" for row in epoch_qc]
    ax.bar(starts, amplitudes, width=settings["epoch_seconds"] * 0.9, color=colors)
    ax.axhline(settings["reject_uv"], color="gray", ls="--", label="Amplitude threshold")
    ax.set(xlabel="Epoch start in original recording (s)", ylabel="Max raw peak-to-peak (µV)", title="Epoch QC: green retained, red rejected (see qc.json for reasons)")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out / "epoch_rejection.png", dpi=150)
    plt.close(fig)


def analyze_edf(
    path: str | Path,
    output_dir: str | Path,
    config: dict[str, Any] | None = None,
    start_s: float = 0.0,
    stop_s: float | None = None,
) -> pd.DataFrame:
    """Analyze a half-open interval [start_s, stop_s); write QC and feature outputs.

    Boundary trimming is explicit in configuration and logged in qc.json. No
    automatic ICA, resampling, channel interpolation, or paired inference occurs.
    """
    header = inspect_edf(path)
    raw = mne.io.read_raw_edf(path, preload=True, verbose="ERROR")
    try:
        return _analyze_raw(raw, Path(output_dir), config, start_s, stop_s, header)
    finally:
        raw.close()


def _analyze_raw(
    raw: mne.io.BaseRaw, out: Path, config: dict[str, Any] | None,
    start_s: float = 0.0, stop_s: float | None = None, header: dict[str, Any] | None = None,
) -> pd.DataFrame:
    """Shared implementation, also exercised with calibrated synthetic RawArray data."""
    sfreq = float(raw.info["sfreq"])
    settings = _settings(config, sfreq)
    duration = raw.n_times / sfreq
    stop = duration if stop_s is None else float(stop_s)
    if not np.isfinite(start_s) or not np.isfinite(stop) or not 0 <= start_s < stop <= duration:
        raise ValueError(f"Require 0 ≤ start_s < stop_s ≤ duration ({duration:g} s)")
    channels = select_eeg_channels(raw.ch_names, raw.get_channel_types(), settings, raw.info["bads"])
    if header:
        native_rates = dict(zip(header["edf_signal_labels"], header["edf_native_sampling_rates_hz"]))
        if any(name in native_rates and not np.isclose(native_rates[name], sfreq) for name in channels):
            raise ValueError("Selected EEG channels have mixed native sampling rates; review/resample explicitly before analysis")
    orig_units = getattr(raw, "_orig_units", {})
    invalid_units = {name: orig_units[name] for name in channels if name in orig_units and orig_units[name] not in {"µV", "μV", "uV", "mV", "V", "nV"}}
    if invalid_units:
        raise ValueError(f"Selected EEG channels have unrecognized physical units: {invalid_units}")
    start_sample, stop_sample = int(round(start_s * sfreq)), int(round(stop * sfreq))
    working = raw.copy().pick(channels).crop(tmin=start_sample / sfreq, tmax=(stop_sample - 1) / sfreq).load_data()
    working.set_channel_types({name: "eeg" for name in channels}, verbose="ERROR")
    raw_uv = working.get_data() * 1e6
    filtered = working.copy()
    if settings["reference"] == "average":
        filtered.set_eeg_reference("average", projection=False, verbose="ERROR")
    filtered.filter(settings["highpass_hz"], settings["lowpass_hz"], method="iir", iir_params={"order": 4, "ftype": "butter"}, phase="zero", verbose="ERROR")
    if settings["line_frequency_hz"] is not None:
        for center in np.arange(settings["line_frequency_hz"], min(settings["lowpass_hz"], sfreq / 2), settings["line_frequency_hz"]):
            filtered.notch_filter([center], notch_widths=2.0, method="iir", iir_params={"order": 2, "ftype": "butter"}, phase="zero", verbose="ERROR")
    data_uv = filtered.get_data() * 1e6
    epoch_samples = int(round(settings["epoch_seconds"] * sfreq))
    trim_samples = int(round(settings["trim_seconds"] * sfreq))
    n_epochs = int((filtered.n_times - 2 * trim_samples) // epoch_samples)
    if n_epochs < 1:
        raise ValueError("Requested interval is too short after boundary trimming for one complete epoch")
    starts = trim_samples + np.arange(n_epochs) * epoch_samples
    events = np.column_stack((starts + filtered.first_samp, np.zeros(n_epochs, int), np.ones(n_epochs, int)))
    annotation_epochs = mne.Epochs(filtered, events, event_id=1, tmin=0, tmax=(epoch_samples - 1) / sfreq, baseline=None, preload=True, reject_by_annotation=True, proj=False, verbose="ERROR")
    epoch_qc: list[dict[str, Any]] = []
    kept = []
    rows = []
    spectral_rows = []
    spectra = []
    raw_epoch_ranges = []
    filtered_epoch_ranges = []
    frequencies = None
    for index, start in enumerate(starts):
        original = raw_uv[:, start : start + epoch_samples]
        epoch = data_uv[:, start : start + epoch_samples]
        raw_p2p = np.ptp(original, axis=1)
        filtered_p2p = np.ptp(epoch, axis=1)
        raw_epoch_ranges.append(raw_p2p)
        filtered_epoch_ranges.append(filtered_p2p)
        reasons = list(annotation_epochs.drop_log[index])
        nonfinite = not np.isfinite(original).all() or not np.isfinite(epoch).all()
        if nonfinite:
            reasons.append("nonfinite_signal")
        high = np.flatnonzero((raw_p2p > settings["reject_uv"]) | (filtered_p2p > settings["reject_uv"]))
        flat = np.flatnonzero((raw_p2p < settings["flat_uv"]) | (filtered_p2p < settings["flat_uv"]))
        reasons += [f"amplitude:{channels[i]}" for i in high]
        reasons += [f"flat:{channels[i]}" for i in flat]
        epoch_start = float((start_sample + start) / sfreq)
        epoch_qc.append({"epoch": index, "start_s": epoch_start, "reasons": reasons, "raw_max_peak_to_peak_uv": _finite(np.max(raw_p2p)), "filtered_max_peak_to_peak_uv": _finite(np.max(filtered_p2p))})
        if reasons:
            continue
        kept.append(index)
        frequencies, epoch_psd = signal.welch(epoch, fs=sfreq, window="hann", nperseg=int(round(2 * sfreq)), noverlap=int(round(sfreq)), detrend="constant", scaling="density", axis=-1)
        spectra.append(epoch_psd)
        for channel, values, spectrum in zip(channels, epoch, epoch_psd):
            features = _channel_features(values, sfreq, frequencies, spectrum, _line_exclusions(settings))
            rows.extend({"epoch": index, "start_s": epoch_start, "channel": channel, "feature": feature, "value": float(value)} for feature, value in features.items())
    out.mkdir(parents=True, exist_ok=True)
    raw_ranges = np.array(raw_epoch_ranges)
    filtered_ranges = np.array(filtered_epoch_ranges)
    pd.DataFrame({
        "channel": channels,
        "raw_epoch_p2p_median_uv": np.median(raw_ranges, axis=0),
        "raw_epoch_p2p_max_uv": np.max(raw_ranges, axis=0),
        "filtered_epoch_p2p_median_uv": np.median(filtered_ranges, axis=0),
        "filtered_epoch_p2p_max_uv": np.max(filtered_ranges, axis=0),
        "n_amplitude_epochs": np.sum((raw_ranges > settings["reject_uv"]) | (filtered_ranges > settings["reject_uv"]), axis=0),
        "n_flat_epochs": np.sum((raw_ranges < settings["flat_uv"]) | (filtered_ranges < settings["flat_uv"]), axis=0),
    }).to_csv(out / "channel_qc.csv", index=False)
    warnings = list((header or {}).get("warnings", []))
    warnings += ["Scalp gamma may contain muscle/movement contamination; amplitude QC alone is insufficient.", "Confirm hardware acquisition filters; sampling rate alone does not establish usable gamma bandwidth."]
    if settings["line_frequency_hz"] is None:
        warnings.append("Line frequency is unconfirmed: no notch or line-band exclusion applied; confirm 50/60 Hz before inference.")
    if len(kept) < 10:
        warnings.append("Fewer than 10 retained epochs: inspect duration and stability before comparing recordings.")
    qc = {
        "header": header or {}, "config": settings, "sfreq_hz": sfreq, "channels": channels,
        "excluded_channels": [name for name in raw.ch_names if name not in channels],
        "requested_interval_s": [float(start_s), stop],
        "actual_interval_s": [start_sample / sfreq, stop_sample / sfreq],
        "boundary_trim_s_each_end": trim_samples / sfreq,
        "unused_tail_seconds_after_trim": (filtered.n_times - 2 * trim_samples - n_epochs * epoch_samples) / sfreq,
        "epoch_seconds_actual": epoch_samples / sfreq,
        "n_epochs_total": n_epochs, "n_epochs_accepted": len(kept),
        "n_epochs_rejected": n_epochs - len(kept),
        "accepted_duration_seconds": len(kept) * epoch_samples / sfreq,
        "rejected_fraction": (n_epochs - len(kept)) / n_epochs,
        "line_excluded_intervals_hz": _line_exclusions(settings),
        "feature_aggregation": "median over accepted epochs per channel; nonfinite feature values omitted",
        "spectral_estimator": "Welch, 2 s Hann windows, 50% overlap within longer epochs; 0.5 Hz grid",
        "preprocessing": "zero-phase Butterworth bandpass order 4; optional notch order 2 ±1 Hz; no ICA/resampling/interpolation",
        "epochs": epoch_qc, "warnings": warnings,
    }
    (out / "qc.json").write_text(json.dumps(qc, indent=2, allow_nan=False) + "\n")
    epoch_table = pd.DataFrame(rows, columns=["epoch", "start_s", "channel", "feature", "value"])
    epoch_table.to_csv(out / "epoch_features.csv", index=False)
    if not kept:
        (out / "psd.png").unlink(missing_ok=True)
        pd.DataFrame(columns=["channel", "feature", "value", "n_epochs"]).to_csv(out / "features.csv", index=False)
        pd.DataFrame(columns=["channel", "frequency_hz", "power_uv2_per_hz"]).to_csv(out / "psd.csv", index=False)
        _plot_outputs(out, raw_uv, channels, sfreq, None, None, epoch_qc, settings)
        raise ValueError(f"No usable epochs remain; review {out / 'qc.json'} and configure bad channels or thresholds after visual review")
    summary = epoch_table.groupby(["channel", "feature"], sort=False)["value"].agg(value="median", n_epochs="count").reset_index()
    summary.to_csv(out / "features.csv", index=False)
    mean_psd = np.mean(spectra, axis=0)
    for channel, spectrum in zip(channels, mean_psd):
        spectral_rows.extend({"channel": channel, "frequency_hz": float(f), "power_uv2_per_hz": float(power)} for f, power in zip(frequencies, spectrum) if 1 <= f <= 80)
    pd.DataFrame(spectral_rows).to_csv(out / "psd.csv", index=False)
    _plot_outputs(out, raw_uv, channels, sfreq, frequencies, mean_psd, epoch_qc, settings)
    return summary
