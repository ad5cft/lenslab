#!/usr/bin/env python3
"""Headless LingBot-Map adapter used by LensLab's optional 3D backend.

Run this script inside the LingBot-Map environment (PyTorch + CUDA + model
checkpoint).  It performs the heavy feed-forward streaming reconstruction and
writes a compact JSON contract (camera poses, sampled point cloud, object
observation 3D positions) that LensLab reads in ``lenslab_3d.py``.

Example::

    python tools/lingbot_map_runner.py \
        --video_path clip.mp4 \
        --model_path /path/to/lingbot-map.pt \
        --output_dir /tmp/out \
        --observations_json observations.json \
        --fps 2 --use_sdpa

``observations.json`` is a list of ``{"timestamp_s", "u", "v", "normalized"}``.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="LensLab headless LingBot-Map runner")
    parser.add_argument("--video_path", required=True)
    parser.add_argument("--model_path", required=True)
    parser.add_argument("--output_dir", required=True)
    parser.add_argument("--repo", default=None, help="optional LingBot-Map repository path")
    parser.add_argument("--observations_json", default=None)
    parser.add_argument("--fps", type=int, default=2)
    parser.add_argument("--mode", default="streaming", choices=["streaming", "windowed"])
    parser.add_argument("--max_frames", type=int, default=24)
    parser.add_argument("--image_size", type=int, default=518)
    parser.add_argument("--patch_size", type=int, default=14)
    parser.add_argument("--device", default=None)
    parser.add_argument("--use_sdpa", action="store_true", default=True)
    parser.add_argument("--camera_num_iterations", type=int, default=2)
    parser.add_argument("--num_scale_frames", type=int, default=8)
    parser.add_argument("--keyframe_interval", type=int, default=None)
    parser.add_argument("--max_cloud_points", type=int, default=1500)
    return parser.parse_args()


def _squeeze_array(value):
    """Convert torch tensors/arrays to compact numpy arrays for one sequence."""
    try:
        import torch

        if isinstance(value, torch.Tensor):
            value = value.detach().cpu().float().numpy()
    except ImportError:
        pass
    array = np.asarray(value)
    # Drop leading singleton batch dimensions only (keep frame dimensions).
    while array.ndim > 3 and array.shape[0] == 1:
        array = array[0]
    return array


def _extract_frames(video_path: str, output_dir: Path, fps: int, max_frames: int):
    import cv2

    frames_dir = output_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    capture = cv2.VideoCapture(video_path)
    if not capture.isOpened():
        raise RuntimeError(f"could not open video: {video_path}")
    source_fps = float(capture.get(cv2.CAP_PROP_FPS) or 30.0)
    if not math.isfinite(source_fps) or source_fps <= 0:
        source_fps = 30.0
    interval = max(1, int(round(source_fps / max(1, fps))))
    timestamps: list[float] = []
    paths: list[str] = []
    original_shapes: list[tuple[int, int]] = []
    index = 0
    while len(paths) < max_frames:
        ok, frame = capture.read()
        if not ok or frame is None:
            break
        if index % interval == 0:
            frame_path = frames_dir / f"{len(paths):06d}.jpg"
            cv2.imwrite(str(frame_path), frame)
            paths.append(str(frame_path))
            timestamps.append(round(index / source_fps, 6))
            original_shapes.append((frame.shape[1], frame.shape[0]))
        index += 1
    capture.release()
    if not paths:
        raise RuntimeError("no frames decoded from video")
    return paths, timestamps, original_shapes, source_fps


def _load_observations(path: str | None) -> list[dict]:
    if not path:
        return []
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return [item for item in raw if isinstance(item, dict)]


def _processed_coordinates(
    observation: dict,
    original_shape: tuple[int, int],
    processed_h: int,
    processed_w: int,
    image_size: int,
    patch_size: int,
) -> tuple[int, int] | None:
    """Map an original-frame pixel to LingBot-Map's crop preprocessing grid."""
    orig_w, orig_h = original_shape
    if orig_w <= 0 or orig_h <= 0:
        return None
    if observation.get("normalized"):
        u = float(observation.get("u", 0.0)) * orig_w
        v = float(observation.get("v", 0.0)) * orig_h
    else:
        u = float(observation.get("u", observation.get("x_px", 0.0)))
        v = float(observation.get("v", observation.get("y_px", 0.0)))
    # load_and_preprocess_images(mode="crop"): width -> target image_size,
    # height -> rounded multiple of patch_size, then center crop to image_size.
    new_width = image_size
    new_height = int(round(orig_h * (new_width / float(orig_w)) / patch_size) * patch_size)
    new_height = max(patch_size, new_height)
    scale_x = new_width / float(orig_w)
    scale_y = new_height / float(orig_h)
    x = u * scale_x
    y = v * scale_y
    if new_height > image_size:
        start_y = (new_height - image_size) // 2
        y -= start_y
    x = int(max(0, min(processed_w - 1, round(x))))
    y = int(max(0, min(processed_h - 1, round(y))))
    return x, y


def main() -> int:
    args = _parse_args()
    started = time.time()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    if args.repo:
        sys.path.insert(0, str(Path(args.repo).resolve()))

    import cv2
    import torch
    from lingbot_map.utils.pose_enc import pose_encoding_to_extri_intri
    from lingbot_map.utils.geometry import closed_form_inverse_se3_general
    from lingbot_map.utils.load_fn import load_and_preprocess_images

    if args.mode == "windowed":
        from lingbot_map.models.gct_stream_window import GCTStream
    else:
        from lingbot_map.models.gct_stream import GCTStream

    device_name = args.device or ("cuda" if torch.cuda.is_available() else "cpu")
    device = torch.device(device_name)
    # Frame extraction produces jpg frames consistent with LingBot-Map demo.
    paths, timestamps, original_shapes, source_fps = _extract_frames(
        args.video_path, output_dir, args.fps, args.max_frames
    )
    images = load_and_preprocess_images(
        paths,
        mode="crop",
        image_size=args.image_size,
        patch_size=args.patch_size,
    )
    if images.ndim == 3:
        images = images.unsqueeze(0)
    num_frames = int(images.shape[0])
    if args.keyframe_interval is None:
        args.keyframe_interval = (num_frames + 319) // 320 if num_frames > 320 else 1
    model = GCTStream(
        img_size=args.image_size,
        patch_size=args.patch_size,
        enable_3d_rope=True,
        max_frame_num=1024,
        kv_cache_sliding_window=64,
        kv_cache_scale_frames=args.num_scale_frames,
        kv_cache_cross_frame_special=True,
        kv_cache_include_scale_frames=True,
        use_sdpa=bool(args.use_sdpa),
        camera_num_iterations=args.camera_num_iterations,
    )
    checkpoint = torch.load(args.model_path, map_location=device, weights_only=False)
    state_dict = checkpoint.get("model", checkpoint) if isinstance(checkpoint, dict) else checkpoint
    model.load_state_dict(state_dict, strict=False)
    model = model.to(device).eval()
    if device.type == "cuda":
        dtype = torch.bfloat16 if torch.cuda.get_device_capability()[0] >= 8 else torch.float16
    else:
        dtype = torch.float32
    if dtype != torch.float32 and getattr(model, "aggregator", None) is not None:
        model.aggregator = model.aggregator.to(dtype=dtype)
    images = images.to(device)
    with torch.no_grad(), torch.amp.autocast("cuda", enabled=device.type == "cuda", dtype=dtype):
        if args.mode == "streaming":
            predictions = model.inference_streaming(
                images,
                num_scale_frames=args.num_scale_frames,
                keyframe_interval=args.keyframe_interval,
                output_device=torch.device("cpu"),
            )
        else:
            predictions = model.inference_windowed(
                images,
                window_size=64,
                overlap_size=16,
                num_scale_frames=args.num_scale_frames,
                keyframe_interval=args.keyframe_interval,
                output_device=torch.device("cpu"),
            )
    # Convert camera-head C2W output to W2C extrinsics as in upstream demo.py.
    pose_enc = predictions["pose_enc"]
    extrinsics, intrinsics = pose_encoding_to_extri_intri(pose_enc, images.shape[-2:])
    extrinsic_4x4 = torch.zeros((*extrinsics.shape[:-2], 4, 4), device=extrinsics.device, dtype=extrinsics.dtype)
    extrinsic_4x4[..., :3, :4] = extrinsics
    extrinsic_4x4[..., 3, 3] = 1.0
    extrinsic_4x4 = closed_form_inverse_se3_general(extrinsic_4x4)
    extrinsic_np = _squeeze_array(extrinsic_4x4[..., :3, :4])
    intrinsic_np = _squeeze_array(intrinsics)
    depth_np = _squeeze_array(predictions.get("depth")) if predictions.get("depth") is not None else None
    world_points_np = _squeeze_array(predictions.get("world_points")) if predictions.get("world_points") is not None else None
    world_conf_np = _squeeze_array(predictions.get("world_points_conf")) if predictions.get("world_points_conf") is not None else None
    # Preprocessed images for RGB coloring of the cloud.
    images_cpu = images.detach().cpu().clamp(0, 1).numpy() if isinstance(images, torch.Tensor) else np.asarray(images)
    if images_cpu.ndim == 4 and images_cpu.shape[0] == 1:
        images_cpu = images_cpu[0]
    processed_h, processed_w = int(images.shape[-2]), int(images.shape[-1])

    def frame_matrix(array, index):
        if array is None:
            return None
        arr = np.asarray(array)
        if arr.ndim == 4 and arr.shape[0] == 1:
            arr = arr[0]
        if arr.ndim == 5 and arr.shape[0] == 1:
            arr = arr[0]
        if arr.ndim == 3 and arr.shape[-1] == 3 and index < arr.shape[0]:
            return arr[index]
        if arr.ndim == 4 and arr.shape[0] == 1 and index < arr.shape[1]:
            return arr[0, index]
        if arr.ndim == 2 and index == 0:
            return arr
        if arr.ndim == 3 and arr.shape[0] > index:
            return arr[index]
        return None

    # Normalize world_points shape: expected [S, H, W, 3]; also accept [S, H, W, 1, 3] etc.
    if world_points_np is not None:
        while world_points_np.ndim > 4 and world_points_np.shape[0] == 1:
            world_points_np = world_points_np[0]
        if world_points_np.ndim == 5 and world_points_np.shape[-1] == 1:
            world_points_np = world_points_np[..., 0, :]
        if world_points_np.ndim == 5 and world_points_np.shape[0] == 1:
            world_points_np = world_points_np[0]
    if world_conf_np is not None:
        while world_conf_np.ndim > 3 and world_conf_np.shape[0] == 1:
            world_conf_np = world_conf_np[0]
        if world_conf_np.ndim == 4 and world_conf_np.shape[-1] == 1:
            world_conf_np = world_conf_np[..., 0]

    def world_points_for_frame(index: int):
        if world_points_np is None:
            return None
        arr = np.asarray(world_points_np)
        if arr.ndim == 4 and arr.shape[0] >= index + 1:
            return arr[index]
        if arr.ndim == 3 and index == 0:
            return arr
        return None

    def conf_for_frame(index: int):
        if world_conf_np is None:
            return None
        arr = np.asarray(world_conf_np)
        if arr.ndim == 3 and arr.shape[0] >= index + 1:
            return arr[index]
        if arr.ndim == 2 and index == 0:
            return arr
        return None

    camera_poses = []
    for index in range(min(num_frames, extrinsic_np.shape[0] if extrinsic_np.ndim >= 2 else num_frames)):
        try:
            ext = np.asarray(extrinsic_np[index] if extrinsic_np.ndim >= 2 else extrinsic_np, dtype=np.float64)
        except Exception:
            ext = None
        if ext is None or ext.shape[0] < 3:
            continue
        try:
            rot = ext[:3, :3]
            trans = ext[:3, 3]
            center = -rot.T @ trans
        except Exception:
            continue
        camera_poses.append({
            "frame_index": index,
            "timestamp_s": timestamps[index] if index < len(timestamps) else 0.0,
            "position": [round(float(v), 6) for v in center],
            "rotation_w2c": [[round(float(v), 6) for v in row] for row in rot],
        })
    camera_trajectory = [pose["position"] for pose in camera_poses]

    # Observations: sample world_points at processed pixel coordinates of the
    # nearest reconstructed frame.  world_points are already in world coords.
    observations_payload = _load_observations(args.observations_json)
    object_observations = []
    for item in observations_payload:
        timestamp = item.get("timestamp_s")
        try:
            timestamp = float(timestamp)
        except (TypeError, ValueError):
            continue
        if not timestamps:
            continue
        nearest_index = int(np.argmin(np.abs(np.asarray(timestamps) - timestamp)))
        original_shape = original_shapes[nearest_index] if nearest_index < len(original_shapes) else (processed_w, processed_h)
        coords = _processed_coordinates(item, original_shape, processed_h, processed_w, args.image_size, args.patch_size)
        if coords is None:
            continue
        x, y = coords
        frame_world = world_points_for_frame(nearest_index)
        entry = {"timestamp_s": timestamp, "frame_index": nearest_index}
        if frame_world is not None:
            if frame_world.ndim == 4 and frame_world.shape[-1] == 1:
                frame_world = frame_world[..., 0, :]
            if frame_world.ndim == 3 and frame_world.shape[-1] >= 3:
                fy = int(max(0, min(frame_world.shape[0] - 1, round(y * frame_world.shape[0] / max(1, processed_h)))))
                fx = int(max(0, min(frame_world.shape[1] - 1, round(x * frame_world.shape[1] / max(1, processed_w)))))
                point = frame_world[fy, fx, :3]
                if np.isfinite(point).all():
                    entry["position"] = [round(float(v), 6) for v in point]
                    entry["status"] = "world_points_at_tracked_pixel"
        conf_frame = conf_for_frame(nearest_index)
        if conf_frame is not None:
            fy = int(max(0, min(conf_frame.shape[0] - 1, round(y * conf_frame.shape[0] / max(1, processed_h)))))
            fx = int(max(0, min(conf_frame.shape[1] - 1, round(x * conf_frame.shape[1] / max(1, processed_w)))))
            value = float(conf_frame[fy, fx]) if np.isfinite(conf_frame[fy, fx]) else None
            if value is not None:
                entry["confidence"] = round(value, 4)
        if "position" not in entry:
            entry["position"] = None
            entry["status"] = "no_world_point_prediction"
        object_observations.append(entry)

    # Point cloud: sample a grid from up to 6 frames, keep confident finite points.
    cloud_points = []
    cloud_colors = []
    sampled_frames = list(range(0, num_frames, max(1, num_frames // 6)))[:6]
    grid_step = max(4, int(round(math.sqrt(max(1.0, (processed_h * processed_w) / 120.0)))))
    for index in sampled_frames:
        frame_world = world_points_for_frame(index)
        if frame_world is None or frame_world.ndim != 3 or frame_world.shape[-1] < 3:
            continue
        frame_world = frame_world[..., :3]
        frame_conf = conf_for_frame(index)
        arr = np.asarray(frame_world)
        conf_arr = np.asarray(frame_conf) if frame_conf is not None and frame_conf.shape[:2] == arr.shape[:2] else None
        rgb_img = None
        if isinstance(images_cpu, np.ndarray) and images_cpu.ndim == 4 and index < images_cpu.shape[0]:
            rgb_img = np.transpose(images_cpu[index], (1, 2, 0))
        for gy in range(0, arr.shape[0], grid_step):
            for gx in range(0, arr.shape[1], grid_step):
                point = arr[gy, gx]
                if not np.isfinite(point).all():
                    continue
                if conf_arr is not None and not math.isfinite(float(conf_arr[gy, gx])):
                    continue
                cloud_points.append([round(float(v), 6) for v in point[:3]])
                if rgb_img is not None:
                    color = rgb_img[min(rgb_img.shape[0] - 1, gy), min(rgb_img.shape[1] - 1, gx)]
                    cloud_colors.append([int(max(0, min(255, round(float(c) * 255.0)))) for c in color[:3]])
                else:
                    cloud_colors.append([160, 180, 200])
                if len(cloud_points) >= args.max_cloud_points:
                    break
            if len(cloud_points) >= args.max_cloud_points:
                break
        if len(cloud_points) >= args.max_cloud_points:
            break
    if len(cloud_points) > args.max_cloud_points:
        cloud_points = cloud_points[: args.max_cloud_points]
        cloud_colors = cloud_colors[: args.max_cloud_points]

    result = {
        "provider": "lingbot-map",
        "status": "reconstructed" if cloud_points else "sparse_scene_only",
        "heavy_lifting_project": "Robbyant/lingbot-map",
        "camera": {
            "model": "lingbot-map-gct-stream",
            "intrinsics": _squeeze_array(intrinsic_np).tolist() if intrinsic_np is not None else {},
            "poses": camera_poses,
            "trajectory": camera_trajectory,
        },
        "point_cloud": {
            "points": cloud_points,
            "colors": cloud_colors,
            "sampled_from": int(processed_h * processed_w * len(sampled_frames)),
        },
        "observations": object_observations,
        "world_frame": {
            "scale": "arbitrary",
            "units": "lingbot_model_units",
            "scale_calibrated": False,
            "up_to_scale": True,
            "depth_recoverable": True,
            "note": "feed-forward monocular reconstruction is scale-ambiguous; metric scale requires calibration",
        },
        "accuracy": {
            "frames": num_frames,
            "camera_poses": len(camera_poses),
            "scale_calibrated": False,
            "depth_status": "predicted_world_points",
        },
        "warnings": [],
        "limitations": [
            "LingBot-Map is a monocular feed-forward reconstruction; pose and depth are scale-ambiguous without calibration",
            "long clips are sampled (max_frames/fps) for latency; keep windows/keyframes appropriate for your scene",
        ],
        "parameters": {
            "fps": args.fps,
            "mode": args.mode,
            "image_size": args.image_size,
            "patch_size": args.patch_size,
            "max_frames": args.max_frames,
            "source_fps": source_fps,
            "device": device_name,
        },
        "timing_s": round(time.time() - started, 3),
    }
    (output_dir / "result.json").write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
