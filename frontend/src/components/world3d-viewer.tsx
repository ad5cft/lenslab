"use client";

import * as React from "react";
import { Box, Info, RotateCcw, Sparkles } from "lucide-react";
import type { World3D } from "@/lib/types";

const STATUS_LABEL: Record<string, string> = {
  reconstructed: "3D reconstructed",
  sparse_scene_only: "Sparse scene only",
  static_camera_bearing_only: "Static camera · bearing-only",
  unavailable: "3D unavailable",
  failed: "3D failed",
  disabled: "3D disabled",
};

function statusTone(status: string): string {
  if (status === "reconstructed") return "border-emerald-400/25 bg-emerald-400/10 text-emerald-200";
  if (status === "static_camera_bearing_only" || status === "sparse_scene_only") {
    return "border-amber-400/25 bg-amber-400/10 text-amber-200";
  }
  return "border-white/10 bg-white/[0.04] text-white/55";
}

interface ProjectedPoint {
  sx: number;
  sy: number;
  depth: number;
  r: number;
  g: number;
  b: number;
}

export function World3DViewer({
  payload,
  height = 360,
}: {
  payload: World3D;
  height?: number;
}) {
  const canvasRef = React.useRef<HTMLCanvasElement>(null);
  const [yaw, setYaw] = React.useState(0.65);
  const [pitch, setPitch] = React.useState(0.35);
  const [zoom, setZoom] = React.useState(1);
  const [autoRotate, setAutoRotate] = React.useState(false);
  const dragRef = React.useRef<{ x: number; y: number; yaw: number; pitch: number } | null>(null);

  const points = payload.point_cloud?.points ?? [];
  const colors = payload.point_cloud?.colors ?? [];
  const cameraTrajectory = payload.camera?.trajectory ?? [];
  const objectTrajectory = (payload.object_trajectory ?? []).filter(
    (item): item is typeof item & { position: number[] } => Array.isArray(item.position) && item.position.length >= 3,
  );
  const objectPath = objectTrajectory.map((item) => item.position);

  const hasGeometry = points.length > 0 || cameraTrajectory.length > 0 || objectPath.length > 0;

  // Center/scale geometry for display without mutating the reported payload.
  const geometry = React.useMemo(() => {
    const all: number[][] = [];
    for (const point of points) all.push(point);
    for (const point of cameraTrajectory) all.push(point);
    for (const point of objectPath) all.push(point);
    if (all.length === 0) {
      return { center: [0, 0, 0], scale: 1, all: [] as number[][] };
    }
    const center = [0, 1, 2].map((axis) => {
      const values = all.map((point) => point[axis]).filter((value) => Number.isFinite(value));
      values.sort((a, b) => a - b);
      return values[Math.floor(values.length / 2)] ?? 0;
    });
    let maxDistance = 1e-6;
    for (const point of all) {
      const distance = Math.hypot(point[0] - center[0], point[1] - center[1], point[2] - center[2]);
      if (Number.isFinite(distance) && distance > maxDistance) maxDistance = distance;
    }
    return { center, scale: 1 / maxDistance, all };
  }, [points, cameraTrajectory, objectPath]);

  const project = React.useCallback(
    (point: number[], width: number, canvasHeight: number): ProjectedPoint => {
      const x = (point[0] - geometry.center[0]) * geometry.scale;
      const y = (point[1] - geometry.center[1]) * geometry.scale;
      const z = (point[2] - geometry.center[2]) * geometry.scale;
      const cosY = Math.cos(yaw);
      const sinY = Math.sin(yaw);
      const x1 = x * cosY + z * sinY;
      const z1 = -x * sinY + z * cosY;
      const cosX = Math.cos(pitch);
      const sinX = Math.sin(pitch);
      const y1 = y * cosX - z1 * sinX;
      const z2 = y * sinX + z1 * cosX;
      const distance = Math.max(0.2, 3.2 - z2 * 1.15);
      const focal = Math.min(width, canvasHeight) * 0.9 * zoom;
      return {
        sx: width / 2 + (x1 * focal) / distance,
        sy: canvasHeight / 2 - (y1 * focal) / distance,
        depth: z2,
        r: 160,
        g: 180,
        b: 200,
      };
    },
    [geometry, pitch, yaw, zoom],
  );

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

    // Subtle background grid.
    ctx.strokeStyle = "rgba(255,255,255,0.035)";
    ctx.lineWidth = 1;
    for (let x = 0; x < cssWidth; x += 36) {
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, cssHeight);
      ctx.stroke();
    }
    for (let y = 0; y < cssHeight; y += 36) {
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(cssWidth, y);
      ctx.stroke();
    }

    // Point cloud sorted back to front.
    const cloud: Array<ProjectedPoint & { index: number }> = [];
    points.forEach((point, index) => {
      if (!Array.isArray(point) || point.length < 3) return;
      if (!point.every((value) => Number.isFinite(value))) return;
      const projected = project(point, cssWidth, cssHeight);
      const color = colors[index] ?? [160, 180, 200];
      cloud.push({ ...projected, r: Number(color[0]) || 160, g: Number(color[1]) || 180, b: Number(color[2]) || 200, index });
    });
    cloud.sort((a, b) => a.depth - b.depth);
    for (const point of cloud) {
      const size = Math.max(1.4, Math.min(3.4, 2.2 - point.depth * 0.25));
      ctx.fillStyle = `rgba(${Math.round(point.r)}, ${Math.round(point.g)}, ${Math.round(point.b)}, 0.72)`;
      ctx.fillRect(point.sx - size / 2, point.sy - size / 2, size, size);
    }

    // Camera trajectory.
    if (cameraTrajectory.length > 0) {
      const projectedCamera = cameraTrajectory
        .filter((point) => Array.isArray(point) && point.length >= 3)
        .map((point) => project(point, cssWidth, cssHeight));
      if (projectedCamera.length >= 2) {
        ctx.strokeStyle = "rgba(251, 191, 36, 0.8)";
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        projectedCamera.forEach((point, index) => {
          if (index === 0) ctx.moveTo(point.sx, point.sy);
          else ctx.lineTo(point.sx, point.sy);
        });
        ctx.stroke();
      }
      for (const point of projectedCamera) {
        ctx.fillStyle = "rgba(251, 191, 36, 0.95)";
        ctx.beginPath();
        ctx.arc(point.sx, point.sy, 2.4, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    // Object trajectory.
    if (objectPath.length > 0) {
      const projectedObject = objectPath.map((point) => project(point, cssWidth, cssHeight));
      if (projectedObject.length >= 2) {
        ctx.strokeStyle = "rgba(125, 211, 252, 0.95)";
        ctx.lineWidth = 2;
        ctx.shadowColor = "rgba(125, 211, 252, 0.5)";
        ctx.shadowBlur = 8;
        ctx.beginPath();
        projectedObject.forEach((point, index) => {
          if (index === 0) ctx.moveTo(point.sx, point.sy);
          else ctx.lineTo(point.sx, point.sy);
        });
        ctx.stroke();
        ctx.shadowBlur = 0;
      }
      projectedObject.forEach((point, index) => {
        ctx.fillStyle = index === projectedObject.length - 1 ? "#f0f9ff" : "rgba(125, 211, 252, 0.85)";
        ctx.beginPath();
        ctx.arc(point.sx, point.sy, index === projectedObject.length - 1 ? 3.4 : 1.8, 0, Math.PI * 2);
        ctx.fill();
      });
    }

    // Axis triad.
    const origin = { x: 38, y: cssHeight - 34 };
    const triad = [
      { label: "X", color: "#fb7185", vector: [1, 0, 0] },
      { label: "Y", color: "#34d399", vector: [0, 1, 0] },
      { label: "Z", color: "#7db4ff", vector: [0, 0, 1] },
    ];
    for (const axis of triad) {
      const p = project(axis.vector.map((v) => v * 0.75), cssWidth, cssHeight);
      const dx = (p.sx - cssWidth / 2) * 0.09;
      const dy = (p.sy - cssHeight / 2) * 0.09;
      const length = Math.hypot(dx, dy) || 1;
      const nx = origin.x + (dx / length) * 22;
      const ny = origin.y + (dy / length) * 22;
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
  }, [cameraTrajectory, colors, geometry, hasGeometry, height, objectPath, pitch, points, project, yaw, zoom]);

  React.useEffect(() => {
    if (!autoRotate) return;
    const timer = window.setInterval(() => setYaw((value) => value + 0.02), 50);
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
    setYaw(0.65);
    setPitch(0.35);
    setZoom(1);
    setAutoRotate(false);
  };

  const status = payload.status || "unavailable";
  const frame = payload.world_frame ?? {};
  const providerLabel = payload.provider === "opencv_sfm" ? "OpenCV CPU fallback" : payload.provider;
  const objectCount = objectTrajectory.length;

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
            <span>provider: {providerLabel}</span>
            {payload.timing_s !== undefined && payload.timing_s !== null ? <span>{payload.timing_s.toFixed(2)} s</span> : null}
            <span>{payload.point_cloud?.count ?? 0} scene points</span>
            <span>{payload.camera?.poses?.length ?? 0} camera poses</span>
            <span>{objectCount} object samples</span>
            <span>{frame.scale_calibrated ? "metric scale" : "scale-ambiguous (up to scale)"}</span>
          </div>
        </div>
        <div className="flex items-center gap-1.5">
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
        <div className="relative mt-3 overflow-hidden rounded-xl border border-white/[0.05] bg-[#0f0f12]">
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
              <span className="size-1.5 rounded-full bg-[#7db4ff]" /> object trajectory
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-black/45 px-2 py-0.5 text-white/65 backdrop-blur">
              <span className="size-1.5 rounded-full bg-amber-400" /> camera trajectory
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-black/45 px-2 py-0.5 text-white/65 backdrop-blur">
              <span className="size-1.5 rounded-full bg-white/45" /> scene point cloud
            </span>
          </div>
          <div className="pointer-events-none absolute bottom-2 right-3 rounded-full border border-white/10 bg-black/45 px-2 py-0.5 text-[9px] text-white/40 backdrop-blur">
            drag to orbit · scroll to zoom
          </div>
        </div>
      ) : (
        <div className="mt-3 flex min-h-[120px] flex-col items-center justify-center rounded-xl border border-dashed border-white/[0.08] bg-[#101013] px-4 text-center">
          <Sparkles className="size-5 text-white/20" />
          <p className="mt-2 text-xs text-white/45">
            {payload.warnings?.[0] || "No 3D geometry is available for this clip."}
          </p>
        </div>
      )}

      {frame.note ? (
        <div className="mt-2.5 flex items-start gap-1.5 rounded-lg border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-[10px] leading-relaxed text-white/45">
          <Info className="mt-[1px] size-3 shrink-0 text-amber-300/70" />
          <span>{frame.note}</span>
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
