"use client";

import * as React from "react";
import {
  AudioLines,
  Combine,
  Download,
  RefreshCw,
  Trash2,
  Upload,
  Video,
  Film,
  Waves,
} from "lucide-react";
import { api, apiUrl } from "@/lib/api";
import { useAsync, parseJsonObject } from "@/lib/hooks";
import { SAMPLE_ENVELOPE } from "@/lib/samples";
import type { AudioRecord, VideoRecord } from "@/lib/types";
import { PageHeader } from "@/components/app-shell";
import { ErrorNotice, LoadingInline } from "@/components/api-feedback";
import { JsonBlock } from "@/components/json-block";
import { SeriesPlot } from "@/components/series-plot";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { formatNumber, formatTime, readNumericFields } from "@/lib/utils";

interface EnvelopeResponse {
  schema_version: number;
  audio_id: string;
  metadata: Record<string, unknown>;
  series: Array<{ timestamp_s: number; value: number }>;
}

const DEFAULT_SERIES = JSON.stringify(
  Array.from({ length: 30 }, (_, index) => ({
    timestamp_s: Number((index * 0.05).toFixed(3)),
    value: Number(((0.35 + 0.3 * Math.sin(index * 0.6) + (index > 18 ? 0.25 : 0))).toFixed(4)),
  })),
  null,
  1,
);

export default function MediaPage() {
  const [tab, setTab] = React.useState("videos");

  // Videos
  const [videos, setVideos] = React.useState<VideoRecord[]>([]);
  const [videoId, setVideoId] = React.useState("");
  const [videoDetail, setVideoDetail] = React.useState<VideoRecord | null>(null);
  const [videoBusy, setVideoBusy] = React.useState<string | null>(null);
  const [videoError, setVideoError] = React.useState<string | null>(null);
  const videoFileRef = React.useRef<HTMLInputElement>(null);

  const loadVideos = React.useCallback(async () => {
    setVideoBusy("list");
    setVideoError(null);
    try {
      const response = await api<{ count: number; videos: VideoRecord[] }>("/v1/videos", { query: { limit: 100 } });
      setVideos(response.videos);
    } catch (error) {
      setVideoError(error instanceof Error ? error.message : String(error));
    } finally {
      setVideoBusy(null);
    }
  }, []);

  React.useEffect(() => {
    if (tab === "videos") void loadVideos();
  }, [tab, loadVideos]);

  const uploadVideo = async () => {
    const file = videoFileRef.current?.files?.[0];
    if (!file) {
      setVideoError("Choose a video file first");
      return;
    }
    setVideoBusy("upload");
    setVideoError(null);
    const formData = new FormData();
    formData.append("file", file);
    try {
      const record = await api<VideoRecord>("/v1/videos", { method: "POST", formData });
      setVideoId(record.video_id);
      setVideoDetail(record);
      if (videoFileRef.current) videoFileRef.current.value = "";
      await loadVideos();
    } catch (error) {
      setVideoError(error instanceof Error ? error.message : String(error));
    } finally {
      setVideoBusy(null);
    }
  };

  const getVideo = async (id = videoId) => {
    if (!id.trim()) return;
    setVideoBusy("detail");
    setVideoError(null);
    try {
      setVideoDetail(await api<VideoRecord>(`/v1/videos/${id.trim()}`));
    } catch (error) {
      setVideoError(error instanceof Error ? error.message : String(error));
    } finally {
      setVideoBusy(null);
    }
  };

  const deleteVideo = async (id: string) => {
    setVideoError(null);
    try {
      await api(`/v1/videos/${id}`, { method: "DELETE" });
      if (videoId === id) {
        setVideoId("");
        setVideoDetail(null);
      }
      await loadVideos();
    } catch (error) {
      setVideoError(error instanceof Error ? error.message : String(error));
    }
  };

  // Audio
  const [audios, setAudios] = React.useState<AudioRecord[]>([]);
  const [audioId, setAudioId] = React.useState("");
  const [audioDetail, setAudioDetail] = React.useState<AudioRecord | null>(null);
  const [envelope, setEnvelope] = React.useState<EnvelopeResponse | null>(null);
  const [windowS, setWindowS] = React.useState("0.02");
  const [hopS, setHopS] = React.useState("");
  const [maxPoints, setMaxPoints] = React.useState("20000");
  const [audioBusy, setAudioBusy] = React.useState<string | null>(null);
  const [audioError, setAudioError] = React.useState<string | null>(null);
  const audioFileRef = React.useRef<HTMLInputElement>(null);

  const loadAudio = React.useCallback(async () => {
    setAudioBusy("list");
    setAudioError(null);
    try {
      const response = await api<{ count: number; audio: AudioRecord[] }>("/v1/audio", { query: { limit: 100 } });
      setAudios(response.audio);
    } catch (error) {
      setAudioError(error instanceof Error ? error.message : String(error));
    } finally {
      setAudioBusy(null);
    }
  }, []);

  React.useEffect(() => {
    if (tab === "audio") void loadAudio();
  }, [tab, loadAudio]);

  const uploadAudio = async () => {
    const file = audioFileRef.current?.files?.[0];
    if (!file) {
      setAudioError("Choose a WAV file first");
      return;
    }
    setAudioBusy("upload");
    setAudioError(null);
    const formData = new FormData();
    formData.append("file", file);
    try {
      const record = await api<AudioRecord>("/v1/audio", { method: "POST", formData });
      setAudioId(record.audio_id);
      setAudioDetail(record);
      setEnvelope(null);
      if (audioFileRef.current) audioFileRef.current.value = "";
      await loadAudio();
    } catch (error) {
      setAudioError(error instanceof Error ? error.message : String(error));
    } finally {
      setAudioBusy(null);
    }
  };

  const getAudio = async (id = audioId) => {
    if (!id.trim()) return;
    setAudioBusy("detail");
    setAudioError(null);
    try {
      setAudioDetail(await api<AudioRecord>(`/v1/audio/${id.trim()}`));
    } catch (error) {
      setAudioError(error instanceof Error ? error.message : String(error));
    } finally {
      setAudioBusy(null);
    }
  };

  const getEnvelope = async (id = audioId) => {
    if (!id.trim()) return;
    const numbers = readNumericFields([
      { label: "window_s", raw: windowS },
      { label: "hop_s", raw: hopS, optional: true },
      { label: "max_points", raw: maxPoints, integer: true },
    ]);
    if (numbers.error) {
      setAudioError(numbers.error);
      return;
    }
    const [windowValue, hopValue, maxValue] = numbers.values;
    setAudioBusy("envelope");
    setAudioError(null);
    try {
      setEnvelope(
        await api<EnvelopeResponse>(`/v1/audio/${id.trim()}/envelope`, {
          query: {
            window_s: windowValue,
            hop_s: hopValue,
            max_points: maxValue,
          },
        }),
      );
    } catch (error) {
      setAudioError(error instanceof Error ? error.message : String(error));
    } finally {
      setAudioBusy(null);
    }
  };

  const deleteAudio = async (id: string) => {
    setAudioError(null);
    try {
      await api(`/v1/audio/${id}`, { method: "DELETE" });
      if (audioId === id) {
        setAudioId("");
        setAudioDetail(null);
        setEnvelope(null);
      }
      await loadAudio();
    } catch (error) {
      setAudioError(error instanceof Error ? error.message : String(error));
    }
  };

  // Channels
  const [envelopeText, setEnvelopeText] = React.useState(JSON.stringify(SAMPLE_ENVELOPE, null, 2));
  const [channelMode, setChannelMode] = React.useState<"series" | "audio">("series");
  const [channelName, setChannelName] = React.useState("accelerometer");
  const [seriesText, setSeriesText] = React.useState(DEFAULT_SERIES);
  const [channelAudioId, setChannelAudioId] = React.useState("");
  const [channelWindow, setChannelWindow] = React.useState("0.02");
  const [channelHop, setChannelHop] = React.useState("");
  const [channelUnit, setChannelUnit] = React.useState("source_units");
  const [maxSkew, setMaxSkew] = React.useState("0.05");
  const [interpolation, setInterpolation] = React.useState("nearest");
  const [clockOffset, setClockOffset] = React.useState("0");
  const [tolerance, setTolerance] = React.useState("0.1");
  const [onsetThreshold, setOnsetThreshold] = React.useState("0.35");
  const [minSeparation, setMinSeparation] = React.useState("0.05");
  const [minProminence, setMinProminence] = React.useState("0.2");
  const [estimateOffset, setEstimateOffset] = React.useState(false);
  const [maxAbsOffset, setMaxAbsOffset] = React.useState("0.25");
  const [offsetStep, setOffsetStep] = React.useState("0.01");
  const [channelError, setChannelError] = React.useState<string | null>(null);
  const [channelBusy, setChannelBusy] = React.useState<string | null>(null);
  const alignAction = useAsync<Record<string, unknown>>();
  const fuseAction = useAsync<Record<string, unknown>>();

  const buildChannel = (): { channel: Record<string, unknown> | null; error: string | null } => {
    const timing = readNumericFields([
      { label: "max_skew_s", raw: maxSkew },
      { label: "clock_offset_s", raw: clockOffset },
    ]);
    if (timing.error) return { channel: null, error: timing.error };
    const [maxSkewValue, clockOffsetValue] = timing.values;
    const common = {
      max_skew_s: maxSkewValue,
      interpolation,
      clock_offset_s: clockOffsetValue,
    };
    if (channelMode === "audio") {
      if (!channelAudioId.trim()) return { channel: null, error: "audio_id is required for audio channel mode" };
      const audioNumbers = readNumericFields([
        { label: "window_s", raw: channelWindow },
        { label: "hop_s", raw: channelHop, optional: true },
      ]);
      if (audioNumbers.error) return { channel: null, error: audioNumbers.error };
      const [windowValue, hopValue] = audioNumbers.values;
      return {
        channel: {
          type: "audio",
          audio_id: channelAudioId.trim(),
          window_s: windowValue,
          hop_s: hopValue,
          name: channelName || undefined,
          ...common,
        },
        error: null,
      };
    }
    try {
      const series = JSON.parse(seriesText);
      if (!Array.isArray(series)) return { channel: null, error: "series must be a JSON array of {timestamp_s, value}" };
      return {
        channel: {
          name: channelName,
          unit: channelUnit,
          series,
          ...common,
        },
        error: null,
      };
    } catch (error) {
      return { channel: null, error: `series JSON: ${error instanceof Error ? error.message : String(error)}` };
    }
  };

  /** Numbers only used by POST /v1/channels/fuse. */
  const buildFuseOptions = (): { options: Record<string, unknown> | null; error: string | null } => {
    const numbers = readNumericFields([
      { label: "tolerance_s", raw: tolerance },
      { label: "onset_threshold_fraction", raw: onsetThreshold },
      { label: "min_onset_separation_s", raw: minSeparation },
      { label: "min_prominence_fraction", raw: minProminence },
      { label: "max_abs_offset_s", raw: maxAbsOffset },
      { label: "offset_step_s", raw: offsetStep },
    ]);
    if (numbers.error) return { options: null, error: numbers.error };
    const [toleranceValue, onsetValue, separationValue, prominenceValue, maxOffsetValue, stepValue] = numbers.values;
    return {
      options: {
        tolerance_s: toleranceValue,
        onset_threshold_fraction: onsetValue,
        min_onset_separation_s: separationValue,
        min_prominence_fraction: prominenceValue,
        estimate_offset: estimateOffset,
        max_abs_offset_s: maxOffsetValue,
        offset_step_s: stepValue,
      },
      error: null,
    };
  };

  const buildEnvelopePayload = (): { payload: Record<string, unknown> | null; error: string | null } => {
    const parsed = parseJsonObject(envelopeText, "result envelope");
    if (parsed.error) return { payload: null, error: parsed.error };
    if (!parsed.value?.world_model) {
      return { payload: null, error: "envelope must contain a world_model object" };
    }
    return { payload: { result: parsed.value }, error: null };
  };

  const [worldIdForEnvelope, setWorldIdForEnvelope] = React.useState("");
  const loadEnvelopeFromWorld = async () => {
    if (!worldIdForEnvelope.trim()) {
      setChannelError("Enter a stored world analysis_id");
      return;
    }
    setChannelBusy("world");
    setChannelError(null);
    try {
      const record = await api<{ result: Record<string, unknown> }>(`/v1/worlds/${worldIdForEnvelope.trim()}`);
      setEnvelopeText(JSON.stringify(record.result, null, 2));
    } catch (error) {
      setChannelError(error instanceof Error ? error.message : String(error));
    } finally {
      setChannelBusy(null);
    }
  };

  const runAlign = async () => {
    const env = buildEnvelopePayload();
    if (env.error || !env.payload) {
      setChannelError(env.error);
      return;
    }
    const built = buildChannel();
    if (built.error || !built.channel) {
      setChannelError(built.error);
      return;
    }
    setChannelError(null);
    await alignAction.execute(() =>
      api<Record<string, unknown>>("/v1/channels/align", {
        body: { ...env.payload, channel: built.channel },
      }),
    );
  };

  const runFuse = async () => {
    const env = buildEnvelopePayload();
    if (env.error || !env.payload) {
      setChannelError(env.error);
      return;
    }
    const built = buildChannel();
    if (built.error || !built.channel) {
      setChannelError(built.error);
      return;
    }
    const fuseNumbers = buildFuseOptions();
    if (fuseNumbers.error || !fuseNumbers.options) {
      setChannelError(fuseNumbers.error);
      return;
    }
    setChannelError(null);
    await fuseAction.execute(() =>
      api<Record<string, unknown>>("/v1/channels/fuse", {
        body: {
          ...env.payload,
          channel: built.channel,
          ...fuseNumbers.options,
        },
      }),
    );
  };

  const envelopePlot = React.useMemo(() => {
    if (!envelope) return null;
    return {
      world_model: {
        observations: envelope.series.map((point, index) => ({
          id: `env-${index}`,
          x: point.timestamp_s,
          y: point.value,
        })),
        event_hypotheses: [],
      },
      input_summary: { x_label: "time (s)", y_label: "normalized RMS amplitude" },
    };
  }, [envelope]);

  return (
    <div>
      <PageHeader
        title="Media & channels"
        description="Upload and inspect videos, WAV audio envelopes, and align or fuse an external channel against event hypotheses. Alignment is temporal only, never proof of physical coupling."
        icon={Film}
      />

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="flex-wrap">
          <TabsTrigger value="videos"><Video className="size-3.5" /> Videos</TabsTrigger>
          <TabsTrigger value="audio"><AudioLines className="size-3.5" /> Audio</TabsTrigger>
          <TabsTrigger value="channels"><Combine className="size-3.5" /> Align & fuse</TabsTrigger>
          <TabsTrigger value="waveform"><Waves className="size-3.5" /> Envelope plot</TabsTrigger>
        </TabsList>

        <TabsContent value="videos">
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <Card>
              <CardHeader className="flex-row items-end justify-between gap-2">
                <div>
                  <CardTitle className="text-base">Video library</CardTitle>
                  <CardDescription>POST /v1/videos · GET /v1/videos · GET/DELETE /v1/videos/&#123;id&#125;</CardDescription>
                </div>
                <Button variant="outline" size="sm" onClick={() => void loadVideos()} disabled={videoBusy === "list"}>
                  <RefreshCw className={videoBusy === "list" ? "size-4 animate-spin" : "size-4"} /> Refresh
                </Button>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex flex-wrap items-end gap-2 rounded-lg border border-dashed p-3">
                  <div className="min-w-[200px] flex-1 space-y-1.5">
                    <Label htmlFor="video-file">Upload video (multipart file)</Label>
                    <Input id="video-file" ref={videoFileRef} type="file" accept="video/*" className="h-9" />
                  </div>
                  <Button onClick={() => void uploadVideo()} disabled={videoBusy === "upload"}>
                    <Upload className="size-4" /> {videoBusy === "upload" ? "Uploading…" : "Upload"}
                  </Button>
                </div>
                <ErrorNotice message={videoError} />
                <div className="space-y-2">
                  {videos.map((record) => (
                    <div key={record.video_id} className="rounded-lg border p-3 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono font-medium break-all">{record.video_id}</span>
                        <Badge variant="muted">{record.original_filename}</Badge>
                        <span className="ml-auto text-muted-foreground">{formatTime(record.uploaded_at)}</span>
                      </div>
                      <div className="mt-1 font-mono text-[11px] text-muted-foreground">
                        {record.width ?? "?"}×{record.height ?? "?"} · {formatNumber(record.fps, 2)} fps ·{" "}
                        {formatNumber(record.duration_s, 2)} s · {formatNumber((record.size_bytes ?? 0) / 1024, 1)} KiB
                      </div>
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        <Button size="sm" variant="outline" onClick={() => { setVideoId(record.video_id); void getVideo(record.video_id); }}>
                          Inspect
                        </Button>
                        <Button size="sm" variant="outline" asChild>
                          <a href={apiUrl(`/v1/videos/${record.video_id}/file`)} target="_blank" rel="noreferrer">
                            <Download className="size-3.5" /> Open file
                          </a>
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => void deleteVideo(record.video_id)}>
                          <Trash2 className="size-3.5" /> Delete
                        </Button>
                      </div>
                    </div>
                  ))}
                  {videos.length === 0 && (
                    <p className="rounded-lg border border-dashed p-4 text-center text-xs text-muted-foreground">
                      No videos uploaded yet.
                    </p>
                  )}
                </div>
              </CardContent>
            </Card>

            <div className="space-y-4">
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">Video inspector</CardTitle>
                  <CardDescription>GET /v1/videos/&#123;video_id&#125; and inline file stream.</CardDescription>
                </CardHeader>
                <CardContent className="space-y-3">
                  <div className="flex gap-2">
                    <Input value={videoId} onChange={(event) => setVideoId(event.target.value)} placeholder="video_id" />
                    <Button variant="outline" onClick={() => void getVideo()} disabled={videoBusy === "detail"}>
                      GET metadata
                    </Button>
                  </div>
                  {videoDetail && (
                    <>
                      <JsonBlock value={videoDetail} maxHeight="18rem" filename={`video-${videoDetail.video_id}.json`} />
                      <div className="overflow-hidden rounded-lg border bg-black">
                        {/* eslint-disable-next-line jsx-a11y/media-has-caption */}
                        <video
                          key={videoDetail.video_id}
                          controls
                          className="max-h-[360px] w-full"
                          src={apiUrl(`/v1/videos/${videoDetail.video_id}/file`)}
                        />
                      </div>
                      <p className="text-[11px] text-muted-foreground">
                        GET /v1/videos/{videoDetail.video_id}/file — range requests supported. If an API key is configured, open the file
                        link directly with the header or use the API client.
                      </p>
                    </>
                  )}
                </CardContent>
              </Card>
            </div>
          </div>
        </TabsContent>

        <TabsContent value="audio">
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <Card>
              <CardHeader className="flex-row items-end justify-between gap-2">
                <div>
                  <CardTitle className="text-base">Audio channels</CardTitle>
                  <CardDescription>POST /v1/audio · GET /v1/audio · GET /v1/audio/&#123;id&#125;/envelope</CardDescription>
                </div>
                <Button variant="outline" size="sm" onClick={() => void loadAudio()} disabled={audioBusy === "list"}>
                  <RefreshCw className={audioBusy === "list" ? "size-4 animate-spin" : "size-4"} /> Refresh
                </Button>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex flex-wrap items-end gap-2 rounded-lg border border-dashed p-3">
                  <div className="min-w-[200px] flex-1 space-y-1.5">
                    <Label htmlFor="audio-file">Upload PCM WAV (multipart file)</Label>
                    <Input id="audio-file" ref={audioFileRef} type="file" accept=".wav,audio/wav" className="h-9" />
                  </div>
                  <Button onClick={() => void uploadAudio()} disabled={audioBusy === "upload"}>
                    <Upload className="size-4" /> {audioBusy === "upload" ? "Uploading…" : "Upload WAV"}
                  </Button>
                </div>
                <ErrorNotice message={audioError} />
                <div className="space-y-2">
                  {audios.map((record) => (
                    <div key={record.audio_id} className="rounded-lg border p-3 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono font-medium break-all">{record.audio_id}</span>
                        <Badge variant="muted">{record.original_filename}</Badge>
                        <span className="ml-auto text-muted-foreground">{formatTime(record.uploaded_at)}</span>
                      </div>
                      <div className="mt-1 font-mono text-[11px] text-muted-foreground">
                        {record.sample_rate} Hz · {record.channels} ch · {formatNumber(record.duration_s, 2)} s
                      </div>
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        <Button size="sm" variant="outline" onClick={() => { setAudioId(record.audio_id); void getAudio(record.audio_id); }}>
                          Metadata
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => { setAudioId(record.audio_id); setChannelAudioId(record.audio_id); void getEnvelope(record.audio_id); }}>
                          Envelope
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => void deleteAudio(record.audio_id)}>
                          <Trash2 className="size-3.5" /> Delete
                        </Button>
                      </div>
                    </div>
                  ))}
                  {audios.length === 0 && (
                    <p className="rounded-lg border border-dashed p-4 text-center text-xs text-muted-foreground">
                      No audio uploaded yet. Only uncompressed PCM WAV is supported.
                    </p>
                  )}
                </div>
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <CardTitle className="text-base">Envelope extraction</CardTitle>
                <CardDescription>GET /v1/audio/&#123;audio_id&#125;/envelope?window_s=&amp;hop_s=&amp;max_points=</CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex gap-2">
                  <Input value={audioId} onChange={(event) => setAudioId(event.target.value)} placeholder="audio_id" />
                  <Button variant="outline" onClick={() => void getAudio()} disabled={audioBusy === "detail"}>.wav metadata</Button>
                </div>
                <div className="grid gap-2 sm:grid-cols-3">
                  <div className="space-y-1">
                    <Label className="text-xs">window_s</Label>
                    <Input value={windowS} onChange={(event) => setWindowS(event.target.value)} />
                  </div>
                  <div className="space-y-1">
                    <Label className="text-xs">hop_s (optional)</Label>
                    <Input value={hopS} onChange={(event) => setHopS(event.target.value)} placeholder="= window_s" />
                  </div>
                  <div className="space-y-1">
                    <Label className="text-xs">max_points</Label>
                    <Input value={maxPoints} onChange={(event) => setMaxPoints(event.target.value)} />
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Button onClick={() => void getEnvelope()} disabled={audioBusy === "envelope"}>
                    <Waves className="size-4" /> {audioBusy === "envelope" ? "Computing…" : "Extract envelope"}
                  </Button>
                  {audioBusy && <LoadingInline label={audioBusy} />}
                </div>
                {audioDetail && (
                  <JsonBlock value={audioDetail} maxHeight="12rem" actions={false} filename={`audio-${audioDetail.audio_id}.json`} />
                )}
                {envelope && (
                  <>
                    <div className="flex flex-wrap gap-1.5 text-xs">
                      <Badge variant="muted">{envelope.series.length} points</Badge>
                      <Badge variant="muted">source: {String(envelope.metadata?.format ?? "wav_pcm")}</Badge>
                    </div>
                    {envelopePlot && <SeriesPlot result={envelopePlot} />}
                    <JsonBlock value={envelope} maxHeight="18rem" filename={`envelope-${envelope.audio_id}.json`} />
                  </>
                )}
              </CardContent>
            </Card>
          </div>
        </TabsContent>

        <TabsContent value="channels">
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)]">
            <div className="space-y-4">
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">Result envelope</CardTitle>
                  <CardDescription>
                    POST /v1/channels/align and /v1/channels/fuse require a v3 envelope (or analysis_id). Paste one or load a stored
                    world.
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-2">
                  <div className="flex flex-wrap gap-2">
                    <Input
                      value={worldIdForEnvelope}
                      onChange={(event) => setWorldIdForEnvelope(event.target.value)}
                      placeholder="stored world analysis_id"
                      className="max-w-[240px] font-mono text-xs"
                    />
                    <Button variant="outline" size="sm" onClick={() => void loadEnvelopeFromWorld()}>
                      Load from /v1/worlds/&#123;id&#125;
                    </Button>
                    <Button variant="outline" size="sm" onClick={() => setEnvelopeText(JSON.stringify(SAMPLE_ENVELOPE, null, 2))}>
                      Reset sample
                    </Button>
                  </div>
                  <Textarea
                    value={envelopeText}
                    onChange={(event) => setEnvelopeText(event.target.value)}
                    className="min-h-[190px] text-xs"
                    spellCheck={false}
                  />
                  {channelBusy === "world" && <LoadingInline label="Loading world…" />}
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle className="text-base">Channel</CardTitle>
                  <CardDescription>Inline timestamped series or a stored WAV audio channel.</CardDescription>
                </CardHeader>
                <CardContent className="space-y-3">
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div className="space-y-1.5">
                      <Label>channel mode</Label>
                      <Select value={channelMode} onChange={(event) => setChannelMode(event.target.value as "series" | "audio")}>
                        <option value="series">inline series</option>
                        <option value="audio">stored audio_id</option>
                      </Select>
                    </div>
                    <div className="space-y-1.5">
                      <Label>name</Label>
                      <Input value={channelName} onChange={(event) => setChannelName(event.target.value)} />
                    </div>
                    <div className="space-y-1.5">
                      <Label>interpolation</Label>
                      <Select value={interpolation} onChange={(event) => setInterpolation(event.target.value)}>
                        <option value="nearest">nearest</option>
                        <option value="linear">linear</option>
                      </Select>
                    </div>
                  </div>
                  {channelMode === "audio" ? (
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div className="space-y-1.5">
                        <Label>audio_id</Label>
                        <Input value={channelAudioId} onChange={(event) => setChannelAudioId(event.target.value)} placeholder="uploaded WAV id" />
                      </div>
                      <div className="space-y-1.5">
                        <Label>window_s</Label>
                        <Input value={channelWindow} onChange={(event) => setChannelWindow(event.target.value)} />
                      </div>
                      <div className="space-y-1.5">
                        <Label>hop_s (optional)</Label>
                        <Input value={channelHop} onChange={(event) => setChannelHop(event.target.value)} placeholder="= window_s" />
                      </div>
                    </div>
                  ) : (
                    <div className="space-y-3">
                      <div className="grid gap-3 sm:grid-cols-2">
                        <div className="space-y-1.5">
                          <Label>unit</Label>
                          <Input value={channelUnit} onChange={(event) => setChannelUnit(event.target.value)} />
                        </div>
                      </div>
                      <div className="space-y-1.5">
                        <Label>series JSON ([&#123;timestamp_s, value&#125;])</Label>
                        <Textarea
                          value={seriesText}
                          onChange={(event) => setSeriesText(event.target.value)}
                          className="min-h-[150px] text-xs"
                          spellCheck={false}
                        />
                      </div>
                    </div>
                  )}
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div className="space-y-1.5">
                      <Label>max_skew_s</Label>
                      <Input value={maxSkew} onChange={(event) => setMaxSkew(event.target.value)} />
                    </div>
                    <div className="space-y-1.5">
                      <Label>clock_offset_s</Label>
                      <Input value={clockOffset} onChange={(event) => setClockOffset(event.target.value)} />
                    </div>
                    <div className="space-y-1.5">
                      <Label>tolerance_s (fuse)</Label>
                      <Input value={tolerance} onChange={(event) => setTolerance(event.target.value)} />
                    </div>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div className="space-y-1.5">
                      <Label>onset_threshold_fraction</Label>
                      <Input value={onsetThreshold} onChange={(event) => setOnsetThreshold(event.target.value)} />
                    </div>
                    <div className="space-y-1.5">
                      <Label>min_onset_separation_s</Label>
                      <Input value={minSeparation} onChange={(event) => setMinSeparation(event.target.value)} />
                    </div>
                    <div className="space-y-1.5">
                      <Label>min_prominence_fraction</Label>
                      <Input value={minProminence} onChange={(event) => setMinProminence(event.target.value)} />
                    </div>
                  </div>
                  <div className="grid gap-3 sm:grid-cols-3">
                    <div className="space-y-1.5">
                      <Label>max_abs_offset_s</Label>
                      <Input value={maxAbsOffset} onChange={(event) => setMaxAbsOffset(event.target.value)} />
                    </div>
                    <div className="space-y-1.5">
                      <Label>offset_step_s</Label>
                      <Input value={offsetStep} onChange={(event) => setOffsetStep(event.target.value)} />
                    </div>
                    <label className="flex items-end gap-2 pb-2 text-sm">
                      <input
                        type="checkbox"
                        checked={estimateOffset}
                        onChange={(event) => setEstimateOffset(event.target.checked)}
                        className="size-4 accent-[var(--primary)]"
                      />
                      estimate_offset
                    </label>
                  </div>
                  <ErrorNotice message={channelError ?? alignAction.error ?? fuseAction.error} />
                  <div className="flex flex-wrap gap-2">
                    <Button onClick={() => void runAlign()} disabled={alignAction.loading || fuseAction.loading}>
                      <Combine className="size-4" /> {alignAction.loading ? "Aligning…" : "POST /v1/channels/align"}
                    </Button>
                    <Button variant="secondary" onClick={() => void runFuse()} disabled={alignAction.loading || fuseAction.loading}>
                      <Combine className="size-4" /> {fuseAction.loading ? "Fusing…" : "POST /v1/channels/fuse"}
                    </Button>
                  </div>
                </CardContent>
              </Card>
            </div>

            <div className="space-y-4">
              {alignAction.data && (
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Alignment response</CardTitle>
                    <CardDescription>Matched pairs, skew diagnostics, and source metadata.</CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <JsonBlock value={alignAction.data} maxHeight="30rem" filename="alignment.json" />
                  </CardContent>
                </Card>
              )}
              {fuseAction.data && (
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Fusion response</CardTitle>
                    <CardDescription>Corroborated/unsupported/ambiguous associations, conflicts, assumptions, limitations.</CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <JsonBlock value={fuseAction.data} maxHeight="34rem" filename="fusion.json" />
                  </CardContent>
                </Card>
              )}
              {!alignAction.data && !fuseAction.data && (
                <Card>
                  <CardContent className="flex h-64 flex-col items-center justify-center gap-2 p-6 text-center text-sm text-muted-foreground">
                    <Combine className="size-8 opacity-50" />
                    Align or fuse a channel to see temporal diagnostics and event associations.
                  </CardContent>
                </Card>
              )}
            </div>
          </div>
        </TabsContent>

        <TabsContent value="waveform">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Latest audio envelope</CardTitle>
              <CardDescription>Plot of GET /v1/audio/&#123;id&#125;/envelope from the Audio tab.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {envelope && envelopePlot ? (
                <>
                  <SeriesPlot result={envelopePlot} />
                  <JsonBlock value={envelope.series} maxHeight="18rem" filename="envelope-series.json" />
                </>
              ) : (
                <p className="rounded-lg border border-dashed p-6 text-center text-xs text-muted-foreground">
                  Extract an envelope on the Audio tab to plot it here.
                </p>
              )}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}
