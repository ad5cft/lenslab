"""Command-line interface for video-to-observation extraction."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .bright_blob import track_bright_blob
from .motion import track_motion_blobs
from .opencv_tracker import OPENCV_TRACKER_METHODS, track_opencv_tracker
from .sam2_adapter import track_sam2
from .tracking import ON_MISSING_POLICIES, TrackingError, track_optical_flow, track_template


def _bbox(value: str) -> tuple[int, int, int, int]:
    try:
        parts = tuple(int(part) for part in value.split(","))
    except ValueError as error:
        raise argparse.ArgumentTypeError("bbox must be four comma-separated integers: x,y,width,height") from error
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("bbox must be four comma-separated integers: x,y,width,height")
    return parts


def _region(value: str) -> tuple[float, float, float, float]:
    try:
        parts = tuple(float(part) for part in value.split(","))
    except ValueError as error:
        raise argparse.ArgumentTypeError("region must be four comma-separated fractions: x0,y0,x1,y1") from error
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("region must be four comma-separated fractions: x0,y0,x1,y1")
    return parts


def main() -> None:
    parser = argparse.ArgumentParser(description="Track a selected first-frame video patch and emit LensLab observation CSV")
    parser.add_argument("--video", required=True, help="input video path")
    parser.add_argument("--bbox", type=_bbox, metavar="X,Y,W,H", help="initial target box in the first frame (required for template, optical_flow, and sam2)")
    parser.add_argument("--output", default="-", help="output CSV path (default: stdout)")
    parser.add_argument("--search-radius", type=int, default=32, help="initial search radius in pixels")
    parser.add_argument("--maximum-search-radius", type=int, default=256, help="maximum adaptive search radius after missed frames")
    parser.add_argument("--minimum-match-score", type=float, default=0.65)
    parser.add_argument(
        "--on-missing",
        choices=ON_MISSING_POLICIES,
        default="omit",
        help="what to do when a frame cannot be tracked confidently (default: omit)",
    )
    parser.add_argument("--metadata", help="optional path to write a JSON metadata sidecar (warnings, timing, failure status)")
    parser.add_argument(
        "--method",
        choices=("template", "optical_flow", "bright_blob", "motion", "sam2") + OPENCV_TRACKER_METHODS,
        default="template",
    )
    parser.add_argument("--region", type=_region, metavar="X0,Y0,X1,Y1", help="fractional search region for --method bright_blob or motion (default: full frame)")
    parser.add_argument("--min-area", type=int, default=None, help="minimum blob area in pixels (default: 50 for bright_blob, 100 for motion)")
    parser.add_argument("--max-area", type=int, default=None, help="maximum blob area in pixels (default: 50000 for bright_blob, 200000 for motion)")
    parser.add_argument("--value-min", type=int, default=195, help="minimum HSV value for bright-blob detection")
    parser.add_argument("--saturation-max", type=int, default=45, help="maximum HSV saturation for bright-blob detection")
    parser.add_argument("--min-fill", type=float, default=None, help="minimum blob fill fraction (default: 0.45 for bright_blob, 0.25 for motion)")
    parser.add_argument("--history", type=int, default=200, help="MOG2 background history in frames for --method motion")
    parser.add_argument("--var-threshold", type=float, default=16.0, help="MOG2 variance threshold for --method motion")
    parser.add_argument("--learning-rate", type=float, default=0.02, help="MOG2 learning rate (default 0.02; -1 = automatic)")
    parser.add_argument("--warmup-frames", type=int, default=3, help="frames to skip while MOG2 learns the background")
    parser.add_argument("--detect-shadows", action="store_true", help="let MOG2 detect shadows for --method motion")
    parser.add_argument(
        "--compensate-camera",
        action="store_true",
        help="estimate global translation by phase correlation before MOG2 (small camera pans)",
    )
    parser.add_argument(
        "--camera-motion-min-response",
        type=float,
        default=0.1,
        help="minimum phase-correlation response to accept a camera shift (default 0.1)",
    )
    parser.add_argument("--sam2-config", help="SAM 2 model config path, e.g. configs/sam2.1/sam2.1_hiera_t.yaml")
    parser.add_argument("--sam2-checkpoint", help="path to a locally downloaded SAM 2 checkpoint")
    parser.add_argument("--device", help="SAM 2 device, e.g. cuda or cpu (default: auto)")
    arguments = parser.parse_args()

    try:
        if arguments.method in ("template", "optical_flow", "sam2", *OPENCV_TRACKER_METHODS) and arguments.bbox is None:
            parser.error("--bbox is required for --method template, optical_flow, sam2, mil, kcf, and csrt")
        if arguments.method == "sam2":
            if not arguments.sam2_config or not arguments.sam2_checkpoint:
                parser.error("--method sam2 requires --sam2-config and --sam2-checkpoint")
            result = track_sam2(
                arguments.video,
                arguments.bbox,
                model_config=arguments.sam2_config,
                checkpoint=arguments.sam2_checkpoint,
                device=arguments.device,
            )
        elif arguments.method in OPENCV_TRACKER_METHODS:
            result = track_opencv_tracker(
                arguments.video,
                arguments.bbox,
                method=arguments.method,
                on_missing=arguments.on_missing,
            )
        elif arguments.method == "optical_flow":
            result = track_optical_flow(
                arguments.video,
                arguments.bbox,
                search_radius=arguments.search_radius,
                maximum_search_radius=arguments.maximum_search_radius,
                minimum_match_score=arguments.minimum_match_score,
                on_missing=arguments.on_missing,
            )
        elif arguments.method == "bright_blob":
            result = track_bright_blob(
                arguments.video,
                region=arguments.region or (0.0, 0.0, 1.0, 1.0),
                min_area=arguments.min_area if arguments.min_area is not None else 50,
                max_area=arguments.max_area if arguments.max_area is not None else 50000,
                value_min=arguments.value_min,
                saturation_max=arguments.saturation_max,
                min_fill=arguments.min_fill if arguments.min_fill is not None else 0.45,
                on_missing=arguments.on_missing,
            )
        elif arguments.method == "motion":
            result = track_motion_blobs(
                arguments.video,
                region=arguments.region or (0.0, 0.0, 1.0, 1.0),
                min_area=arguments.min_area if arguments.min_area is not None else 100,
                max_area=arguments.max_area if arguments.max_area is not None else 200000,
                min_fill=arguments.min_fill if arguments.min_fill is not None else 0.25,
                history=arguments.history,
                var_threshold=arguments.var_threshold,
                learning_rate=arguments.learning_rate,
                warmup_frames=arguments.warmup_frames,
                detect_shadows=arguments.detect_shadows,
                on_missing=arguments.on_missing,
                compensate_camera=arguments.compensate_camera,
                camera_motion_min_response=arguments.camera_motion_min_response,
            )
        else:
            result = track_template(
                arguments.video,
                arguments.bbox,
                search_radius=arguments.search_radius,
                maximum_search_radius=arguments.maximum_search_radius,
                minimum_match_score=arguments.minimum_match_score,
                on_missing=arguments.on_missing,
            )
        if arguments.output == "-":
            result.write_csv(sys.stdout)
        else:
            with Path(arguments.output).open("w", newline="", encoding="utf-8") as output:
                result.write_csv(output)
        if arguments.metadata:
            metadata = {
                "source_id": result.source_id,
                "width": result.width,
                "height": result.height,
                "fps": result.fps,
                "time_basis": result.time_basis,
                "failure_status": result.failure_status,
                "point_count": len(result.points),
                "warnings": list(result.warnings),
                "timing": result.timing.to_dict() if result.timing is not None else None,
            }
            Path(arguments.metadata).write_text(json.dumps(metadata, indent=2))
        print(
            f"tracked {len(result.points)} points from {result.width}x{result.height} video "
            f"at {result.fps:g} FPS; time basis: {result.time_basis}; status: {result.failure_status}",
            file=sys.stderr,
        )
        for warning in result.warnings:
            print(f"warning: {warning}", file=sys.stderr)
    except (TrackingError, OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
