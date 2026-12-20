"""Capability registry for optional external science/vision ecosystems.

LensLab's core runs with NumPy + OpenCV + FastAPI. These 19 upstream projects
were evaluated for the Video Lab and multi-domain science expansion; this
module reports honestly what is installed/available in the current deployment
and what each project is used for (or why it remains optional).
"""

from __future__ import annotations

import importlib.util
import shutil
from typing import Any

ECOSYSTEM: list[dict[str, Any]] = [
    {
        "id": "vggt",
        "name": "VGGT",
        "url": "https://github.com/facebookresearch/vggt",
        "license": "see repository (metadata NOASSERTION)",
        "category": "3D vision",
        "role": "Feed-forward multi-view geometry / camera + point-map prediction.",
        "integration": "optional 3D provider; not bundled (needs PyTorch/weights)",
        "modules": ["vggt"],
    },
    {
        "id": "colmap",
        "name": "COLMAP",
        "url": "https://github.com/colmap/colmap",
        "license": "new BSD (per README)",
        "category": "3D reconstruction",
        "role": "Structure-from-Motion and Multi-View Stereo from image collections.",
        "integration": "optional CLI backend for calibrated multi-view scenes",
        "binaries": ["colmap"],
    },
    {
        "id": "co-tracker",
        "name": "CoTracker",
        "url": "https://github.com/facebookresearch/co-tracker",
        "license": "see repository (metadata NOASSERTION)",
        "category": "point tracking",
        "role": "Dense transformer point tracking across video.",
        "integration": "optional point-tracking provider; license/weights require review",
        "modules": ["cotracker"],
    },
    {
        "id": "sam2",
        "name": "SAM 2",
        "url": "https://github.com/facebookresearch/sam2",
        "license": "Apache-2.0",
        "category": "segmentation / tracking",
        "role": "Prompted mask propagation for the selected object.",
        "integration": "optional adapter already in lenslab_video.sam2_adapter",
        "modules": ["sam2"],
    },
    {
        "id": "open3d",
        "name": "Open3D",
        "url": "https://github.com/isl-org/Open3D",
        "license": "MIT (repository license file)",
        "category": "3D processing",
        "role": "Point-cloud/mesh reconstruction, registration and visualization.",
        "integration": "optional point-cloud consumer for multi-view output",
        "modules": ["open3d"],
    },
    {
        "id": "warp",
        "name": "NVIDIA Warp",
        "url": "https://github.com/NVIDIA/warp",
        "license": "Apache-2.0",
        "category": "simulation",
        "role": "GPU-accelerated differentiable kernels and physics.",
        "integration": "optional GPU simulation verifier",
        "modules": ["warp"],
    },
    {
        "id": "dust3r",
        "name": "DUSt3R",
        "url": "https://github.com/naver/dust3r",
        "license": "see repository (metadata NOASSERTION)",
        "category": "3D vision",
        "role": "Pose-free dense stereo / point-map reconstruction.",
        "integration": "optional 3D provider; license/weights require review",
        "modules": ["dust3r"],
    },
    {
        "id": "nerfstudio",
        "name": "Nerfstudio",
        "url": "https://github.com/nerfstudio-project/nerfstudio",
        "license": "Apache-2.0",
        "category": "3D/novel view",
        "role": "NeRF / Gaussian-splatting training and inspection.",
        "integration": "optional offline scene reconstruction workflow",
        "modules": ["nerfstudio", "ns"],
    },
    {
        "id": "tapnet",
        "name": "TAPNet",
        "url": "https://github.com/google-deepmind/tapnet",
        "license": "Apache-2.0",
        "category": "point tracking",
        "role": "Tracking Any Point models (TAPIR/TAPNext).",
        "integration": "optional point-tracking provider; needs JAX/TF + weights",
        "modules": ["tapnet", "jax"],
    },
    {
        "id": "napari",
        "name": "napari",
        "url": "https://github.com/napari/napari",
        "license": "BSD-3-Clause",
        "category": "visualization",
        "role": "Multi-dimensional image/track viewer for desktop exploration.",
        "integration": "optional desktop viewer for exported image stacks/tracks",
        "modules": ["napari"],
    },
    {
        "id": "physicsnemo",
        "name": "PhysicsNeMo",
        "url": "https://github.com/NVIDIA/physicsnemo",
        "license": "Apache-2.0",
        "category": "physics AI",
        "role": "PINN/neural-operator training for PDE/physics surrogates.",
        "integration": "optional GPU physics-AI workflow",
        "modules": ["physicsnemo", "nvidia.physicsnemo"],
    },
    {
        "id": "newton",
        "name": "Newton",
        "url": "https://github.com/newton-physics/newton",
        "license": "Apache-2.0",
        "category": "physics simulation",
        "role": "Warp-based GPU physics simulation for robots/rigid bodies.",
        "integration": "optional simulation comparison backend",
        "modules": ["newton"],
    },
    {
        "id": "scikit-image",
        "name": "scikit-image",
        "url": "https://github.com/scikit-image/scikit-image",
        "license": "BSD-3-Clause",
        "category": "image analysis",
        "role": "Blob/LoG detection, filtering, morphology, region properties.",
        "integration": "algorithm reference; lenslab particle detector mirrors DoG+components with OpenCV/NumPy for CPU portability",
        "modules": ["skimage"],
    },
    {
        "id": "trackpy",
        "name": "trackpy",
        "url": "https://github.com/soft-matter/trackpy",
        "license": "BSD-3-Clause",
        "category": "particle tracking",
        "role": "Particle locating, linking, filtering and MSD/diffusion analysis.",
        "integration": "algorithm reference; LensLab Kalman/Hungarian linking + MSD/diffusion fit mirror the workflow",
        "modules": ["trackpy"],
    },
    {
        "id": "fiftyone",
        "name": "FiftyOne",
        "url": "https://github.com/voxel51/fiftyone",
        "license": "Apache-2.0",
        "category": "dataset curation",
        "role": "Dataset/model inspection and curation.",
        "integration": "optional dataset export/inspection",
        "modules": ["fiftyone"],
    },
    {
        "id": "gtsam",
        "name": "GTSAM",
        "url": "https://github.com/borglab/gtsam",
        "license": "BSD-style (repository license)",
        "category": "estimation",
        "role": "Factor-graph smoothing and mapping for trajectories/calibration.",
        "integration": "optional trajectory/calibration smoother",
        "modules": ["gtsam"],
    },
    {
        "id": "xarray",
        "name": "xarray",
        "url": "https://github.com/pydata/xarray",
        "license": "Apache-2.0",
        "category": "labeled arrays",
        "role": "N-D labeled scientific arrays and NetCDF/Zarr workflows.",
        "integration": "optional export target for multi-dimensional series/tracks",
        "modules": ["xarray"],
    },
    {
        "id": "zarr",
        "name": "Zarr",
        "url": "https://github.com/zarr-developers/zarr-python",
        "license": "MIT",
        "category": "array storage",
        "role": "Chunked compressed N-D array storage for large video/track data.",
        "integration": "optional artifact/export target",
        "modules": ["zarr"],
    },
    {
        "id": "lingbot-map",
        "name": "LingBot-Map",
        "url": "https://github.com/Robbyant/lingbot-map",
        "license": "Apache-2.0",
        "category": "3D reconstruction",
        "role": "Feed-forward streaming 3D reconstruction (camera poses, depth, world points) at ~20 FPS.",
        "integration": "optional primary 3D backend via tools/lingbot_map_runner.py; set LINGBOT_MAP_PYTHON/LINGBOT_MAP_MODEL (needs CUDA + weights)",
        "modules": ["lingbot_map"],
    },
    {
        "id": "lingbot-map-v2",
        "name": "LingBot-Map 2.0",
        "url": "https://github.com/Robbyant/lingbot-map-v2",
        "license": "Apache-2.0",
        "category": "3D reconstruction",
        "role": "Reconsolidatable streaming 3D reconstruction base model.",
        "integration": "optional 3D backend through the same runner contract (set LENSLAB_3D_BACKEND=lingbot-map with v2 environment)",
        "modules": ["lingbot_map"],
    },
    {
        "id": "map2slam",
        "name": "Map2SLAM",
        "url": "https://github.com/robbyant-research/Map2SLAM",
        "license": "see repository",
        "category": "SLAM",
        "role": "Real-time SLAM built on LingBot-Map.",
        "integration": "optional external command adapter (LENSLAB_3D_COMMAND + result.json contract)",
        "modules": [],
    },
    {
        "id": "mast3r",
        "name": "MASt3R",
        "url": "https://github.com/naver/mast3r",
        "license": "see repository (metadata NOASSERTION)",
        "category": "3D vision",
        "role": "Matching-aware dense stereo / point-map reconstruction.",
        "integration": "optional external command adapter (LENSLAB_3D_COMMAND + result.json contract)",
        "modules": ["mast3r"],
    },
    {
        "id": "cut3r",
        "name": "CUT3R",
        "url": "https://github.com/CUT3R/CUT3R",
        "license": "see repository (metadata NOASSERTION)",
        "category": "3D vision",
        "role": "Continuous/streaming 3D reconstruction transformer.",
        "integration": "optional external command adapter (LENSLAB_3D_COMMAND + result.json contract)",
        "modules": ["cut3r"],
    },
    {
        "id": "midas",
        "name": "MiDaS (Intel ISL)",
        "url": "https://github.com/isl-org/MiDaS",
        "license": "MIT",
        "category": "monocular depth",
        "role": "Single-view relative depth estimation (MiDaS v2.1 Small ONNX via OpenCV DNN).",
        "integration": "CPU depth prior for 3D scene surface construction; model at var/models/midas_v21_small.onnx or LENSLAB_DEPTH_MODEL (tools/download_depth_model.py)",
        "modules": [],
    },
    {
        "id": "cvat",
        "name": "CVAT",
        "url": "https://github.com/cvat-ai/cvat",
        "license": "MIT",
        "category": "annotation",
        "role": "Human annotation/ground-truth workflow for image/video tracks.",
        "integration": "optional annotation exchange format (JSON/XML) workflow",
        "binaries": ["cvat"],
    },
]


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def ecosystem_status() -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for entry in ECOSYSTEM:
        modules = list(entry.get("modules", []))
        binaries = list(entry.get("binaries", []))
        present_modules = [module for module in modules if _module_available(module)]
        present_binaries = [binary for binary in binaries if shutil.which(binary)]
        available = bool(present_modules or present_binaries)
        items.append({
            "id": entry["id"],
            "name": entry["name"],
            "url": entry["url"],
            "license": entry["license"],
            "category": entry["category"],
            "role": entry["role"],
            "integration": entry["integration"],
            "available": available,
            "detected_modules": present_modules,
            "detected_binaries": present_binaries,
        })
    return {
        "schema_version": 1,
        "report_kind": "ecosystem_capabilities",
        "summary": {
            "projects": len(items),
            "available": sum(1 for item in items if item["available"]),
            "core_stack": ["numpy", "opencv-python-headless"],
        },
        "items": items,
        "note": (
            "LensLab core runs without these optional projects; availability is detected at runtime. "
            "Heavy AI/3D providers remain optional and require separate dependency/license installation."
        ),
    }


__all__ = ["ECOSYSTEM", "ecosystem_status"]
