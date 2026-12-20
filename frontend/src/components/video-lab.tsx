"use client";

import * as React from "react";
import {
  Activity,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Crosshair,
  Download,
  Loader2,
  Microscope,
  Palette,
  Pause,
  Play,
  RotateCcw,
  Ruler,
  Sprout,
  Sun,
  Upload,
  Weight,
} from "lucide-react";
import { api, apiUrl } from "@/lib/api";
import type { LabChart, LabMeasurement, LabMode, LabSeries, VideoLabResult, VideoRecord } from "@/lib/types";
import { MotionPlot, type MotionSeries } from "@/components/motion-plot";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn, formatNumber } from "@/lib/utils";

interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

interface Point {
  x: number;
  y: number;
}

const PALETTE = ["#e09132", "#4c9aff", "#3ea66e", "#d95c50", "#9b87f5", "#2ca6a4"];
const SPEEDS = [0.25, 0.5, 1, 2] as const;

const MODES: Array<{
  id: LabMode;
  label: string;
  hint: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  { id: "motion", label: "Motion", hint: "Speed, acceleration, bounces, or swing period", icon: Activity },
  { id: "growth", label: "Growth", hint: "See how fast an object grows over time", icon: Sprout },
  { id: "color", label: "Color", hint: "Measure color and brightness changes", icon: Palette },
  { id: "particles", label: "Particles", hint: "Track many moving spots or cells at once", icon: Microscope },
  { id: "photometry", label: "Light", hint: "Measure how bright a spot gets over time", icon: Sun },
];

const PRIORITY: Record<LabMode, string[]> = {
  motion: [
    "peak-speed",
    "peak-acceleration",
    "peak-momentum",
    "oscillation-period",
    "gravity",
    "bounce-count",
    "peak-kinetic-energy",
    "impulse",
    "restitution",
    "median-speed",
  ],
  growth: ["growth-rate", "doubling-time", "area-change", "growth-r2", "area-rate", "area-r2"],
  color: ["delta-e-max", "brightness-change", "hue-shift", "brightness-half-life"],
  particles: [
    "particle-count",
    "diffusion-coefficient",
    "anomalous-exponent",
    "mean-speed",
    "mean-drift-speed",
    "msd-fit-r2",
    "mean-track-duration",
  ],
  photometry: ["period", "relative-variability", "mean-flux", "amplitude", "periodicity-r2"],
};

function clampRect(rect: Rect, width: number, height: number): Rect {
  const x = Math.max(0, Math.min(rect.x, width - 3));
  const y = Math.max(0, Math.min(rect.y, height - 3));
  const w = Math.max(3, Math.min(rect.w, width - x));
  const h = Math.max(3, Math.min(rect.h, height - y));
  return {
    x: Math.round(x),
    y: Math.round(y),
    w: Math.round(w),
    h: Math.round(h),
  };
}

function metricValue(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return "—";
  const magnitude = Math.abs(value);
  if (magnitude >= 1000) return formatNumber(value, 0);
  if (magnitude >= 100) return formatNumber(value, 1);
  if (magnitude >= 10) return formatNumber(value, 2);
  return formatNumber(value, 3);
}

function seriesColor(index: number): string {
  return PALETTE[index % PALETTE.length];
}

/** Binary search for the sample whose timestamp (index 0) is closest to `time`. */
function findNearestByTime<T extends readonly number[]>(samples: T[], time: number): T {
  let lo = 0;
  let hi = samples.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (samples[mid][0] < time) lo = mid + 1;
    else hi = mid;
  }
  if (lo > 0 && Math.abs(samples[lo - 1][0] - time) < Math.abs(samples[lo][0] - time)) {
    return samples[lo - 1];
  }
  return samples[lo];
}

export function VideoLab() {
  const videoRef = React.useRef<HTMLVideoElement>(null);
  const canvasRef = React.useRef<HTMLCanvasElement>(null);
  const fileInputRef = React.useRef<HTMLInputElement>(null);
  const objectUrlRef = React.useRef<string | null>(null);
  const startRef = React.useRef<Point | null>(null);
  const movedRef = React.useRef(false);
  const timeLabelRef = React.useRef<HTMLSpanElement>(null);
  const scrubberRef = React.useRef<HTMLInputElement>(null);
  const currentTimeRef = React.useRef(0);
  const rafRef = React.useRef<number | null>(null);

  const [file, setFile] = React.useState<File | null>(null);
  const [uploadedVideoId, setUploadedVideoId] = React.useState<string | null>(null);
  const [videoSrc, setVideoSrc] = React.useState<string | null>(null);
  const [videoName, setVideoName] = React.useState("");
  const [natural, setNatural] = React.useState<{ width: number; height: number } | null>(null);
  const [selection, setSelection] = React.useState<Rect | null>(null);
  const [selectionTime, setSelectionTime] = React.useState<number | null>(null);
  const [draft, setDraft] = React.useState<Rect | null>(null);
  const [dragActive, setDragActive] = React.useState(false);
  const [mode, setMode] = React.useState<LabMode>("motion");
  const [massKg, setMassKg] = React.useState("1");
  const [pixelsPerMeter, setPixelsPerMeter] = React.useState("");
  const [busyStage, setBusyStage] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [result, setResult] = React.useState<VideoLabResult | null>(null);
  const [activeChart, setActiveChart] = React.useState("");
  const [playing, setPlaying] = React.useState(false);
  const [duration, setDuration] = React.useState(0);
  const [playbackRate, setPlaybackRate] = React.useState<number>(1);
  const [recentVideos, setRecentVideos] = React.useState<VideoRecord[]>([]);
  const [rawOpen, setRawOpen] = React.useState(false);

  // Refs mirrored for fast zero-allocation rAF canvas drawing.
  const naturalRef = React.useRef(natural);
  const selectionRef = React.useRef(selection);
  const draftRef = React.useRef(draft);
  const resultRef = React.useRef(result);
  const durationRef = React.useRef(duration);
  naturalRef.current = natural;
  selectionRef.current = selection;
  draftRef.current = draft;
  resultRef.current = result;
  durationRef.current = duration;

  React.useEffect(() => {
    return () => {
      if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current);
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current);
    };
  }, []);

  React.useEffect(() => {
    let cancelled = false;
    api<{ videos: VideoRecord[] }>("/v1/videos", { query: { limit: 6 } })
      .then((response) => {
        if (!cancelled) setRecentVideos(response.videos ?? []);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  const syncTimeUI = React.useCallback((time: number) => {
    currentTimeRef.current = time;
    if (timeLabelRef.current) {
      const dur = durationRef.current;
      timeLabelRef.current.textContent = `${time.toFixed(2)} / ${dur > 0 ? dur.toFixed(2) : "—"} s`;
    }
    if (scrubberRef.current) {
      scrubberRef.current.value = String(Math.min(time, durationRef.current || 0));
    }
  }, []);

  // Size canvas backing store ONLY when video dimensions change.
  React.useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !natural) return;
    if (canvas.width !== natural.width) canvas.width = natural.width;
    if (canvas.height !== natural.height) canvas.height = natural.height;
  }, [natural]);

  // Fast overlay renderer with zero shadowBlur and zero backing-store reallocations.
  const drawOverlay = React.useCallback((time: number) => {
    const canvas = canvasRef.current;
    const nat = naturalRef.current;
    if (!canvas || !nat) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const { width, height } = nat;
    ctx.clearRect(0, 0, width, height);
    const unit = Math.max(1.25, width / 560);

    const box = draftRef.current ?? selectionRef.current;
    if (box) {
      ctx.fillStyle = "rgba(10, 12, 14, 0.42)";
      const { x, y, w, h } = box;
      if (y > 0) ctx.fillRect(0, 0, width, y);
      if (y + h < height) ctx.fillRect(0, y + h, width, height - (y + h));
      if (x > 0) ctx.fillRect(0, y, x, h);
      if (x + w < width) ctx.fillRect(x + w, y, width - (x + w), h);
      if (w > 0 && h > 0) {
        // Dark contrast stroke underneath for bright scenes
        ctx.strokeStyle = "rgba(0, 0, 0, 0.65)";
        ctx.lineWidth = unit * 2.2;
        ctx.strokeRect(x, y, w, h);

        ctx.strokeStyle = "#e09132";
        ctx.lineWidth = unit * 1.1;
        ctx.strokeRect(x, y, w, h);

        const corner = Math.min(w * 0.35, h * 0.35, unit * 10);
        ctx.strokeStyle = "#fef3c7";
        ctx.lineWidth = unit * 1.9;
        ctx.beginPath();
        for (const [cx, cy, dx, dy] of [
          [x, y, 1, 1],
          [x + w, y, -1, 1],
          [x, y + h, 1, -1],
          [x + w, y + h, -1, -1],
        ] as Array<[number, number, number, number]>) {
          ctx.moveTo(cx + dx * corner, cy);
          ctx.lineTo(cx, cy);
          ctx.lineTo(cx, cy + dy * corner);
        }
        ctx.stroke();
      }
    }

    const res = resultRef.current;
    if (!res) return;

    if (res.path.length > 1) {
      const path = res.path;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";

      // Full faint trajectory
      ctx.lineWidth = unit * 1.1;
      ctx.strokeStyle = "rgba(236, 238, 240, 0.28)";
      ctx.beginPath();
      ctx.moveTo(path[0][1], path[0][2]);
      for (let i = 1; i < path.length; i++) {
        ctx.lineTo(path[i][1], path[i][2]);
      }
      ctx.stroke();

      // Elapsed active trajectory
      ctx.lineWidth = unit * 1.8;
      ctx.strokeStyle = "#e09132";
      ctx.beginPath();
      ctx.moveTo(path[0][1], path[0][2]);
      const limit = time + 0.06;
      for (let i = 1; i < path.length; i++) {
        if (path[i][0] > limit) break;
        ctx.lineTo(path[i][1], path[i][2]);
      }
      ctx.stroke();
    }

    if (res.tracks && res.tracks.length > 0) {
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      for (let trackIndex = 0; trackIndex < res.tracks.length; trackIndex++) {
        const track = res.tracks[trackIndex];
        if (track.points.length < 2) continue;
        const color = seriesColor(trackIndex);
        ctx.globalAlpha = 0.65;
        ctx.strokeStyle = color;
        ctx.lineWidth = unit * 1.0;
        ctx.beginPath();
        ctx.moveTo(track.points[0][1], track.points[0][2]);
        for (let i = 1; i < track.points.length; i++) {
          ctx.lineTo(track.points[i][1], track.points[i][2]);
        }
        ctx.stroke();

        const nearest = findNearestByTime(track.points, time);
        ctx.globalAlpha = 1;
        ctx.fillStyle = color;
        ctx.strokeStyle = "rgba(0,0,0,0.7)";
        ctx.lineWidth = unit * 0.9;
        ctx.beginPath();
        ctx.arc(nearest[1], nearest[2], Math.max(3, unit * 2.1), 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
      }
    }

    if (res.boxes.length > 0) {
      const [, cx, cy, w, h] = findNearestByTime(res.boxes, time);
      ctx.strokeStyle = "rgba(0, 0, 0, 0.7)";
      ctx.lineWidth = unit * 2.0;
      ctx.strokeRect(cx - w / 2, cy - h / 2, w, h);

      ctx.strokeStyle = "#4c9aff";
      ctx.lineWidth = unit * 1.1;
      ctx.strokeRect(cx - w / 2, cy - h / 2, w, h);

      ctx.fillStyle = "#4c9aff";
      ctx.beginPath();
      ctx.arc(cx, cy, Math.max(2.5, unit * 2.1), 0, Math.PI * 2);
      ctx.fill();
    }
  }, []);

  // Redraw when geometry or result changes.
  React.useEffect(() => {
    drawOverlay(currentTimeRef.current);
  }, [natural, selection, draft, result, drawOverlay]);

  // Smooth rAF loop only while video is playing; zero React state churn per frame.
  React.useEffect(() => {
    if (!playing) {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
      return;
    }
    const tick = () => {
      const video = videoRef.current;
      if (video && !video.paused && !video.ended) {
        const t = video.currentTime;
        syncTimeUI(t);
        drawOverlay(t);
        rafRef.current = requestAnimationFrame(tick);
      } else {
        rafRef.current = null;
      }
    };
    rafRef.current = requestAnimationFrame(tick);
    return () => {
      if (rafRef.current !== null) {
        cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
    };
  }, [playing, drawOverlay, syncTimeUI]);

  const seekTo = React.useCallback(
    (time: number) => {
      const video = videoRef.current;
      const clamped = Math.max(0, Math.min(durationRef.current || time, time));
      if (video) video.currentTime = clamped;
      syncTimeUI(clamped);
      drawOverlay(clamped);
    },
    [syncTimeUI, drawOverlay],
  );

  const togglePlay = React.useCallback(() => {
    const video = videoRef.current;
    if (!video) return;
    if (video.paused) {
      if (video.ended) video.currentTime = 0;
      void video.play();
    } else {
      video.pause();
    }
  }, []);

  // Keyboard shortcuts: Space (play/pause), Left/Right arrows (step frame ~1/30s).
  React.useEffect(() => {
    if (!videoSrc) return;
    const onKeyDown = (event: KeyboardEvent) => {
      const tag = (event.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (event.code === "Space") {
        event.preventDefault();
        togglePlay();
      } else if (event.code === "ArrowLeft") {
        event.preventDefault();
        const fps = resultRef.current?.source.fps || 30;
        seekTo(currentTimeRef.current - 1 / fps);
      } else if (event.code === "ArrowRight") {
        event.preventDefault();
        const fps = resultRef.current?.source.fps || 30;
        seekTo(currentTimeRef.current + 1 / fps);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [videoSrc, togglePlay, seekTo]);

  const clearAnalysis = () => {
    setResult(null);
    setError(null);
    setBusyStage(null);
    setRawOpen(false);
  };

  const resetVideo = () => {
    const video = videoRef.current;
    if (video) video.pause();
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current);
      objectUrlRef.current = null;
    }
    setFile(null);
    setUploadedVideoId(null);
    setVideoSrc(null);
    setVideoName("");
    setNatural(null);
    setSelection(null);
    setSelectionTime(null);
    setDraft(null);
    setResult(null);
    setError(null);
    setBusyStage(null);
    setActiveChart("");
    setPlaying(false);
    setDuration(0);
    setRawOpen(false);
    syncTimeUI(0);
  };

  const chooseFile = (nextFile: File) => {
    if (!/\.(mp4|m4v|mov|avi|mkv|webm|mpg|mpeg)$/i.test(nextFile.name) && !nextFile.type.startsWith("video/")) {
      setError("Choose a video file (MP4, MOV, WebM, AVI, MKV).");
      return;
    }
    if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current);
    const url = URL.createObjectURL(nextFile);
    objectUrlRef.current = url;
    setFile(nextFile);
    setUploadedVideoId(null);
    setVideoSrc(url);
    setVideoName(nextFile.name);
    setNatural(null);
    setSelection(null);
    setSelectionTime(null);
    setDraft(null);
    setResult(null);
    setError(null);
    setBusyStage(null);
    setActiveChart("");
    setPlaying(false);
    setDuration(0);
    setRawOpen(false);
    syncTimeUI(0);
  };

  const chooseRecent = (video: VideoRecord) => {
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current);
      objectUrlRef.current = null;
    }
    setFile(null);
    setUploadedVideoId(video.video_id);
    setVideoSrc(apiUrl(`/v1/videos/${video.video_id}/file`));
    setVideoName(video.original_filename || video.video_id);
    setNatural(null);
    setSelection(null);
    setSelectionTime(null);
    setDraft(null);
    setResult(null);
    setError(null);
    setBusyStage(null);
    setActiveChart("");
    setPlaying(false);
    setDuration(0);
    setRawOpen(false);
    syncTimeUI(0);
  };

  const naturalPoint = (event: React.PointerEvent<HTMLCanvasElement>): Point | null => {
    const canvas = canvasRef.current;
    if (!canvas || !natural) return null;
    const bounds = canvas.getBoundingClientRect();
    if (bounds.width <= 0 || bounds.height <= 0) return null;
    return {
      x: Math.max(0, Math.min(natural.width, ((event.clientX - bounds.left) / bounds.width) * natural.width)),
      y: Math.max(0, Math.min(natural.height, ((event.clientY - bounds.top) / bounds.height) * natural.height)),
    };
  };

  const onPointerDown = (event: React.PointerEvent<HTMLCanvasElement>) => {
    const point = naturalPoint(event);
    if (!point) return;
    startRef.current = point;
    movedRef.current = false;
    event.currentTarget.setPointerCapture(event.pointerId);
    setDraft({ x: point.x, y: point.y, w: 0, h: 0 });
    if (result) clearAnalysis();
  };

  const onPointerMove = (event: React.PointerEvent<HTMLCanvasElement>) => {
    const start = startRef.current;
    if (!start || !natural) return;
    const point = naturalPoint(event);
    if (!point) return;
    if (Math.hypot(point.x - start.x, point.y - start.y) > 2) movedRef.current = true;
    setDraft(
      clampRect(
        {
          x: Math.min(start.x, point.x),
          y: Math.min(start.y, point.y),
          w: Math.abs(point.x - start.x),
          h: Math.abs(point.y - start.y),
        },
        natural.width,
        natural.height,
      ),
    );
  };

  const onPointerUp = (event: React.PointerEvent<HTMLCanvasElement>) => {
    const start = startRef.current;
    if (!start || !natural) return;
    try {
      event.currentTarget.releasePointerCapture(event.pointerId);
    } catch {
      // pointer capture may already be released
    }
    const point = naturalPoint(event) ?? start;
    let next: Rect;
    if (movedRef.current) {
      next = clampRect(
        {
          x: Math.min(start.x, point.x),
          y: Math.min(start.y, point.y),
          w: Math.abs(point.x - start.x),
          h: Math.abs(point.y - start.y),
        },
        natural.width,
        natural.height,
      );
    } else {
      const side = Math.max(20, Math.min(180, Math.round(0.12 * Math.min(natural.width, natural.height))));
      next = clampRect(
        {
          x: start.x - side / 2,
          y: start.y - side / 2,
          w: side,
          h: side,
        },
        natural.width,
        natural.height,
      );
    }
    startRef.current = null;
    movedRef.current = false;
    setDraft(null);
    setSelection(next);
    setSelectionTime(currentTimeRef.current);
    clearAnalysis();
  };

  const onPointerCancel = () => {
    startRef.current = null;
    movedRef.current = false;
    setDraft(null);
  };

  const requiresSelection = mode !== "particles";

  const analyze = async () => {
    if (!natural || !videoSrc) return;
    if (requiresSelection && !selection) return;
    const mass = massKg.trim() === "" ? 1 : Number(massKg);
    if (!Number.isFinite(mass) || mass <= 0) {
      setError("Mass must be a positive number.");
      return;
    }
    let ppm: number | null = null;
    if (pixelsPerMeter.trim()) {
      ppm = Number(pixelsPerMeter);
      if (!Number.isFinite(ppm) || ppm <= 0) {
        setError("Scale must be a positive number (pixels per metre).");
        return;
      }
    }
    setError(null);
    try {
      let videoId = uploadedVideoId;
      if (!videoId) {
        if (!file) throw new Error("No video file available.");
        setBusyStage("Uploading…");
        const form = new FormData();
        form.append("file", file);
        const uploaded = await api<VideoRecord>("/v1/videos", { method: "POST", formData: form });
        videoId = uploaded.video_id;
        setUploadedVideoId(videoId);
        setRecentVideos((current) => [uploaded, ...current.filter((item) => item.video_id !== videoId)].slice(0, 6));
      }
      setBusyStage(
        mode === "particles"
          ? "Detecting particles…"
          : mode === "photometry"
            ? "Measuring light curve…"
            : "Tracking selection…",
      );
      const body: Record<string, unknown> = {
        video_id: videoId,
        mode,
        mass_kg: mass,
      };
      if (selection) {
        body.bbox = [selection.x, selection.y, selection.w, selection.h];
        if (selectionTime !== null && selectionTime > 0) {
          body.start_time_s = Number(selectionTime.toFixed(4));
        }
      }
      if (ppm !== null) body.pixels_per_meter = ppm;
      const response = await api<VideoLabResult>("/v1/lab/analyze", { method: "POST", body });
      setResult(response);
      setActiveChart(response.charts[0]?.id ?? "");
      setBusyStage(null);
      const startAt = response.path.length > 0 ? response.path[0][0] : 0;
      const video = videoRef.current;
      if (video) {
        video.pause();
        video.currentTime = startAt;
      }
      syncTimeUI(startAt);
    } catch (caught) {
      setBusyStage(null);
      setError(caught instanceof Error ? caught.message : String(caught));
    }
  };

  const orderedMeasurements = React.useMemo<LabMeasurement[]>(() => {
    if (!result) return [];
    const byId = new Map(result.measurements.map((item) => [item.id, item]));
    const ordered: LabMeasurement[] = [];
    for (const id of PRIORITY[result.mode]) {
      const item = byId.get(id);
      if (item && item.value !== null) ordered.push(item);
    }
    for (const item of result.measurements) {
      if (item.value !== null && !ordered.some((existing) => existing.id === item.id)) ordered.push(item);
    }
    return ordered;
  }, [result]);

  const chartDefinition: LabChart | null = React.useMemo(() => {
    if (!result) return null;
    return result.charts.find((chart) => chart.id === activeChart) ?? result.charts[0] ?? null;
  }, [result, activeChart]);

  const chartSeries = React.useMemo<MotionSeries[]>(() => {
    if (!result || !chartDefinition) return [];
    const byId = new Map<string, LabSeries>(result.series.map((series) => [series.id, series]));
    return chartDefinition.series_ids
      .map((seriesId, index) => {
        const series = byId.get(seriesId);
        if (!series) return null;
        return {
          name: series.label,
          color: seriesColor(index),
          points: series.points.map(([x, y]) => ({ x, y })),
        };
      })
      .filter((item): item is MotionSeries => item !== null);
  }, [result, chartDefinition]);

  const chartMarkers = React.useMemo(() => {
    if (!chartDefinition?.markers) return undefined;
    return chartDefinition.markers.map((x) => ({ x }));
  }, [chartDefinition]);

  // Only serialize raw JSON when the user expands the panel.
  const rawJsonText = React.useMemo(() => {
    if (!rawOpen || !result) return "";
    return JSON.stringify(result, null, 2);
  }, [rawOpen, result]);

  const selectedMode = MODES.find((item) => item.id === mode) ?? MODES[0];

  const downloadResult = (format: "json" | "csv", payload: VideoLabResult) => {
    let content: string;
    let mime: string;
    let extension: string;
    if (format === "json") {
      content = JSON.stringify(payload, null, 2);
      mime = "application/json";
      extension = "json";
    } else {
      const rows = [
        ["id", "label", "value", "unit", "uncertainty", "status", "method"],
        ...payload.measurements.map((item) => [
          item.id,
          item.label,
          item.value ?? "",
          item.unit,
          item.uncertainty ?? "",
          item.status,
          item.method,
        ]),
      ];
      content = rows
        .map((row) => row.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(","))
        .join("\n");
      mime = "text/csv";
      extension = "csv";
    }
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${payload.analysis_id || "lenslab"}-${payload.mode}.${extension}`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

  const stepSize = 1 / (result?.source.fps || 30);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-border pb-4">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">Video Lab</h1>
          <p className="mt-0.5 text-xs text-muted-foreground">
            Upload a video, draw a box around what you want to track, and get clear measurements.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <div className="hidden items-center gap-2 text-[11px] text-muted-foreground sm:flex">
            <span className={cn(!videoSrc ? "font-medium text-foreground" : "text-success")}>1. Upload</span>
            <span className="opacity-40">→</span>
            <span className={cn(videoSrc && !selection && requiresSelection ? "font-medium text-foreground" : selection || !requiresSelection ? "text-success" : "")}>
              2. Select object
            </span>
            <span className="opacity-40">→</span>
            <span className={cn(result ? "text-success" : videoSrc && (selection || !requiresSelection) ? "font-medium text-foreground" : "")}>
              3. Measure
            </span>
          </div>
          {videoSrc ? (
            <Button variant="outline" size="sm" onClick={resetVideo}>
              <RotateCcw className="size-3.5" /> Start over
            </Button>
          ) : null}
        </div>
      </div>

      <input
        ref={fileInputRef}
        type="file"
        accept="video/*,.avi,.mkv,.mov,.m4v,.webm"
        className="hidden"
        onChange={(event) => {
          const next = event.target.files?.[0];
          if (next) chooseFile(next);
          event.target.value = "";
        }}
      />

      {!videoSrc ? (
        <div className="mx-auto max-w-3xl space-y-4">
          <div
            onDragOver={(event) => {
              event.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragActive(false);
              const next = event.dataTransfer.files?.[0];
              if (next) chooseFile(next);
            }}
            className={cn(
              "flex min-h-[320px] flex-col items-center justify-center rounded-2xl border-2 border-dashed px-6 py-12 text-center transition-all duration-300",
              dragActive ? "border-signal bg-signal-muted/30 scale-[1.01]" : "border-border/50 bg-card hover:border-muted-foreground/40 hover:bg-card/80",
            )}
          >
            <div className="flex size-12 items-center justify-center rounded-md border border-border bg-muted text-muted-foreground">
              <Upload className="size-5" />
            </div>
            <h2 className="mt-4 text-base font-semibold tracking-tight">Drop a video here</h2>
            <p className="mt-1 text-xs text-muted-foreground">Works with MP4, MOV, WebM, AVI, and MKV files.</p>
            <Button className="mt-5" onClick={() => fileInputRef.current?.click()}>
              <Upload className="size-3.5" /> Choose a video
            </Button>
          </div>

          {recentVideos.length > 0 ? (
            <div className="rounded-lg border border-border bg-card p-4">
              <div className="text-xs font-medium text-muted-foreground">Or pick a recent video</div>
              <div className="mt-2.5 flex flex-wrap gap-2">
                {recentVideos.map((video) => (
                  <button
                    key={video.video_id}
                    type="button"
                    onClick={() => chooseRecent(video)}
                    className="max-w-[240px] truncate rounded-md border border-border bg-background px-3 py-1.5 text-xs text-foreground transition-colors hover:border-signal"
                  >
                    {video.original_filename || video.video_id}
                  </button>
                ))}
              </div>
            </div>
          ) : null}

          <div className="grid gap-3 text-xs sm:grid-cols-3">
            <div className="rounded-xl border border-border bg-card p-4 animate-fade-up stagger-1 hover-lift">
              <div className="font-semibold text-foreground">1. Upload</div>
              <p className="mt-1 leading-relaxed text-muted-foreground">
                Add a short clip of a moving ball, pendulum, growing plant, or color change.
              </p>
            </div>
            <div className="rounded-xl border border-border bg-card p-4 animate-fade-up stagger-2 hover-lift">
              <div className="font-semibold text-foreground">2. Draw a box</div>
              <p className="mt-1 leading-relaxed text-muted-foreground">
                Drag over the object you want to follow (or skip this step for Particles).
              </p>
            </div>
            <div className="rounded-xl border border-border bg-card p-4 animate-fade-up stagger-3 hover-lift">
              <div className="font-semibold text-foreground">3. Read results</div>
              <p className="mt-1 leading-relaxed text-muted-foreground">
                See measurements with units, interactive charts, and export as CSV or JSON.
              </p>
            </div>
          </div>
        </div>
      ) : null}

      {error ? (
        <div className="flex items-start justify-between gap-3 rounded-md border border-destructive/35 bg-destructive/10 px-3.5 py-2.5 text-xs text-destructive">
          <span className="break-words font-mono">{error}</span>
          <button type="button" onClick={() => setError(null)} className="shrink-0 opacity-70 hover:opacity-100">
            ×
          </button>
        </div>
      ) : null}

      {videoSrc ? (
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1.55fr)_minmax(310px,0.75fr)]">
          <div className="space-y-2.5">
            <div className="overflow-hidden rounded-lg border border-border bg-black">
              <div
                className="relative w-full bg-black"
                style={natural ? { aspectRatio: `${natural.width} / ${natural.height}` } : { minHeight: 320 }}
              >
                <video
                  ref={videoRef}
                  src={videoSrc}
                  playsInline
                  preload="auto"
                  className="absolute inset-0 h-full w-full object-contain"
                  onLoadedMetadata={(event) => {
                    const target = event.currentTarget;
                    if (target.videoWidth > 0 && target.videoHeight > 0) {
                      setNatural({ width: target.videoWidth, height: target.videoHeight });
                    }
                    const dur = Number.isFinite(target.duration) ? target.duration : 0;
                    durationRef.current = dur;
                    setDuration(dur);
                    target.playbackRate = playbackRate;
                    syncTimeUI(target.currentTime);
                  }}
                  onPlay={() => setPlaying(true)}
                  onPause={() => {
                    setPlaying(false);
                    const t = videoRef.current?.currentTime ?? currentTimeRef.current;
                    syncTimeUI(t);
                    drawOverlay(t);
                  }}
                  onEnded={() => {
                    setPlaying(false);
                    const t = videoRef.current?.currentTime ?? durationRef.current;
                    syncTimeUI(t);
                    drawOverlay(t);
                  }}
                  onSeeked={(event) => {
                    if (!playing) {
                      const t = event.currentTarget.currentTime;
                      syncTimeUI(t);
                      drawOverlay(t);
                    }
                  }}
                  onError={() => setError("This browser could not decode that video.")}
                />
                <canvas
                  ref={canvasRef}
                  className="absolute inset-0 h-full w-full touch-none cursor-crosshair"
                  onPointerDown={onPointerDown}
                  onPointerMove={onPointerMove}
                  onPointerUp={onPointerUp}
                  onPointerCancel={onPointerCancel}
                />
                {!selection && !draft && mode !== "particles" ? (
                  <div className="pointer-events-none absolute bottom-3 left-1/2 -translate-x-1/2 rounded-sm border border-white/15 bg-black/80 px-3 py-1 text-xs text-white/90">
                    Click or drag a box around the object
                  </div>
                ) : null}
                <div className="pointer-events-none absolute left-2.5 top-2.5 max-w-[70%] truncate rounded-sm border border-white/15 bg-black/75 px-2 py-0.5 font-mono text-[10px] text-white/80">
                  {videoName}
                </div>
              </div>

              {/* Transport bar */}
              <div className="flex flex-wrap items-center gap-2 border-t border-border bg-card px-2.5 py-2">
                <div className="flex items-center gap-0.5">
                  <Button
                    size="icon"
                    variant="ghost"
                    className="size-7"
                    onClick={() => seekTo(currentTimeRef.current - stepSize)}
                    aria-label="Previous frame"
                    title="Previous frame (←)"
                  >
                    <ChevronLeft className="size-3.5" />
                  </Button>
                  <Button
                    size="icon"
                    variant="ghost"
                    className="size-7"
                    onClick={togglePlay}
                    aria-label={playing ? "Pause" : "Play"}
                    title="Play / Pause (Space)"
                  >
                    {playing ? <Pause className="size-3.5" /> : <Play className="size-3.5" />}
                  </Button>
                  <Button
                    size="icon"
                    variant="ghost"
                    className="size-7"
                    onClick={() => seekTo(currentTimeRef.current + stepSize)}
                    aria-label="Next frame"
                    title="Next frame (→)"
                  >
                    <ChevronRight className="size-3.5" />
                  </Button>
                </div>
                <span
                  ref={timeLabelRef}
                  className="w-24 font-mono text-[11px] tabular-nums text-muted-foreground"
                >
                  0.00 / {duration > 0 ? duration.toFixed(2) : "—"} s
                </span>
                <input
                  ref={scrubberRef}
                  type="range"
                  min={0}
                  max={duration > 0 ? duration : 0}
                  step={0.005}
                  defaultValue={0}
                  onChange={(event) => seekTo(Number(event.target.value))}
                  className="h-1 min-w-[100px] flex-1 cursor-pointer accent-[color:var(--signal)]"
                  aria-label="Video time"
                />
                <div className="flex items-center rounded-sm border border-border bg-muted p-0.5">
                  {SPEEDS.map((speed) => (
                    <button
                      key={speed}
                      type="button"
                      onClick={() => {
                        setPlaybackRate(speed);
                        if (videoRef.current) videoRef.current.playbackRate = speed;
                      }}
                      className={cn(
                        "rounded-[3px] px-1.5 py-0.5 font-mono text-[10px] transition-colors",
                        playbackRate === speed
                          ? "bg-background text-foreground shadow-xs"
                          : "text-muted-foreground hover:text-foreground",
                      )}
                    >
                      {speed}×
                    </button>
                  ))}
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-muted-foreground">
              <div className="flex flex-wrap items-center gap-2">
                {selection ? (
                  <span>
                    Selected area: {selection.w}×{selection.h} px
                    {selectionTime !== null && selectionTime > 0 ? ` at ${selectionTime.toFixed(2)} s` : ""}
                  </span>
                ) : null}
                {result ? (
                  <Badge variant={result.tracking.status === "ok" ? "success" : "warning"}>
                    Tracked {result.tracking.tracked_frame_count} frames
                  </Badge>
                ) : null}
              </div>
              <span className="hidden sm:inline">Space to play/pause · Arrow keys step frames</span>
            </div>
          </div>

          <div className="space-y-3">
            <div className="rounded-lg border border-border bg-card p-3.5">
              <div className="text-xs font-semibold text-foreground">What do you want to measure?</div>
              <p className="mt-0.5 text-[11px] text-muted-foreground">{selectedMode.hint}</p>
              <div className="mt-3 grid grid-cols-3 gap-1.5">
                {MODES.map((item) => {
                  const Icon = item.icon;
                  const active = mode === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => {
                        setMode(item.id);
                        clearAnalysis();
                      }}
                      title={item.hint}
                      className={cn(
                        "flex flex-col items-center gap-1 rounded-md border px-2 py-2.5 text-[11px] font-medium transition-colors",
                        active
                          ? "border-signal bg-signal-muted text-foreground"
                          : "border-border bg-background text-muted-foreground hover:border-muted-foreground/50 hover:text-foreground",
                      )}
                    >
                      <Icon className={cn("size-3.5", active && "text-signal")} />
                      {item.label}
                    </button>
                  );
                })}
              </div>

              <details className="group mt-3 rounded-md border border-border bg-background">
                <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-xs text-muted-foreground hover:text-foreground">
                  <Ruler className="size-3.5" />
                  <span>Scale &amp; mass (optional)</span>
                  {pixelsPerMeter ? (
                    <span className="ml-1 font-mono text-[11px] text-signal">{pixelsPerMeter} px/m</span>
                  ) : null}
                  <ChevronDown className="ml-auto size-3.5 transition-transform group-open:rotate-180" />
                </summary>
                <div className="space-y-2.5 border-t border-border p-3">
                  <p className="text-[11px] leading-relaxed text-muted-foreground">
                    Leave blank to keep measurements in pixels. Add a scale if you know how many pixels equal 1 meter.
                  </p>
                  <div className="grid grid-cols-2 gap-2">
                    <label className="space-y-1">
                      <span className="block text-[11px] text-muted-foreground">Pixels per meter</span>
                      <input
                        value={pixelsPerMeter}
                        onChange={(event) => {
                          setPixelsPerMeter(event.target.value);
                          if (result) clearAnalysis();
                        }}
                        inputMode="decimal"
                        placeholder="e.g. 200"
                        className="h-8 w-full rounded-sm border border-input bg-card px-2 font-mono text-xs outline-none focus:border-signal"
                      />
                    </label>
                    <label className="space-y-1">
                      <span className="flex items-center gap-1 text-[11px] text-muted-foreground">
                        <Weight className="size-3" /> Mass (kg)
                      </span>
                      <input
                        value={massKg}
                        onChange={(event) => {
                          setMassKg(event.target.value);
                          if (result) clearAnalysis();
                        }}
                        inputMode="decimal"
                        className="h-8 w-full rounded-sm border border-input bg-card px-2 font-mono text-xs outline-none focus:border-signal"
                      />
                    </label>
                  </div>
                </div>
              </details>

              <Button
                className="mt-3 w-full"
                onClick={() => void analyze()}
                disabled={(!selection && requiresSelection) || Boolean(busyStage)}
              >
                {busyStage ? (
                  <>
                    <Loader2 className="size-3.5 animate-spin" /> {busyStage}
                  </>
                ) : (
                  <>
                    <Crosshair className="size-3.5" />
                    {mode === "particles"
                      ? selection
                        ? "Analyze selected area"
                        : "Analyze whole video"
                      : selection
                        ? "Analyze"
                        : "Draw a box on the video first"}
                  </>
                )}
              </Button>
            </div>

            {result ? (
              <div className="rounded-lg border border-border bg-card p-3.5">
                <div className="mb-2.5 flex items-center justify-between">
                  <span className="text-xs font-semibold text-foreground">Results</span>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => downloadResult("json", result)}
                      className="flex h-6 items-center gap-1 rounded-sm border border-border bg-background px-1.5 font-mono text-[11px] text-muted-foreground transition-colors hover:text-foreground"
                      title="Download full JSON result"
                    >
                      <Download className="size-3" /> JSON
                    </button>
                    <button
                      type="button"
                      onClick={() => downloadResult("csv", result)}
                      className="h-6 rounded-sm border border-border bg-background px-1.5 font-mono text-[11px] text-muted-foreground transition-colors hover:text-foreground"
                      title="Download measurements as CSV"
                    >
                      CSV
                    </button>
                  </div>
                </div>
                <div className="divide-y divide-border rounded-md border border-border bg-background">
                  {orderedMeasurements.slice(0, 6).map((measurement) => (
                    <div
                      key={measurement.id}
                      className="flex items-baseline justify-between gap-3 px-3 py-2"
                      title={measurement.note ?? undefined}
                    >
                      <div className="min-w-0 truncate text-xs font-medium text-foreground">
                        {measurement.label}
                      </div>
                      <div className="shrink-0 text-right">
                        <div className="font-mono text-sm font-semibold tabular-nums text-foreground">
                          {metricValue(measurement.value)}
                          <span className="ml-1 text-[11px] font-normal text-muted-foreground">
                            {measurement.unit}
                          </span>
                        </div>
                        {measurement.uncertainty !== null ? (
                          <div className="font-mono text-[11px] tabular-nums text-muted-foreground">
                            ±{metricValue(measurement.uncertainty)}
                          </div>
                        ) : null}
                      </div>
                    </div>
                  ))}
                </div>
                {orderedMeasurements.length > 6 ? (
                  <details className="mt-2.5 text-[11px] text-muted-foreground">
                    <summary className="cursor-pointer select-none font-mono text-[11px] hover:text-foreground">
                      + {orderedMeasurements.length - 6} more values
                    </summary>
                    <div className="mt-2 space-y-1 border-t border-border pt-2">
                      {orderedMeasurements.slice(6).map((measurement) => (
                        <div key={measurement.id} className="flex items-baseline justify-between gap-3">
                          <span className="truncate">{measurement.label}</span>
                          <span className="shrink-0 font-mono tabular-nums text-foreground">
                            {metricValue(measurement.value)} {measurement.unit}
                          </span>
                        </div>
                      ))}
                    </div>
                  </details>
                ) : null}
                {orderedMeasurements.some((item) => item.note) ? (
                  <div className="mt-2.5 space-y-1 border-t border-border pt-2 text-[11px] leading-relaxed text-muted-foreground">
                    {orderedMeasurements
                      .filter((item) => item.note)
                      .slice(0, 3)
                      .map((item) => (
                        <div key={item.id}>{item.note}</div>
                      ))}
                  </div>
                ) : null}
              </div>
            ) : (
              <div className="rounded-lg border border-dashed border-border bg-card/50 px-4 py-6 text-center text-xs text-muted-foreground">
                {mode === "particles"
                  ? "No box needed — click Analyze to track moving spots across the whole frame."
                  : selection
                    ? "Object selected. Click Analyze to get results."
                    : "Click or drag a box around the object in the video."}
              </div>
            )}
          </div>
        </div>
      ) : null}

      {result && result.charts.length > 0 ? (
        <div className="rounded-lg border border-border bg-card p-3.5">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1">
              {result.charts.map((chart) => (
                <button
                  key={chart.id}
                  type="button"
                  onClick={() => setActiveChart(chart.id)}
                  className={cn(
                    "rounded-sm border px-2.5 py-1 text-xs font-medium transition-colors",
                    chartDefinition?.id === chart.id
                      ? "border-signal bg-signal-muted text-foreground"
                      : "border-transparent text-muted-foreground hover:bg-muted hover:text-foreground",
                  )}
                >
                  {chart.label}
                </button>
              ))}
            </div>
            <span className="font-mono text-[11px] text-muted-foreground">
              {result.source.width}×{result.source.height} ·{" "}
              {result.source.fps ? formatNumber(result.source.fps, 2) : "—"} fps
            </span>
          </div>
          {chartDefinition ? (
            <MotionPlot
              series={chartSeries}
              xLabel={chartDefinition.x_label}
              yLabel={chartDefinition.y_label}
              markers={chartMarkers}
              height={260}
              onSeek={
                chartDefinition.id !== "msd" &&
                chartDefinition.id !== "speed-distribution" &&
                chartDefinition.x_label.toLowerCase().includes("time")
                  ? seekTo
                  : undefined
              }
            />
          ) : null}
        </div>
      ) : null}

      {result ? (
        <details
          open={rawOpen}
          onToggle={(event) => setRawOpen(event.currentTarget.open)}
          className="rounded-lg border border-border bg-card px-4 py-3 text-xs text-muted-foreground"
        >
          <summary className="cursor-pointer select-none text-xs font-medium hover:text-foreground">
            Technical details &amp; raw data
          </summary>
          {rawOpen ? (
            <div className="mt-3 grid gap-4 border-t border-border pt-3 lg:grid-cols-2">
              <div>
                <div className="mb-1.5 font-mono text-[11px] font-medium uppercase tracking-wider text-foreground">
                  Limitations
                </div>
                <ul className="list-disc space-y-1 pl-4 leading-relaxed">
                  {result.limitations.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
                {result.warnings.length > 0 ? (
                  <>
                    <div className="mb-1.5 mt-3 font-mono text-[11px] font-medium uppercase tracking-wider text-foreground">
                      Warnings
                    </div>
                    <ul className="list-disc space-y-1 pl-4 leading-relaxed text-warning">
                      {result.warnings.slice(0, 8).map((item, index) => (
                        <li key={`${item}-${index}`}>{item}</li>
                      ))}
                    </ul>
                  </>
                ) : null}
              </div>
              <pre className="scrollbar-thin max-h-72 overflow-auto rounded-md border border-border bg-background p-3 font-mono text-[11px] leading-relaxed">
                {rawJsonText}
              </pre>
            </div>
          ) : null}
        </details>
      ) : null}
    </div>
  );
}
