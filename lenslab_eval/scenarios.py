"""Synthetic scenario generators with known ground truth."""

from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass(frozen=True)
class Truth:
    """Ground-truth motion parameters for a scenario."""

    kind: str
    velocity: tuple[float, float]
    acceleration: tuple[float, float]
    bounce_time: float | None = None
    pre_velocity_y: float | None = None
    post_velocity_y: float | None = None
    velocity_jump_y: float | None = None


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    observations: list[dict]
    truth: Truth
    conditions: dict[str, object]


def _observations(points: list[tuple[float, float, float]]) -> list[dict]:
    return [
        {
            "id": f"frame-{index}",
            "source_id": "synthetic",
            "timestamp_s": round(timestamp, 6),
            "coordinates": [round(x, 6), round(y, 6)],
        }
        for index, (timestamp, x, y) in enumerate(points)
    ]


def linear_track(
    *,
    velocity: tuple[float, float] = (40.0, -15.0),
    origin: tuple[float, float] = (10.0, 80.0),
    sample_count: int = 12,
    dt: float = 0.1,
    noise_sigma_px: float = 0.0,
    jitter_fraction: float = 0.0,
    missing_fraction: float = 0.0,
    seed: int = 0,
) -> tuple[list[dict], Truth]:
    """Constant-velocity track with optional noise, irregular timing, gaps."""
    rng = random.Random(seed)
    points: list[tuple[float, float, float]] = []
    timestamp = 0.0
    for index in range(sample_count):
        if missing_fraction > 0.0 and rng.random() < missing_fraction and index not in (0, sample_count - 1):
            timestamp += dt
            continue
        x = origin[0] + velocity[0] * timestamp
        y = origin[1] + velocity[1] * timestamp
        if noise_sigma_px > 0.0:
            x += rng.gauss(0.0, noise_sigma_px)
            y += rng.gauss(0.0, noise_sigma_px)
        points.append((timestamp, x, y))
        step = dt * (1.0 + jitter_fraction * rng.uniform(-1.0, 1.0))
        timestamp += max(step, dt * 0.25)
    truth = Truth("linear", velocity, (0.0, 0.0))
    return _observations(points), truth


def ballistic_track(
    *,
    velocity: tuple[float, float] = (35.0, 120.0),
    acceleration: tuple[float, float] = (0.0, 200.0),
    origin: tuple[float, float] = (20.0, 30.0),
    sample_count: int = 14,
    dt: float = 0.05,
    noise_sigma_px: float = 0.0,
    missing_fraction: float = 0.0,
    seed: int = 0,
) -> tuple[list[dict], Truth]:
    """Constant-acceleration track (ballistic parabola by default)."""
    rng = random.Random(seed)
    points: list[tuple[float, float, float]] = []
    timestamp = 0.0
    for index in range(sample_count):
        if missing_fraction > 0.0 and rng.random() < missing_fraction and index not in (0, sample_count - 1):
            timestamp += dt
            continue
        x = origin[0] + velocity[0] * timestamp + 0.5 * acceleration[0] * timestamp ** 2
        y = origin[1] + velocity[1] * timestamp + 0.5 * acceleration[1] * timestamp ** 2
        if noise_sigma_px > 0.0:
            x += rng.gauss(0.0, noise_sigma_px)
            y += rng.gauss(0.0, noise_sigma_px)
        points.append((timestamp, x, y))
        timestamp += dt
    truth = Truth("ballistic", velocity, acceleration)
    return _observations(points), truth


def bounce_track(
    *,
    bounce_time: float = 0.7,
    pre_velocity: tuple[float, float] = (45.0, 250.0),
    post_velocity_y: float = -170.0,
    acceleration_y: float = 110.0,
    origin: tuple[float, float] = (20.0, 60.0),
    sample_count: int = 15,
    dt: float = 0.1,
    noise_sigma_px: float = 0.0,
    missing_fraction: float = 0.0,
    seed: int = 0,
) -> tuple[list[dict], Truth]:
    """Ball moving under gravity that reverses vertical velocity at bounce_time."""
    rng = random.Random(seed)
    points: list[tuple[float, float, float]] = []
    timestamp = 0.0
    impact_y = origin[1] + pre_velocity[1] * bounce_time + 0.5 * acceleration_y * bounce_time ** 2
    for index in range(sample_count):
        if missing_fraction > 0.0 and rng.random() < missing_fraction and index not in (0, sample_count - 1):
            timestamp += dt
            continue
        x = origin[0] + pre_velocity[0] * timestamp
        if timestamp <= bounce_time:
            y = origin[1] + pre_velocity[1] * timestamp + 0.5 * acceleration_y * timestamp ** 2
        else:
            elapsed = timestamp - bounce_time
            y = impact_y + post_velocity_y * elapsed + 0.5 * acceleration_y * elapsed ** 2
        if noise_sigma_px > 0.0:
            x += rng.gauss(0.0, noise_sigma_px)
            y += rng.gauss(0.0, noise_sigma_px)
        points.append((timestamp, x, y))
        timestamp += dt
    pre_velocity_at_impact = pre_velocity[1] + acceleration_y * bounce_time
    truth = Truth(
        "bounce",
        pre_velocity,
        (0.0, acceleration_y),
        bounce_time=bounce_time,
        pre_velocity_y=pre_velocity_at_impact,
        post_velocity_y=post_velocity_y,
        velocity_jump_y=post_velocity_y - pre_velocity_at_impact,
    )
    return _observations(points), truth


def build_scenarios() -> list[Scenario]:
    """The standard evaluation set used by the report and CI smoke checks."""
    scenarios: list[Scenario] = []

    observations, truth = linear_track(noise_sigma_px=0.0)
    scenarios.append(Scenario(
        "linear_noise_free",
        "Noise-free constant velocity; checks estimator exactness.",
        observations, truth, {"noise_sigma_px": 0.0},
    ))

    observations, truth = linear_track(noise_sigma_px=1.0, sample_count=16)
    scenarios.append(Scenario(
        "linear_gaussian_noise",
        "Constant velocity with 1 px Gaussian position noise.",
        observations, truth, {"noise_sigma_px": 1.0},
    ))

    observations, truth = linear_track(noise_sigma_px=0.5, jitter_fraction=0.35, sample_count=16)
    scenarios.append(Scenario(
        "linear_irregular_sampling",
        "Constant velocity with +-35% timestamp jitter; estimator must use real timestamps.",
        observations, truth, {"noise_sigma_px": 0.5, "jitter_fraction": 0.35},
    ))

    observations, truth = linear_track(noise_sigma_px=0.5, missing_fraction=0.25, sample_count=18, seed=7)
    scenarios.append(Scenario(
        "linear_missing_frames",
        "Constant velocity with about 25% of frames dropped.",
        observations, truth, {"missing_fraction": 0.25},
    ))

    observations, truth = ballistic_track(noise_sigma_px=0.0)
    scenarios.append(Scenario(
        "ballistic_parabola_noise_free",
        "Noise-free constant acceleration; checks acceleration recovery and classification.",
        observations, truth, {"noise_sigma_px": 0.0},
    ))

    observations, truth = ballistic_track(noise_sigma_px=0.6, sample_count=20, seed=3)
    scenarios.append(Scenario(
        "ballistic_parabola_noisy",
        "Ballistic motion with 0.6 px noise; acceleration must stay resolved.",
        observations, truth, {"noise_sigma_px": 0.6},
    ))

    observations, truth = bounce_track(noise_sigma_px=0.0)
    scenarios.append(Scenario(
        "bounce_noise_free",
        "Synthetic bounce with exact samples; event should be confirmed.",
        observations, truth, {"noise_sigma_px": 0.0},
    ))

    observations, truth = bounce_track(noise_sigma_px=0.6, seed=5)
    scenarios.append(Scenario(
        "bounce_noisy",
        "Synthetic bounce with 0.6 px noise; event should be confirmed.",
        observations, truth, {"noise_sigma_px": 0.6},
    ))

    observations, truth = bounce_track(noise_sigma_px=0.6, missing_fraction=0.2, sample_count=18, seed=11)
    scenarios.append(Scenario(
        "bounce_noisy_missing",
        "Synthetic bounce with 0.6 px noise and about 20% dropped frames.",
        observations, truth, {"noise_sigma_px": 0.6, "missing_fraction": 0.2},
    ))

    return scenarios


def calibration_error_analysis(
    *,
    reference_error_fraction: float = 0.05,
    velocity_px_per_s: float = 100.0,
    true_meters_per_pixel: float = 0.01,
) -> dict[str, float]:
    """How a reference-length error propagates into calibrated velocity.

    A uniform scale error multiplies the metric velocity by the same fraction,
    so a 5% reference error yields a 5% velocity bias. LensLab reports
    calibration uncertainty as not propagated, which this function quantifies
    for the report rather than hiding.
    """
    observations, truth = linear_track(velocity=(velocity_px_per_s, 0.0), noise_sigma_px=0.0)
    reported_meters_per_pixel = true_meters_per_pixel * (1.0 + reference_error_fraction)
    # The kernel with a perfect calibration would report true_velocity * true_mpp.
    true_velocity_m_s = truth.velocity[0] * true_meters_per_pixel
    reported_velocity_m_s = truth.velocity[0] * reported_meters_per_pixel
    relative_error = (reported_velocity_m_s - true_velocity_m_s) / true_velocity_m_s
    _ = observations
    return {
        "reference_error_fraction": reference_error_fraction,
        "true_meters_per_pixel": true_meters_per_pixel,
        "reported_meters_per_pixel": reported_meters_per_pixel,
        "true_velocity_m_s": true_velocity_m_s,
        "reported_velocity_m_s": reported_velocity_m_s,
        "relative_velocity_error": relative_error,
        "absolute_velocity_error_m_s": abs(reported_velocity_m_s - true_velocity_m_s),
        "note": "uniform scale error propagates linearly; calibration uncertainty is not propagated by the kernel",
    }
