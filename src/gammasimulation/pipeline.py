"""Reviewed manifest execution and reproducible local result bundles."""
from __future__ import annotations

import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from .metadata import load_manifest
from .signals import analyze_edf, inspect_edf, DEFAULT_CONFIG, select_eeg_channels
from .statistics import paired_comparisons


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def prepare_output(path):
    out = Path(path)
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"Output directory must be new or empty: {out}")
    out.mkdir(parents=True, exist_ok=True)
    return out


def provenance(config, files):
    return {
        'config': {**DEFAULT_CONFIG, **(config or {})},
        'python': platform.python_version(),
        'packages': {name: version(name) for name in
                     ['gammasimulation', 'mne', 'numpy', 'scipy', 'pandas', 'openpyxl', 'matplotlib']},
        'inputs': [{'filename': Path(p).name, 'sha256': sha256(p)} for p in files],
        'aggregation': 'Median per epoch feature, then equal-weight paired sessions within subject',
        'interpretation': 'Exploratory pre/post associations; epochs and sessions are not participants',
    }


def plot_paired(subjects, out):
    targets = ['gamma_40_log10_power_uv2', 'gamma_low_log10_power_uv2']
    for feature in targets:
        data = subjects[subjects.feature == feature]
        for i, (keys, group) in enumerate(data.groupby(['condition', 'state'])):
            # Each line is one subject and one channel, not an independent test.
            fig, ax = plt.subplots(figsize=(7, 5))
            for _, row in group.iterrows():
                ax.plot([0, 1], [row.pre, row.post], marker='o', alpha=0.4, lw=0.8)
            ax.set(xticks=[0, 1], xticklabels=['Pre', 'Post'], ylabel='log10 power (µV²)',
                   title=f'{keys[0]} / {keys[1]}: {feature}\nOne line per subject/channel; descriptive display')
            fig.tight_layout()
            fig.savefig(out / f'paired_{feature}_{i:02d}.png', dpi=150)
            plt.close(fig)


def run_manifest(manifest_path, data_root, output_dir, config=None):
    manifest = load_manifest(manifest_path, data_root)
    config = config or {}
    # Reference and feature comparisons require identical channel sets/rates.
    headers = {p: inspect_edf(p) for p in manifest.path.unique()}
    pair_key = ['subject', 'session', 'condition', 'state']
    for _, group in manifest.groupby(pair_key):
        chosen = []
        rates = []
        for row in group.itertuples():
            info = headers[row.path]
            channels = sorted(select_eeg_channels(
                info['channel_names'], info['channel_types'], config,
                info.get('marked_bad_channels', [])))
            chosen.append(channels)
            rates.append(info['sfreq_hz'])
            if row.stop_s > info['duration_seconds'] + 1e-8:
                raise ValueError(f'Segment exceeds EDF duration: {row.filename}')
        if chosen[0] != chosen[1] or rates[0] != rates[1]:
            raise ValueError('Paired recordings need matched channel/reference sets and sampling rates')
    out = prepare_output(output_dir)
    manifest.to_csv(out / 'manifest_used.csv', index=False)
    (out / 'provenance.json').write_text(json.dumps(
        provenance(config, [manifest_path, *manifest.path.unique()]), indent=2), encoding='utf-8')
    tables = []
    for number, row in enumerate(manifest.itertuples()):
        # Numeric folder avoids injecting participant identifiers into output paths.
        folder = out / 'recordings' / f'{number:04d}'
        table = analyze_edf(row.path, folder, config=config, start_s=row.start_s, stop_s=row.stop_s)
        for field in [*pair_key, 'phase', 'record_id']:
            table[field] = getattr(row, field)
        tables.append(table)
    features = pd.concat(tables, ignore_index=True)
    features.to_csv(out / 'recording_features.csv', index=False)
    pairs, subjects, results = paired_comparisons(features)
    pairs.to_csv(out / 'session_pairs.csv', index=False)
    subjects.to_csv(out / 'subject_pairs.csv', index=False)
    results.to_csv(out / 'paired_statistics.csv', index=False)
    plot_paired(subjects, out)
    summary = {
        'recording_segments': len(manifest), 'subjects': int(manifest.subject.nunique()),
        'comparisons': len(results), 'status': 'complete',
        'population_inference_available': bool((results.n_subjects >= 2).any()),
        'notes': ['No automated ICA or acquisition-filter verification.',
                  'Review signal QC before interpreting any result.',
                  'Inferential tests use independent subjects after averaging matched repeats.'],
    }
    (out / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    return results
