"use client";

import * as React from "react";
import { Box, Info, RotateCcw, Sparkles } from "lucide-react";
import type { World3D } from "@/lib/types";

const STATUS_LABEL: Record<string, string> = {
  reconstructed: "3D reconstructed",
  depth_estimated: "3D scene · monocular depth",
  depth_scene_only: "3D depth scene",
  sparse_scene_only: "Sparse scene only",
  static_camera_bearing_only: "Static camera · bearing-only",
  unavailable: "3D unavailable",
  failed: "3D failed",
  disabled: "3D disabled",
};

function statusTone(status: string): string {
  if (status === "reconstructed" || status === "depth_estimated") {
    return "border-emerald-400/25 bg-emerald-400/10 text-emerald-200";
  }
  if (status === "static_camera_bearing_only" || status === "sparse_scene_only" || status === "depth_scene_only") {
    return "border-amber-400/25 bg-amber-400/10 text-amber-200";
  }
  return "border-white/10 bg-white/[0.04] text-white/55";
}

function providerLabel(provider: string): string {
  if (provider === "midas_depth_cpu") return "MiDaS depth prior · CPU";
  if (provider === "opencv_sfm") return "OpenCV SfM · CPU";
  if (provider === "lingbot-map") return "LingBot-Map";
  return provider;
}

interface Projected {
  sx: number;
  sy: number;
  depth: number;
}

interface Quad {
  indices: [number, number, number, number];
  color: [number, number, number];
  center: [number, number, number];
}

function rotatePoint(point: number[], center: number[], scale: number, yaw: number, pitch: number) {
  const x = (point[0] - center[0]) * scale;
  const y = (point[1] - center[1]) * scale;
  const z = (point[2] - center[2]) * scale;
  const cosY = Math.cos(yaw);
  const sinY = Math.sin(yaw);
  const x1 = x * cosY + z * sinY;
  const z1 = -x * sinY + z * cosY;
  const cosX = Math.cos(pitch);
  const sinX = Math.sin(pitch);
  const y1 = y * cosX - z1 * sinX;
  const z2 = y * sinX + z1 * cosX;
  return { x: x1, y: y1, z: z2 };
}

function projectRotated(rotated: { x: number; y: number; z: number }, width: number, height: number, zoom: number): Projected {
  const distance = Math.max(0.25, 3.1 - rotated.z * 1.2);
  const focal = Math.min(width, height) * 1.02 * zoom;
  return {
    sx: width / 2 + (rotated.x * focal) / distance,
    sy: height / 2 - (rotated.y * focal) / distance,
    depth: rotated.z,
  };
}

export function World3DViewer({
  payload,
  height = 400,
}: {
  payload: World3D;
  height?: number;
}) {
  const canvasRef = React.useRef<HTMLCanvasElement>(null);
  const [yaw, setYaw] = React.useState(0.72);
  const [pitch, setPitch] = React.useState(0.3);
  const [zoom, setZoom] = React.useState(1);
  const [autoRotate, setAutoRotate] = React.useState(false);
  const [showPoints, setShowPoints] = React.useState<boolean | null>(null);
  const dragRef = React.useRef<{ x: number; y: number; yaw: number; pitch: number } | null>(null);

  const points = payload.point_cloud?.points ?? [];
  const colors = payload.point_cloud?.colors ?? [];
  const surface = payload.surface;
  const hasSurface = Boolean(surface && surface.points.length > 0 && surface.rows > 1 && surface.cols > 1);
  const cameraTrajectory = payload.camera?.trajectory ?? [];
  const objectTrajectory = (payload.object_trajectory ?? []).filter(
    (item): item is typeof item & { position: number[] } => Array.isArray(item.position) && item.position.length >= 3,
  );
  const objectPath = objectTrajectory.map((item) => item.position);
  const effectiveShowPoints = showPoints ?? !hasSurface;
  const hasGeometry = points.length > 0 || hasSurface || cameraTrajectory.length > 0 || objectPath.length > 0;

  const geometry = React.useMemo(() => {
    const all: number[][] = [];
    if (surface && surface.points.length > 0) {
      for (const point of surface.points) all.push(point);
    } else {
      for (const point of points) all.push(point);
    }
    for (const point of cameraTrajectory) all.push(point);
    for (const point of objectPath) all.push(point);
    if (all.length === 0) return { center: [0, 0, 0], scale: 1, maxY: 1 };
    const center = [0, 1, 2].map((axis) => {
      const values = all.map((point) => point[axis]).filter((value) => Number.isFinite(value));
      values.sort((a, b) => a - b);
      return values[Math.floor(values.length / 2)] ?? 0;
    });
    let maxDistance = 1e-6;
    let maxY = -Infinity;
    for (const point of all) {
      const distance = Math.hypot(point[0] - center[0], point[1] - center[1], point[2] - center[2]);
      if (Number.isFinite(distance) && distance > maxDistance) maxDistance = distance;
      if (Number.isFinite(point[1]) && point[1] > maxY) maxY = point[1];
    }
    return { center, scale: 1 / maxDistance, maxY: Number.isFinite(maxY) ? maxY : 1 };
  }, [points, surface, cameraTrajectory, objectPath]);

  // Precompute surface quads once from the backend grid (row-major).
  const quads = React.useMemo<Quad[]>(() => {
    if (!hasSurface || !surface) return [];
    const result: Quad[] = [];
    const { rows, cols, points: gridPoints, colors: gridColors } = surface;
    const getColor = (index: number): [number, number, number] => {
      const color = gridColors[index] ?? [150, 165, 185];
      return [Number(color[0]) || 150, Number(color[1]) || 165, Number(color[2]) || 185];
    };
    for (let row = 0; row < rows - 1; row += 1) {
      for (let col = 0; col < cols - 1; col += 1) {
        const i0 = row * cols + col;
        const i1 = i0 + 1;
        const i2 = i0 + cols + 1;
        const i3 = i0 + cols;
        const p0 = gridPoints[i0];
        const p1 = gridPoints[i1];
        const p2 = gridPoints[i2];
        const p3 = gridPoints[i3];
        if (!p0 || !p1 || !p2 || !p3) continue;
        if (![...p0, ...p1, ...p2, ...p3].every((value) => Number.isFinite(value))) continue;
        const c0 = getColor(i0);
        const c1 = getColor(i1);
        const c2 = getColor(i2);
        const c3 = getColor(i3);
        result.push({
          indices: [i0, i1, i2, i3],
          color: [
            Math.round((c0[0] + c1[0] + c2[0] + c3[0]) / 4),
            Math.round((c0[1] + c1[1] + c2[1] + c3[1]) / 4),
            Math.round((c0[2] + c1[2] + c2[2] + c3[2]) / 4),
          ],
          center: [
            (p0[0] + p1[0] + p2[0] + p3[0]) / 4,
            (p0[1] + p1[1] + p2[1] + p3[1]) / 4,
            (p0[2] + p1[2] + p2[2] + p3[2]) / 4,
          ],
        });
      }
    }
    return result;
  }, [hasSurface, surface]);

  React.useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !hasGeometry) return;
    const rect = canvas.getBoundingClientRect();
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const cssWidth = Math.max(280, rect.width);
    const cssHeight = height;
    canvas.width = Math.round(cssWidth * dpr);
    canvas.height = Math.round(cssHeight * dpr);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, cssWidth, cssHeight);

    // Studio backdrop gradient.
    const background = ctx.createRadialGradient(
      cssWidth * 0.5,
      cssHeight * 0.38,
      20,
      cssWidth * 0.5,
      cssHeight * 0.45,
      Math.max(cssWidth, cssHeight) * 0.75,
    );
    background.addColorStop(0, "#171a22");
    background.addColorStop(0.55, "#101116");
    background.addColorStop(1, "#090a0d");
    ctx.fillStyle = background;
    ctx.fillRect(0, 0, cssWidth, cssHeight);

    const projectPoint = (point: number[]): Projected =>
      projectRotated(rotatePoint(point, geometry.center, geometry.scale, yaw, pitch), cssWidth, cssHeight, zoom);

    // 3D reference floor grid below the scene.
    const gridY = geometry.maxY + (1 / geometry.scale) * 0.06;
    const floorY = (gridY - geometry.center[1]) * geometry.scale;
    const gridExtent = 1.45;
    ctx.lineWidth = 0.8;
    for (let index = -6; index <= 6; index += 1) {
      const fraction = index / 6;
      const pointsA = [
        [fraction * gridExtent, floorY / geometry.scale + geometry.center[1], -gridExtent],
        [fraction * gridExtent, floorY / geometry.scale + geometry.center[1], gridExtent],
      ].map((point) => projectRotated(rotatePoint(point, geometry.center, geometry.scale, yaw, pitch), cssWidth, cssHeight, zoom));
      const pointsB = [
        [-gridExtent, floorY / geometry.scale + geometry.center[1], fraction * gridExtent],
        [gridExtent, floorY / geometry.scale + geometry.center[1], fraction * gridExtent],
      ].map((point) => projectRotated(rotatePoint(point, geometry.center, geometry.scale, yaw, pitch), cssWidth, cssHeight, zoom));
      ctx.strokeStyle = "rgba(125, 160, 220, 0.09)";
      ctx.beginPath();
      ctx.moveTo(pointsA[0].sx, pointsA[0].sy);
      ctx.lineTo(pointsA[1].sx, pointsA[1].sy);
      ctx.stroke();
      ctx.beginPath();
      ctx.moveTo(pointsB[0].sx, pointsB[0].sy);
      ctx.lineTo(pointsB[1].sx, pointsB[1].sy);
      ctx.stroke();
    }

    // Textured surface mesh (depth prior / dense reconstruction), shaded and
    // painted back-to-front so the scene reads as a volume rather than dots.
    if (hasSurface && surface && quads.length > 0) {
      const gridPoints = surface.points;
      const projected = new Map<number, Projected>();
      for (let index = 0; index < gridPoints.length; index += 1) {
        projected.set(index, projectPoint(gridPoints[index]));
      }
      const light = { x: 0.35, y: -0.55, z: 0.76 };
      const lightLength = Math.hypot(light.x, light.y, light.z);
      light.x /= lightLength;
      light.y /= lightLength;
      light.z /= lightLength;
      const rendered = quads
        .map((quad) => {
          const [i0, i1, i2, i3] = quad.indices;
          const p0 = projected.get(i0);
          const p1 = projected.get(i1);
          const p2 = projected.get(i2);
          const p3 = projected.get(i3);
          if (!p0 || !p1 || !p2 || !p3) return null;
          const p0w = gridPoints[i0];
          const p1w = gridPoints[i1];
          const p3w = gridPoints[i3];
          const ux = p1w[0] - p0w[0];
          const uy = p1w[1] - p0w[1];
          const uz = p1w[2] - p0w[2];
          const vx = p3w[0] - p0w[0];
          const vy = p3w[1] - p0w[1];
          const vz = p3w[2] - p0w[2];
          let nx = uy * vz - uz * vy;
          let ny = uz * vx - ux * vz;
          let nz = ux * vy - uy * vx;
          const nLength = Math.hypot(nx, ny, nz) || 1;
          nx /= nLength;
          ny /= nLength;
          nz /= nLength;
          // Rotate normal with the view so shading follows the scene.
          const rotatedNormal = rotatePoint([nx, ny, nz], [0, 0, 0], 1, yaw, pitch);
          const diffuse = Math.abs(rotatedNormal.x * light.x + rotatedNormal.y * light.y + rotatedNormal.z * light.z);
          const depthCenter = projectPoint(quad.center);
          const depthFade = Math.max(0.48, Math.min(1, 0.9 - depthCenter.depth * 0.24));
          const shade = (0.58 + 0.52 * diffuse) * depthFade;
          return {
            quad,
            p0,
            p1,
            p2,
            p3,
            depth: depthCenter.depth,
            fill: `rgb(${Math.min(255, Math.round(quad.color[0] * shade))}, ${Math.min(255, Math.round(quad.color[1] * shade))}, ${Math.min(255, Math.round(quad.color[2] * shade))})`,
          };
        })
        .filter((item): item is NonNullable<typeof item> => item !== null)
        .sort((a, b) => a.depth - b.depth);
      for (const item of rendered) {
        ctx.beginPath();
        ctx.moveTo(item.p0.sx, item.p0.sy);
        ctx.lineTo(item.p1.sx, item.p1.sy);
        ctx.lineTo(item.p2.sx, item.p2.sy);
        ctx.lineTo(item.p3.sx, item.p3.sy);
        ctx.closePath();
        ctx.fillStyle = item.fill;
        ctx.fill();
        ctx.strokeStyle = item.fill;
        ctx.lineWidth = 0.55;
        ctx.stroke();
      }
    }

    // Point cloud (when no surface, or when the user enables the overlay).
    if (effectiveShowPoints && points.length > 0) {
      const projectedCloud = points
        .map((point, index) => {
          if (!Array.isArray(point) || point.length < 3) return null;
          if (!point.every((value) => Number.isFinite(value))) return null;
          const projectedPoint = projectPoint(point);
          const color = colors[index] ?? [150, 175, 205];
          return { ...projectedPoint, color };
        })
        .filter((item): item is NonNullable<typeof item> => item !== null)
        .sort((a, b) => a.depth - b.depth);
      for (const point of projectedCloud) {
        const size = Math.max(1.4, Math.min(3.6, 2.6 - point.depth * 0.35));
        ctx.fillStyle = `rgba(${Math.round(point.color[0] ?? 150)}, ${Math.round(point.color[1] ?? 175)}, ${Math.round(point.color[2] ?? 205)}, ${hasSurface ? 0.45 : 0.78})`;
        ctx.beginPath();
        ctx.arc(point.sx, point.sy, size / 2, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    // Camera trajectory (amber) with small camera glyphs.
    const validCamera = cameraTrajectory.filter((point) => Array.isArray(point) && point.length >= 3);
    if (validCamera.length > 0) {
      const projectedCamera = validCamera.map((point) => projectPoint(point));
      if (projectedCamera.length >= 2) {
        ctx.strokeStyle = "rgba(251, 191, 36, 0.82)";
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        projectedCamera.forEach((point, index) => {
          if (index === 0) ctx.moveTo(point.sx, point.sy);
          else ctx.lineTo(point.sx, point.sy);
        });
        ctx.stroke();
      }
      projectedCamera.forEach((point, index) => {
        if (projectedCamera.length > 12 && index % 2 !== 0) return;
        ctx.fillStyle = "rgba(251, 191, 36, 0.95)";
        ctx.beginPath();
        ctx.arc(point.sx, point.sy, 2.4, 0, Math.PI * 2);
        ctx.fill();
      });
    }

    // Object trajectory with a time gradient (cyan start -> magenta end).
    if (objectPath.length > 0) {
      const projectedObject = objectPath.map((point) => projectPoint(point));
      for (let index = 0; index < projectedObject.length - 1; index += 1) {
        const fraction = index / Math.max(1, projectedObject.length - 1);
        const red = Math.round(125 + 120 * fraction);
        const green = Math.round(211 - 110 * fraction);
        const blue = Math.round(252 - 5 * fraction);
        ctx.strokeStyle = `rgba(${red}, ${green}, ${blue}, 0.95)`;
        ctx.lineWidth = 2.2;
        ctx.beginPath();
        ctx.moveTo(projectedObject[index].sx, projectedObject[index].sy);
        ctx.lineTo(projectedObject[index + 1].sx, projectedObject[index + 1].sy);
        ctx.stroke();
      }
      projectedObject.forEach((point, index) => {
        const fraction = index / Math.max(1, projectedObject.length - 1);
        const isLast = index === projectedObject.length - 1;
        ctx.fillStyle = isLast
          ? "#ffffff"
          : `rgb(${Math.round(125 + 120 * fraction)}, ${Math.round(211 - 110 * fraction)}, ${Math.round(252 - 5 * fraction)})`;
        ctx.beginPath();
        ctx.arc(point.sx, point.sy, isLast ? 3.6 : 1.7, 0, Math.PI * 2);
        ctx.fill();
        if (isLast) {
          ctx.strokeStyle = "rgba(255,255,255,0.55)";
          ctx.lineWidth = 1.4;
          ctx.beginPath();
          ctx.arc(point.sx, point.sy, 6.5, 0, Math.PI * 2);
          ctx.stroke();
        }
      });
    }

    // Axis triad.
    const origin = { x: 40, y: cssHeight - 34 };
    const triad = [
      { label: "X", color: "#fb7185", vector: [1, 0, 0] },
      { label: "Y", color: "#34d399", vector: [0, 1, 0] },
      { label: "Z", color: "#7db4ff", vector: [0, 0, 1] },
    ];
    for (const axis of triad) {
      const rotated = rotatePoint(axis.vector, [0, 0, 0], 1, yaw, pitch);
      const nx = origin.x + rotated.x * 24;
      const ny = origin.y - rotated.y * 24;
      ctx.strokeStyle = axis.color;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(origin.x, origin.y);
      ctx.lineTo(nx, ny);
      ctx.stroke();
      ctx.fillStyle = axis.color;
      ctx.font = "10px sans-serif";
      ctx.fillText(axis.label, nx + 3, ny + 3);
    }
  }, [cameraTrajectory, colors, effectiveShowPoints, geometry, hasGeometry, hasSurface, height, objectPath, pitch, points, quads, surface, yaw, zoom]);

  React.useEffect(() => {
    if (!autoRotate) return;
    const timer = window.setInterval(() => setYaw((value) => value + 0.018), 50);
    return () => window.clearInterval(timer);
  }, [autoRotate]);

  React.useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !hasGeometry) return;
    const handleWheel = (event: WheelEvent) => {
      event.preventDefault();
      setZoom((value) => Math.max(0.45, Math.min(3.2, value * (event.deltaY < 0 ? 1.09 : 0.92))));
    };
    canvas.addEventListener("wheel", handleWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", handleWheel);
  }, [hasGeometry]);

  const resetView = () => {
    setYaw(0.72);
    setPitch(0.3);
    setZoom(1);
    setAutoRotate(false);
  };

  const status = payload.status || "unavailable";
  const frame = payload.world_frame ?? {};
  const objectCount = objectTrajectory.length;
  const depthNote = frame.note;

  return (
    <div className="rounded-2xl border border-white/[0.07] bg-[#151518]/85 p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex size-7 items-center justify-center rounded-lg border border-white/[0.08] bg-white/[0.04] text-[#9bb9ff]">
              <Box className="size-3.5" />
            </div>
            <h3 className="text-sm font-semibold tracking-tight text-white/90">3D world reconstruction</h3>
            <span className={`rounded-full border px-2 py-0.5 text-[10px] ${statusTone(status)}`}>
              {STATUS_LABEL[status] ?? status.replace(/_/g, " ")}
            </span>
            {payload.fallback_used ? (
              <span className="rounded-full border border-amber-400/20 bg-amber-400/10 px-2 py-0.5 text-[9px] text-amber-200">
                fallback used
              </span>
            ) : null}
          </div>
          <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-white/40">
            <span>provider: {providerLabel(payload.provider)}</span>
            {payload.timing_s !== undefined && payload.timing_s !== null ? <span>{payload.timing_s.toFixed(2)} s</span> : null}
            {hasSurface ? (
              <span>
                {surface?.rows}×{surface?.cols} textured surface
              </span>
            ) : null}
            <span>{payload.point_cloud?.count ?? 0} points</span>
            <span>{payload.camera?.poses?.length ?? 0} camera pose{payload.camera?.poses?.length === 1 ? "" : "s"}</span>
            <span>{objectCount} object samples</span>
            <span>{frame.scale_calibrated ? "metric scale" : "scale-arbitrary"}</span>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {hasSurface ? (
            <button
              type="button"
              onClick={() => setShowPoints((value) => !(value ?? false))}
              className={`rounded-lg border px-2 py-1 text-[10px] transition-colors ${
                effectiveShowPoints
                  ? "border-[#7db4ff]/40 bg-[#7db4ff]/10 text-[#a8c8ff]"
                  : "border-white/[0.08] bg-white/[0.03] text-white/50 hover:text-white"
              }`}
            >
              {effectiveShowPoints ? "Hide points" : "Show points"}
            </button>
          ) : null}
          <button
            type="button"
            onClick={() => setAutoRotate((value) => !value)}
            className={`rounded-lg border px-2 py-1 text-[10px] transition-colors ${
              autoRotate
                ? "border-[#7db4ff]/40 bg-[#7db4ff]/10 text-[#a8c8ff]"
                : "border-white/[0.08] bg-white/[0.03] text-white/50 hover:text-white"
            }`}
          >
            {autoRotate ? "Stop orbit" : "Orbit"}
          </button>
          <button
            type="button"
            onClick={resetView}
            className="inline-flex items-center gap-1 rounded-lg border border-white/[0.08] bg-white/[0.03] px-2 py-1 text-[10px] text-white/50 transition-colors hover:text-white"
          >
            <RotateCcw className="size-3" /> Reset
          </button>
        </div>
      </div>

      {hasGeometry ? (
        <div className="relative mt-3 overflow-hidden rounded-xl border border-white/[0.05] bg-[#0b0c10]">
          <canvas
            ref={canvasRef}
            style={{ height, touchAction: "none" }}
            className="block h-auto w-full cursor-grab active:cursor-grabbing"
            onPointerDown={(event) => {
              event.currentTarget.setPointerCapture(event.pointerId);
              dragRef.current = { x: event.clientX, y: event.clientY, yaw, pitch };
            }}
            onPointerMove={(event) => {
              const drag = dragRef.current;
              if (!drag) return;
              const dx = event.clientX - drag.x;
              const dy = event.clientY - drag.y;
              setYaw(drag.yaw - dx * 0.008);
              setPitch(Math.max(-1.35, Math.min(1.35, drag.pitch + dy * 0.008)));
            }}
            onPointerUp={(event) => {
              dragRef.current = null;
              try {
                event.currentTarget.releasePointerCapture(event.pointerId);
              } catch {
                // pointer capture may already be released
              }
            }}
            onPointerCancel={() => {
              dragRef.current = null;
            }}
          />
          <div className="pointer-events-none absolute left-3 top-3 flex flex-col gap-1 text-[10px]">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-black/45 px-2 py-0.5 text-white/65 backdrop-blur">
              <span className="size-1.5 rounded-full bg-[#7db4ff]" /> scene surface / cloud
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-black/45 px-2 py-0.5 text-white/65 backdrop-blur">
              <span className="size-1.5 rounded-full bg-gradient-to-r from-[#7dd3fc] to-[#f472b6]" /> object trajectory (time)
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-black/45 px-2 py-0.5 text-white/65 backdrop-blur">
              <span className="size-1.5 rounded-full bg-amber-400" /> camera
            </span>
          </div>
          <div className="pointer-events-none absolute bottom-2 right-3 rounded-full border border-white/10 bg-black/45 px-2 py-0.5 text-[9px] text-white/45 backdrop-blur">
            drag to orbit · scroll to zoom
          </div>
        </div>
      ) : (
        <div className="mt-3 flex min-h-[140px] flex-col items-center justify-center rounded-xl border border-dashed border-white/[0.08] bg-[#101013] px-4 text-center">
          <Sparkles className="size-5 text-white/20" />
          <p className="mt-2 text-xs text-white/45">
            {payload.warnings?.[0] || "No 3D geometry is available for this clip."}
          </p>
        </div>
      )}

      {depthNote ? (
        <div className="mt-2.5 flex items-start gap-1.5 rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-[10px] leading-relaxed text-white/45">
          <Info className="mt-[1px] size-3 shrink-0 text-amber-300/70" />
          <span>{depthNote}</span>
        </div>
      ) : null}

      {(payload.warnings?.length ?? 0) > 0 || (payload.limitations?.length ?? 0) > 0 || payload.provider_error ? (
        <details className="mt-2 text-[10px] text-white/40">
          <summary className="cursor-pointer select-none text-white/45 hover:text-white/70">
            Accuracy, warnings &amp; limitations
          </summary>
          <div className="mt-2 space-y-1.5 rounded-lg border border-white/[0.06] bg-white/[0.02] p-3">
            {payload.provider_error ? (
              <div className="text-amber-200/80">Configured backend issue: {payload.provider_error}</div>
            ) : null}
            {payload.warnings?.map((warning) => (
              <div key={warning} className="text-amber-200/80">• {warning}</div>
            ))}
            {payload.limitations?.map((item) => (
              <div key={item}>• {item}</div>
            ))}
            {payload.accuracy && Object.keys(payload.accuracy).length > 0 ? (
              <div className="pt-1 font-mono text-[9px] text-white/30">
                accuracy: {JSON.stringify(payload.accuracy)}
              </div>
            ) : null}
          </div>
        </details>
      ) : null}
    </div>
  );
}
