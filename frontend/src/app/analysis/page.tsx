"use client";

import * as React from "react";
import {
  Activity,
  Download,
  FileJson,
  ListChecks,
  Play,
  RefreshCw,
  Send,
  Trash2,
  Video,
} from "lucide-react";
import { api, downloadArtifact } from "@/lib/api";
import { useAsync, parseJsonObject } from "@/lib/hooks";
import {
  ANALYSIS_BOUNCE_CSV,
  ANALYSIS_BOUNCE_OBSERVATIONS,
  ANALYSIS_LINEAR_CSV,
} from "@/lib/samples";
import type { AnalysisResponse, JobRecord } from "@/lib/types";
import { PageHeader } from "@/components/app-shell";
import { ErrorNotice, LoadingInline, StatusPill, SuccessNotice } from "@/components/api-feedback";
import { JsonBlock } from "@/components/json-block";
import { ResultExplorer } from "@/components/result-explorer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { formatTime, parseNumberList, readNumericFields } from "@/lib/utils";

type InputType = "csv" | "observations" | "video";

const VIDEO_METHODS = ["auto", "template", "optical_flow", "bright_blob", "motion", "mil", "kcf", "csrt", "sam2"];

function artifactFilename(key: string): string {
  const map: Record<string, string> = {
    result: "result.json",
    summary: "summary.txt",
    track: "track.csv",
    overlay: "overlay.mp4",
  };
  if (map[key]) return map[key];
  if (/^track-\d+$/.test(key)) return `${key}.csv`;
  return key;
}

const POLL_INTERVAL_MS = 250;
const POLL_ATTEMPTS = 160;

async function pollJob(
  base: "/v1/analysis-jobs" | "/v1/pipeline-jobs",
  id: string,
  onUpdate: (job: JobRecord) => void,
): Promise<JobRecord> {
  for (let attempt = 0; attempt < POLL_ATTEMPTS; attempt += 1) {
    const job = await api<JobRecord>(`${base}/${id}`);
    onUpdate(job);
    if (job.status === "succeeded" || job.status === "failed") return job;
    await new Promise((resolve) => window.setTimeout(resolve, POLL_INTERVAL_MS));
  }
  // Returning null here used to leave the spinner running with no explanation.
  const seconds = Math.round((POLL_ATTEMPTS * POLL_INTERVAL_MS) / 1000);
  throw new Error(
    `Stopped polling after ${seconds} seconds — the job may still be running. ` +
      "Close this panel and press Refresh to check its status.",
  );
}

export default function AnalysisPage() {
  const [tab, setTab] = React.useState("sync");
  const [inputType, setInputType] = React.useState<InputType>("csv");
  const [csvText, setCsvText] = React.useState(ANALYSIS_LINEAR_CSV);
  const [observationsText, setObservationsText] = React.useState(ANALYSIS_BOUNCE_OBSERVATIONS);
  const [analysisId, setAnalysisId] = React.useState("console-demo");
  const [confidence, setConfidence] = React.useState("0.95");
  const [accelerationSig, setAccelerationSig] = React.useState("0.05");
  const [calibrationText, setCalibrationText] = React.useState("");
  const [alignChannelText, setAlignChannelText] = React.useState("");
  const [persistWorld, setPersistWorld] = React.useState(true);
  const [worldReason, setWorldReason] = React.useState("console run");
  const [videoId, setVideoId] = React.useState("");
  const [videoMethod, setVideoMethod] = React.useState("auto");
  const [videoBBox, setVideoBBox] = React.useState("");
  const [videoRegion, setVideoRegion] = React.useState("");
  const [videoTracking, setVideoTracking] = React.useState("");
  const [formError, setFormError] = React.useState<string | null>(null);

  const syncAction = useAsync<AnalysisResponse>();
  const queueAction = useAsync<JobRecord>();

  const buildAnalysesPayload = React.useCallback(() => {
    const numeric = readNumericFields([
      { label: "confidence_level", raw: confidence },
      { label: "acceleration_significance", raw: accelerationSig },
    ]);
    if (numeric.error) return { payload: null, error: numeric.error };
    const [confidenceLevel, accelerationValue] = numeric.values;

    let input: Record<string, unknown>;
    if (inputType === "csv") {
      if (!csvText.trim()) return { payload: null, error: "CSV text is required" };
      input = { type: "csv", csv_text: csvText };
    } else if (inputType === "observations") {
      try {
        const value = JSON.parse(observationsText || "[]");
        if (!Array.isArray(value)) return { payload: null, error: "Observations must be a JSON array" };
        input = { type: "observations", observations: value };
      } catch (error) {
        return {
          payload: null,
          error: `Observations JSON: ${error instanceof Error ? error.message : String(error)}`,
        };
      }
    } else {
      if (!videoId.trim()) return { payload: null, error: "video_id is required for video input" };
      input = { type: "video", video_id: videoId.trim(), method: videoMethod };
      if (videoBBox.trim()) {
        const parsed = parseNumberList(videoBBox, "bbox");
        if (parsed.error || parsed.value?.length !== 4) {
          return {
            payload: null,
            error: parsed.error ?? `bbox must be [x, y, width, height] — 4 numbers, got ${parsed.value?.length ?? 0}`,
          };
        }
        input.bbox = parsed.value;
      }
      if (videoRegion.trim()) {
        const parsed = parseNumberList(videoRegion, "region");
        if (parsed.error || parsed.value?.length !== 4) {
          return {
            payload: null,
            error: parsed.error ?? `region must be [x0, y0, x1, y1] — 4 numbers, got ${parsed.value?.length ?? 0}`,
          };
        }
        input.region = parsed.value;
      }
      if (videoTracking.trim()) {
        const parsed = parseJsonObject<Record<string, unknown>>(videoTracking, "tracking options");
        if (parsed.error) return { payload: null, error: parsed.error };
        input.tracking = parsed.value;
      }
    }
    const payload: Record<string, unknown> = {
      input,
      persist_world: persistWorld,
      confidence_level: confidenceLevel,
      acceleration_significance: accelerationValue,
    };
    if (analysisId.trim()) payload.analysis_id = analysisId.trim();
    if (worldReason.trim()) payload.world_reason = worldReason;
    if (calibrationText.trim()) {
      const parsed = parseJsonObject(calibrationText, "calibration");
      if (parsed.error) return { payload: null, error: parsed.error };
      payload.calibration = parsed.value;
    }
    if (alignChannelText.trim()) {
      const parsed = parseJsonObject(alignChannelText, "align_channel");
      if (parsed.error) return { payload: null, error: parsed.error };
      payload.align_channel = parsed.value;
    }
    return { payload, error: null };
  }, [
    inputType, csvText, observationsText, videoId, videoMethod, videoBBox, videoRegion,
    videoTracking, persistWorld, confidence, accelerationSig, analysisId, worldReason,
    calibrationText, alignChannelText,
  ]);

  const preview = React.useMemo(() => buildAnalysesPayload(), [buildAnalysesPayload]);

  const runSync = async () => {
    setFormError(preview.error);
    if (!preview.payload) return;
    await syncAction.execute(() => api<AnalysisResponse>("/v1/analyses", { body: preview.payload }));
    setTab("sync");
  };

  const queueAnalysis = async () => {
    setFormError(preview.error);
    if (!preview.payload) return;
    const created = await queueAction.execute(() => api<JobRecord>("/v1/analysis-jobs", { body: preview.payload }));
    if (created?.id) {
      setJobId(created.id);
      setJob(created);
      setTab("jobs");
    }
  };

  // ---------------- analysis jobs ----------------
  const [jobs, setJobs] = React.useState<JobRecord[]>([]);
  const [jobsLoading, setJobsLoading] = React.useState(false);
  const [jobsError, setJobsError] = React.useState<string | null>(null);
  const [jobFilter, setJobFilter] = React.useState("");
  const [jobId, setJobId] = React.useState("");
  const [job, setJob] = React.useState<JobRecord | null>(null);
  const [jobResult, setJobResult] = React.useState<unknown>(null);
  const [jobExtra, setJobExtra] = React.useState<{ label: string; value: unknown } | null>(null);
  const [evidenceId, setEvidenceId] = React.useState("f0");
  const [jobBusy, setJobBusy] = React.useState<string | null>(null);

  const loadJobs = React.useCallback(async () => {
    setJobsLoading(true);
    setJobsError(null);
    try {
      const response = await api<{ jobs: JobRecord[] }>("/v1/analysis-jobs", {
        query: { limit: 50, status: jobFilter || undefined },
      });
      setJobs(response.jobs);
    } catch (error) {
      setJobsError(error instanceof Error ? error.message : String(error));
    } finally {
      setJobsLoading(false);
    }
  }, [jobFilter]);

  React.useEffect(() => {
    if (tab === "jobs") void loadJobs();
  }, [tab, loadJobs]);

  const loadJob = async (id = jobId) => {
    if (!id.trim()) return;
    setJobBusy("load");
    setJobsError(null);
    try {
      const record = await api<JobRecord>(`/v1/analysis-jobs/${id.trim()}`);
      setJob(record);
      if (record.status === "succeeded") {
        const result = await api<unknown>(`/v1/analysis-jobs/${id.trim()}/result`);
        setJobResult(result);
      } else {
        setJobResult(null);
      }
    } catch (error) {
      setJobsError(error instanceof Error ? error.message : String(error));
    } finally {
      setJobBusy(null);
    }
  };

  const pollSelectedJob = async () => {
    if (!jobId.trim()) return;
    setJobBusy("poll");
    setJobsError(null);
    try {
      const final = await pollJob("/v1/analysis-jobs", jobId.trim(), setJob);
      if (final?.status === "succeeded") {
        setJobResult(await api<unknown>(`/v1/analysis-jobs/${jobId.trim()}/result`));
      }
    } catch (error) {
      setJobsError(error instanceof Error ? error.message : String(error));
    } finally {
      setJobBusy(null);
    }
  };

  const jobWorldView = async () => {
    if (!jobId.trim()) return;
    setJobBusy("world-view");
    try {
      const value = await api<unknown>(`/v1/analysis-jobs/${jobId.trim()}/world-view`);
      setJobExtra({ label: `World view · ${jobId.trim()}`, value });
    } catch (error) {
      setJobsError(error instanceof Error ? error.message : String(error));
    } finally {
      setJobBusy(null);
    }
  };

  const jobEvidence = async () => {
    if (!jobId.trim() || !evidenceId.trim()) return;
    setJobBusy("evidence");
    try {
      const value = await api<unknown>(`/v1/analysis-jobs/${jobId.trim()}/evidence/${evidenceId.trim()}`);
      setJobExtra({ label: `Evidence ${evidenceId.trim()}`, value });
    } catch (error) {
      setJobsError(error instanceof Error ? error.message : String(error));
    } finally {
      setJobBusy(null);
    }
  };

  const deleteJob = async (id: string) => {
    setJobsError(null);
    try {
      await api(`/v1/analysis-jobs/${id}`, { method: "DELETE" });
      if (job?.id === id) {
        setJob(null);
        setJobResult(null);
      }
      await loadJobs();
    } catch (error) {
      setJobsError(error instanceof Error ? error.message : String(error));
    }
  };

  // ---------------- pipeline ----------------
  const [pipeVideoId, setPipeVideoId] = React.useState("");
  const [pipeAnalysisId, setPipeAnalysisId] = React.useState("pipeline-demo");
  const [pipeMethod, setPipeMethod] = React.useState("auto");
  const [pipeRegion, setPipeRegion] = React.useState("");
  const [pipeBBox, setPipeBBox] = React.useState("");
  const [pipeMaxObjects, setPipeMaxObjects] = React.useState("1");
  const [pipeRender, setPipeRender] = React.useState(true);
  const [pipeSegmentArcs, setPipeSegmentArcs] = React.useState(true);
  const [pipeCalibration, setPipeCalibration] = React.useState("");
  const [pipeError, setPipeError] = React.useState<string | null>(null);
  const pipeAction = useAsync<Record<string, unknown>>();
  const pipeJobAction = useAsync<JobRecord>();
  const [pipelineJobs, setPipelineJobs] = React.useState<JobRecord[]>([]);
  const [pipelineJobResult, setPipelineJobResult] = React.useState<unknown>(null);
  const [pipelineArtifact, setPipelineArtifact] = React.useState<{ name: string; value: unknown } | null>(null);
  const [pipelineBusy, setPipelineBusy] = React.useState<string | null>(null);
  const [pipelineError, setPipelineError] = React.useState<string | null>(null);
  const [pipelineNotice, setPipelineNotice] = React.useState<string | null>(null);
  const [storedPipelineId, setStoredPipelineId] = React.useState("");
  const [storedResult, setStoredResult] = React.useState<unknown>(null);

  const buildPipelinePayload = React.useCallback(() => {
    if (!pipeVideoId.trim()) return { payload: null, error: "video_id is required (upload one on the Media page)" };
    const maxObjects = readNumericFields([{ label: "max_objects", raw: pipeMaxObjects, integer: true }]);
    if (maxObjects.error) return { payload: null, error: maxObjects.error };
    const input: Record<string, unknown> = {
      type: "video",
      video_id: pipeVideoId.trim(),
      method: pipeMethod,
      max_objects: maxObjects.values[0],
      render: pipeRender,
      segment_arcs: pipeSegmentArcs,
    };
    if (pipeRegion.trim()) {
      const parsed = parseNumberList(pipeRegion, "region");
      if (parsed.error || parsed.value?.length !== 4) {
        return {
          payload: null,
          error: parsed.error ?? `region must be [x0, y0, x1, y1] — 4 numbers, got ${parsed.value?.length ?? 0}`,
        };
      }
      input.region = parsed.value;
    }
    if (pipeBBox.trim()) {
      const parsed = parseNumberList(pipeBBox, "bbox");
      if (parsed.error || parsed.value?.length !== 4) {
        return {
          payload: null,
          error: parsed.error ?? `bbox must be [x, y, width, height] — 4 numbers, got ${parsed.value?.length ?? 0}`,
        };
      }
      input.bbox = parsed.value;
    }
    const payload: Record<string, unknown> = { input };
    if (pipeAnalysisId.trim()) payload.analysis_id = pipeAnalysisId.trim();
    if (pipeCalibration.trim()) {
      const parsed = parseJsonObject(pipeCalibration, "calibration");
      if (parsed.error) return { payload: null, error: parsed.error };
      payload.calibration = parsed.value;
    }
    return { payload, error: null };
  }, [
    pipeVideoId, pipeAnalysisId, pipeMethod, pipeRegion, pipeBBox, pipeMaxObjects,
    pipeRender, pipeSegmentArcs, pipeCalibration,
  ]);

  const runPipeline = async () => {
    const built = buildPipelinePayload();
    setPipeError(built.error);
    setPipelineNotice(null);
    if (!built.payload) return;
    await pipeAction.execute(() => api<Record<string, unknown>>("/v1/pipeline", { body: built.payload }));
  };

  const queuePipeline = async () => {
    const built = buildPipelinePayload();
    setPipelineError(built.error);
    if (!built.payload) return;
    const created = await pipeJobAction.execute(() => api<JobRecord>("/v1/pipeline-jobs", { body: built.payload }));
    if (created?.id) {
      setPipelineJobId(created.id);
      setPipelineJob(created);
      setTab("pipeline-jobs");
    }
  };

  const loadPipelineJobs = React.useCallback(async () => {
    setPipelineBusy("list");
    setPipelineError(null);
    try {
      const response = await api<{ jobs: JobRecord[] }>("/v1/pipeline-jobs", { query: { limit: 50 } });
      setPipelineJobs(response.jobs);
    } catch (error) {
      setPipelineError(error instanceof Error ? error.message : String(error));
    } finally {
      setPipelineBusy(null);
    }
  }, []);

  React.useEffect(() => {
    if (tab === "pipeline-jobs") void loadPipelineJobs();
  }, [tab, loadPipelineJobs]);

  const [pipelineJobId, setPipelineJobId] = React.useState("");
  const [pipelineJob, setPipelineJob] = React.useState<JobRecord | null>(null);

  const pollPipelineJob = async () => {
    if (!pipelineJobId.trim()) return;
    setPipelineBusy("poll");
    setPipelineError(null);
    try {
      const final = await pollJob("/v1/pipeline-jobs", pipelineJobId.trim(), setPipelineJob);
      if (final?.status === "succeeded") {
        setPipelineJobResult(await api<unknown>(`/v1/pipeline-jobs/${pipelineJobId.trim()}/result`));
      }
    } catch (error) {
      setPipelineError(error instanceof Error ? error.message : String(error));
    } finally {
      setPipelineBusy(null);
    }
  };

  const loadPipelineJob = async () => {
    if (!pipelineJobId.trim()) return;
    setPipelineError(null);
    try {
      const record = await api<JobRecord>(`/v1/pipeline-jobs/${pipelineJobId.trim()}`);
      setPipelineJob(record);
      if (record.status === "succeeded") {
        setPipelineJobResult(await api<unknown>(`/v1/pipeline-jobs/${pipelineJobId.trim()}/result`));
      }
      if (record.request?.analysis_id) setStoredPipelineId(String(record.request.analysis_id));
    } catch (error) {
      setPipelineError(error instanceof Error ? error.message : String(error));
    }
  };

  const deletePipelineJob = async (id: string) => {
    setPipelineError(null);
    try {
      await api(`/v1/pipeline-jobs/${id}`, { method: "DELETE" });
      if (pipelineJob?.id === id) {
        setPipelineJob(null);
        setPipelineJobResult(null);
      }
      await loadPipelineJobs();
    } catch (error) {
      setPipelineError(error instanceof Error ? error.message : String(error));
    }
  };

  const downloadPipelineArtifact = async (prefix: string, key: string) => {
    setPipelineNotice(null);
    try {
      await downloadArtifact(`${prefix}/artifacts/${key}`, artifactFilename(key));
      setPipelineNotice(`Downloaded ${artifactFilename(key)}.`);
    } catch (error) {
      setPipelineError(error instanceof Error ? error.message : String(error));
    }
  };

  const previewPipelineArtifact = async (prefix: string, key: string) => {
    setPipelineError(null);
    setPipelineNotice(null);
    try {
      const value = await api<unknown>(`${prefix}/artifacts/${key}`);
      setPipelineArtifact({ name: `${prefix}/artifacts/${key}`, value });
    } catch (error) {
      setPipelineError(error instanceof Error ? error.message : String(error));
    }
  };

  const artifactKeys = (payload: Record<string, unknown> | null): string[] => {
    const urls = (payload?.artifact_urls ?? {}) as Record<string, unknown>;
    return Object.keys(urls);
  };

  return (
    <div>
      <PageHeader
        title="Motion analysis"
        description="Exercise synchronous analyses, queued jobs, world views, evidence lookup, the video pipeline, and pipeline artifacts."
        icon={Activity}
      />

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="flex-wrap">
          <TabsTrigger value="sync">Run analysis</TabsTrigger>
          <TabsTrigger value="jobs">Analysis jobs</TabsTrigger>
          <TabsTrigger value="pipeline">Video pipeline</TabsTrigger>
          <TabsTrigger value="pipeline-jobs">Pipeline jobs</TabsTrigger>
        </TabsList>

        <TabsContent value="sync">
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)]">
            <div className="space-y-4">
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">Build and run an analysis</CardTitle>
                  <CardDescription>
                    Pick an input, edit the numbers, then run it. Sent as <span className="font-mono">POST /v1/analyses</span>;
                    the exact JSON payload is previewed below the form.
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="space-y-1.5">
                      <Label>Input type</Label>
                      <Select value={inputType} onChange={(event) => setInputType(event.target.value as InputType)}>
                        <option value="csv">csv (csv_text)</option>
                        <option value="observations">observations (inline JSON)</option>
                        <option value="video">video (video_id)</option>
                      </Select>
                    </div>
                    <div className="space-y-1.5">
                      <Label>analysis_id</Label>
                      <Input value={analysisId} onChange={(event) => setAnalysisId(event.target.value)} placeholder="auto-generated if empty" />
                    </div>
                  </div>

                  {inputType === "csv" && (
                    <div className="space-y-2">
                      <div className="flex flex-wrap gap-2">
                        <Button variant="outline" size="sm" onClick={() => setCsvText(ANALYSIS_LINEAR_CSV)}>
                          Load linear sample
                        </Button>
                        <Button variant="outline" size="sm" onClick={() => setCsvText(ANALYSIS_BOUNCE_CSV)}>
                          Load bounce sample
                        </Button>
                      </div>
                      <Label htmlFor="csv-input">CSV track (id,source_id,timestamp_s,x_px,y_px)</Label>
                      <Textarea
                        id="csv-input"
                        value={csvText}
                        onChange={(event) => setCsvText(event.target.value)}
                        className="min-h-[230px] text-xs"
                        spellCheck={false}
                      />
                    </div>
                  )}

                  {inputType === "observations" && (
                    <div className="space-y-2">
                      <Button variant="outline" size="sm" onClick={() => setObservationsText(ANALYSIS_BOUNCE_OBSERVATIONS)}>
                        Load bounce observations
                      </Button>
                      <Label htmlFor="obs-input">Observations JSON array</Label>
                      <Textarea
                        id="obs-input"
                        value={observationsText}
                        onChange={(event) => setObservationsText(event.target.value)}
                        className="min-h-[230px] text-xs"
                        spellCheck={false}
                      />
                    </div>
                  )}

                  {inputType === "video" && (
                    <div className="space-y-3 rounded-lg border p-3">
                      <div className="grid gap-3 sm:grid-cols-2">
                        <div className="space-y-1.5">
                          <Label>video_id</Label>
                          <Input value={videoId} onChange={(event) => setVideoId(event.target.value)} placeholder="uploaded video id" />
                        </div>
                        <div className="space-y-1.5">
                          <Label>method</Label>
                          <Select value={videoMethod} onChange={(event) => setVideoMethod(event.target.value)}>
                            {VIDEO_METHODS.map((method) => (
                              <option key={method} value={method}>{method}</option>
                            ))}
                          </Select>
                        </div>
                        <div className="space-y-1.5">
                          <Label>bbox [x, y, w, h]</Label>
                          <Input value={videoBBox} onChange={(event) => setVideoBBox(event.target.value)} placeholder="[40, 50, 32, 32]" />
                        </div>
                        <div className="space-y-1.5">
                          <Label>region [x0, y0, x1, y1] fractions</Label>
                          <Input value={videoRegion} onChange={(event) => setVideoRegion(event.target.value)} placeholder="[0.35, 0.15, 1.0, 1.0]" />
                        </div>
                      </div>
                      <div className="space-y-1.5">
                        <Label>tracking options (JSON)</Label>
                        <Textarea
                          value={videoTracking}
                          onChange={(event) => setVideoTracking(event.target.value)}
                          placeholder='{"search_radius": 32, "on_missing": "interpolate"}'
                          className="min-h-[80px] text-xs"
                        />
                      </div>
                      <p className="text-[11px] text-muted-foreground">
                        Methods like <span className="font-mono">bright_blob</span> / <span className="font-mono">motion</span> need
                        region or tracking options; bbox-based methods need bbox. Upload a video on the Media page first.
                      </p>
                    </div>
                  )}

                  <div className="grid gap-3 sm:grid-cols-3">
                    <div className="space-y-1.5">
                      <Label>confidence_level</Label>
                      <Input value={confidence} onChange={(event) => setConfidence(event.target.value)} />
                    </div>
                    <div className="space-y-1.5">
                      <Label>acceleration_significance</Label>
                      <Input value={accelerationSig} onChange={(event) => setAccelerationSig(event.target.value)} />
                    </div>
                    <div className="space-y-1.5">
                      <Label>world_reason</Label>
                      <Input value={worldReason} onChange={(event) => setWorldReason(event.target.value)} />
                    </div>
                  </div>

                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="space-y-1.5">
                      <Label>calibration (JSON, optional)</Label>
                      <Textarea
                        value={calibrationText}
                        onChange={(event) => setCalibrationText(event.target.value)}
                        placeholder='{"reference_px": 100, "reference_m": 0.5, "origin_x": 0, "origin_y": 0}'
                        className="min-h-[80px] text-xs"
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label>align_channel (JSON, optional)</Label>
                      <Textarea
                        value={alignChannelText}
                        onChange={(event) => setAlignChannelText(event.target.value)}
                        placeholder='{"name":"sensor","series":[{"timestamp_s":0,"value":1}],"max_skew_s":0.05}'
                        className="min-h-[80px] text-xs"
                      />
                    </div>
                  </div>

                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={persistWorld}
                      onChange={(event) => setPersistWorld(event.target.checked)}
                      className="size-4 accent-[var(--primary)]"
                    />
                    persist_world (save result as revision 0 in the SQLite world store)
                  </label>

                  <ErrorNotice message={formError ?? syncAction.error ?? queueAction.error} />

                  <div className="flex flex-wrap gap-2">
                    <Button onClick={() => void runSync()} disabled={syncAction.loading || queueAction.loading}>
                      <Play className="size-4" />
                      {syncAction.loading ? "Running…" : "Run analysis now"}
                    </Button>
                    <Button variant="secondary" onClick={() => void queueAnalysis()} disabled={syncAction.loading || queueAction.loading}>
                      <Send className="size-4" />
                      Queue as a background job
                    </Button>
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle className="text-base">Request payload preview</CardTitle>
                </CardHeader>
                <CardContent>
                  <JsonBlock value={preview.payload ?? { error: preview.error }} maxHeight="18rem" filename="analysis-request.json" />
                </CardContent>
              </Card>
            </div>

            <div className="space-y-4">
              {syncAction.data ? (
                <>
                  <Card>
                    <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
                      <div>
                        <CardTitle className="text-base">Analysis response</CardTitle>
                        <CardDescription>
                          analysis_id <span className="font-mono">{syncAction.data.analysis_id}</span> · schema v
                          {syncAction.data.schema_version}
                        </CardDescription>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        <Badge variant="muted">
                          backend: {String((syncAction.data.progress as Record<string, unknown>)?.kernel_backend ?? "—")}
                        </Badge>
                        <Badge variant="muted">
                          {Array.isArray(syncAction.data.warnings) ? syncAction.data.warnings.length : 0} warnings
                        </Badge>
                      </div>
                    </CardHeader>
                    <CardContent>
                      <JsonBlock value={syncAction.data.summary} maxHeight="16rem" filename="summary.json" />
                    </CardContent>
                  </Card>
                  <ResultExplorer value={syncAction.data.result} title="Result envelope" />
                  <Card>
                    <CardHeader>
                      <CardTitle className="text-base">Full response</CardTitle>
                    </CardHeader>
                    <CardContent>
                      <JsonBlock value={syncAction.data} maxHeight="24rem" />
                    </CardContent>
                  </Card>
                </>
              ) : (
                <Card>
                  <CardContent className="flex h-64 flex-col items-center justify-center gap-2 p-6 text-center text-sm text-muted-foreground">
                    <FileJson className="size-8 opacity-50" />
                    Run an analysis to inspect measurements, events, observations, warnings, and raw JSON.
                  </CardContent>
                </Card>
              )}
            </div>
          </div>
        </TabsContent>

        <TabsContent value="jobs">
          <div className="grid gap-4 xl:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
            <Card>
              <CardHeader className="flex-row items-end justify-between gap-2">
                <div>
                  <CardTitle className="text-base">Analysis jobs</CardTitle>
                  <CardDescription>GET /v1/analysis-jobs · POST /v1/analysis-jobs</CardDescription>
                </div>
                <Button variant="outline" size="sm" onClick={() => void loadJobs()} disabled={jobsLoading}>
                  <RefreshCw className={jobsLoading ? "size-4 animate-spin" : "size-4"} />
                  Refresh
                </Button>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex gap-2">
                  <Select value={jobFilter} onChange={(event) => setJobFilter(event.target.value)} className="max-w-[180px]">
                    <option value="">all statuses</option>
                    <option value="queued">queued</option>
                    <option value="running">running</option>
                    <option value="succeeded">succeeded</option>
                    <option value="failed">failed</option>
                  </Select>
                  <Input value={jobId} onChange={(event) => setJobId(event.target.value)} placeholder="job id" />
                  <Button variant="outline" onClick={() => void loadJob()}>Load</Button>
                </div>
                {jobsError && <ErrorNotice message={jobsError} />}
                <div className="space-y-2">
                  {jobs.map((record) => (
                    <div key={record.id} className="rounded-lg border p-3 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono font-medium break-all">{record.id}</span>
                        <StatusPill status={record.status} />
                        <span className="ml-auto text-muted-foreground">{formatTime(record.created_at)}</span>
                      </div>
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        <Button size="sm" variant="outline" onClick={() => { setJobId(record.id); void loadJob(record.id); }}>
                          Inspect
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => { setJobId(record.id); void deleteJob(record.id); }}>
                          <Trash2 className="size-3.5" /> Delete
                        </Button>
                      </div>
                    </div>
                  ))}
                  {jobs.length === 0 && (
                    <p className="rounded-lg border border-dashed p-4 text-center text-xs text-muted-foreground">
                      No analysis jobs yet. Queue one from the sync tab.
                    </p>
                  )}
                </div>
              </CardContent>
            </Card>

            <div className="space-y-4">
              <Card>
                <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
                  <div>
                    <CardTitle className="text-base">Job inspector</CardTitle>
                    <CardDescription>Poll status, fetch result, world view, evidence, and delete.</CardDescription>
                  </div>
                  {jobBusy && <LoadingInline label={jobBusy} />}
                </CardHeader>
                <CardContent className="space-y-3">
                  <div className="flex flex-wrap gap-2">
                    <Button variant="outline" size="sm" onClick={() => void loadJob()} disabled={!jobId.trim()}>
                      Refresh job
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => void pollSelectedJob()} disabled={!jobId.trim()}>
                      Poll to completion
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => void jobWorldView()} disabled={!jobId.trim()}>
                      World view
                    </Button>
                    <div className="flex gap-1">
                      <Input
                        value={evidenceId}
                        onChange={(event) => setEvidenceId(event.target.value)}
                        className="h-8 w-28 font-mono text-xs"
                        placeholder="evidence id"
                      />
                      <Button variant="outline" size="sm" onClick={() => void jobEvidence()} disabled={!jobId.trim()}>
                        Evidence
                      </Button>
                    </div>
                  </div>
                  {job && <JsonBlock value={job} maxHeight="20rem" filename={`job-${job.id}.json`} />}
                  {jobExtra && (
                    <div>
                      <div className="mb-1 text-xs font-medium text-muted-foreground">{jobExtra.label}</div>
                      <JsonBlock value={jobExtra.value} maxHeight="22rem" />
                    </div>
                  )}
                </CardContent>
              </Card>
              {jobResult ? <ResultExplorer value={jobResult} title="Job result envelope" /> : null}
            </div>
          </div>
        </TabsContent>

        <TabsContent value="pipeline">
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <Card>
              <CardHeader>
                <CardTitle className="text-base">POST /v1/pipeline</CardTitle>
                <CardDescription>
                  Opinionated end-to-end video pipeline: auto provider selection, arcs, derived physics, JSON/report/overlay artifacts.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <Label>video_id</Label>
                    <Input value={pipeVideoId} onChange={(event) => setPipeVideoId(event.target.value)} placeholder="uploaded video id" />
                  </div>
                  <div className="space-y-1.5">
                    <Label>analysis_id</Label>
                    <Input value={pipeAnalysisId} onChange={(event) => setPipeAnalysisId(event.target.value)} />
                  </div>
                  <div className="space-y-1.5">
                    <Label>method</Label>
                    <Select value={pipeMethod} onChange={(event) => setPipeMethod(event.target.value)}>
                      {VIDEO_METHODS.map((method) => (
                        <option key={method} value={method}>{method}</option>
                      ))}
                    </Select>
                  </div>
                  <div className="space-y-1.5">
                    <Label>max_objects</Label>
                    <Input value={pipeMaxObjects} onChange={(event) => setPipeMaxObjects(event.target.value)} />
                  </div>
                  <div className="space-y-1.5">
                    <Label>region [fractions]</Label>
                    <Input value={pipeRegion} onChange={(event) => setPipeRegion(event.target.value)} placeholder="[0.35, 0.15, 1.0, 1.0]" />
                  </div>
                  <div className="space-y-1.5">
                    <Label>bbox [px]</Label>
                    <Input value={pipeBBox} onChange={(event) => setPipeBBox(event.target.value)} placeholder="[40, 50, 32, 32]" />
                  </div>
                </div>
                <div className="space-y-1.5">
                  <Label>calibration (JSON, optional)</Label>
                  <Textarea
                    value={pipeCalibration}
                    onChange={(event) => setPipeCalibration(event.target.value)}
                    placeholder='{"reference_px": 100, "reference_m": 0.5, "origin_x": 0, "origin_y": 0}'
                    className="min-h-[70px] text-xs"
                  />
                </div>
                <div className="flex flex-wrap gap-4 text-sm">
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={pipeRender} onChange={(event) => setPipeRender(event.target.checked)} className="size-4 accent-[var(--primary)]" />
                    render overlay
                  </label>
                  <label className="flex items-center gap-2">
                    <input type="checkbox" checked={pipeSegmentArcs} onChange={(event) => setPipeSegmentArcs(event.target.checked)} className="size-4 accent-[var(--primary)]" />
                    segment_arcs
                  </label>
                </div>
                <ErrorNotice message={pipeError ?? pipeAction.error ?? pipeJobAction.error} />
                <div className="flex flex-wrap gap-2">
                  <Button onClick={() => void runPipeline()} disabled={pipeAction.loading}>
                    <Play className="size-4" />
                    {pipeAction.loading ? "Running pipeline…" : "Run sync pipeline"}
                  </Button>
                  <Button variant="secondary" onClick={() => void queuePipeline()} disabled={pipeJobAction.loading}>
                    <Send className="size-4" />
                    Queue pipeline job
                  </Button>
                </div>
              </CardContent>
            </Card>

            <div className="space-y-4">
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">Pipeline response & artifacts</CardTitle>
                  <CardDescription>
                    GET/DELETE /v1/pipeline/&#123;analysis_id&#125; and /artifacts/&#123;artifact&#125;
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-3">
                  {pipeAction.data ? (
                    <>
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge variant="muted">analysis_id: {String(pipeAction.data.analysis_id ?? "—")}</Badge>
                        {artifactKeys(pipeAction.data).map((key) => (
                          <Button key={key} size="sm" variant="outline" onClick={() => void previewPipelineArtifact(`/v1/pipeline/${String(pipeAction.data?.analysis_id)}`, key)}>
                            Preview {artifactFilename(key)}
                          </Button>
                        ))}
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        {artifactKeys(pipeAction.data).map((key) => (
                          <Button key={`dl-${key}`} size="sm" variant="secondary" onClick={() => void downloadPipelineArtifact(`/v1/pipeline/${String(pipeAction.data?.analysis_id)}`, key)}>
                            <Download className="size-3.5" /> {artifactFilename(key)}
                          </Button>
                        ))}
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <Input
                          value={storedPipelineId}
                          onChange={(event) => setStoredPipelineId(event.target.value)}
                          placeholder="analysis_id"
                          className="max-w-[240px] font-mono text-xs"
                        />
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={async () => {
                            setPipelineError(null);
                            setPipelineNotice(null);
                            try {
                              setStoredResult(await api<unknown>(`/v1/pipeline/${storedPipelineId.trim()}`));
                            } catch (error) {
                              setPipelineError(error instanceof Error ? error.message : String(error));
                            }
                          }}
                        >
                          GET result.json
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={async () => {
                            setPipelineError(null);
                            setPipelineNotice(null);
                            try {
                              const response = await api<Record<string, unknown>>(`/v1/pipeline/${storedPipelineId.trim()}`, { method: "DELETE" });
                              setPipelineNotice(`Deleted pipeline output for ${storedPipelineId.trim()}: ${JSON.stringify(response)}`);
                            } catch (error) {
                              setPipelineError(error instanceof Error ? error.message : String(error));
                            }
                          }}
                        >
                          <Trash2 className="size-3.5" /> DELETE output
                        </Button>
                      </div>
                      <JsonBlock value={pipeAction.data} maxHeight="22rem" filename="pipeline-response.json" />
                    </>
                  ) : (
                    <p className="rounded-lg border border-dashed p-4 text-center text-xs text-muted-foreground">
                      Upload a video on the Media page, then run the pipeline.
                    </p>
                  )}
                  <ErrorNotice message={pipelineError} />
                  <SuccessNotice message={pipelineNotice} />
                  {pipelineArtifact && (
                    <div>
                      <div className="mb-1 text-xs font-medium text-muted-foreground">{pipelineArtifact.name}</div>
                      <JsonBlock value={pipelineArtifact.value} maxHeight="22rem" />
                    </div>
                  )}
                  {storedResult !== null && (
                    <div>
                      <div className="mb-1 text-xs font-medium text-muted-foreground">Stored result.json</div>
                      <JsonBlock value={storedResult} maxHeight="22rem" filename="result.json" />
                    </div>
                  )}
                </CardContent>
              </Card>
            </div>
          </div>
        </TabsContent>

        <TabsContent value="pipeline-jobs">
          <div className="grid gap-4 xl:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
            <Card>
              <CardHeader className="flex-row items-end justify-between gap-2">
                <div>
                  <CardTitle className="text-base">Pipeline jobs</CardTitle>
                  <CardDescription>GET /v1/pipeline-jobs · queue via POST /v1/pipeline-jobs</CardDescription>
                </div>
                <Button variant="outline" size="sm" onClick={() => void loadPipelineJobs()} disabled={pipelineBusy === "list"}>
                  <RefreshCw className={pipelineBusy === "list" ? "size-4 animate-spin" : "size-4"} />
                  Refresh
                </Button>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex gap-2">
                  <Input value={pipelineJobId} onChange={(event) => setPipelineJobId(event.target.value)} placeholder="pipeline job id" />
                  <Button variant="outline" onClick={() => void loadPipelineJob()}>Load</Button>
                </div>
                <ErrorNotice message={pipelineError} />
                <div className="space-y-2">
                  {pipelineJobs.map((record) => (
                    <div key={record.id} className="rounded-lg border p-3 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono font-medium break-all">{record.id}</span>
                        <StatusPill status={record.status} />
                        <span className="ml-auto text-muted-foreground">{formatTime(record.created_at)}</span>
                      </div>
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        <Button size="sm" variant="outline" onClick={() => { setPipelineJobId(record.id); void loadPipelineJob(); }}>
                          Inspect
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => void deletePipelineJob(record.id)}>
                          <Trash2 className="size-3.5" /> Delete
                        </Button>
                      </div>
                    </div>
                  ))}
                  {pipelineJobs.length === 0 && (
                    <p className="rounded-lg border border-dashed p-4 text-center text-xs text-muted-foreground">
                      No pipeline jobs yet.
                    </p>
                  )}
                </div>
              </CardContent>
            </Card>

            <div className="space-y-4">
              <Card>
                <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
                  <div>
                    <CardTitle className="text-base">Pipeline job inspector</CardTitle>
                    <CardDescription>Status, progress, result, and artifact downloads.</CardDescription>
                  </div>
                  {pipelineBusy && <LoadingInline label={pipelineBusy} />}
                </CardHeader>
                <CardContent className="space-y-3">
                  <div className="flex flex-wrap gap-2">
                    <Button variant="outline" size="sm" onClick={() => void loadPipelineJob()} disabled={!pipelineJobId.trim()}>
                      Refresh
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => void pollPipelineJob()} disabled={!pipelineJobId.trim()}>
                      Poll to completion
                    </Button>
                  </div>
                  {pipelineJob && (
                    <>
                      <div className="flex flex-wrap items-center gap-2">
                        {Object.keys(pipelineJob.artifact_urls ?? {}).map((key) => (
                          <Button
                            key={key}
                            size="sm"
                            variant="outline"
                            onClick={() => void downloadPipelineArtifact(`/v1/pipeline-jobs/${pipelineJob.id}`, key)}
                          >
                            <Download className="size-3.5" /> {artifactFilename(key)}
                          </Button>
                        ))}
                      </div>
                      <JsonBlock value={pipelineJob} maxHeight="18rem" filename={`pipeline-job-${pipelineJob.id}.json`} />
                    </>
                  )}
                  {pipelineJobResult !== null && (
                    <div>
                      <div className="mb-1 text-xs font-medium text-muted-foreground">GET /v1/pipeline-jobs/&#123;id&#125;/result</div>
                      <JsonBlock value={pipelineJobResult} maxHeight="22rem" />
                    </div>
                  )}
                </CardContent>
              </Card>
              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2 text-base">
                    <ListChecks className="size-4" /> Artifact notes
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-2 text-xs text-muted-foreground">
                  <p>
                    Pipeline artifacts are streamed through <span className="font-mono">/artifacts/&#123;artifact&#125;</span> where artifact
                    is one of <span className="font-mono">result</span>, <span className="font-mono">summary</span>,{" "}
                    <span className="font-mono">track</span>, <span className="font-mono">overlay</span>, or{" "}
                    <span className="font-mono">track-&lt;n&gt;</span> for multi-object runs.
                  </p>
                  <p>
                    Use <span className="font-mono">GET /v1/pipeline-jobs/&#123;id&#125;/artifacts/&#123;name&#125;</span> for job artifacts, and
                    <span className="font-mono"> DELETE</span> removes outputs once the job is terminal.
                  </p>
                </CardContent>
              </Card>
            </div>
          </div>
        </TabsContent>
      </Tabs>

      <div className="mt-4 flex items-center gap-2 text-xs text-muted-foreground">
        <Video className="size-3.5" />
        Video inputs require an uploaded video_id from the Media page. CSV and observation inputs work immediately.
      </div>
    </div>
  );
}
