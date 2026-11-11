# EEG before/after light-and-sound stimulation: analysis plan

This is a prospective analysis specification for the supplied recording inventory, with an executable starter workflow described in the README. Proposed extensions below are not claims that the starter already implements them. Finalize the protocol and review the manifest before interpreting pre/post differences.

## 1. Questions and limits of the available material

The primary question is whether EEG features differ between matched recordings before and after the reported month of daily 40 Hz audiovisual stimulation. Keep the following comparisons separate:

| Comparison | Required matching | Interpretation |
| --- | --- | --- |
| Chronic pre/post, eyes closed | Same participant, task block, eyes condition, run/protocol, acquisition and processing history | Change over the intervention period |
| Chronic pre/post, eyes open | Same requirements; verify the ambiguous control description first | Change in an eyes-open recording condition |
| During stimulation versus no stimulation | Verified stimulation timing, matched task/eyes condition, suitable control intervals | Acute stimulus-related response |
| Change in the acute response over the month | Both stimulation and matched control at each visit | Exploratory difference of differences |

A pre/post resting-state power difference does not establish entrainment to a stimulus. Human stimulation experiments measure responses during controlled stimulation; chronic exposure and acute stimulation are separate study dimensions. [Chan et al. (2022)](https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0278412), [Blanpain et al. (2024)](https://www.nature.com/articles/s41467-024-47263-y).

Without a randomized comparison group, attribute a result to the pre/post period, not specifically to treatment. Changes in vigilance, task, electrode contact, muscle activity, reference, recording time, or previous cleaning can produce apparent changes. The currently described recordings appear to concern one participant. Three runs are repeated measurements of that participant; epochs and electrodes are not independent participants. For one participant, report descriptive differences and within-recording variability, not a population treatment-effect p-value.

## 2. What the supplied materials establish

Inspection found a sample EDF with 32 standard EEG channel labels, a 250 Hz sampling rate, and approximately 428 seconds of data. Its Nyquist frequency is 125 Hz. No EDF annotation channel supplies task boundaries. Hardware-prefilter information is unavailable/NaN, so acquisition bandwidth and earlier processing remain unverified.

The workbook's first sheet names 11 files. It describes three eyes-closed pre recordings and three eyes-closed post recordings with a nominal sequence of three minutes `MW` followed by three minutes `FA`. Additional rows concern stimulation and eyes-open/control conditions. The visit descriptions refer to before versus after one month of daily audiovisual 40 Hz exposure.

Resolve these issues before releasing an analysis manifest:

- The sample's basename lacks the `c` suffix in the corresponding workbook entry. Do not silently assume the files are equivalent. Record an explicit alias only after the owner confirms whether `c` denotes a cleaned or otherwise different export.
- The nominal two-block protocol totals 360 seconds, whereas the sample is approximately 428 seconds. Obtain exact block onsets/offsets and the meaning of `MW` and `FA`; do not divide the file in half or assume that time zero is task onset.
- A post control-named file has a stimulation description, followed by a description-only row for an eyes-open control. Keep these rows unresolved; a parser must not silently attach the orphan description to the previous file.
- Multiple pre-stimulation names could represent alternatives, repeats, or distinct conditions. They must not be paired automatically by a shared `pre` token.
- Post rows mention that gamma-frequency ICA was not removed. Confirm whether pre and post exports received identical processing, which components were removed, and whether original unprocessed recordings exist. Differential removal of gamma activity would bias the outcome under study.
- The second sheet has five paired behavioral values and an existing statistical calculation, but no validated participant linkage to the EEG inventory. Treat it as a separate table until identities, outcome definition, units, and repeated-measure structure are supplied. Do not use its five rows as the EEG sample size.

Keep the macro-enabled workbook byte-for-byte unchanged. Read it without executing macros or saving it. Store a SHA-256 fingerprint before and after inspection; write extracted tables and review decisions to new files. Preserve sheet names and source row numbers, including rows that could not be interpreted. Keep original EDFs, workbook, participant-level exports, and identifiable metadata outside version control.

## 3. Inventory, provenance, and pairing

Build an inventory from each EDF's header and workbook cells. Record file checksum, relative path, original labels, channel types, physical units, sampling rate, sample count, duration, annotations, acquisition filters if known, and processing provenance. EDF headers may contain direct identifiers or recording dates; keep full header reports local. MNE reads EDF/EDF+ and can infer channel types from recognized label prefixes; verify the assignments, especially for EOG and reference channels. [MNE EDF reader](https://mne.tools/stable/generated/mne.io.read_raw_edf.html).

Create one reviewed manifest row per analyzable recording segment, with:

- Participant ID, visit (`pre`/`post`), run ID, contrast/pair ID, condition, eyes state, and task block.
- Resolved EDF path and any explicit workbook-to-file alias.
- Segment start/end in seconds relative to the EDF; preserve original event labels separately.
- Stimulation status/frequency, duration of chronic exposure, and time since the most recent stimulation session when available.
- Known acquisition reference and filters, prior cleaning/export version, bad channels, exclusion rationale, and reviewer status.

Pair only explicit, unique pre/post entries with matching participant, condition, task, and intended repeat. Reject duplicate or incomplete pairs and list missing files. Filename matching may suggest candidates; it cannot establish task equivalence or original-versus-cleaned provenance. Keep unmatched data available for QC without including it in a paired comparison.

If run numbers have no meaningful correspondence, summarize all eligible runs within each participant/visit/condition using a prespecified equal-run rule, then compare visits. Do not invent one-to-one run pairing. Never pair an eyes-closed rest segment with a during-stimulation or eyes-open segment.

## 4. Preprocessing and quality control

Use identical settings for both visits, chosen without inspecting the direction of the gamma result. Save the exact configuration and package versions with each run.

1. **Validate the signal.** Read with MNE; check finite values, physical-unit scaling, clipped or constant channels, missing channels, sampling rates, channel types, duration, and header-versus-data consistency. Inspect representative traces and raw PSD before deciding filters. The 250 Hz sample supports the proposed 1–80 Hz processing range, but sampling rate alone does not establish the acquisition passband.
2. **Review channels and segments.** Mark bad channels and artifact intervals using traces, per-channel amplitude, and PSD. Look for blinks, movement, electrode jumps, flat channels, narrow electrical peaks, and broad peripheral high-frequency activity. Match channel sets across visits. An automatic amplitude threshold cannot certify artifact-free gamma.
3. **Reference consistently.** The starter uses an average reference as a provisional setting. Verify the original reference and use the same accepted reference-channel set across paired recordings; record excluded channels. Avoid computing two average references from different electrode sets and interpreting their difference as physiology. Interpolation is an optional, documented later step with a sensitivity analysis excluding interpolated channels.
4. **Filter with documented parameters.** The starter range is 1–80 Hz. Confirm it against the scientific question and hardware bandwidth. Filter continuous data before epoching; exclude filter-edge and task-transition regions. Explicitly choose mains frequency from acquisition information and raw spectra: 50 Hz, 60 Hz, or a justified choice of no notch. Do not notch 40 Hz. Do not use a 30 Hz low-pass for gamma analysis. Record filter design, order/length, phase, and notch widths. Filtering can distort signals and must be inspected rather than treated as neutral. [MNE filtering background](https://mne.tools/stable/auto_tutorials/preprocessing/25_background_filtering.html).
5. **Create stationary analysis epochs.** Use non-overlapping two-second epochs strictly within verified task segments. At 250 Hz, a 500-sample spectral window has 0.5 Hz bin spacing. Exclude boundary-crossing and marked-artifact epochs. The starter's provisional peak-to-peak rejection threshold is 150 µV and flatness threshold is 0.5 µV; inspect rejection reasons and tune these only through a documented protocol review. A planned minimum is 30 retained epochs (60 seconds) per segment; review this feasibility criterion before applying it to the entire dataset.
6. **Review gamma contamination.** Jaw, forehead, and neck muscle activity can contribute substantially above 20 Hz, including the gamma range. Interpret gamma changes with trace, spatial, and broadband-noise evidence. [Whitham et al. (2007)](https://pubmed.ncbi.nlm.nih.gov/17574912/). The starter does not perform automatic ICA. A later ICA branch requires reviewed component evidence and a common procedure at both visits; preserve the original data and component decisions. Do not remove or retain a component merely because it contains 40 Hz power.
7. **Balance measurement quality.** Record retained seconds, rejection rate, bad-channel count, and artifact burden for every segment. Compare equal-duration, matched-channel data as a sensitivity analysis using reproducible subsampling. Do not let longer or cleaner visits contribute more participant-level weight by accident.

Mandatory review outputs are raw/processed traces, raw/processed PSD, channel amplitude summaries, retained/rejected epoch counts, bad-channel and artifact logs, and a 40 Hz power time course. Add verified-montage topographies and spectrograms when appropriate. For 250 Hz EEG, do not use a default muscle detector requiring 110–140 Hz: that upper band exceeds Nyquist. A lower-band detector would require validation and may overlap the outcome itself.

## 5. Feature specification

Freeze one primary outcome, one task contrast, and one electrode region before testing. A candidate primary outcome is the pre/post change in `log10` absolute 38–42 Hz band power, summarized across a prespecified posterior region (for example P3, Pz, P4, O1, O2, when verified and available at both visits). This is a proposed ROI, not a region selected from an observed effect. If a required channel fails QC, use a predefined common subset or exclude the pair according to a documented minimum; do not change regions to improve the result. The starter reports exploratory features per channel and now supports an **optional** fixed-channel ROI endpoint through an owner-reviewed JSON specification and `--roi-spec`. The example configuration is a draft, not an approved primary endpoint; the code cannot verify when an analysis plan was locked or make a post hoc choice confirmatory. All required channels must be present at both visits.

The starter estimates PSD using SciPy Welch with two-second Hann windows, DC removal, and 50% overlap when the analysis epoch is longer than two seconds. Integrate PSD over band limits, keeping PSD units (V²/Hz) distinct from power units (V² or µV²). Preserve channel-level features before aggregation. A single Welch segment per two-second epoch provides a windowed periodogram; precision comes from aggregation over eligible epochs, not zero-padding. Window duration, overlap, and FFT length must be recorded explicitly; see the corresponding concepts in the [MNE Welch PSD parameters](https://mne.tools/stable/generated/mne.time_frequency.psd_array_welch.html).

| Feature | Definition and role |
| --- | --- |
| Target-frequency power | Absolute and log10 power in 38–42 Hz; candidate primary endpoint |
| Low-gamma power | Absolute/log10 30–45 Hz power; secondary robustness endpoint, avoids the 50/60 Hz fundamentals |
| Relative band power | The starter divides each band's power by 1–80 Hz total power, with the same configured line-frequency exclusions in numerator and denominator. This includes relative gamma; denominator changes can mimic gamma changes |
| Broader spectrum | Delta 1–4, theta 4–8, alpha 8–13, beta 13–30 Hz; exploratory, with band-edge handling specified |
| High-frequency QC | The starter includes 55–80 Hz and broad 30–80 Hz power, conditional on usable acquisition bandwidth. With a configured mains frequency, integrals omit ±2 Hz around its harmonics in range; these features are artifact-sensitive, not primary neural endpoints |
| Local 40 Hz contrast | Implemented as `10 log10(mean PSD 38–42 Hz / mean PSD across 33–37 and 43–47 Hz)` in dB. The denominator is the sum of the two flank integrals divided by their combined 8 Hz bandwidth; flag contamination/leakage in the flank bands |
| Local peak frequency | Largest PSD bin between 35 and 45 Hz; an exploratory descriptor that always returns a peak location even when no convincing narrowband peak is present |
| Time-domain features | Standard deviation/variance, RMS, peak-to-peak amplitude, line length, Hjorth mobility and complexity; record units and definitions, keep sampling rate/filtering identical |
| Optional later features | Spectral entropy and separation of narrowband peaks from the aperiodic spectrum, with model-fit QC and fixed fitting range |

The starter computes every feature within each retained epoch and then takes its median per channel/recording. Log-power summaries are the median of per-epoch log10 powers; relative-power and local-contrast summaries are medians of the per-epoch ratios or dB contrasts. These need not equal a ratio of aggregated powers or the corresponding feature computed from the mean PSD. Nonfinite feature values are omitted and each feature retains its valid-epoch count. PSD plots instead show the mean accepted-epoch PSD. The optional ROI stage averages fixed, prespecified channel-level log10 powers once per recording, then averages paired repeats within participant before inference. Missing channels block ROI analysis; nonfinite ROI channels exclude the affected complete session pair. Preserve per-epoch distributions for QC without treating those epochs as independent study participants. Treat connectivity, cross-frequency coupling, and source localization as later work requiring a separate specification and stronger control of reference, volume conduction, sample size, and artifact.

During-stimulation analysis additionally needs verified onsets and a stimulus reference or event timing for phase-locking. A narrow 40 Hz peak alone can also arise from device/electrical artifact. Compare matched off/sham intervals and device controls where available. Do not calculate stimulus phase-locking from an unmarked post-rest file.

## 6. Paired comparisons and uncertainty

Construct one pre and one post summary per independent participant for each prespecified condition/feature/ROI. First combine eligible repeats within participant using equal run weights; pair-level differences may be displayed but do not increase participant count. For a log10 power endpoint, report `post − pre`, and convert it to a geometric fold change with `10**difference` (percent change is `(10**difference − 1) × 100`).

For multiple independent participants with complete pairs, report the number included, mean paired difference, standard deviation of differences, a 95% paired t interval, paired t-test, and Cohen's `dz = mean(difference) / SD(difference)`. Inspect the distribution of participant differences and outliers. A Wilcoxon signed-rank sensitivity analysis has its own symmetry assumptions; it is not a universal fix for small samples. Explicitly handle zero variance, all-zero differences, ties, missing pairs, and small sample sizes. Two pairs are a computational minimum, not evidence of adequate statistical power. Plan sample size from a scientifically meaningful effect and plausible participant-level variance before a larger confirmatory study.

The one-participant case must return a descriptive status and unavailable inferential fields. Do not substitute epochs, channels, three repeats, or unrelated behavioral rows for participants. Temporal block resampling can describe signal stability in that participant but does not create population inference.

Use a two-sided alpha of 0.05 for a single locked primary test. Define secondary hypothesis families across all tested bands, regions, task contrasts, and visits before testing; apply Benjamini–Hochberg false-discovery-rate correction within each declared family. Report raw p-values, adjusted q-values, effect sizes, confidence intervals, and the complete tested family, including null results. Do not apply FDR separately to whichever small subsets produced promising results. Channel maps should show effects; any channel-wise inferential map needs an explicitly corrected family or a separately designed participant-level permutation procedure.

Sensitivity analyses should examine equal retained duration, common electrode sets, stricter artifact thresholds, raw-versus-reviewed cleaning, absolute versus relative gamma, 38–42 versus 30–45 Hz bands, and acquisition-filter uncertainty. Treat disagreement as a limitation to explain, not an opportunity to select the preferred result. Behavioral analyses require a separate data dictionary and validated participant links before EEG–behavior associations are attempted.

## 7. Deliverables and sequence

| Stage | Deliverable | Exit criterion |
| --- | --- | --- |
| Initial implementation | EDF reader, read-only workbook extraction, explicit manifest/pair validation, preprocessing/features, QC plots, descriptive/paired summaries, synthetic tests | Synthetic workflow succeeds; source workbook fingerprint unchanged |
| Data reconciliation, approximately 1–2 working days after complete inputs | Inventory, missing-file report, reviewed aliases/conditions, task boundaries, processing history | Every included segment has unambiguous identity and protocol |
| QC pilot, approximately 1–2 working days | Per-recording QC, locked configuration, proposed ROI and exclusion decisions | A reviewer confirms comparable pre/post data and usable gamma bandwidth |
| Full extraction, approximately 1 working day depending on dataset size | Features, exclusions, provenance, matched-pair table | Complete provenance and no unreviewed automatic pairings |
| Analysis/report, approximately 1–2 working days | Paired plots, effect tables, sensitivity results, interpretation and limitations | Inference uses independent participants; unresolved confounds are explicit |

These durations are planning estimates, conditional on data availability and protocol clarification. Keep generated participant-level results local. The repository should contain code, configuration templates, documentation, and synthetic fixtures. A final report should clearly separate observed data, missing inputs, exploratory findings, and conclusions supported by the design.

## 8. Protocol information still needed

1. The full set of EDFs, participant count/IDs, visit dates or order, and whether runs 01/02/03 correspond across visits.
2. Definitions and exact timing of MW/FA, eyes-open/closed blocks, stimulation intervals, and setup/rest periods.
3. Meaning of the `c` suffix and the sample-to-workbook alias; raw versus cleaned exports and all prior filters/ICA decisions.
4. Resolution of the control/stimulation description conflict and the description-only workbook row.
5. Amplifier, montage, acquisition reference, hardware/software filters, mains frequency, auxiliary channels, and device timing records.
6. Stimulation frequency verification, daily session duration/adherence, time since the last exposure, and matched control/sham availability.
7. Behavioral outcome definition, units, participant linkage, and whether its five rows are people, trials, sessions, or another unit.
8. Which task/ROI is the primary scientific target and which practical QC minimums should govern inclusion.

## 9. Implementation follow-up (November 2026)

An opt-in ROI summary and a paired QC triage table were added to the research branch.
The ROI JSON requires exactly one condition, state, log10 power feature, an explicit
set of two or more EEG channels, and an owner attestation about prior locking.
The starter never infers an ROI from observed effect size. With one independent
participant, ROI output is descriptive, with no population p-value.

For each pre/post pair, the pipeline now records accepted epoch counts/duration,
rejection fractions, a duration-balance ratio and provisional numeric QC flags.
The illustrative review triggers are <60 s accepted, a duration ratio below
0.8, and >25% epochs rejected. They **do not** exclude data or certify quality.
The intended locked scientific inclusion criteria, hardware bandwidth, gamma
muscle artifact review, exact MW/FA boundaries and raw-vs-cleaned provenance are
still unresolved. Do not infer stimulation causality from uncontrolled pre/post
comparisons or infer population effects from multiple EEG runs in one person.
