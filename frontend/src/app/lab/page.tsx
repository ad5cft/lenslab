"use client";

import * as React from "react";
import {
  ArrowRight,
  Atom,
  BadgeCheck,
  Beaker,
  Bug,
  CircleDot,
  Film,
  Globe2,
  Microscope,
  Play,
  RotateCcw,
  Sparkles,
  Telescope,
  Upload,
  Zap,
} from "lucide-react";
import { api, apiUrl } from "@/lib/api";
import { ErrorNotice, LoadingInline, SuccessNotice } from "@/components/api-feedback";
import { PageHeader } from "@/components/app-shell";
import { MotionPlot, TrajectoryMap, type MotionSeries } from "@/components/motion-plot";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { formatNumber } from "@/lib/utils";

/* ------------------------------------------------------------------ *
 * Types
 * ------------------------------------------------------------------ */

type Phase = "idle" | "uploading" | "queued" | "running" | "done" | "error";

interface TrackPoint {
  t: number;
  x: number;
  y: number;
  score: number;
}

interface ObjectStats {
  points: number;
  durationS: number;
  pathPx: number;
  displacementPx: number;
  avgSpeed: number;
  maxSpeed: number;
  maxAccel: number;
  startX: number;
  startY: number;
  endX: number;
  endY: number;
  meanScore: number;
  turns: number;
  bounceCount: number | null;
  gravity: number | null;
}

interface TrackedObject {
  index: number;
  points: TrackPoint[];
  stats: ObjectStats;
}

interface JobProgress {
  stage?: string;
  track_index?: number;
  track_count?: number;
  video?: string;
}

/* ------------------------------------------------------------------ *
 * Plain-language stage labels — the raw stages are engine plumbing
 * ------------------------------------------------------------------ */

const STAGE_TEXT: Record<string, string> = {
  starting: "Waking up the analysis engine…",
  probing: "Reading your video (size, length, frame rate)…",
  probed: "Video read — now detecting motion…",
  tracking: "Finding the moving things…",
  tracked: "Objects found — following them frame by frame…",
  measuring: "Measuring position, speed and acceleration…",
  measured: "Measurements done…",
  rendering: "Drawing the result…",
  complete: "All done!",
};

function stageLabel(progress: JobProgress | null): string {
  if (!progress?.stage) return "Getting ready…";
  const base = STAGE_TEXT[progress.stage] ?? `Working: ${progress.stage}`;
  if (progress.stage === "measuring" && progress.track_count) {
    const current = (progress.track_index ?? 0) + 1;
    return `Measuring object ${current} of ${progress.track_count}…`;
  }
  return base;
}

/* ------------------------------------------------------------------ *
 * CSV → points
 * ------------------------------------------------------------------ */

function parseTrackCsv(text: string): TrackPoint[] {
  const lines = text.trim().split(/\r?\n/);
  if (lines.length < 2) return [];
  const header = lines[0].split(",").map((cell) => cell.trim());
  const iT = header.indexOf("timestamp_s");
  const iX = header.indexOf("x_px");
  const iY = header.indexOf("y_px");
  const iS = header.indexOf("perception_score");
  if (iT < 0 || iX < 0 || iY < 0) return [];
  const out: TrackPoint[] = [];
  for (const line of lines.slice(1)) {
    if (!line.trim()) continue;
    const cells = line.split(",");
    const t = Number(cells[iT]);
    const x = Number(cells[iX]);
    const y = Number(cells[iY]);
    if (Number.isFinite(t) && Number.isFinite(x) && Number.isFinite(y)) {
      out.push({ t, x, y, score: iS >= 0 ? Number(cells[iS]) : Number.NaN });
    }
  }
  out.sort((a, b) => a.t - b.t);
  return out;
}

/**
 * Differentiate a sampled series with central differences, so position →
 * velocity → acceleration all come out on the same time base as the track.
 */
function differentiate(values: number[], times: number[]): number[] {
  const out = new Array<number>(values.length).fill(0);
  for (let i = 0; i < values.length; i += 1) {
    const before = Math.max(0, i - 1);
    const after = Math.min(values.length - 1, i + 1);
    const dt = times[after] - times[before];
    out[i] = dt > 0 ? (values[after] - values[before]) / dt : 0;
  }
  return out;
}

function summarise(points: TrackPoint[], gravity: number | null, bounces: number | null): ObjectStats {
  const times = points.map((p) => p.t);
  const xs = points.map((p) => p.x);
  const ys = points.map((p) => p.y);
  const vx = differentiate(xs, times);
  const vy = differentiate(ys, times);
  const speed = points.map((_, i) => Math.hypot(vx[i], vy[i]));
  const ax = differentiate(vx, times);
  const ay = differentiate(vy, times);
  const accel = points.map((_, i) => Math.hypot(ax[i], ay[i]));

  const durationS = times[times.length - 1] - times[0];
  let pathPx = 0;
  for (let i = 1; i < points.length; i += 1) {
    pathPx += Math.hypot(points[i].x - points[i - 1].x, points[i].y - points[i - 1].y);
  }
  // Count heading reversals — a cheap, honest "did it change direction?" cue.
  let turns = 0;
  let previousSign = 0;
  for (let i = 1; i < vx.length; i += 1) {
    const horizontal = Math.abs(vx[i]) > Math.abs(vy[i]) ? vx[i] : vy[i];
    const sign = Math.abs(horizontal) < 1e-6 ? 0 : Math.sign(horizontal);
    if (sign !== 0 && previousSign !== 0 && sign !== previousSign) turns += 1;
    if (sign !== 0) previousSign = sign;
  }
  const scores = points.map((p) => p.score).filter((s) => Number.isFinite(s));

  return {
    points: points.length,
    durationS,
    pathPx,
    displacementPx: Math.hypot(xs[xs.length - 1] - xs[0], ys[ys.length - 1] - ys[0]),
    avgSpeed: durationS > 0 ? pathPx / durationS : 0,
    maxSpeed: speed.length ? Math.max(...speed) : 0,
    maxAccel: accel.length ? Math.max(...accel) : 0,
    startX: xs[0],
    startY: ys[0],
    endX: xs[xs.length - 1],
    endY: ys[ys.length - 1],
    meanScore: scores.length ? scores.reduce((a, b) => a + b, 0) / scores.length : Number.NaN,
    turns,
    bounceCount: bounces,
    gravity,
  };
}

function seriesFor(
  points: TrackPoint[],
  pick: (p: TrackPoint, i: number, derived: { vx: number[]; vy: number[]; speed: number[]; ax: number[]; ay: number[]; accel: number[] }) => number,
  name: string,
  color: string,
): MotionSeries {
  const times = points.map((p) => p.t);
  const xs = points.map((p) => p.x);
  const ys = points.map((p) => p.y);
  const vx = differentiate(xs, times);
  const vy = differentiate(ys, times);
  const speed = points.map((_, i) => Math.hypot(vx[i], vy[i]));
  const ax = differentiate(vx, times);
  const ay = differentiate(vy, times);
  const accel = points.map((_, i) => Math.hypot(ax[i], ay[i]));
  return {
    name,
    color,
    points: points.map((p, i) => ({ x: p.t, y: pick(p, i, { vx, vy, speed, ax, ay, accel }) })),
  };
}

const OBJECT_COLORS = [
  "oklch(0.72 0.16 245)",
  "oklch(0.75 0.17 150)",
  "oklch(0.78 0.16 80)",
  "oklch(0.72 0.19 25)",
  "oklch(0.70 0.17 320)",
];

/* ------------------------------------------------------------------ *
 * Other kinds of science offered by the platform
 * ------------------------------------------------------------------ */

const OTHER_SCIENCE: Array<{
  domain: string;
  blurb: string;
  example: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  { domain: "chemistry", blurb: "What is that substance?", example: "Find peaks in a spectrum and read off concentrations", icon: Beaker },
  { domain: "biology", blurb: "Is it growing?", example: "Growth rate and doubling time from a curve", icon: Bug },
  { domain: "astronomy", blurb: "Is it blinking?", example: "Periodic signals from a star's brightness", icon: Telescope },
  { domain: "physics", blurb: "Is it decaying or oscillating?", example: "Half-life and swing rate from a time series", icon: Atom },
  { domain: "earth", blurb: "Is it seasonal?", example: "Trends in temperature or CO₂ over years", icon: Globe2 },
  { domain: "materials", blurb: "How strong is it?", example: "Stress–strain curves and yield points", icon: Zap },
  { domain: "neuroscience", blurb: "How often does it fire?", example: "Spike rates from recorded neurons", icon: Microscope },
  { domain: "mechanics", blurb: "This is the video science", example: "The motion measurements you are looking at now", icon: CircleDot },
];

/* ================================================================== *
 * Page
 * ================================================================== */

export default function LabPage() {
  const [phase, setPhase] = React.useState<Phase>("idle");
  const [error, setError] = React.useState<string | null>(null);
  const [notice, setNotice] = React.useState<string | null>(null);

  const [file, setFile] = React.useState<File | null>(null);
  const [objectCount, setObjectCount] = React.useState("3");

  const [videoId, setVideoId] = React.useState<string | null>(null);
  const [videoName, setVideoName] = React.useState<string>("");
  const [videoPlayable, setVideoPlayable] = React.useState(true);
  const [progress, setProgress] = React.useState<JobProgress | null>(null);
  const [stageText, setStageText] = React.useState("Getting ready…");

  const [objects, setObjects] = React.useState<TrackedObject[]>([]);
  const [selected, setSelected] = React.useState(0);
  const [summary, setSummary] = React.useState<string>("");
  const [limitations, setLimitations] = React.useState<string[]>([]);
  const [jobId, setJobId] = React.useState<string | null>(null);
  const [artifactUrls, setArtifactUrls] = React.useState<Record<string, string>>({});

  const busy = phase === "uploading" || phase === "queued" || phase === "running";
  const current = objects[selected] ?? null;

  function reset() {
    setPhase("idle");
    setError(null);
    setNotice(null);
    setFile(null);
    setVideoId(null);
    setVideoName("");
    setVideoPlayable(true);
    setProgress(null);
    setStageText("Getting ready…");
    setObjects([]);
    setSelected(0);
    setSummary("");
    setLimitations([]);
    setJobId(null);
    setArtifactUrls({});
  }

  async function analyse() {
    if (!file) return;
    setError(null);
    setNotice(null);
    try {
      /* Step 1 — hand the file to the media store. */
      setPhase("uploading");
      setStageText("Uploading your video…");
      const form = new FormData();
      form.append("file", file);
      const uploaded = await api<{ video_id?: string }>("/v1/videos", { method: "POST", formData: form });
      if (!uploaded?.video_id) throw new Error("The upload finished but no video id came back.");
      const id = uploaded.video_id;
      setVideoId(id);
      setVideoName(file.name);

      /* Step 2 — queue the pipeline and watch its plain-language stages. */
      setPhase("queued");
      setStageText("Queued — starting the analysis…");
      const analysisId = `lab-${Date.now().toString(36)}`;
      const submitted = await api<{ id?: string; job_id?: string }>("/v1/pipeline-jobs", {
        method: "POST",
        body: {
          analysis_id: analysisId,
          input: {
            type: "video",
            video_id: id,
            method: "auto",
            max_objects: Number(objectCount) || 3,
            render: false,
          },
        },
      });
      const jid = submitted?.id ?? submitted?.job_id;
      if (!jid) throw new Error("The analysis did not start — no job id was returned.");
      setJobId(jid);
      setPhase("running");

      /* Poll until it finishes; the API's stage names are engine plumbing, so
         they are translated before anyone sees them. */
      let record: Record<string, unknown> = {};
      for (let attempt = 0; attempt < 600; attempt += 1) {
        const delay = attempt < 20 ? 250 : 500;
        await new Promise((resolve) => window.setTimeout(resolve, delay));
        record = await api<Record<string, unknown>>(`/v1/pipeline-jobs/${jid}`);
        const stage = record.progress as JobProgress | undefined;
        if (stage) {
          setProgress(stage);
          setStageText(stageLabel(stage));
        }
        const status = String(record.status ?? "");
        if (status === "succeeded") break;
        if (status === "failed") {
          const err = record.error as { message?: string; code?: string } | string | undefined;
          const message =
            typeof err === "string" ? err : (err?.message ?? "The analysis failed.");
          throw new Error(message);
        }
      }
      if (String(record.status ?? "") !== "succeeded") {
        throw new Error("The analysis is taking too long. Try a shorter clip (a few seconds works best).");
      }

      /* Step 3 — measurements, one CSV per tracked object. */
      setStageText("Collecting the measurements…");
      const urls = (record.artifact_urls ?? {}) as Record<string, string>;
      setArtifactUrls(urls);
      const result = await api<Record<string, unknown>>(`/v1/pipeline-jobs/${jid}/result`);
      const derived = (result.derived ?? {}) as Record<string, unknown>;
      const perObject = Array.isArray(derived.objects) ? (derived.objects as Array<Record<string, unknown>>) : [];

      const built: TrackedObject[] = [];
      for (let i = 0; i < Math.max(perObject.length, Number(objectCount) || 3); i += 1) {
        const url = urls[`track-${i}`];
        if (!url) continue;
        let csv: string;
        try {
          csv = await api<string>(url);
        } catch {
          continue;
        }
        if (typeof csv !== "string") continue;
        const points = parseTrackCsv(csv);
        if (points.length < 2) continue;
        const meta = perObject[i] ?? {};
        const gravity =
          typeof meta.gravity_px_s2_median === "number" && Number.isFinite(meta.gravity_px_s2_median)
            ? meta.gravity_px_s2_median
            : null;
        const bounces = typeof meta.confirmed_bounce_count === "number" ? meta.confirmed_bounce_count : null;
        built.push({ index: i, points, stats: summarise(points, gravity, bounces) });
      }
      if (built.length === 0) {
        throw new Error(
          "Nothing steady enough to measure was found. Try a clip where one clear object moves against a still background.",
        );
      }
      setObjects(built);
      setSelected(0);

      const count = built.length;
      setSummary(
        count === 1
          ? "Found 1 moving object and measured it across every frame."
          : `Found ${count} moving objects — pick any one below to read its science.`,
      );
      const warns = Array.isArray(result.limitations) ? (result.limitations as string[]) : [];
      setLimitations(warns.slice(0, 3));
      setPhase("done");
      setNotice("Analysis complete. Scroll down for the graphs.");
      window.setTimeout(() => {
        document.getElementById("lab-results")?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 150);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      setPhase("error");
    }
  }

  /* ---------------- derived chart series for the selected object -------- */

  const charts = React.useMemo(() => {
    if (!current) return null;
    const p = current.points;
    const color = OBJECT_COLORS[selected % OBJECT_COLORS.length];
    return {
      position: [
        seriesFor(p, (pt) => pt.x, "horizontal position (x)", "oklch(0.72 0.16 245)"),
        seriesFor(p, (pt) => pt.y, "vertical position (y)", "oklch(0.75 0.17 150)"),
      ],
      speed: [seriesFor(p, (_pt, _i, d) => d.speed[_i], "speed", color)],
      acceleration: [seriesFor(p, (_pt, _i, d) => d.accel[_i], "acceleration", color)],
      trajectory: p.map((pt) => ({ x: pt.x, y: pt.y })),
    };
  }, [current, selected]);

  /* ================================================================== */

  return (
    <div className="space-y-6">
      <PageHeader
        title="Video Lab"
        description="Drop in a science video — a bouncing ball, a swinging pendulum, a growing plant — and read the measurements off it. Position, speed and acceleration, in plain words."
        icon={Film}
      >
        {phase !== "idle" ? (
          <Button variant="outline" onClick={reset}>
            <RotateCcw className="size-4" /> Start over
          </Button>
        ) : null}
      </PageHeader>

      {/* ---------------------------- STEPS ---------------------------- */}
      <ol className="grid gap-3 sm:grid-cols-3">
        {[
          { n: 1, label: "Choose a video", done: !!videoId || phase === "done", active: phase === "idle" },
          { n: 2, label: "We measure it", done: phase === "done", active: busy },
          { n: 3, label: "Read the science", done: phase === "done", active: phase === "done" },
        ].map((step) => (
          <li
            key={step.n}
            className={`flex items-center gap-3 rounded-lg border px-4 py-3 text-sm ${
              step.active
                ? "border-primary/50 bg-primary/5 text-foreground"
                : step.done
                  ? "border-emerald-500/40 bg-emerald-500/5"
                  : "bg-background/40 text-muted-foreground"
            }`}
          >
            <span
              className={`flex size-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                step.done
                  ? "bg-emerald-500/20 text-emerald-300"
                  : step.active
                    ? "bg-primary/20 text-primary"
                    : "bg-muted text-muted-foreground"
              }`}
            >
              {step.done ? <BadgeCheck className="size-4" /> : step.n}
            </span>
            {step.label}
          </li>
        ))}
      </ol>

      <ErrorNotice message={error} />
      <SuccessNotice message={notice} />

      {/* ------------------------- STEP 1+2 --------------------------- */}
      {phase !== "done" && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Upload className="size-4" /> {busy ? "Working on it…" : "Choose a video"}
            </CardTitle>
            <CardDescription>
              Short clips (2–10 seconds) with one clear moving object and a still background work best. MP4, MOV, AVI and
              WebM are all accepted.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="lab-file">Your video file</Label>
              <Input
                id="lab-file"
                type="file"
                accept="video/*,.avi,.mov,.mkv,.webm"
                disabled={busy}
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
              {file ? (
                <p className="text-xs text-muted-foreground">
                  {file.name} · {(file.size / 1024 / 1024).toFixed(2)} MB
                </p>
              ) : (
                <p className="text-xs text-muted-foreground">Nothing chosen yet.</p>
              )}
            </div>

            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="lab-objects">How many moving things should we look for?</Label>
                <Select id="lab-objects" value={objectCount} onChange={(e) => setObjectCount(e.target.value)} disabled={busy}>
                  <option value="1">1 — I know exactly what I want</option>
                  <option value="2">Up to 2</option>
                  <option value="3">Up to 3 (recommended)</option>
                  <option value="5">Up to 5</option>
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label>What you get</Label>
                <p className="rounded-lg border bg-background/60 px-3 py-2 text-xs text-muted-foreground">
                  Position, speed and acceleration over time, the path it drew, plus distance, timing and peak values — all
                  in pixels and seconds.
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <Button onClick={() => void analyse()} disabled={!file || busy}>
                {busy ? (
                  <>
                    <Sparkles className="size-4 animate-pulse" /> Measuring…
                  </>
                ) : (
                  <>
                    <Play className="size-4" /> Upload and measure
                  </>
                )}
              </Button>
              {!file && <span className="text-xs text-muted-foreground">Pick a file first.</span>}
            </div>

            {busy && (
              <div className="rounded-lg border border-primary/30 bg-primary/5 p-4">
                <LoadingInline label={stageText} />
                {progress?.stage && (
                  <p className="mt-2 font-mono text-[11px] text-muted-foreground">engine stage: {progress.stage}</p>
                )}
              </div>
            )}
          </CardContent>
        </Card>
      )}

      {/* ------------------------- STEP 3 ----------------------------- */}
      {phase === "done" && current && charts && (
        <div id="lab-results" className="space-y-6">
          <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/5 p-4 text-sm">
            <p className="font-medium text-emerald-200">{summary}</p>
            {videoName && <p className="mt-1 text-xs text-muted-foreground">Source: {videoName}</p>}
          </div>

          <div className="grid gap-4 lg:grid-cols-[320px_minmax(0,1fr)]">
            {/* ---------- video ---------- */}
            <div className="space-y-3">
              <Card>
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm">Your video</CardTitle>
                </CardHeader>
                <CardContent>
                  {videoId && videoPlayable ? (
                    <video
                      key={videoId}
                      src={apiUrl(`/v1/videos/${videoId}/file`)}
                      controls
                      playsInline
                      className="w-full rounded-lg border bg-black"
                      onError={() => setVideoPlayable(false)}
                    />
                  ) : (
                    <div className="rounded-lg border border-dashed p-6 text-center text-xs text-muted-foreground">
                      {videoId
                        ? "This browser can't play that file format — the measurements below are complete anyway."
                        : "Video unavailable."}
                    </div>
                  )}
                </CardContent>
              </Card>

              {/* ---------- object picker ---------- */}
              <Card>
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm">Pick an object</CardTitle>
                  <CardDescription>Click one to see its science.</CardDescription>
                </CardHeader>
                <CardContent className="space-y-2">
                  {objects.map((obj, i) => (
                    <button
                      key={obj.index}
                      onClick={() => setSelected(i)}
                      className={`flex w-full items-center gap-3 rounded-lg border px-3 py-2.5 text-left transition-colors ${
                        i === selected ? "border-primary bg-primary/10" : "bg-background/50 hover:border-primary/40"
                      }`}
                    >
                      <span
                        className="size-3 shrink-0 rounded-full"
                        style={{ background: OBJECT_COLORS[i % OBJECT_COLORS.length] }}
                      />
                      <span className="min-w-0 flex-1">
                        <span className="block text-sm font-medium">Object {i + 1}</span>
                        <span className="block text-xs text-muted-foreground">
                          {formatNumber(obj.stats.durationS, 1)} s · moved {formatNumber(obj.stats.pathPx, 0)} px
                        </span>
                      </span>
                      <ArrowRight className="size-3.5 shrink-0 text-muted-foreground" />
                    </button>
                  ))}
                </CardContent>
              </Card>
            </div>

            {/* ---------- the science ---------- */}
            <div className="space-y-4">
              <div className="flex flex-wrap items-center gap-2">
                <Badge variant="default">Object {selected + 1}</Badge>
                <Badge variant="muted">{current.stats.points} measurements</Badge>
                <Badge variant="muted">{formatNumber(current.stats.durationS, 2)} seconds</Badge>
                {current.stats.bounceCount !== null && current.stats.bounceCount > 0 && (
                  <Badge variant="success">{current.stats.bounceCount} bounces</Badge>
                )}
              </div>

              {/* headline numbers, in words */}
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                {[
                  {
                    label: "Distance travelled",
                    value: `${formatNumber(current.stats.pathPx, 0)} px`,
                    note: `vs ${formatNumber(current.stats.displacementPx, 0)} px straight-line`,
                  },
                  {
                    label: "Average speed",
                    value: `${formatNumber(current.stats.avgSpeed, 1)} px/s`,
                    note: `peaked at ${formatNumber(current.stats.maxSpeed, 1)} px/s`,
                  },
                  {
                    label: "Biggest acceleration",
                    value: `${formatNumber(current.stats.maxAccel, 0)} px/s²`,
                    note: current.stats.gravity
                      ? `median gravity estimate ${formatNumber(current.stats.gravity, 1)} px/s²`
                      : "how quickly the speed changed",
                  },
                  {
                    label: "Changed direction",
                    value: `${current.stats.turns} times`,
                    note: `${formatNumber(current.stats.meanScore, 2)} detection confidence`,
                  },
                ].map((stat) => (
                  <div key={stat.label} className="rounded-lg border bg-background/60 p-3">
                    <p className="text-[11px] uppercase tracking-wide text-muted-foreground">{stat.label}</p>
                    <p className="mt-1 text-xl font-semibold tabular-nums">{stat.value}</p>
                    <p className="mt-0.5 text-[11px] text-muted-foreground">{stat.note}</p>
                  </div>
                ))}
              </div>

              {/* plain sentence */}
              <p className="rounded-lg border bg-background/60 p-3 text-sm leading-relaxed text-muted-foreground">
                Object {selected + 1} travelled{" "}
                <span className="font-medium text-foreground">{formatNumber(current.stats.pathPx, 0)} pixels</span> in{" "}
                <span className="font-medium text-foreground">{formatNumber(current.stats.durationS, 2)} seconds</span>,
                starting at ({formatNumber(current.stats.startX, 0)}, {formatNumber(current.stats.startY, 0)}) and ending at (
                {formatNumber(current.stats.endX, 0)}, {formatNumber(current.stats.endY, 0)}). Its speed averaged{" "}
                <span className="font-medium text-foreground">{formatNumber(current.stats.avgSpeed, 1)} px/s</span> and never
                exceeded <span className="font-medium text-foreground">{formatNumber(current.stats.maxSpeed, 1)} px/s</span>.
              </p>

              {/* ---------- graphs ---------- */}
              <div className="space-y-4">
                <section className="space-y-2">
                  <h3 className="text-sm font-semibold">Where it was — position over time</h3>
                  <MotionPlot series={charts.position} xLabel="time (seconds)" yLabel="position (pixels)" />
                </section>

                <section className="space-y-2">
                  <h3 className="text-sm font-semibold">How fast — speed over time</h3>
                  <MotionPlot series={charts.speed} xLabel="time (seconds)" yLabel="speed (pixels / second)" />
                </section>

                <section className="space-y-2">
                  <h3 className="text-sm font-semibold">Speeding up or slowing down — acceleration over time</h3>
                  <MotionPlot
                    series={charts.acceleration}
                    xLabel="time (seconds)"
                    yLabel="acceleration (pixels / second²)"
                  />
                </section>

                <section className="space-y-2">
                  <h3 className="text-sm font-semibold">The path it drew</h3>
                  <TrajectoryMap
                    points={charts.trajectory}
                    width={undefined}
                    height={undefined}
                    label={`Object ${selected + 1}`}
                  />
                </section>
              </div>
            </div>
          </div>

          {/* ---------- honesty + raw data ---------- */}
          {limitations.length > 0 && (
            <div className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-4 text-xs text-amber-200">
              <p className="mb-1 font-medium">Worth knowing about this measurement</p>
              <ul className="list-inside list-disc space-y-0.5">
                {limitations.map((line) => (
                  <li key={line}>{line}</li>
                ))}
              </ul>
            </div>
          )}

          <details className="rounded-lg border bg-background/40 p-4">
            <summary className="cursor-pointer text-sm font-medium">Show the raw data and API calls</summary>
            <div className="mt-3 space-y-3">
              <pre className="scrollbar-thin overflow-auto rounded-lg border bg-background/70 p-3 font-mono text-[11px] text-muted-foreground">
                {JSON.stringify(
                  {
                    job_id: jobId,
                    result_url: jobId ? `/v1/pipeline-jobs/${jobId}/result` : null,
                    artifacts: artifactUrls,
                    object: current
                      ? {
                          track_index: current.index,
                          points: current.stats.points,
                          duration_s: Number(current.stats.durationS.toFixed(4)),
                          path_px: Number(current.stats.pathPx.toFixed(2)),
                          avg_speed_px_s: Number(current.stats.avgSpeed.toFixed(3)),
                          max_speed_px_s: Number(current.stats.maxSpeed.toFixed(3)),
                          max_accel_px_s2: Number(current.stats.maxAccel.toFixed(3)),
                        }
                      : null,
                  },
                  null,
                  2,
                )}
              </pre>
              <p className="text-[11px] text-muted-foreground">
                Measurements are computed in your browser by differentiating the tracked positions the engine recorded —
                position → velocity → acceleration by central difference. They are inspection aids, not publication
                figures.
              </p>
            </div>
          </details>
        </div>
      )}

      {/* --------------------- OTHER SCIENCE ------------------------- */}
      <section className="space-y-3">
        <div>
          <h2 className="text-base font-semibold">Motion is only one kind of science here</h2>
          <p className="text-sm text-muted-foreground">
            Same engine, different questions. Every module takes your data and returns numbers with honest uncertainty
            attached.
          </p>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {OTHER_SCIENCE.map((entry) => {
            const Icon = entry.icon;
            const isVideo = entry.domain === "mechanics";
            return (
              <a
                key={entry.domain}
                href={isVideo ? "/lab" : "/domains"}
                className={`group rounded-lg border p-3 transition-colors ${
                  isVideo ? "border-primary/40 bg-primary/5" : "bg-background/40 hover:border-primary/40"
                }`}
              >
                <div className="flex items-center gap-2">
                  <Icon className="size-4 text-primary" />
                  <span className="text-sm font-medium capitalize">{entry.domain}</span>
                </div>
                <p className="mt-1.5 text-sm text-foreground/90">{entry.blurb}</p>
                <p className="mt-1 text-xs text-muted-foreground">{entry.example}</p>
              </a>
            );
          })}
        </div>
        <p className="text-xs text-muted-foreground">
          Not video? The <a href="/domains" className="text-primary underline-offset-2 hover:underline">Domains page</a>{" "}
          runs the other seven directly on CSV data — spectra, growth curves, light curves and more.
        </p>
      </section>
    </div>
  );
}
