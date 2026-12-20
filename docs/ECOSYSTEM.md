# External ecosystem assessment (25 repositories)

LensLab's production core stays lightweight: **NumPy + OpenCV + FastAPI (and
optional SciPy)**. The projects below were inspected (README, repository
metadata, license metadata) to generalize Video Lab beyond ball bounce/plant
growth without making heavy GPU stacks mandatory. Runtime availability is
reported by `GET /v1/ecosystem`.

| Repository | License | Role | How LensLab uses / integrates it |
| --- | --- | --- | --- |
| [facebookresearch/vggt](https://github.com/facebookresearch/vggt) | metadata NOASSERTION (check license file/weights) | Feed-forward multi-view geometry | Optional 3D provider; not bundled (PyTorch + weights). Monocular scale ambiguity must be recorded. |
| [colmap/colmap](https://github.com/colmap/colmap) | new BSD (README) | Structure-from-Motion / MVS | Optional CLI backend for calibrated multi-view scenes. |
| [facebookresearch/co-tracker](https://github.com/facebookresearch/co-tracker) | metadata NOASSERTION | Dense point tracking | Optional point tracker; license/weights review required before bundling. |
| [facebookresearch/sam2](https://github.com/facebookresearch/sam2) | Apache-2.0 | Prompted video segmentation | Existing optional adapter in `lenslab_video/sam2_adapter.py`; heavier than CPU classical path. |
| [isl-org/Open3D](https://github.com/isl-org/Open3D) | MIT license file (metadata NOASSERTION) | 3D point clouds/meshes | Optional consumer for multi-view point clouds and registration. |
| [NVIDIA/warp](https://github.com/NVIDIA/warp) | Apache-2.0 | GPU differentiable simulation | Optional simulation verifier for physics models. |
| [naver/dust3r](https://github.com/naver/dust3r) | metadata NOASSERTION | Pose-free dense stereo / point maps | Optional 3D provider; license/weights require review. |
| [nerfstudio-project/nerfstudio](https://github.com/nerfstudio-project/nerfstudio) | Apache-2.0 | NeRF / Gaussian splatting | Optional offline 3D reconstruction workflow. |
| [google-deepmind/tapnet](https://github.com/google-deepmind/tapnet) | Apache-2.0 | Tracking Any Point models | Optional point-tracking provider (JAX/TF + weights). |
| [napari/napari](https://github.com/napari/napari) | BSD-3-Clause | Multi-dimensional image viewer | Optional desktop viewer for exported frames/tracks. |
| [NVIDIA/physicsnemo](https://github.com/NVIDIA/physicsnemo) | Apache-2.0 | Physics-informed ML / neural operators | Optional GPU physics-AI workflow. |
| [newton-physics/newton](https://github.com/newton-physics/newton) | Apache-2.0 | Warp-based physics simulation | Optional simulation comparison backend. |
| [scikit-image/scikit-image](https://github.com/scikit-image/scikit-image) | BSD-3-Clause (metadata NOASSERTION) | Blob/LoG detection, morphology, region props | Algorithm reference; `lenslab_video.particle_tracker` implements intensity-weighted DoG + connected components with OpenCV/NumPy so it runs on a CPU-only hackathon/Python 3.15 environment where wheels were unavailable. |
| [soft-matter/trackpy](https://github.com/soft-matter/trackpy) | BSD-3-Clause (metadata NOASSERTION) | Particle locating, linking, MSD | Workflow reference; LensLab combines Kalman + Hungarian linking with MSD/diffusion fitting (`physics.diffusion`). Validated on trackpy's own real 1-µm latex-sphere sequence. |
| [voxel51/fiftyone](https://github.com/voxel51/fiftyone) | Apache-2.0 | Dataset curation/inspection | Optional export/inspection workflow for tracks/datasets. |
| [borglab/gtsam](https://github.com/borglab/gtsam) | BSD-style (repository license) | Factor-graph smoothing/SLAM | Optional trajectory/calibration smoother for future 3D workflows. |
| [pydata/xarray](https://github.com/pydata/xarray) | Apache-2.0 | Labeled N-D arrays | Optional labeled-array/NetCDF export target. |
| [zarr-developers/zarr-python](https://github.com/zarr-developers/zarr-python) | MIT | Chunked compressed arrays | Optional large video/track artifact storage target. |
| [Robbyant/lingbot-map](https://github.com/Robbyant/lingbot-map) | Apache-2.0 | Feed-forward streaming 3D reconstruction | Primary optional 3D backend through `tools/lingbot_map_runner.py` (`LINGBOT_MAP_PYTHON`/`LINGBOT_MAP_MODEL`; needs CUDA + weights). Returns camera poses, world points, point cloud and object 3D samples. |
| [Robbyant/lingbot-map-v2](https://github.com/Robbyant/lingbot-map-v2) | Apache-2.0 | Reconsolidatable streaming 3D reconstruction | Optional LingBot-Map 2.0 backend via the same runner contract. |
| [robbyant-research/Map2SLAM](https://github.com/robbyant-research/Map2SLAM) | see repository | Real-time SLAM on LingBot-Map | Optional external command adapter (`LENSLAB_3D_COMMAND` + `result.json` contract). |
| [naver/mast3r](https://github.com/naver/mast3r) | see repository (metadata NOASSERTION) | Matching-aware dense stereo | Optional external command adapter for dense point maps. |
| [CUT3R/CUT3R](https://github.com/CUT3R/CUT3R) | see repository (metadata NOASSERTION) | Continuous 3D reconstruction transformer | Optional external command adapter for streaming point maps. |
| [isl-org/MiDaS](https://github.com/isl-org/MiDaS) | MIT | Monocular relative depth | Optional CPU depth prior (`midas_depth_cpu`) via MiDaS v2.1 Small ONNX + OpenCV DNN; builds a textured 3D scene surface and lifts tracked object pixels in 3D. Model not bundled (`tools/download_depth_model.py`). |
| [cvat-ai/cvat](https://github.com/cvat-ai/cvat) | MIT | Annotation platform | Optional annotation exchange/ground-truth workflow. |

## Implemented generalizations

- **Video Lab modes**: `motion` (mechanics + momentum vectors, kinetic energy,
  impulse, oscillation detection), `growth` (biology area/growth), `color`
  (chemistry-adjacent color kinetics), `particles` (multi-particle/cell
  tracking, MSD, diffusion coefficient, anomalous exponent), `photometry`
  (background-subtracted aperture light curves + periodicity).
- **Domain engine**: added `physics.diffusion` for MSD power-law fitting
  (`MSD = 2·d·D·τ^α`), alongside chemistry spectra/calibration, biology
  growth/Michaelis-Menten, physics decay/oscillation, astronomy periodicity,
  materials stress-strain, earth seasonal trend, neuroscience spike rate.
- **Runtime capability endpoint**: `GET /v1/ecosystem` checks all 19 projects
  (modules/binaries) and returns availability, license notes, roles and
  integration status. Heavy optional providers fail gracefully when absent.

## Deliberate boundaries

- Heavy neural models (SAM 2, CoTracker, TAPNet, VGGT, DUSt3R, Nerfstudio,
  PhysicsNeMo, Newton, Warp) are not auto-downloaded and are not required for
  the app to work. Their weights/licensing and GPU dependencies need explicit
  deployment decisions.
- No GPU is assumed. Geometry/3D backends are optional so a monocular video is
  never silently given a fake metric scale. The built-in CPU fallback is a
  sparse ORB/essential-matrix chain; static-camera clips are labelled
  `static_camera_bearing_only` (fronto-parallel bearing projection, no invented
  depth), while LingBot-Map/VGGT/DUSt3R/etc. can be plugged in for dense or
  learned reconstruction. `result.json` contract is documented in `docs/API.md`.
- Scientific graphs are computed deterministically by `lenslab_graphs.py`;
  vision models only pick recipe IDs/profiles from a fixed catalog, so the AI
  never fabricates plotted numbers.
- The MiDaS Small ONNX model (32 MB, `tools/download_depth_model.py`) is an
  existing-project CPU depth prior; it turns static-camera clips into a
  textured relative-depth 3D surface instead of flat dots. It remains
  scale-ambiguous and is clearly labelled `monocular_relative_depth_prior`.
  Place it at `var/models/midas_v21_small.onnx` or set `LENSLAB_DEPTH_MODEL`.
- Validation uses real internet data/videos; see
  [`FRONTIER_VALIDATION.md`](FRONTIER_VALIDATION.md) and
  [`REAL_DATA_VALIDATION.md`](REAL_DATA_VALIDATION.md).
