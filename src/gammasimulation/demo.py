"""Synthetic integration demonstration, unrelated to any participant's results."""
from pathlib import Path
import numpy as np
import pandas as pd
import mne
from .pipeline import prepare_output, run_manifest


def create_demo(output_dir):
    out = prepare_output(output_dir)
    data = out / 'synthetic_data'
    data.mkdir()
    rng = np.random.default_rng(20260918)
    t = np.arange(20 * 250) / 250
    rows = []
    for i in range(4):
        for phase in ['pre', 'post']:
            amplitude = 5 + i * 0.3 + (2 + 0.4 * i if phase == 'post' else 0)
            waves = np.array([amplitude * np.sin(2 * np.pi * 40 * t + shift)
                              + 4 * np.sin(2 * np.pi * 10 * t + shift)
                              + rng.normal(0, 1, len(t)) for shift in [0, 1.5, 3, 4.5]])
            raw = mne.io.RawArray(waves * 1e-6,
                mne.create_info(['P3', 'P4', 'O1', 'O2'], 250, 'eeg'), verbose='ERROR')
            name = f'SYNTHETIC_{i}_{phase}.edf'
            mne.export.export_raw(data / name, raw, fmt='edf', overwrite=False, verbose='ERROR')
            rows.append(dict(subject=f'SYNTHETIC_{i}', session='pair01', condition='synthetic_rest',
                             state='synthetic', phase=phase, path=name, start_s=0, stop_s=20,
                             ica_policy='synthetic_no_ica', approved=True))
    manifest = out / 'synthetic_manifest.csv'
    pd.DataFrame(rows).to_csv(manifest, index=False)
    return run_manifest(manifest, data, out / 'results', config={'line_frequency_hz': 50})
