# Cross-Modal Channels and Fusion

LensLab's second modality is a synchronized timestamped channel — currently an
uncompressed PCM WAV RMS envelope or a generic numeric sensor series. The
pipeline preserves each modality's own meaning and provenance; it does not claim
that temporal proximity proves physical coupling.

## Alignment

`lenslab_video.channels.align_channels` (used by `align_channel` in analyses and
`POST /v1/channels/align`) supports:

- `interpolation="nearest"` — nearest sample within `max_skew_s`; reports
  matched pairs, median/RMS skew, unmatched counts, and warnings.
- `interpolation="linear"` — linear interpolation between bracketing samples;
  reports `alignment_uncertainty_s` (half median source interval) and warns
  when that exceeds `max_skew_s`.
- `clock_offset_s` — additive correction applied to series timestamps before
  matching (canonical sensor time = raw sensor time + `clock_offset_s`).

`POST /v1/channels/fuse` and `lenslab_analysis.fusion.fuse_events` add:

- relative threshold onset/burst detection (`threshold_fraction`,
  `min_prominence_fraction`, `min_onset_separation_s`);
- association of onsets to video event hypotheses within a tolerance;
- per-event statuses `corroborated`, `unsupported_by_channel`,
  `ambiguous_multiple_onsets`;
- explicit conflict records:
  - `event_without_channel_support`
  - `channel_onset_without_event_support`
  - `ambiguous_event_onsets`
  - `competing_hypotheses_conflict` (overlapping competing candidates where
    the channel supports another alternative);
- optional clock-offset grid search (`estimate_offset`, `max_abs_offset_s`,
  `offset_step_s`) scored by matched event count and onset distance to matched
  event-window centers; returns the grid and `offset_uncertainty_s`;
- fused event time = mean matched channel onset time when corroborated, with
  combined half-width from channel alignment uncertainty and event-window
  half-width in quadrature. Without corroboration, the video window center is
  retained and labelled as such.

## Prospective experiment

`lenslab-validate-fusion` / `python -m lenslab_eval.cross_modal` runs synthetic
bounce tracks with a synchronized channel pulse at the true impact time. It
measures event-time error against the known bounce time for video-only
(kernel bounce-window midpoint) and fused timing, and separately verifies that
shifting the channel pulse by +0.35 s produces explicit conflicts rather than
silent agreement. The committed report is
[`cross_modal_fusion_report.json`](cross_modal_fusion_report.json).

## Honest limits

- A missing onset may mean the channel is insensitive to the event, not that
  the video event is false.
- An unmatched onset may be a missed video event or an unrelated signal.
- Fused timing is a transparent descriptive combination, not a calibrated
  posterior.
- Synthetic pulse onsets are idealized compared with real acoustic propagation
  and room effects.
