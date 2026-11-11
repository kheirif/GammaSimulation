# GammaSimulation

A Python research starter for EEG recorded before and after audiovisual stimulation. It reads EDFs, extracts workbook metadata without modifying it, validates explicitly reviewed pre/post segments, runs conservative EEG QC, computes gamma and other features, and compares independent participants. See the [concrete analysis plan](docs/analysis_plan.md) for scientific decisions and remaining protocol questions.

**Current data status:** the supplied sample has 32 channels, 250 Hz sampling, and 428 seconds of data. The workbook lists 11 EDF filenames. Only one post recording was provided, so no observed pre/post effect can yet be calculated. The sample filename differs from the workbook's cleaned-looking filename; no alias is assumed. The inventory also identifies a conflicting control description and an orphan row. Existing behavioral statistics in Sheet2 are kept separate from the EEG analysis.

## Install and verify

Python 3.11 or later:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
python -m pip install -e '.[dev]'
python -m pytest -q
gammasim demo --out results/synthetic_demo
```

The demo creates synthetic EDFs with an intentionally larger 40 Hz component after a simulated intervention. It exercises the entire workflow and is **not an analysis of the supplied EEG**. Install without `[dev]` for ordinary analysis; the demo additionally needs `edfio`. CI runs the synthetic tests on Python 3.11 and 3.13. `requirements-tested.txt` records the exact environment used for local verification; the compatible dependency ranges live in `pyproject.toml`.

## Data layout and preservation

```text
GammaSimulation/
  src/gammasimulation/       # metadata, signals, statistics, pipeline, CLI
  tests/                    # synthetic signals and validation cases
  config/default.json       # provisional signal/QC settings
  examples/manifest.csv     # unapproved illustrative rows; not real timings
  docs/analysis_plan.md
  data/                     # local only; create these folders
    raw/                    # original EDFs, unchanged
    metadata/               # original .xlsm + separately reviewed CSV manifest
  results/                  # local only; one fresh output folder per run
```

Original EDFs, Excel workbooks, the entire `data/` folder and derived `results/` are ignored by Git. Do not force-add them. Retain institutional storage/access controls and pseudonymous IDs in your own data directory. Original EDFs may contain identifying header information. The header-inspection command omits patient and recording-date fields. Local manifest/result files can still contain sensitive filenames and paths.

The workbook parser opens read-only and never saves or executes it. The inventory command compares its SHA-256 before and after parsing; exported inventories are new CSVs. Preserve the original `.xlsm` bytes even if no VBA project is present in this particular file. Macro preservation does not require converting or resaving the file.

## Inspect the supplied material

After placing the original attachments under `data/`:

```bash
gammasim inspect data/raw/FK_post01.edf --out results/sample_header.json
gammasim inventory --workbook 'data/metadata/Farshad_EEG_Files list.xlsm' \
  --data-root data/raw --out results/inventory
gammasim qc data/raw/FK_post01.edf --config config/default.json \
  --out results/sample_qc
```

`inventory` exports records, source sheet/row provenance, issues, candidate pairs, exact-filename availability counts, unlisted EDF names, and workbook checksum. Candidate pairs are review hints only. `qc` analyzes an unlabeled interval (the whole recording by default), without claiming that it is MW, FA, or stimulation. A failed quality gate produces `qc.json` and diagnostic plots with an error exit; it does not lower thresholds to manufacture usable data. Choose a new/empty output folder for each command to avoid stale or overwritten results.

## Review and pair segments

Copy `examples/manifest.csv` to `data/metadata/reviewed_manifest.csv` and replace every illustrative value using the recording protocol. Keep `approved=false` until reviewed. The example's 0–180/180–360 boundaries are **illustrations only**; the 428-second sample has no task annotations, so those boundaries are not established.

| Required field | Meaning |
| --- | --- |
| `subject` | Independent participant ID, never an epoch/run ID |
| `session` | Shared identifier for one matched pre/post run pair |
| `condition` | Matched recording condition, e.g. eyes_closed or audiovisual_stimulation |
| `state` | Verified task block, e.g. MW or FA once defined |
| `phase` | `pre` or `post` |
| `path` | Literal EDF path relative to `--data-root` (or explicit absolute path) |
| `start_s`, `stop_s` | Explicit bounds in seconds; stop is exclusive |
| `ica_policy` | Known, matching prior processing policy for both visits |
| `approved` | Explicit true/false review decision |

The loader accepts only approved rows and rejects incomplete/duplicate pairs, mismatched prior ICA policies, reused overlapping intervals, unequal requested durations, or missing literal file paths. It never strips `c` suffixes to infer equivalence. Record any confirmed filename alias and its rationale in additional manifest columns or review notes. Rows not approved are excluded; a manifest with no approved pairs is rejected.

```bash
gammasim run --manifest data/metadata/reviewed_manifest.csv \
  --data-root data/raw --config config/default.json --out results/run_001
```

Before running, confirm mains frequency (50 or 60 Hz) and set `line_frequency_hz` in a copied configuration. The default `null` performs no notch and reports that mains frequency is unconfirmed. It is intended for initial inspection. Do not notch 40 Hz. Record bad channels in `bad_channels` and, where needed, an explicit `eeg_channels` list. Use the same accepted reference/channel set at both visits; the paired workflow rejects mismatched sets or sampling rates. Standard EDF labels are provisionally treated as EEG by MNE; explicitly select EEG channels for other acquisition systems. Do not equate ADC sampling rate with verified hardware bandwidth.

## Implemented signal analysis

- MNE EDF reading with calibrated units; volt data are explicitly converted to microvolts for features. Inspection separates actual EDF prefilter strings from MNE reader defaults.
- Provisional average reference, 1–80 Hz filtering, optional 50/60 Hz notch, no downsampling or automatic ICA. A two-second margin is removed from each end of the requested segment; nonoverlapping two-second epochs follow. The configuration and accepted/rejected duration are recorded.
- Whole-epoch rejection for raw/filtered peak-to-peak amplitude above 150 µV, raw/filtered flatness below 0.5 µV, nonfinite samples, and BAD annotations. These starting thresholds require review. Excluding a bad channel changes the reference and must be justified consistently across pairs.
- Hann-window Welch PSD with a two-second segment and 0.5 Hz resolution. Per-epoch features are summarized by median per channel. The saved overview PSD is the mean of accepted epoch PSDs, so integrating its plot will not generally equal the median band feature.
- Absolute µV², log10 absolute, and relative power for delta 1–4, theta 4–8, alpha 8–13, beta 13–30, low gamma 30–45, high gamma 55–80, broad gamma 30–80, and target band 38–42 Hz. Relative power uses the 1–80 Hz denominator. Configured mains bands ±2 Hz are excluded from numerator and denominator integration without bridging the omitted interval. Bands overlap at boundaries and gamma subsets overlap; do not sum all feature bands as a partition.
- 40 Hz local SNR: `10*log10(mean PSD 38–42 / mean PSD in 33–37 and 43–47)`. A 35–45 Hz peak location is exploratory; it does not establish a significant oscillatory peak or entrainment.
- RMS, standard deviation, peak-to-peak, line length (µV/s), and Hjorth activity (µV²), mobility (1/s), and complexity. Log power is calculated per epoch before median aggregation.

The full 1–80 Hz feature set requires Nyquist above 80 Hz and appropriate configured passband. Low-bandwidth data fail explicitly. Unknown hardware filters, muscle contamination, electrode noise, and prior ICA require review; software cannot recover gamma removed by previous processing. No automatic muscle/ocular ICA, aperiodic decomposition, source localization, or stimulus phase-locking is included.

## Statistics and outputs

Paired session differences are **post minus pre**. Complete matched repeats receive equal weight within each participant. Tests use participant count, not the number of recordings, channels, or epochs. One participant yields descriptive differences and unavailable p-values. For at least two independent participants, the starter computes a paired t test, 95% t interval, Cohen's dz, and two-sided Wilcoxon sensitivity test. Two participants are a computational minimum, not adequate evidence by themselves. Constant differences leave t inference undefined; missing feature values exclude the whole affected session pair and are counted.

Benjamini–Hochberg correction covers all generated channel × feature × condition × state contrasts in the run, separately for the t-test and Wilcoxon families. The current channel-level exploration does not implement the plan's future locked ROI primary test. Agree on the primary contrast/ROI before confirmatory analysis. Uncontrolled pre/post changes cannot alone establish a treatment effect.

Every recording segment produces:

- `qc.json`, per-epoch feature CSV, recording feature CSV, and PSD CSV;
- raw trace, raw PSD, channel QC CSV, and epoch-rejection PNGs; processed PSD/features require accepted epochs.

A paired run additionally produces `manifest_used.csv`, `provenance.json` with input checksums, exact configuration and package versions, `recording_features.csv`, `session_pairs.csv`, `subject_pairs.csv`, `paired_statistics.csv`, paired gamma plots, and `summary.json`. Run completion does not substitute for human QC. Retained durations can differ after rejection; equal retained duration is a planned sensitivity analysis.

## Fixed ROI analysis and paired QC audit (optional)

The exploratory channel-level statistics remain available. A single **owner-specified**
40 Hz ROI contrast can additionally be computed with `--roi-spec`. The shipped
`examples/roi_spec_draft.json` is an **illustration**, not a scientifically
approved or preregistered endpoint. It proposes eyes-closed MW, log10 absolute
38–42 Hz power and P3/Pz/P4/O1/O2; these choices require review against the
actual channel montage and study protocol. The example sets
`locked_before_analysis: false` intentionally.

Create a reviewed JSON copy **outside the repository**, fix its condition,
state, feature and *exact* ROI channels prior to inspecting effects, and only
then set `locked_before_analysis: true` to attest that design decision.
That flag is an owner attestation, **not independent proof of preregistration**
and cannot turn post hoc choices into a confirmatory test.

```bash
gammasim run --manifest data/metadata/reviewed_manifest.csv \
  --data-root data/raw --config config/default.json \
  --roi-spec data/metadata/roi_reviewed.json --out results/run_with_roi
```

The new ROI CSVs are `roi_recording_features.csv`,
`roi_session_pairs.csv`, `roi_subject_pairs.csv`, and
`roi_statistics.csv`. ROI log10 power is the **equal-channel mean of each
recording's median epoch log10 powers**. Every specified channel must exist
in every matching recording; missing channels cause a hard error instead of
quietly redefining the ROI. A nonfinite channel value makes that recording
ROI nonfinite and excludes the affected session pair from ROI inference.
Eligible repeated sessions are averaged within each participant, and no
population p-value is calculated for a single participant. The ROI result
also reports `10 ** mean_delta` as the geometric post/pre power ratio.

Every manifest run also writes `recording_qc_summary.csv` and
`pair_quality_summary.csv`. The latter flags pairs with less than 60 seconds
retained, an accepted-duration ratio below 0.8, or more than 25% epochs
rejected. These are **provisional triage thresholds**, not scientific inclusion
criteria and not automatic exclusions. A clean numerical audit does not
certify that 40 Hz power is neural rather than EMG/electrical artifact.
Human QC, protocol validation, matching of acquisition/ICA histories and,
where possible, a sham comparator remain necessary. The summary file
reports whether numeric flags were raised and always marks human QC pending.

## Next steps

1. Supply the remaining EDFs and resolve the sample filename, control-row ambiguity, meanings/timings of MW/FA, and run matching.
2. Confirm acquisition bandwidth/reference, mains frequency, and identical pre/post ICA/cleaning history. Review the sample's channel QC before selecting exclusions.
3. Finalize the manifest and primary task/ROI, lock preprocessing, then run matched comparisons. Add control/sham information and additional independent participants for stronger inference.

Methodological rationale and primary/official references are linked in [docs/analysis_plan.md](docs/analysis_plan.md).
