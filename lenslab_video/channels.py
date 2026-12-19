"""Timestamped channel alignment (for example a sensor time series vs. video).

Alignment is reported as diagnostics only. LensLab does not infer that two
aligned channels measure the same physical phenomenon; it reports matched
pairs, residual timing skew, and shared gaps so callers can decide whether a
combined inference is justified.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


class ChannelError(ValueError):
    """A channel series is malformed or cannot be aligned."""


@dataclass(frozen=True)
class AlignedChannel:
    name: str
    track_samples: int
    series_samples: int
    matched_samples: int
    unmatched_track_samples: int
    unmatched_series_samples: int
    max_skew_s: float
    median_skew_s: float | None
    skew_rms_s: float | None
    matched_pairs: tuple[tuple[float, float, float], ...]  # (track_t, series_t, value)
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "track_samples": self.track_samples,
            "series_samples": self.series_samples,
            "matched_samples": self.matched_samples,
            "unmatched_track_samples": self.unmatched_track_samples,
            "unmatched_series_samples": self.unmatched_series_samples,
            "max_skew_s": self.max_skew_s,
            "median_skew_s": self.median_skew_s,
            "skew_rms_s": self.skew_rms_s,
            "matched_pairs": [list(pair) for pair in self.matched_pairs],
            "warnings": list(self.warnings),
        }


def _validate_series(series: list[dict]) -> list[tuple[float, float]]:
    if not isinstance(series, list) or not series:
        raise ChannelError("channel series must be a non-empty list of {timestamp_s, value}")
    parsed: list[tuple[float, float]] = []
    for index, item in enumerate(series):
        if not isinstance(item, dict) or "timestamp_s" not in item or "value" not in item:
            raise ChannelError(f"series item {index} requires timestamp_s and value")
        timestamp = float(item["timestamp_s"])
        value = float(item["value"])
        if not math.isfinite(timestamp) or not math.isfinite(value):
            raise ChannelError(f"series item {index} has non-finite values")
        parsed.append((timestamp, value))
    parsed.sort(key=lambda pair: pair[0])
    if any(second[0] <= first[0] for first, second in zip(parsed, parsed[1:])):
        raise ChannelError("series timestamps must be strictly increasing")
    return parsed


def align_channels(
    track_timestamps: list[float],
    series: list[dict],
    *,
    name: str = "sensor",
    max_skew_s: float = 0.05,
) -> AlignedChannel:
    """Align a sensor series to track timestamps by nearest sample in time.

    Each track timestamp is matched to its nearest series sample when the
    absolute time difference is at most ``max_skew_s``. Matching is purely
    temporal; no interpolation or physical association is performed.
    """
    if max_skew_s < 0.0 or not math.isfinite(max_skew_s):
        raise ChannelError("max_skew_s must be a finite non-negative number")
    if not track_timestamps:
        raise ChannelError("track timestamps must be non-empty")
    if any(not math.isfinite(value) for value in track_timestamps):
        raise ChannelError("track timestamps must be finite")
    ordered_track = sorted(track_timestamps)
    parsed = _validate_series(series)
    series_times = [pair[0] for pair in parsed]

    import bisect

    pairs: list[tuple[float, float, float]] = []
    skews: list[float] = []
    matched_series: set[int] = set()
    for timestamp in ordered_track:
        insertion = bisect.bisect_left(series_times, timestamp)
        candidates = []
        if insertion > 0:
            candidates.append(insertion - 1)
        if insertion < len(series_times):
            candidates.append(insertion)
        if not candidates:
            continue
        best = min(candidates, key=lambda i: abs(series_times[i] - timestamp))
        skew = series_times[best] - timestamp
        if abs(skew) <= max_skew_s:
            pairs.append((timestamp, series_times[best], parsed[best][1]))
            skews.append(skew)
            matched_series.add(best)

    warnings: list[str] = []
    median: float | None = None
    skew_rms: float | None = None
    if not pairs:
        warnings.append(
            f"no {name} samples matched within {max_skew_s:g} s; channels are not time-aligned"
        )
    else:
        skews_sorted = sorted(skews)
        middle = len(skews_sorted) // 2
        median = (
            skews_sorted[middle]
            if len(skews_sorted) % 2
            else 0.5 * (skews_sorted[middle - 1] + skews_sorted[middle])
        )
        skew_rms = math.sqrt(sum(value * value for value in skews) / len(skews))
        if skew_rms > 0.5 * max_skew_s:
            warnings.append(
                f"alignment skew RMS {skew_rms:.4f} s is more than half the tolerance "
                f"{max_skew_s:g} s; check clock alignment between channels"
            )
    return AlignedChannel(
        name=name,
        track_samples=len(ordered_track),
        series_samples=len(parsed),
        matched_samples=len(pairs),
        unmatched_track_samples=len(ordered_track) - len(pairs),
        unmatched_series_samples=len(parsed) - len(matched_series),
        max_skew_s=max_skew_s,
        median_skew_s=median,
        skew_rms_s=skew_rms,
        matched_pairs=tuple(pairs),
        warnings=tuple(warnings),
    )
