"use client";

import * as React from "react";
import {
  Activity,
  Check,
  ChevronDown,
  Clock,
  Download,
  Film,
  LineChart,
  Loader2,
  Microscope,
  Palette,
  Pause,
  Play,
  RotateCcw,
  Ruler,
  Sparkles,
  Sprout,
  Sun,
  Upload,
  Weight,
} from "lucide-react";
import { api, apiUrl } from "@/lib/api";
import type {
  LabChart,
  LabContext,
  LabContextEstimate,
  LabGraph,
  LabMeasurement,
  LabMode,
  LabSeries,
  SavedAnalysisSummary,
  VideoLabResult,
  VideoRecord,
} from "@/lib/types";
import { MotionPlot, type MotionSeries } from "@/components/motion-plot";
import { ScientificPlot } from "@/components/scientific-plot";
import { World3DViewer } from "@/components/world3d-viewer";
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

const PALETTE = ["#5eead4", "#7dd3fc", "#fbbf24", "#fb7185", "#c4b5fd", "#34d399"];
const NEWTONIAN_CORE_RECIPES = ["velocity_time", "acceleration_time", "velocity_vs_s", "acceleration_vs_s"];

const MODES: Array<{
  id: LabMode;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  { id: "motion", label: "Motion", icon: Activity },
  { id: "growth", label: "Growth", icon: Sprout },
  { id: "color", label: "Color", icon: Palette },
  { id: "particles", label: "Particles", icon: Microscope },
  { id: "photometry", label: "Light", icon: Sun },
];

const PRIORITY: Record<LabMode, string[]> = {
  motion: ["peak-speed", "peak-acceleration", "peak-momentum", "oscillation-period", "gravity", "bounce-count", "peak-kinetic-energy", "impulse", "restitution", "median-speed"],
  growth: ["growth-rate", "doubling-time", "area-change", "growth-r2", "area-rate", "area-r2"],
  color: ["delta-e-max", "brightness-change", "hue-shift", "brightness-half-life"],
  particles: ["particle-count", "diffusion-coefficient", "anomalous-exponent", "mean-speed", "mean-drift-speed", "msd-fit-r2", "mean-track-duration"],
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

interface VideoLabJob {
  id: string;
  status: "queued" | "running" | "succeeded" | "failed";
  progress?: Record<string, unknown> | null;
  error?: { code?: string; message?: string } | null;
  result_url?: string;
}

function describeStage(progress: Record<string, unknown> | null | undefined, fallback: string): string {
  if (!progress) return fallback;
  const stage = String(progress.stage ?? "");
  const mode = typeof progress.mode === "string" ? progress.mode : null;
  const processed = typeof progress.processed_frames === "number" ? progress.processed_frames : null;
  const tracked = typeof progress.tracked_frames === "number" ? progress.tracked_frames : null;
  switch (stage) {
    case "starting":
      return "Starting analysis…";
    case "tracking":
      if (processed !== null) return `Tracking selected object… ${processed} frame${processed === 1 ? "" : "s"} scanned`;
      return mode === "particles" ? "Detecting particles…" : mode === "photometry" ? "Measuring light curve…" : "Tracking selected object…";
    case "detecting":
      return "Detecting features across frames…";
    case "measuring_lightcurve":
      return "Measuring aperture light curve…";
    case "inferring":
      return `Computing scientific measurements…${tracked ? ` (${tracked} samples)` : ""}`;
    case "estimating_context":
      return "Estimating scene context & properties…";
    case "reconstructing_3d":
      return "Reconstructing 3D world & computing graphs…";
    case "complete":
      return "Finalising result…";
    case "failed":
      return "Analysis failed";
    default:
      return fallback;
  }
}

function confidenceTone(label: string): string {
  if (label === "high") return "text-emerald-300 border-emerald-400/30 bg-emerald-400/10";
  if (label === "medium") return "text-sky-300 border-sky-400/30 bg-sky-400/10";
  return "text-amber-300 border-amber-400/30 bg-amber-400/10";
}

function estimateValue(estimate: LabContextEstimate): string {
  if (Array.isArray(estimate.range) && estimate.range.length === 2) {
    return `${estimate.range[0]}–${estimate.range[1]}${estimate.unit ? ` ${estimate.unit}` : ""}`;
  }
  if (estimate.value !== null && estimate.value !== undefined && estimate.value !== "") {
    return `${estimate.value}${estimate.unit ? ` ${estimate.unit}` : ""}`;
  }
  return "";
}

export function VideoLab() {
  const videoRef = React.useRef<HTMLVideoElement>(null);
  const canvasRef = React.useRef<HTMLCanvasElement>(null);
  const fileInputRef = React.useRef<HTMLInputElement>(null);
  const objectUrlRef = React.useRef<string | null>(null);
  const startRef = React.useRef<Point | null>(null);
  const movedRef = React.useRef(false);
  const uploadPromiseRef = React.useRef<Promise<string> | null>(null);
  const uploadGenerationRef = React.useRef(0);
  const userAdjustedRef = React.useRef(false);
  const autoAppliedRef = React.useRef<string | null>(null);
  const deepLinkHandledRef = React.useRef<string | null>(null);

  const [file, setFile] = React.useState<File | null>(null);
  const [uploadedVideoId, setUploadedVideoId] = React.useState<string | null>(null);
  const [videoSrc, setVideoSrc] = React.useState<string | null>(null);
  const [videoName, setVideoName] = React.useState("");
  const [natural, setNatural] = React.useState<{ width: number; height: number } | null>(null);
  const [selection, setSelection] = React.useState<Rect | null>(null);
  const [draft, setDraft] = React.useState<Rect | null>(null);
  const [dragActive, setDragActive] = React.useState(false);
  const [mode, setMode] = React.useState<LabMode>("motion");
  const [massKg, setMassKg] = React.useState("");
  const [pixelsPerMeter, setPixelsPerMeter] = React.useState("");
  const [busyStage, setBusyStage] = React.useState<string | null>(null);
  const [busyProgress, setBusyProgress] = React.useState<Record<string, unknown> | null>(null);
  const [elapsed, setElapsed] = React.useState(0);
  const [jobId, setJobId] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [result, setResult] = React.useState<VideoLabResult | null>(null);
  const [selectionTime, setSelectionTime] = React.useState(0);
  const [context, setContext] = React.useState<LabContext | null>(null);
  const [contextLoading, setContextLoading] = React.useState(false);
  const [contextError, setContextError] = React.useState<string | null>(null);
  const [activeChart, setActiveChart] = React.useState("");
  const [activeGraphRecipe, setActiveGraphRecipe] = React.useState("");
  const [autoAppliedNote, setAutoAppliedNote] = React.useState<string | null>(null);
  const [savedResult, setSavedResult] = React.useState(false);
  const [playing, setPlaying] = React.useState(false);
  const [currentTime, setCurrentTime] = React.useState(0);
  const [duration, setDuration] = React.useState(0);
  const [recentVideos, setRecentVideos] = React.useState<VideoRecord[]>([]);

  React.useEffect(() => {
    return () => {
      if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current);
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

  React.useEffect(() => {
    if (!playing) return;
    const timer = window.setInterval(() => {
      const video = videoRef.current;
      if (video) setCurrentTime(video.currentTime);
    }, 50);
    return () => window.clearInterval(timer);
  }, [playing]);

  const busy = Boolean(busyStage);
  React.useEffect(() => {
    if (!busy) return;
    const started = Date.now();
    setElapsed(0);
    const timer = window.setInterval(() => setElapsed((Date.now() - started) / 1000), 200);
    return () => window.clearInterval(timer);
  }, [busy]);

  // Fetch advisory scene context once the video is uploaded and whenever the
  // user finishes drawing a selection.  Estimates remain explicitly advisory.
  React.useEffect(() => {
    if (result) {
      setContextLoading(false);
      return;
    }
    if (!uploadedVideoId) {
      setContext(null);
      setContextError(null);
      setContextLoading(false);
      return;
    }
    let cancelled = false;
    setContextLoading(true);
    setContextError(null);
    const timer = window.setTimeout(() => {
      const body: Record<string, unknown> = {
        video_id: uploadedVideoId,
        start_time_s: selectionTime,
      };
      if (selection) body.bbox = [selection.x, selection.y, selection.w, selection.h];
      api<{ video_id: string; context: LabContext }>("/v1/lab/context", { method: "POST", body })
        .then((response) => {
          if (!cancelled) setContext(response.context);
        })
        .catch((caught) => {
          if (!cancelled) setContextError(caught instanceof Error ? caught.message : String(caught));
        })
        .finally(() => {
          if (!cancelled) setContextLoading(false);
        });
    }, 180);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uploadedVideoId, selection, selectionTime, result?.analysis_id]);

  const clearAnalysis = () => {
    setResult(null);
    setSavedResult(false);
    setError(null);
    setBusyStage(null);
    setBusyProgress(null);
    setJobId(null);
    if (typeof window !== "undefined" && window.location.search.includes("analysis_id=")) {
      window.history.replaceState(null, "", "/lab");
    }
  };

  const resetVideo = () => {
    const video = videoRef.current;
    if (video) video.pause();
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current);
      objectUrlRef.current = null;
    }
    uploadGenerationRef.current += 1;
    uploadPromiseRef.current = null;
    setFile(null);
    setUploadedVideoId(null);
    setVideoSrc(null);
    setVideoName("");
    setNatural(null);
    setSelection(null);
    setSelectionTime(0);
    setDraft(null);
    setResult(null);
    setContext(null);
    setContextError(null);
    setError(null);
    setBusyStage(null);
    setBusyProgress(null);
    setJobId(null);
    setActiveChart("");
    setActiveGraphRecipe("");
    setAutoAppliedNote(null);
    autoAppliedRef.current = null;
    userAdjustedRef.current = false;
    setPlaying(false);
    setCurrentTime(0);
    setDuration(0);
  };

  const startUpload = (nextFile: File): Promise<string> => {
    if (uploadPromiseRef.current) return uploadPromiseRef.current;
    const generation = uploadGenerationRef.current;
    setBusyStage("Uploading video…");
    const promise = (async () => {
      const form = new FormData();
      form.append("file", nextFile);
      const uploaded = await api<VideoRecord>("/v1/videos", { method: "POST", formData: form });
      if (uploadGenerationRef.current === generation) {
        setUploadedVideoId(uploaded.video_id);
        setRecentVideos((current) => [uploaded, ...current.filter((item) => item.video_id !== uploaded.video_id)].slice(0, 6));
        setBusyStage(null);
      }
      return uploaded.video_id;
    })().catch((caught) => {
      if (uploadGenerationRef.current === generation) setBusyStage(null);
      throw caught;
    });
    uploadPromiseRef.current = promise;
    promise.catch(() => undefined);
    return promise;
  };

  const chooseFile = (nextFile: File) => {
    if (!/\.(mp4|m4v|mov|avi|mkv|webm|mpg|mpeg)$/i.test(nextFile.name) && !nextFile.type.startsWith("video/")) {
      setError("Choose a video file.");
      return;
    }
    if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current);
    const url = URL.createObjectURL(nextFile);
    objectUrlRef.current = url;
    uploadGenerationRef.current += 1;
    uploadPromiseRef.current = null;
    setFile(nextFile);
    setUploadedVideoId(null);
    setVideoSrc(url);
    setVideoName(nextFile.name);
    setNatural(null);
    setSelection(null);
    setSelectionTime(0);
    setDraft(null);
    setResult(null);
    setContext(null);
    setContextError(null);
    setError(null);
    setBusyStage(null);
    setBusyProgress(null);
    setJobId(null);
    setActiveChart("");
    setActiveGraphRecipe("");
    setAutoAppliedNote(null);
    autoAppliedRef.current = null;
    userAdjustedRef.current = false;
    setPlaying(false);
    setCurrentTime(0);
    setDuration(0);
    void startUpload(nextFile);
  };

  const chooseRecent = (video: VideoRecord) => {
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current);
      objectUrlRef.current = null;
    }
    uploadGenerationRef.current += 1;
    uploadPromiseRef.current = null;
    setFile(null);
    setUploadedVideoId(video.video_id);
    setVideoSrc(apiUrl(`/v1/videos/${video.video_id}/file`));
    setVideoName(video.original_filename || video.video_id);
    setNatural(null);
    setSelection(null);
    setSelectionTime(0);
    setDraft(null);
    setResult(null);
    setSavedResult(false);
    setContext(null);
    setContextError(null);
    setError(null);
    setBusyStage(null);
    setBusyProgress(null);
    setJobId(null);
    setActiveChart("");
    setActiveGraphRecipe("");
    setAutoAppliedNote(null);
    autoAppliedRef.current = null;
    userAdjustedRef.current = false;
    setPlaying(false);
    setCurrentTime(0);
    setDuration(0);
    if (typeof window !== "undefined" && window.location.search) {
      window.history.replaceState(null, "", "/lab");
    }
  };

  const loadSavedAnalysis = React.useCallback(async (analysisId: string) => {
    const record = await api<VideoLabResult>(`/v1/lab/analyses/${encodeURIComponent(analysisId)}`);
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current);
      objectUrlRef.current = null;
    }
    uploadGenerationRef.current += 1;
    uploadPromiseRef.current = null;
    autoAppliedRef.current = null;
    userAdjustedRef.current = true;
    const videoId = record.video_id;
    setFile(null);
    setUploadedVideoId(videoId);
    setVideoSrc(videoId ? apiUrl(`/v1/videos/${videoId}/file`) : null);
    setVideoName(record.source?.filename || videoId || record.analysis_id);
    setNatural(null);
    const bbox = record.selection?.bbox;
    if (Array.isArray(bbox) && bbox.length === 4) {
      setSelection({ x: Number(bbox[0]), y: Number(bbox[1]), w: Number(bbox[2]), h: Number(bbox[3]) });
    } else {
      setSelection(null);
    }
    setSelectionTime(Number(record.tracking?.start_time_s ?? 0) || 0);
    setDraft(null);
    setMode(record.mode ?? "motion");
    setContext(record.context ?? null);
    setContextError(null);
    setContextLoading(false);
    setError(null);
    setBusyStage(null);
    setBusyProgress(null);
    setJobId(null);
    setAutoAppliedNote(null);
    setResult(record);
    setSavedResult(true);
    setActiveChart(record.charts?.[0]?.id ?? "");
    const nextGraphs = record.graphs ?? [];
    const focusGraph = nextGraphs.find(
      (graph) => !NEWTONIAN_CORE_RECIPES.includes(graph.recipe_id) && graph.status === "computed",
    ) ?? nextGraphs[0];
    setActiveGraphRecipe(focusGraph?.recipe_id ?? "");
    setPlaying(false);
    setCurrentTime(Number(record.path?.[0]?.[0] ?? record.tracking?.start_time_s ?? 0) || 0);
    setDuration(Number(record.source?.duration_s ?? 0) || 0);
    if (typeof window !== "undefined") {
      window.history.replaceState(null, "", `/lab?analysis_id=${encodeURIComponent(record.analysis_id)}`);
    }
  }, []);

  // Deep-links: /lab?analysis_id=... reopens a saved result without rerunning
  // anything; /lab?video_id=... resumes the latest saved analysis for a video.
  React.useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const requestedAnalysis = params.get("analysis_id");
    const requestedVideo = params.get("video_id");
    const key = requestedAnalysis ? `a:${requestedAnalysis}` : requestedVideo ? `v:${requestedVideo}` : null;
    if (!key || deepLinkHandledRef.current === key) return;
    deepLinkHandledRef.current = key;
    let cancelled = false;
    if (requestedAnalysis) {
      loadSavedAnalysis(requestedAnalysis).catch((caught) => {
        if (!cancelled) setError(caught instanceof Error ? caught.message : String(caught));
      });
      return () => {
        cancelled = true;
      };
    }
    if (requestedVideo) {
      const existing = recentVideos.find((item) => item.video_id === requestedVideo);
      api<{ analyses: SavedAnalysisSummary[] }>("/v1/lab/analyses", {
        query: { video_id: requestedVideo, limit: 1 },
      })
        .then(async (response) => {
          if (cancelled) return;
          const latest = response.analyses?.[0];
          if (latest) {
            await loadSavedAnalysis(latest.analysis_id);
            return;
          }
          if (existing) {
            chooseRecent(existing);
            return;
          }
          const vids = await api<{ videos: VideoRecord[] }>("/v1/videos", { query: { limit: 200 } });
          const found = (vids.videos ?? []).find((item) => item.video_id === requestedVideo);
          if (found && !cancelled) chooseRecent(found);
        })
        .catch((caught) => {
          if (!cancelled) setError(caught instanceof Error ? caught.message : String(caught));
        });
    }
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recentVideos, uploadedVideoId]);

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
    userAdjustedRef.current = true;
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
    setDraft(clampRect({
      x: Math.min(start.x, point.x),
      y: Math.min(start.y, point.y),
      w: Math.abs(point.x - start.x),
      h: Math.abs(point.y - start.y),
    }, natural.width, natural.height));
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
      next = clampRect({
        x: Math.min(start.x, point.x),
        y: Math.min(start.y, point.y),
        w: Math.abs(point.x - start.x),
        h: Math.abs(point.y - start.y),
      }, natural.width, natural.height);
    } else {
      // A click selects a compact box around the clicked point.
      const side = Math.max(20, Math.min(180, Math.round(0.12 * Math.min(natural.width, natural.height))));
      next = clampRect({
        x: start.x - side / 2,
        y: start.y - side / 2,
        w: side,
        h: side,
      }, natural.width, natural.height);
    }
    startRef.current = null;
    movedRef.current = false;
    setDraft(null);
    setSelection(next);
    const time = videoRef.current?.currentTime ?? currentTime;
    setSelectionTime(Number.isFinite(time) ? time : 0);
    clearAnalysis();
  };

  const onPointerCancel = () => {
    startRef.current = null;
    movedRef.current = false;
    setDraft(null);
  };

  // Draw selection / trajectory / current object on the overlay canvas.
  React.useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !natural) return;
    canvas.width = natural.width;
    canvas.height = natural.height;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const { width, height } = natural;
    ctx.clearRect(0, 0, width, height);
    const unit = Math.max(1.5, width / 520);

    const box = draft ?? selection;
    if (box) {
      ctx.fillStyle = "rgba(2, 6, 23, 0.4)";
      const x = box.x;
      const y = box.y;
      const w = box.w;
      const h = box.h;
      if (y > 0) ctx.fillRect(0, 0, width, y);
      if (y + h < height) ctx.fillRect(0, y + h, width, height - (y + h));
      if (x > 0) ctx.fillRect(0, y, x, h);
      if (x + w < width) ctx.fillRect(x + w, y, width - (x + w), h);
      if (w > 0 && h > 0) {
        ctx.save();
        ctx.strokeStyle = "#5eead4";
        ctx.shadowColor = "rgba(94, 234, 212, 0.7)";
        ctx.shadowBlur = unit * 5;
        ctx.lineWidth = unit;
        ctx.strokeRect(x, y, w, h);
        ctx.restore();
        const corner = Math.min(w, h, unit * 8);
        ctx.strokeStyle = "#ccfbf1";
        ctx.lineWidth = unit * 1.8;
        for (const [cx, cy, dx, dy] of [
          [x, y, 1, 1],
          [x + w, y, -1, 1],
          [x, y + h, 1, -1],
          [x + w, y + h, -1, -1],
        ] as Array<[number, number, number, number]>) {
          ctx.beginPath();
          ctx.moveTo(cx + dx * corner, cy);
          ctx.lineTo(cx, cy);
          ctx.lineTo(cx, cy + dy * corner);
          ctx.stroke();
        }
      }
    }

    if (result && result.path.length > 1) {
      const path = result.path;
      ctx.save();
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.lineWidth = unit * 1.3;
      ctx.strokeStyle = "rgba(125, 211, 252, 0.35)";
      ctx.beginPath();
      path.forEach((point, index) => {
        const px = point[1];
        const py = point[2];
        if (index === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.stroke();
      ctx.strokeStyle = "rgba(94, 234, 212, 0.95)";
      ctx.shadowColor = "rgba(94, 234, 212, 0.6)";
      ctx.shadowBlur = unit * 4;
      ctx.beginPath();
      let started = false;
      for (const point of path) {
        if (point[0] > currentTime + 0.06) break;
        if (!started) {
          ctx.moveTo(point[1], point[2]);
          started = true;
        } else {
          ctx.lineTo(point[1], point[2]);
        }
      }
      ctx.stroke();
      ctx.restore();
    }

    if (result && result.tracks && result.tracks.length > 0) {
      result.tracks.forEach((track, trackIndex) => {
        if (track.points.length < 2) return;
        const color = seriesColor(trackIndex);
        ctx.save();
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        ctx.strokeStyle = color;
        ctx.globalAlpha = 0.7;
        ctx.lineWidth = unit * 1.1;
        ctx.beginPath();
        track.points.forEach((point, index) => {
          if (index === 0) ctx.moveTo(point[1], point[2]);
          else ctx.lineTo(point[1], point[2]);
        });
        ctx.stroke();
        let nearest = track.points[0];
        let bestDelta = Infinity;
        for (const point of track.points) {
          const delta = Math.abs(point[0] - currentTime);
          if (delta < bestDelta) {
            bestDelta = delta;
            nearest = point;
          }
        }
        ctx.globalAlpha = 1;
        ctx.fillStyle = color;
        ctx.shadowColor = color;
        ctx.shadowBlur = unit * 4;
        ctx.beginPath();
        ctx.arc(nearest[1], nearest[2], Math.max(3, unit * 2), 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      });
    }

    if (result && result.boxes.length > 0) {
      let nearest = result.boxes[0];
      let bestDelta = Infinity;
      for (const sample of result.boxes) {
        const delta = Math.abs(sample[0] - currentTime);
        if (delta < bestDelta) {
          bestDelta = delta;
          nearest = sample;
        }
      }
      const [, cx, cy, w, h] = nearest;
      ctx.save();
      ctx.strokeStyle = "rgba(125, 211, 252, 0.9)";
      ctx.lineWidth = unit;
      ctx.shadowColor = "rgba(125, 211, 252, 0.55)";
      ctx.shadowBlur = unit * 3;
      ctx.strokeRect(cx - w / 2, cy - h / 2, w, h);
      ctx.fillStyle = "#7dd3fc";
      ctx.beginPath();
      ctx.arc(cx, cy, Math.max(3, unit * 2.4), 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }
  }, [natural, selection, draft, result, currentTime]);

  const requiresSelection = mode !== "particles";

  const applySuggestedMode = () => {
    if (!context) return;
    userAdjustedRef.current = true;
    if (context.suggested_mode !== mode) {
      setMode(context.suggested_mode);
      clearAnalysis();
    }
  };

  const applySuggestedSelection = () => {
    if (!context || !videoRef.current) return;
    userAdjustedRef.current = true;
    const bbox = context.suggested_bbox;
    const time = context.suggested_start_time_s ?? 0;
    if (context.suggested_mode !== mode) {
      setMode(context.suggested_mode);
      clearAnalysis();
    }
    if (Array.isArray(bbox) && bbox.length === 4) {
      const next = clampRect({ x: bbox[0], y: bbox[1], w: bbox[2], h: bbox[3] }, natural?.width ?? bbox[0] + bbox[2], natural?.height ?? bbox[1] + bbox[3]);
      videoRef.current.currentTime = time;
      setCurrentTime(time);
      setSelection(next);
      setSelectionTime(time);
      clearAnalysis();
    } else if (time > 0) {
      videoRef.current.currentTime = time;
      setCurrentTime(time);
    }
  };

  const applySuggestedMass = (estimate: LabContextEstimate) => {
    if (!Array.isArray(estimate.range) || estimate.range.length !== 2) return;
    const midpoint = (Number(estimate.range[0]) + Number(estimate.range[1])) / 2;
    if (!Number.isFinite(midpoint) || midpoint <= 0) return;
    setMassKg(String(Number(midpoint.toFixed(3))));
    if (result) clearAnalysis();
  };

  // Automatically apply a confident, non-ambiguous context suggestion once per
  // uploaded video when the user has not drawn a selection yet. This keeps a
  // live-demo upload to two clicks (drop video -> Analyze) while the box and
  // mode remain fully editable.
  React.useEffect(() => {
    if (!context || !natural || !uploadedVideoId || !videoRef.current) return;
    if (result || busyStage || selection || userAdjustedRef.current) return;
    if (context.requires_confirmation || context.confidence < 0.55) return;
    const bbox = context.suggested_bbox;
    if (!Array.isArray(bbox) || bbox.length !== 4) return;
    const key = `${uploadedVideoId}:${context.suggested_mode}:${context.content_type}:${JSON.stringify(bbox)}:${context.suggested_start_time_s}`;
    if (autoAppliedRef.current === key) return;
    const next = clampRect(
      { x: Number(bbox[0]), y: Number(bbox[1]), w: Number(bbox[2]), h: Number(bbox[3]) },
      natural.width,
      natural.height,
    );
    if (!Number.isFinite(next.w) || !Number.isFinite(next.h) || next.w < 4 || next.h < 4) return;
    autoAppliedRef.current = key;
    const time = Number(context.suggested_start_time_s ?? 0);
    const safeTime = Number.isFinite(time) && time >= 0 ? time : 0;
    setMode(context.suggested_mode);
    setSelection(next);
    setSelectionTime(safeTime);
    if (safeTime > 0 && videoRef.current) {
      videoRef.current.currentTime = safeTime;
      setCurrentTime(safeTime);
    }
    setResult(null);
    setError(null);
    setBusyStage(null);
    setBusyProgress(null);
    setJobId(null);
    setActiveChart("");
    setActiveGraphRecipe("");
    setAutoAppliedNote(
      `Suggestion applied: ${context.suggested_mode} · ${context.content_type.replace(/_/g, " ")} ` +
      `(${Math.round(context.confidence * 100)}% context confidence). Adjust the box if needed, then press Analyze.`,
    );
  }, [context, natural, uploadedVideoId, result, busyStage, selection]);

  const analyze = async () => {
    if (!natural || !videoSrc) return;
    if (requiresSelection && !selection) return;
    let mass: number | null = null;
    if (massKg.trim() !== "") {
      mass = Number(massKg);
      if (!Number.isFinite(mass) || mass <= 0) {
        setError("Mass must be a positive number (or leave blank to keep momentum/energy indeterminate).");
        return;
      }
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
    setBusyProgress(null);
    setJobId(null);
    try {
      let videoId = uploadedVideoId;
      if (!videoId) {
        if (!file) throw new Error("No video file available.");
        const pending = uploadPromiseRef.current ?? startUpload(file);
        videoId = await pending;
      }
      setBusyStage("Analyzing video…");
      const body: Record<string, unknown> = {
        video_id: videoId,
        mode,
      };
      if (selection) {
        body.bbox = [selection.x, selection.y, selection.w, selection.h];
        body.start_time_s = selectionTime;
      }
      if (mass !== null) body.mass_kg = mass;
      if (ppm !== null) body.pixels_per_meter = ppm;
      const created = await api<VideoLabJob>("/v1/lab/jobs", { method: "POST", body });
      setJobId(created.id);
      let job = created;
      for (let attempt = 0; attempt < 400; attempt += 1) {
        if (job.status === "succeeded") break;
        if (job.status === "failed") {
          throw new Error(job.error?.message || "Video analysis failed");
        }
        await new Promise((resolve) => window.setTimeout(resolve, 350));
        job = await api<VideoLabJob>(`/v1/lab/jobs/${created.id}`);
        setBusyProgress(job.progress ?? null);
      }
      if (job.status !== "succeeded") {
        throw new Error("Video analysis is taking longer than expected; check the job list or try a shorter clip.");
      }
      const response = await api<VideoLabResult>(`/v1/lab/jobs/${created.id}/result`);
      setResult(response);
      setSavedResult(true);
      if (typeof window !== "undefined") {
        window.history.replaceState(null, "", `/lab?analysis_id=${encodeURIComponent(response.analysis_id)}`);
        window.dispatchEvent(new Event("lenslab:analyses-updated"));
      }
      if (response.context) setContext(response.context);
      setActiveChart(response.charts[0]?.id ?? "");
      const nextGraphs = response.graphs ?? [];
      const focusGraph = nextGraphs.find(
        (graph) => !NEWTONIAN_CORE_RECIPES.includes(graph.recipe_id) && graph.status === "computed",
      ) ?? nextGraphs[0];
      setActiveGraphRecipe(focusGraph?.recipe_id ?? "");
      setBusyStage(null);
      setBusyProgress(null);
      const startTime = response.path[0]?.[0] ?? selectionTime;
      const video = videoRef.current;
      if (video) {
        video.pause();
        video.currentTime = Math.max(0, Math.min(duration || startTime, startTime));
      }
      setCurrentTime(Math.max(0, startTime));
    } catch (caught) {
      setBusyStage(null);
      setBusyProgress(null);
      setError(caught instanceof Error ? caught.message : String(caught));
    }
  };

  const togglePlay = () => {
    const video = videoRef.current;
    if (!video) return;
    if (video.paused) {
      if (video.ended) video.currentTime = 0;
      void video.play();
    } else {
      video.pause();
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

  const graphList = React.useMemo(() => result?.graphs ?? [], [result]);

  const featuredGraphs = React.useMemo(() => {
    if (!result || graphList.length === 0) return [];
    if (result.mode === "motion") {
      return NEWTONIAN_CORE_RECIPES
        .map((recipeId) => graphList.find((graph) => graph.recipe_id === recipeId && graph.status === "computed"))
        .filter((graph): graph is LabGraph => Boolean(graph));
    }
    return graphList.filter((graph) => graph.status === "computed" && graph.recommended).slice(0, 4);
  }, [result, graphList]);

  const otherGraphs = React.useMemo(
    () => graphList.filter((graph) => !featuredGraphs.some((featured) => featured.recipe_id === graph.recipe_id)),
    [graphList, featuredGraphs],
  );

  const activeGraph = React.useMemo(() => {
    if (otherGraphs.length === 0) return null;
    return (
      otherGraphs.find((graph) => graph.recipe_id === activeGraphRecipe) ??
      otherGraphs.find((graph) => graph.status === "computed") ??
      otherGraphs[0]
    );
  }, [otherGraphs, activeGraphRecipe]);

  const seekForGraph = React.useCallback((graph: LabGraph | null) => {
    if (!graph) return undefined;
    const timeAxis = graph.x_unit === "s" && graph.x_label.toLowerCase().includes("time");
    if (!timeAxis || graph.status !== "computed") return undefined;
    return (x: number) => {
      const video = videoRef.current;
      const next = Math.max(0, Math.min(duration || x, x));
      if (video) video.currentTime = next;
      setCurrentTime(next);
    };
  }, [duration]);

  const graphSeek = React.useMemo(() => seekForGraph(activeGraph), [activeGraph, seekForGraph]);

  const selectedMode = MODES.find((item) => item.id === mode) ?? MODES[0];
  const SelectedModeIcon = selectedMode.icon;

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

  const motionModel = result?.motion_model ?? null;
  const credibleArcs = (motionModel?.arc_fits ?? []).filter((arc) => arc.fit_credible !== false);
  const oscillationResult = result?.domain_results?.physics_oscillation as
    | { models?: Array<Record<string, unknown>> }
    | undefined;
  const oscillationModel = oscillationResult?.models?.[0];

  return (
    <div className="mx-auto w-full max-w-6xl space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="flex size-9 items-center justify-center rounded-xl border border-white/[0.08] bg-white/[0.04] text-[#9bb9ff]">
            <Film className="size-4.5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-xl font-semibold tracking-tight text-white">Video Lab</h1>
              {savedResult && result ? (
                <span className="rounded-full border border-emerald-400/25 bg-emerald-400/10 px-2 py-0.5 text-[9px] font-medium uppercase tracking-wide text-emerald-300">
                  Saved
                </span>
              ) : null}
            </div>
            <p className="text-[11px] text-white/40">Upload · select · measure · graph · reconstruct</p>
          </div>
        </div>
        {videoSrc ? (
          <Button variant="ghost" size="sm" onClick={resetVideo} className="text-white/60 hover:text-white">
            <RotateCcw className="size-4" /> New video
          </Button>
        ) : null}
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
            "flex min-h-[380px] flex-col items-center justify-center rounded-[26px] border border-dashed px-6 py-12 text-center transition-all",
            dragActive
              ? "border-[#7db4ff]/70 bg-[#7db4ff]/[0.07] shadow-[0_0_60px_-24px] shadow-[#7db4ff]/50"
              : "border-white/[0.09] bg-[#151518]/70 hover:border-white/[0.18]",
          )}
        >
          <div className="flex size-16 items-center justify-center rounded-2xl border border-white/[0.08] bg-white/[0.04] text-[#9bb9ff] shadow-sm">
            <Upload className="size-6" />
          </div>
          <h2 className="mt-5 text-xl font-medium tracking-tight text-white">Drop a video</h2>
          <p className="mt-1 text-xs text-white/40">MP4 · MOV · WebM · AVI — get measurements, graphs and 3D context</p>
          <Button className="mt-5 bg-[#7db4ff] text-[#0c1424] hover:bg-[#99c4ff]" onClick={() => fileInputRef.current?.click()}>
            <Upload className="size-4" /> Choose file
          </Button>
          {recentVideos.length > 0 ? (
            <div className="mt-8 flex max-w-xl flex-wrap items-center justify-center gap-2">
              <span className="text-[11px] text-muted-foreground">Recent</span>
              {recentVideos.map((video) => (
                <button
                  key={video.video_id}
                  type="button"
                  onClick={() => chooseRecent(video)}
                  className="max-w-[220px] truncate rounded-full border bg-background/50 px-3 py-1 text-xs text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
                >
                  {video.original_filename || video.video_id}
                </button>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      {error ? (
        <div className="flex items-start justify-between gap-3 rounded-xl border border-destructive/35 bg-destructive/8 px-4 py-3 text-xs text-destructive">
          <span className="break-words">{error}</span>
          <button type="button" onClick={() => setError(null)} className="shrink-0 opacity-70 hover:opacity-100">
            ×
          </button>
        </div>
      ) : null}

      {autoAppliedNote ? (
        <div className="flex items-start justify-between gap-3 rounded-xl border border-[#7db4ff]/25 bg-[#7db4ff]/[0.06] px-4 py-2.5 text-xs leading-relaxed text-[#b7d0ff]">
          <span className="inline-flex items-start gap-2">
            <Sparkles className="mt-0.5 size-3.5 shrink-0" />
            {autoAppliedNote}
          </span>
          <button
            type="button"
            onClick={() => setAutoAppliedNote(null)}
            className="shrink-0 opacity-60 transition-opacity hover:opacity-100"
            aria-label="Dismiss suggestion note"
          >
            ×
          </button>
        </div>
      ) : null}

      {videoSrc ? (
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1.45fr)_minmax(300px,0.75fr)]">
          <div className="space-y-3">
            <div
              className="mx-auto w-full overflow-hidden rounded-2xl border bg-black/80 shadow-2xl shadow-black/30"
              style={natural ? { maxWidth: `calc(50vh * ${natural.width} / ${natural.height})` } : undefined}
            >
              <div
                className="relative w-full bg-black"
                style={natural ? { aspectRatio: `${natural.width} / ${natural.height}` } : { minHeight: 320 }}
              >
                <video
                  ref={videoRef}
                  src={videoSrc}
                  playsInline
                  className="absolute inset-0 h-full w-full object-contain"
                  onLoadedMetadata={(event) => {
                    const target = event.currentTarget;
                    if (target.videoWidth > 0 && target.videoHeight > 0) {
                      setNatural({ width: target.videoWidth, height: target.videoHeight });
                    }
                    setDuration(Number.isFinite(target.duration) ? target.duration : 0);
                  }}
                  onTimeUpdate={(event) => setCurrentTime(event.currentTarget.currentTime)}
                  onPlay={() => setPlaying(true)}
                  onPause={() => setPlaying(false)}
                  onEnded={() => setPlaying(false)}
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
                  <div className="pointer-events-none absolute bottom-3 left-1/2 -translate-x-1/2 rounded-full border border-white/10 bg-black/65 px-3 py-1 text-[11px] text-white/85 backdrop-blur">
                    Scrub to a clear frame, then drag over the object
                  </div>
                ) : null}
                <div className="pointer-events-none absolute left-3 top-3 rounded-full border border-white/10 bg-black/55 px-2.5 py-1 text-[10px] text-white/70 backdrop-blur">
                  {videoName}
                </div>
              </div>
              <div className="flex items-center gap-3 border-t border-border/70 px-3 py-2">
                <Button size="icon" variant="ghost" className="size-8" onClick={togglePlay} aria-label="Play or pause">
                  {playing ? <Pause className="size-4" /> : <Play className="size-4" />}
                </Button>
                <span className="w-24 font-mono text-[11px] tabular-nums text-muted-foreground">
                  {currentTime.toFixed(2)} / {duration > 0 ? duration.toFixed(2) : "—"} s
                </span>
                <input
                  type="range"
                  min={0}
                  max={duration > 0 ? duration : 0}
                  step={0.01}
                  value={Math.min(currentTime, duration || 0)}
                  onChange={(event) => {
                    const next = Number(event.target.value);
                    const video = videoRef.current;
                    if (video) video.currentTime = next;
                    setCurrentTime(next);
                  }}
                  className="h-1 flex-1 cursor-pointer accent-[color:var(--primary)]"
                  aria-label="Video time"
                />
              </div>
            </div>

            <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
              <span className="inline-flex items-center gap-1 rounded-full border bg-background/40 px-2.5 py-1">
                <SelectedModeIcon className="size-3 text-primary" />
                {result ? result.mode : mode}
              </span>
              {selection ? (
                <span className="font-mono">
                  {selection.x},{selection.y} · {selection.w}×{selection.h}px · from {selectionTime.toFixed(2)}s
                </span>
              ) : null}
              {result ? (
                <Badge variant={result.tracking.status === "ok" ? "success" : "warning"}>
                  {result.tracking.tracked_frame_count}/
                  {result.tracking.sampled_frame_count ?? result.tracking.frame_count} frames
                  {result.tracking.frame_stride && result.tracking.frame_stride > 1
                    ? ` · 1/${result.tracking.frame_stride}`
                    : ""}
                  {result.tracking.start_time_s && result.tracking.start_time_s > 0
                    ? ` · from ${result.tracking.start_time_s.toFixed(2)}s`
                    : ""}
                  {result.tracking.stop_reason && result.tracking.stop_reason !== "end_of_video"
                    ? ` · ${result.tracking.stop_reason.replace(/_/g, " ")}`
                    : ""}
                </Badge>
              ) : null}
            </div>
          </div>

          <div className="space-y-3">
            {contextLoading && !context ? (
              <div className="flex items-center gap-2 rounded-2xl border bg-card/30 px-4 py-3 text-xs text-muted-foreground">
                <Loader2 className="size-3.5 animate-spin" /> Inspecting the observation and estimating context…
              </div>
            ) : context ? (
              <div className="rounded-2xl border bg-card/45 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                    <Sparkles className="size-3 text-primary" /> Observation context
                  </div>
                  <span className={`rounded-full border px-2 py-0.5 text-[10px] ${confidenceTone(context.confidence_label)}`}>
                    {context.confidence_label} confidence
                  </span>
                </div>
                <div className="mt-2 text-sm font-medium capitalize">
                  {context.content_type.replace(/_/g, " ")}
                </div>
                <p className="mt-1 text-[11px] leading-relaxed text-muted-foreground">{context.summary}</p>
                <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[10px]">
                  <Badge variant="outline">{context.recommended_domain}</Badge>
                  <Badge variant="outline">suggests: {context.suggested_mode}</Badge>
                  {context.suggested_operation ? (
                    <Badge variant="outline">check: {context.suggested_operation}</Badge>
                  ) : null}
                  <span className="font-mono text-muted-foreground/80">{context.provider.replace("openai_compatible:", "vision API: ")}</span>
                </div>
                {context.graph_profile || (context.suggested_graphs && context.suggested_graphs.length > 0) ? (
                  <div className="mt-2 rounded-lg border border-[#7db4ff]/20 bg-[#7db4ff]/[0.05] px-2.5 py-1.5 text-[10px] leading-relaxed text-white/50">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <LineChart className="size-3 text-[#9bb9ff]" />
                      <span className="text-white/70">Planned graphs:</span>
                      {context.graph_profile ? (
                        <span className="rounded-full border border-white/10 px-1.5 py-0.5 font-mono text-[9px] text-white/55">
                          {context.graph_profile.replace(/_/g, " ")}
                        </span>
                      ) : null}
                      <span className="text-[9px] text-white/30">
                        {context.graph_selection_source
                          ? `chosen by ${context.graph_selection_source.replace("openai_compatible:", "AI · ").replace("openrouter_decisions:", "AI decisions · ")}`
                          : ""}
                      </span>
                    </div>
                    {context.suggested_graphs && context.suggested_graphs.length > 0 ? (
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {context.suggested_graphs.slice(0, 7).map((recipe) => (
                          <span key={recipe} className="rounded-md bg-white/[0.05] px-1.5 py-0.5 font-mono text-[9px] text-white/45">
                            {recipe.replace(/_/g, " ")}
                          </span>
                        ))}
                      </div>
                    ) : null}
                    <div className="mt-1 text-[9px] text-white/30">AI only selects recipes; the app computes every point on CPU.</div>
                  </div>
                ) : null}
                {context.suggested_mode === "motion" && context.suggested_operation === "oscillation" ? (
                  <p className="mt-2 rounded-lg border border-primary/25 bg-primary/5 px-2.5 py-1.5 text-[10px] leading-relaxed text-muted-foreground">
                    Periodic object motion detected. Motion mode runs the oscillation check automatically and reports period / frequency when a clear cycle is present.
                  </p>
                ) : null}
                {context.requires_confirmation ? (
                  <div className="mt-2 rounded-lg border border-amber-400/25 bg-amber-400/5 px-2.5 py-1.5 text-[10px] leading-relaxed text-amber-200/90">
                    Classification is ambiguous. Confirm the observation type before relying on the suggested mode.
                  </div>
                ) : null}
                {context.candidates && context.candidates.length > 1 ? (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {context.candidates.slice(0, 3).map((candidate) => (
                      <button
                        key={`${candidate.mode}-${candidate.content_type}`}
                        type="button"
                        onClick={() => {
                          userAdjustedRef.current = true;
                          setMode(candidate.mode);
                          clearAnalysis();
                        }}
                        className={cn(
                          "rounded-full border px-2.5 py-1 text-[10px] transition-colors",
                          candidate.mode === mode
                            ? "border-primary/50 bg-primary/10 text-primary"
                            : "border-border/70 text-muted-foreground hover:border-primary/40 hover:text-foreground",
                        )}
                        title={candidate.basis}
                      >
                        {candidate.mode} · {Math.round(candidate.confidence * 100)}%
                      </button>
                    ))}
                  </div>
                ) : null}
                <div className="mt-2.5 flex flex-wrap gap-2">
                  {context.suggested_mode !== mode ? (
                    <Button size="sm" variant="secondary" onClick={applySuggestedMode}>
                      <Check className="size-3.5" /> Use suggested mode
                    </Button>
                  ) : null}
                  {(!selection && context.suggested_bbox) || context.suggested_start_time_s > 0 && !selection ? (
                    <Button size="sm" variant="secondary" onClick={applySuggestedSelection}>
                      <Clock className="size-3.5" /> Jump to suggested frame
                      {context.suggested_start_time_s > 0 ? ` (${context.suggested_start_time_s.toFixed(1)}s)` : ""}
                    </Button>
                  ) : null}
                </div>
                {context.estimates.length > 0 ? (
                  <div className="mt-3 space-y-2 border-t border-border/60 pt-3">
                    <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-wide text-muted-foreground">
                      AI/heuristic estimates · not measurements
                    </div>
                    {context.estimates.slice(0, 5).map((estimate) => (
                      <div key={estimate.id} className="rounded-lg border border-border/60 bg-background/35 px-2.5 py-2">
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="text-[11px] font-medium leading-snug">{estimate.label}</div>
                            <div className="mt-0.5 text-[10px] text-muted-foreground">
                              {estimate.category.replace(/_/g, " ")}
                              {estimateValue(estimate) ? ` · ${estimateValue(estimate)}` : ""}
                              {estimate.range ? " (assumed prior range)" : ""}
                            </div>
                          </div>
                          <span className={`shrink-0 rounded-full border px-1.5 py-0.5 text-[9px] uppercase ${confidenceTone(estimate.confidence_label)}`}>
                            {estimate.confidence_label}
                          </span>
                        </div>
                        {estimate.basis ? (
                          <p className="mt-1 text-[10px] leading-relaxed text-muted-foreground">{estimate.basis}</p>
                        ) : null}
                        {estimate.category === "mass_kg" && estimate.range && estimate.range.length === 2 ? (
                          <button
                            type="button"
                            onClick={() => applySuggestedMass(estimate)}
                            className="mt-1.5 rounded-md border border-border/70 px-2 py-1 text-[10px] text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
                            title="Assumed prior midpoint, not a measured mass"
                          >
                            Apply midpoint as assumed mass
                          </button>
                        ) : null}
                      </div>
                    ))}
                    <details className="text-[10px] text-muted-foreground">
                      <summary className="cursor-pointer select-none">Assumptions &amp; limitations</summary>
                      <ul className="mt-1.5 list-disc space-y-1 pl-4 leading-relaxed">
                        {context.estimates.flatMap((estimate) => estimate.limitations.slice(0, 1).map((item) => `${estimate.category}: ${item}`)).slice(0, 4).map((item, index) => (
                          <li key={`${item}-${index}`}>{item}</li>
                        ))}
                        {context.limitations.map((item) => (
                          <li key={item}>{item}</li>
                        ))}
                      </ul>
                    </details>
                  </div>
                ) : null}
              </div>
            ) : contextError ? (
              <div className="rounded-2xl border border-border/60 bg-background/25 px-4 py-2.5 text-[11px] text-muted-foreground">
                Context estimate unavailable: {contextError}
              </div>
            ) : null}
            <div className="rounded-2xl border bg-card/45 p-4">
              <div className="flex items-center justify-between">
                <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">Mode</div>
                {context?.suggested_mode ? (
                  <span className="text-[10px] text-muted-foreground">
                    suggested: <span className="text-primary">{context.suggested_mode}</span>
                  </span>
                ) : null}
              </div>
              <div className="mt-2.5 grid grid-cols-3 gap-2">
                {MODES.map((item) => {
                  const Icon = item.icon;
                  const active = mode === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => {
                        userAdjustedRef.current = true;
                        setMode(item.id);
                        clearAnalysis();
                      }}
                      className={cn(
                        "flex flex-col items-center gap-1.5 rounded-xl border px-2 py-3 text-xs font-medium transition-all",
                        active
                          ? "border-primary/55 bg-primary/10 text-primary shadow-[0_0_24px_-12px] shadow-primary/70"
                          : context?.suggested_mode === item.id
                            ? "border-primary/25 bg-primary/5 text-foreground/90 hover:border-primary/45"
                            : "border-transparent bg-background/35 text-muted-foreground hover:border-border hover:text-foreground",
                      )}
                    >
                      <Icon className="size-4" />
                      {item.label}
                    </button>
                  );
                })}
              </div>

              <details className="group mt-3 rounded-xl border border-border/70 bg-background/30">
                <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-xs text-muted-foreground">
                  <Ruler className="size-3.5" />
                  Scale &amp; mass
                  <ChevronDown className="ml-auto size-3.5 transition-transform group-open:rotate-180" />
                </summary>
                <div className="grid grid-cols-2 gap-2 border-t border-border/60 p-3">
                  <label className="space-y-1">
                    <span className="block text-[10px] uppercase tracking-wide text-muted-foreground">px / m</span>
                    <input
                      value={pixelsPerMeter}
                      onChange={(event) => {
                        setPixelsPerMeter(event.target.value);
                        if (result) clearAnalysis();
                      }}
                      inputMode="decimal"
                      placeholder="optional"
                      className="h-8 w-full rounded-lg border border-input bg-background/70 px-2 text-xs outline-none focus:border-primary/60"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="flex items-center gap-1 text-[10px] uppercase tracking-wide text-muted-foreground">
                      <Weight className="size-3" /> mass kg
                    </span>
                    <input
                      value={massKg}
                      onChange={(event) => {
                        setMassKg(event.target.value);
                        if (result) clearAnalysis();
                      }}
                      inputMode="decimal"
                      placeholder="not supplied"
                      className="h-8 w-full rounded-lg border border-input bg-background/70 px-2 text-xs outline-none focus:border-primary/60"
                    />
                  </label>
                  <p className="col-span-2 text-[10px] leading-relaxed text-muted-foreground">
                    Mass is never invented: leaving it blank reports momentum, impulse and energy as indeterminate.
                  </p>
                </div>
              </details>

              <Button
                className="mt-3 w-full shadow-[0_0_36px_-16px] shadow-primary/70"
                size="lg"
                onClick={() => void analyze()}
                disabled={(!selection && requiresSelection) || Boolean(busyStage)}
              >
                {busyStage ? (
                  <>
                    <Loader2 className="size-4 animate-spin" /> {busyStage}
                    {elapsed >= 1 ? <span className="font-mono text-[11px] opacity-80">{elapsed.toFixed(1)}s</span> : null}
                  </>
                ) : (
                  <>
                    <Sparkles className="size-4" />
                    {mode === "particles"
                      ? selection
                        ? "Analyze region"
                        : "Analyze full frame"
                      : selection
                        ? "Analyze selection"
                        : "Select an object"}
                  </>
                )}
              </Button>
              {busyStage ? (
                <div className="mt-2 flex items-center justify-between gap-2 text-[10px] text-muted-foreground">
                  <span>{describeStage(busyProgress, busyStage)}</span>
                  {jobId ? <span className="font-mono opacity-70">job {jobId.slice(0, 8)}</span> : null}
                </div>
              ) : null}
            </div>

            {result ? (
              <div className="rounded-2xl border bg-card/45 p-4">
                <div className="mb-3 flex items-center justify-between">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                    Readout
                  </div>
                  <div className="flex items-center gap-1.5">
                    <Badge variant="outline">{result.mode}</Badge>
                    <a
                      href={`/knowledge?analysis_id=${encodeURIComponent(result.analysis_id)}`}
                      className="rounded-md border border-border/70 px-1.5 py-0.5 text-[9px] text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
                      title="Open evidence, derivation DAG and scientific claims"
                    >
                      knowledge
                    </a>
                    <button
                      type="button"
                      onClick={() => downloadResult("json", result)}
                      className="flex size-6 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-background/60 hover:text-foreground"
                      title="Download JSON"
                    >
                      <Download className="size-3" />
                    </button>
                    <button
                      type="button"
                      onClick={() => downloadResult("csv", result)}
                      className="rounded-md px-1 py-0.5 font-mono text-[9px] text-muted-foreground transition-colors hover:bg-background/60 hover:text-foreground"
                      title="Download measurements CSV"
                    >
                      CSV
                    </button>
                  </div>
                </div>
                <div className="grid grid-cols-2 gap-2.5">
                  {orderedMeasurements.slice(0, 6).map((measurement) => (
                    <div
                      key={measurement.id}
                      className="rounded-xl border border-border/70 bg-background/45 p-3"
                      title={measurement.note ?? undefined}
                    >
                      <div className="text-[10px] uppercase tracking-wide text-muted-foreground">
                        {measurement.label}
                      </div>
                      <div className="mt-0.5 break-words text-xl font-semibold tabular-nums leading-tight">
                        {metricValue(measurement.value)}
                      </div>
                      <div className="mt-0.5 text-[10px] text-muted-foreground">
                        {measurement.unit}
                        {measurement.uncertainty !== null ? ` · ±${metricValue(measurement.uncertainty)}` : ""}
                      </div>
                    </div>
                  ))}
                </div>
                {orderedMeasurements.length > 6 ? (
                  <details className="mt-3 text-[11px] text-muted-foreground">
                    <summary className="cursor-pointer select-none">More values</summary>
                    <div className="mt-2 space-y-1.5">
                      {orderedMeasurements.slice(6).map((measurement) => (
                        <div key={measurement.id} className="flex items-baseline justify-between gap-3">
                          <span>{measurement.label}</span>
                          <span className="font-mono tabular-nums text-foreground/90">
                            {metricValue(measurement.value)} {measurement.unit}
                          </span>
                        </div>
                      ))}
                    </div>
                  </details>
                ) : null}
                {orderedMeasurements.some((item) => item.note) ? (
                  <div className="mt-2.5 space-y-1 text-[10px] leading-relaxed text-muted-foreground">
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
              <div className="rounded-2xl border border-dashed border-border/70 bg-background/20 px-4 py-6 text-center text-xs text-muted-foreground">
                {mode === "particles"
                  ? "No box needed — analyses full frame."
                  : selection
                    ? "Ready."
                    : "Scrub to a meaningful frame, then draw a box over the object."}
              </div>
            )}
          </div>
        </div>
      ) : null}

      {result && graphList.length > 0 ? (
        <div className="rounded-2xl border border-white/[0.07] bg-[#151518]/80 p-4">
          <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <div className="flex size-7 items-center justify-center rounded-lg border border-white/[0.08] bg-white/[0.04] text-[#9bb9ff]">
                  <LineChart className="size-3.5" />
                </div>
                <h2 className="text-sm font-semibold tracking-tight text-white/90">Scientific graphs</h2>
                <span className="rounded-full border border-white/[0.08] bg-white/[0.03] px-2 py-0.5 text-[9px] text-white/45">
                  {result.graph_selection?.graph_selection_source
                    ? `selected by ${result.graph_selection.graph_selection_source.replace("openai_compatible:", "AI · ").replace("openrouter_decisions:", "AI decisions · ")}`
                    : "local heuristics"}
                </span>
                {result.graph_selection?.graph_profile ? (
                  <span className="rounded-full border border-white/[0.08] bg-white/[0.03] px-2 py-0.5 font-mono text-[9px] text-white/45">
                    {result.graph_selection.graph_profile.replace(/_/g, " ")}
                  </span>
                ) : null}
              </div>
              <p className="mt-1 text-[10px] text-white/35">
                The AI selects recipe families; every plotted value is computed locally on CPU from the tracked series and ballistic fits. Click a time-axis graph to seek the video.
              </p>
            </div>
            <span className="text-[10px] text-white/35">
              {result.source.width}×{result.source.height} · {result.source.fps ? formatNumber(result.source.fps, 2) : "—"} fps
            </span>
          </div>

          {featuredGraphs.length > 0 ? (
            <div>
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <div className="text-[10px] font-medium uppercase tracking-[0.16em] text-white/35">
                  {result.mode === "motion" ? "Core Newtonian kinematics · v–t · a–t · v–s · a–s" : "Recommended graphs"}
                </div>
                <div className="text-[10px] text-white/30">{featuredGraphs.length} computed locally</div>
              </div>
              <div className={cn("grid gap-3", featuredGraphs.length > 1 && "lg:grid-cols-2")}>
                {featuredGraphs.map((graph) => (
                  <ScientificPlot
                    key={graph.recipe_id}
                    graph={graph}
                    height={result.mode === "motion" ? 270 : 285}
                    onSeek={seekForGraph(graph)}
                  />
                ))}
              </div>
            </div>
          ) : null}

          {otherGraphs.length > 0 ? (
            <div className={cn(featuredGraphs.length > 0 && "mt-4")}>
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                <div className="text-[10px] font-medium uppercase tracking-[0.16em] text-white/35">
                  More scientific graphs
                </div>
                <span className="text-[10px] text-white/30">
                  {result.mode === "motion" ? "position, phase portrait, energy/momentum, fit residuals & oscillation" : "additional recipes"}
                </span>
              </div>
              <div className="mb-3 flex flex-wrap gap-1.5">
                {otherGraphs.map((graph) => (
                  <button
                    key={graph.recipe_id}
                    type="button"
                    onClick={() => setActiveGraphRecipe(graph.recipe_id)}
                    className={cn(
                      "inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-[11px] transition-colors",
                      activeGraph?.recipe_id === graph.recipe_id
                        ? "border-[#7db4ff]/45 bg-[#7db4ff]/10 text-[#b7d0ff]"
                        : graph.status === "indeterminate"
                          ? "border-transparent text-white/30 hover:bg-white/[0.04] hover:text-white/55"
                          : "border-transparent text-white/50 hover:bg-white/[0.04] hover:text-white/85",
                    )}
                    title={graph.title}
                  >
                    {graph.recommended ? <span className="size-1.5 rounded-full bg-[#7db4ff]" /> : null}
                    {graph.short_label}
                    {graph.status === "indeterminate" ? <span className="text-[9px] opacity-60">n/a</span> : null}
                  </button>
                ))}
              </div>
              {activeGraph ? <ScientificPlot graph={activeGraph} height={330} onSeek={graphSeek} /> : null}
            </div>
          ) : null}

          <details className="mt-3 text-[10px] text-white/35">
            <summary className="cursor-pointer select-none hover:text-white/60">
              All graph recipes &amp; why mass-dependent plots may be indeterminate
            </summary>
            <div className="mt-2 grid gap-1 sm:grid-cols-2">
              {graphList.map((graph) => (
                <button
                  key={`all-${graph.recipe_id}`}
                  type="button"
                  onClick={() => {
                    if (!featuredGraphs.some((featured) => featured.recipe_id === graph.recipe_id)) {
                      setActiveGraphRecipe(graph.recipe_id);
                    }
                  }}
                  className="flex items-center justify-between gap-2 rounded-lg border border-white/[0.05] bg-white/[0.02] px-2.5 py-1.5 text-left text-[10px] text-white/45 transition-colors hover:text-white/80"
                >
                  <span>{graph.title}</span>
                  <span className={graph.status === "computed" ? "text-emerald-300/70" : "text-amber-300/70"}>
                    {graph.status}
                  </span>
                </button>
              ))}
            </div>
          </details>
        </div>
      ) : result && result.charts.length > 0 ? (
        <div className="rounded-2xl border border-white/[0.07] bg-[#151518]/80 p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-1.5">
              {result.charts.map((chart) => (
                <button
                  key={chart.id}
                  type="button"
                  onClick={() => setActiveChart(chart.id)}
                  className={cn(
                    "rounded-full border px-3 py-1 text-xs transition-colors",
                    chartDefinition?.id === chart.id
                      ? "border-primary/50 bg-primary/12 text-primary"
                      : "border-transparent text-muted-foreground hover:bg-muted/60 hover:text-foreground",
                  )}
                >
                  {chart.label}
                </button>
              ))}
            </div>
            <span className="text-[10px] text-muted-foreground">
              {result.source.width}×{result.source.height} · {result.source.fps ? formatNumber(result.source.fps, 2) : "—"} fps
            </span>
          </div>
          {chartDefinition ? (
            <MotionPlot
              series={chartSeries}
              xLabel={chartDefinition.x_label}
              yLabel={chartDefinition.y_label}
              markers={chartMarkers}
              height={270}
              onSeek={
                chartDefinition.id !== "msd" &&
                chartDefinition.id !== "speed-distribution" &&
                chartDefinition.x_label.toLowerCase().includes("time")
                  ? (x) => {
                      const video = videoRef.current;
                      const next = Math.max(0, Math.min(duration || x, x));
                      if (video) video.currentTime = next;
                      setCurrentTime(next);
                    }
                  : undefined
              }
            />
          ) : null}
        </div>
      ) : null}

      {motionModel ? (
        <div className="rounded-2xl border border-white/[0.07] bg-[#151518]/80 p-4">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <div className="flex size-7 items-center justify-center rounded-lg border border-white/[0.08] bg-white/[0.04] text-[#9bb9ff]">
                  <Activity className="size-3.5" />
                </div>
                <h2 className="text-sm font-semibold tracking-tight text-white/90">Newtonian physics model</h2>
                <span className="rounded-full border border-white/[0.08] bg-white/[0.03] px-2 py-0.5 text-[9px] text-white/45">
                  {motionModel.coordinate_frame === "planar_calibrated" ? "calibrated planar frame" : "image pixel frame"}
                </span>
                {motionModel.gravity_fit ? (
                  <span className="rounded-full border border-emerald-400/20 bg-emerald-400/10 px-2 py-0.5 text-[9px] text-emerald-200">
                    free-flight fits credible
                  </span>
                ) : null}
              </div>
              <p className="mt-1 text-[10px] leading-relaxed text-white/35">
                Per-arc ballistic fits model each free-flight segment as y(t) = y₀ + v_y0·t + ½a_y t² (image y increases downward); velocity is the local quadratic derivative with fit windows clamped at impacts.
              </p>
            </div>
            {typeof motionModel.smoothing?.algorithm_version === "string" ? (
              <span className="rounded-full border border-white/[0.08] bg-white/[0.03] px-2 py-0.5 font-mono text-[9px] text-white/35">
                {String(motionModel.smoothing.algorithm_version)}
              </span>
            ) : null}
          </div>

          <div className="mt-3 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-xl border border-white/[0.07] bg-white/[0.025] p-3">
              <div className="text-[10px] uppercase tracking-wide text-white/35">Fitted |a| (free flight)</div>
              <div className="mt-1 text-xl font-semibold tabular-nums text-white/90">
                {motionModel.gravity_fit?.value !== undefined
                  ? formatNumber(motionModel.gravity_fit.value, Math.abs(motionModel.gravity_fit.value) >= 100 ? 1 : 3)
                  : "—"}
              </div>
              <div className="mt-0.5 text-[10px] text-white/40">
                {String(motionModel.gravity_fit?.unit ?? motionModel.acceleration_unit ?? "px/s²")}
                {motionModel.gravity_fit?.r_squared_median !== undefined
                  ? ` · median R² ${formatNumber(motionModel.gravity_fit.r_squared_median, 3)}`
                  : ""}
              </div>
            </div>
            <div className="rounded-xl border border-white/[0.07] bg-white/[0.025] p-3">
              <div className="text-[10px] uppercase tracking-wide text-white/35">Credible free-flight arcs</div>
              <div className="mt-1 text-xl font-semibold tabular-nums text-white/90">
                {motionModel.gravity_fit?.arc_count ?? credibleArcs.length}
              </div>
              <div className="mt-0.5 text-[10px] text-white/40">
                {motionModel.bounce_times_s?.length ?? 0} impact candidates detected
              </div>
            </div>
            <div className="rounded-xl border border-white/[0.07] bg-white/[0.025] p-3">
              <div className="text-[10px] uppercase tracking-wide text-white/35">Restitution (fit)</div>
              <div className="mt-1 text-xl font-semibold tabular-nums text-white/90">
                {motionModel.restitution_fit?.value !== undefined
                  ? formatNumber(motionModel.restitution_fit.value, 3)
                  : "—"}
              </div>
              <div className="mt-0.5 text-[10px] text-white/40">
                {motionModel.restitution_fit?.count
                  ? `post/pre vertical speed · ${motionModel.restitution_fit.count} impact(s)`
                  : "requires two credible arcs around an impact"}
              </div>
            </div>
            <div className="rounded-xl border border-white/[0.07] bg-white/[0.025] p-3">
              <div className="text-[10px] uppercase tracking-wide text-white/35">Track cleaning &amp; smoothing</div>
              <div className="mt-1 text-sm font-medium tabular-nums text-white/85">
                {Number(motionModel.outlier_cleaning?.repaired_count ?? 0)} spike(s) repaired
              </div>
              <div className="mt-0.5 text-[10px] leading-relaxed text-white/40">
                v window {String(motionModel.smoothing?.velocity_window_samples ?? "—")} samples · a window{" "}
                {String(motionModel.smoothing?.acceleration_window_samples ?? "—")} samples
              </div>
            </div>
          </div>

          {credibleArcs.length > 0 ? (
            <div className="mt-3 overflow-x-auto rounded-xl border border-white/[0.06] bg-[#101013]">
              <table className="w-full min-w-[620px] text-left text-[11px]">
                <thead className="border-b border-white/[0.06] text-[9px] uppercase tracking-wider text-white/35">
                  <tr>
                    <th className="px-3 py-2 font-medium">Arc</th>
                    <th className="px-3 py-2 font-medium">Flight window</th>
                    <th className="px-3 py-2 font-medium">|a_y| fit</th>
                    <th className="px-3 py-2 font-medium">R²</th>
                    <th className="px-3 py-2 font-medium">Horizontal v</th>
                    <th className="px-3 py-2 font-medium">Residual RMS</th>
                  </tr>
                </thead>
                <tbody>
                  {credibleArcs.slice(0, 10).map((arc) => (
                    <tr key={arc.arc_index} className="border-b border-white/[0.04] last:border-0">
                      <td className="px-3 py-2 font-mono text-white/60">#{arc.arc_index}</td>
                      <td className="px-3 py-2 font-mono text-white/55">
                        {arc.start_time_s.toFixed(2)}–{arc.end_time_s.toFixed(2)} s
                      </td>
                      <td className="px-3 py-2 font-mono text-white/85">
                        {formatNumber(arc.gravity_magnitude, 1)} {arc.acceleration_unit}
                      </td>
                      <td className="px-3 py-2 font-mono text-emerald-300/80">{formatNumber(arc.r_squared_y, 3)}</td>
                      <td className="px-3 py-2 font-mono text-white/55">
                        {formatNumber(arc.velocity_x_mean, 1)} {arc.speed_unit}
                      </td>
                      <td className="px-3 py-2 font-mono text-white/45">
                        {formatNumber(arc.residual_rms, 2)} {motionModel.length_unit ?? ""}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : oscillationModel ? (
            <div className="mt-3 rounded-xl border border-white/[0.06] bg-[#101013] px-3 py-2.5 text-[11px] text-white/55">
              Periodic/oscillatory motion detected — ballistic arc fitting was suppressed. Dominant sinusoid period{" "}
              {oscillationModel.period !== undefined ? `${formatNumber(Number(oscillationModel.period), 3)} s` : "unresolved"}
              {oscillationModel.r_squared !== undefined
                ? ` · fit R² ${formatNumber(Number(oscillationModel.r_squared), 3)}`
                : ""}
              .
            </div>
          ) : (
            <div className="mt-3 rounded-xl border border-dashed border-white/[0.07] bg-white/[0.02] px-3 py-2.5 text-[11px] text-white/40">
              No credible free-flight arc was resolved yet. For a bouncing ball, record a clip with at least one visible impact and free flight; for an oscillator, the periodic sinusoid model is used instead.
            </div>
          )}
        </div>
      ) : null}

      {result?.world3d && result.world3d.status !== "disabled" ? (
        <World3DViewer payload={result.world3d} height={360} />
      ) : null}

      {result ? (
        <details className="rounded-2xl border bg-card/25 px-4 py-3 text-xs text-muted-foreground">
          <summary className="cursor-pointer select-none">Method, limitations &amp; raw result</summary>
          <div className="mt-3 grid gap-4 lg:grid-cols-2">
            <div>
              <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wide text-foreground/80">
                Limitations
              </div>
              <ul className="list-disc space-y-1 pl-4 leading-relaxed">
                {result.limitations.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
              {result.warnings.length > 0 ? (
                <>
                  <div className="mb-1.5 mt-3 text-[10px] font-semibold uppercase tracking-wide text-foreground/80">
                    Warnings
                  </div>
                  <ul className="list-disc space-y-1 pl-4 leading-relaxed text-amber-300/90">
                    {result.warnings.slice(0, 8).map((item, index) => (
                      <li key={`${item}-${index}`}>{item}</li>
                    ))}
                  </ul>
                </>
              ) : null}
            </div>
            <pre className="scrollbar-thin max-h-72 overflow-auto rounded-xl border bg-background/60 p-3 font-mono text-[10px] leading-relaxed">
              {JSON.stringify(result, null, 2)}
            </pre>
          </div>
        </details>
      ) : null}
    </div>
  );
}
