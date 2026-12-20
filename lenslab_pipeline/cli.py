"""Command-line interface for the end-to-end LensLab pipeline."""

from __future__ import annotations

import argparse
import json
import sys

from .pipeline import SUPPORTED_METHODS, run_batch, run_pipeline


def _region(value: str) -> tuple[float, float, float, float]:
    try:
        parts = tuple(float(part) for part in value.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("region must be four comma-separated fractions: x0,y0,x1,y1")
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("region must be four comma-separated fractions: x0,y0,x1,y1")
    return parts


def _bbox(value: str) -> tuple[int, int, int, int]:
    try:
        parts = tuple(int(part) for part in value.split(","))
    except ValueError:
        raise argparse.ArgumentTypeError("bbox must be four comma-separated integers: x,y,width,height")
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("bbox must be four comma-separated integers: x,y,width,height")
    return parts


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Turn a video into an evidence-backed motion result: probe, track, "
            "measure, split into arcs, estimate physics, and write JSON + report + overlay."
        )
    )
    parser.add_argument("videos", nargs="+", help="input video path(s); pass several for batch mode")
    parser.add_argument("--out", help="output directory (default: <video>.lenslab/)")
    parser.add_argument(
        "--method",
        choices=SUPPORTED_METHODS,
        default="auto",
        help="perception provider; auto tries bright_blob then motion and keeps the best coverage; mil/kcf/csrt require --bbox",
    )
    parser.add_argument("--region", type=_region, metavar="X0,Y0,X1,Y1", help="fractional search region")
    parser.add_argument("--bbox", type=_bbox, metavar="X,Y,W,H", help="first-frame box for mil/kcf/csrt")
    parser.add_argument("--tracking-options", help="JSON object of extra provider options")
    parser.add_argument("--reference-px", type=float, help="calibration reference length in pixels")
    parser.add_argument("--reference-m", type=float, help="calibration reference length in meters")
    parser.add_argument("--origin-x", type=float, help="calibration origin x in pixels")
    parser.add_argument("--origin-y", type=float, help="calibration origin y in pixels")
    parser.add_argument(
        "--max-objects",
        type=int,
        default=1,
        help=(
            "track up to N objects; values above 1 use the multi-object providers "
            "and run the kernel once per associated track"
        ),
    )
    parser.add_argument("--no-arcs", action="store_true", help="skip apex-to-apex arc analysis")
    parser.add_argument("--no-render", action="store_true", help="do not write the overlay video")
    parser.add_argument("--force-fallback", action="store_true", help="use the Python kernel fallback")
    arguments = parser.parse_args()

    calibration = None
    provided = {
        "reference_px": arguments.reference_px,
        "reference_m": arguments.reference_m,
        "origin_x": arguments.origin_x,
        "origin_y": arguments.origin_y,
    }
    supplied = {key: value for key, value in provided.items() if value is not None}
    if supplied:
        missing = [key for key, value in provided.items() if value is None]
        if missing:
            parser.error(f"calibration requires all of reference-px, reference-m, origin-x, origin-y (missing {', '.join(missing)})")
        calibration = {key: float(value) for key, value in supplied.items()}

    tracking_options = None
    if arguments.tracking_options:
        try:
            tracking_options = json.loads(arguments.tracking_options)
        except json.JSONDecodeError:
            parser.error("--tracking-options must be a JSON object")
        if not isinstance(tracking_options, dict):
            parser.error("--tracking-options must be a JSON object")

    from pathlib import Path

    common = {
        "method": arguments.method,
        "region": arguments.region,
        "bbox": arguments.bbox,
        "tracking_options": tracking_options,
        "calibration": calibration,
        "segment_arcs": not arguments.no_arcs,
        "render": not arguments.no_render,
        "max_objects": arguments.max_objects,
    }

    if len(arguments.videos) > 1:
        batch = run_batch(arguments.videos, output_dir=arguments.out, **common)
        destination = Path(arguments.out) if arguments.out else Path("lenslab-batch")
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "batch.json").write_text(json.dumps(batch, indent=2) + "\n")
        print(f"{'clip':40s} {'ok':3s} {'provider':22s} {'impacts':7s} {'interval':9s} {'gravity':>10s}")
        for clip in batch["clips"]:
            if not clip["ok"]:
                print(f"{Path(clip['source']).name:40s} ERR  {clip['error']}")
                continue
            derived = clip["derived"]
            interval = derived.get("bounce_interval_s_median")
            gravity = derived.get("gravity_px_s2_median")
            print(
                f"{Path(clip['source']).name:40s} ok   {clip['provider']:22s} "
                f"{derived.get('confirmed_bounce_count', 0):<7d} "
                f"{(f'{interval:.3f}' if interval is not None else '-'):9s} "
                f"{(f'{gravity:.0f}' if gravity is not None else '-'):>10s}"
            )
        print(f"\nwrote {destination / 'batch.json'}")
        raise SystemExit(0 if batch["summary"]["failed"] == 0 else 1)

    try:
        output = run_pipeline(
            arguments.videos[0],
            output_dir=arguments.out,
            use_rust=not arguments.force_fallback,
            **common,
        )
    except Exception as error:  # noqa: BLE001 - CLI reports any pipeline failure uniformly
        parser.error(str(error))

    sys.stdout.write(Path(output.paths["summary"]).read_text())
    print(
        f"wrote {', '.join(output.paths.keys())} to {output.output_dir}",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
