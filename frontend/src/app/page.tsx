"use client";

import * as React from "react";
import Link from "next/link";
import {
  Activity,
  ArrowUpRight,
  Boxes,
  CheckCircle2,
  CircleAlert,
  Cpu,
  Database,
  FlaskConical,
  Gauge,
  HeartPulse,
  Radio,
  RefreshCw,
  ShieldCheck,
  Video,
} from "lucide-react";
import { api } from "@/lib/api";
import type { DomainSpec, HealthResponse, ReadyResponse, WorldSummary } from "@/lib/types";
import { PageHeader } from "@/components/app-shell";
import { JsonBlock } from "@/components/json-block";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { formatNumber } from "@/lib/utils";

interface MetricsSummary {
  raw: string;
  entries: Array<{ name: string; labels: string; value: number }>;
}

function parseMetrics(text: string): MetricsSummary {
  const entries: MetricsSummary["entries"] = [];
  for (const line of text.split("\n")) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#")) continue;
    const match = trimmed.match(/^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{[^}]*\})?\s+([0-9eE+.-]+)$/);
    if (!match) continue;
    entries.push({ name: match[1], labels: match[2] ?? "", value: Number(match[3]) });
  }
  return { raw: text, entries };
}

const QUICK_LINKS = [
  {
    href: "/analysis",
    title: "Motion analysis",
    description: "Run sync/async analyses from CSV, inline observations, or uploaded video; inspect pipeline artifacts.",
    icon: Activity,
  },
  {
    href: "/domains",
    title: "Scientific domains",
    description: "7 dispatchable modules: chemistry, biology, physics, astronomy, materials, earth, neuroscience.",
    icon: FlaskConical,
  },
  {
    href: "/worlds",
    title: "World state",
    description: "Evidence-linked revisions, corrections, queries, entities, graph and uncertainty budgets.",
    icon: Boxes,
  },
  {
    href: "/media",
    title: "Media & channels",
    description: "Upload video/WAV, inspect envelopes, align and fuse an external channel with event hypotheses.",
    icon: Video,
  },
  {
    href: "/tools",
    title: "Analysis tools",
    description: "Model comparison, uncertainty propagation, advice, experiment planning and prospective validation.",
    icon: Cpu,
  },
];

const ENDPOINT_GROUPS: Array<{
  group: string;
  items: Array<{ method: string; path: string; note: string }>;
}> = [
  {
    group: "Probes",
    items: [
      { method: "GET", path: "/health", note: "Version, schema, kernel backend, data dir" },
      { method: "GET", path: "/livez", note: "Process liveness" },
      { method: "GET", path: "/readyz", note: "Storage writability + kernel readiness" },
      { method: "GET", path: "/metrics", note: "Prometheus text counters" },
    ],
  },
  {
    group: "Analyses & pipeline",
    items: [
      { method: "POST", path: "/v1/analyses", note: "Sync CSV / observations / video analysis" },
      { method: "POST", path: "/v1/analysis-jobs", note: "Queue async analysis (202)" },
      { method: "GET", path: "/v1/analysis-jobs", note: "List analysis jobs" },
      { method: "GET", path: "/v1/analysis-jobs/{id}", note: "Job status" },
      { method: "GET", path: "/v1/analysis-jobs/{id}/result", note: "Full result envelope" },
      { method: "GET", path: "/v1/analysis-jobs/{id}/world-view", note: "Compact world view" },
      { method: "GET", path: "/v1/analysis-jobs/{id}/evidence/{eid}", note: "Evidence detail" },
      { method: "DELETE", path: "/v1/analysis-jobs/{id}", note: "Delete finished job" },
      { method: "POST", path: "/v1/world-view", note: "World view from envelope" },
      { method: "POST", path: "/v1/pipeline", note: "Sync video pipeline + artifacts" },
      { method: "GET", path: "/v1/pipeline/{id}", note: "Stored pipeline result.json" },
      { method: "GET", path: "/v1/pipeline/{id}/artifacts/{name}", note: "result.json, summary.txt, track.csv, overlay.mp4" },
      { method: "DELETE", path: "/v1/pipeline/{id}", note: "Delete pipeline output" },
      { method: "POST", path: "/v1/pipeline-jobs", note: "Queue pipeline job (202)" },
      { method: "GET", path: "/v1/pipeline-jobs", note: "List pipeline jobs" },
      { method: "GET", path: "/v1/pipeline-jobs/{id}", note: "Pipeline job status" },
      { method: "GET", path: "/v1/pipeline-jobs/{id}/result", note: "Pipeline result JSON" },
      { method: "GET", path: "/v1/pipeline-jobs/{id}/artifacts/{name}", note: "Pipeline job artifact" },
      { method: "DELETE", path: "/v1/pipeline-jobs/{id}", note: "Delete finished pipeline job" },
    ],
  },
  {
    group: "Media & channels",
    items: [
      { method: "POST", path: "/v1/videos", note: "Multipart upload + probe" },
      { method: "GET", path: "/v1/videos", note: "List uploaded videos" },
      { method: "GET", path: "/v1/videos/{id}", note: "Video metadata" },
      { method: "GET", path: "/v1/videos/{id}/file", note: "Stream stored video" },
      { method: "DELETE", path: "/v1/videos/{id}", note: "Delete video" },
      { method: "POST", path: "/v1/audio", note: "Multipart WAV upload" },
      { method: "GET", path: "/v1/audio", note: "List audio channels" },
      { method: "GET", path: "/v1/audio/{id}", note: "Audio metadata" },
      { method: "GET", path: "/v1/audio/{id}/envelope", note: "RMS envelope series" },
      { method: "DELETE", path: "/v1/audio/{id}", note: "Delete audio" },
      { method: "POST", path: "/v1/channels/align", note: "Align numeric/audio series to observations" },
      { method: "POST", path: "/v1/channels/fuse", note: "Fuse channel onsets with event hypotheses" },
    ],
  },
  {
    group: "Domains",
    items: [
      { method: "GET", path: "/v1/domains", note: "All domains, operations, input columns" },
      { method: "GET", path: "/v1/domains/{domain}", note: "One domain specification" },
      { method: "POST", path: "/v1/domains/{domain}/{operation}", note: "Dispatch domain analysis" },
    ],
  },
  {
    group: "Models, uncertainty, experiments",
    items: [
      { method: "POST", path: "/v1/models/compare", note: "Compare linear/quadratic/exponential/oscillatory" },
      { method: "POST", path: "/v1/uncertainties/propagate", note: "First-order error budget" },
      { method: "POST", path: "/v1/advice", note: "Active-observation advice" },
      { method: "POST", path: "/v1/experiments/plan", note: "Optimal next observation" },
      { method: "POST", path: "/v1/experiments/validate", note: "Prospective validation simulation" },
    ],
  },
  {
    group: "Worlds & entities",
    items: [
      { method: "POST", path: "/v1/worlds", note: "Import v3 envelope as revision 0" },
      { method: "GET", path: "/v1/worlds", note: "List stored worlds" },
      { method: "GET", path: "/v1/worlds/{id}", note: "Latest revision + metadata" },
      { method: "DELETE", path: "/v1/worlds/{id}", note: "Delete world + revisions" },
      { method: "GET", path: "/v1/worlds/{id}/revisions", note: "Revision history" },
      { method: "GET", path: "/v1/worlds/{id}/revisions/{n}", note: "Immutable revision result" },
      { method: "POST", path: "/v1/worlds/{id}/corrections", note: "Create corrected revision" },
      { method: "POST", path: "/v1/worlds/{id}/query", note: "Filter observations/claims/evidence" },
      { method: "GET", path: "/v1/worlds/{id}/graph", note: "Typed world property graph" },
      { method: "GET", path: "/v1/worlds/{id}/entities", note: "World entities + catalog links" },
      { method: "POST", path: "/v1/worlds/{id}/entities/resolve", note: "Link entities to canonical IDs" },
      { method: "GET", path: "/v1/worlds/{id}/advice", note: "Advice from stored world" },
      { method: "GET", path: "/v1/worlds/{id}/uncertainty-budget", note: "Error budget (query params)" },
      { method: "GET", path: "/v1/entities", note: "Entity catalog" },
      { method: "POST", path: "/v1/entities", note: "Upsert canonical entity" },
      { method: "POST", path: "/v1/entities/resolve", note: "Resolve ID/alias" },
      { method: "GET", path: "/v1/entities/{id}", note: "Get canonical entity" },
      { method: "PATCH", path: "/v1/entities/{id}", note: "Update entity" },
      { method: "DELETE", path: "/v1/entities/{id}", note: "Delete entity" },
    ],
  },
];

const METHOD_COLORS: Record<string, string> = {
  GET: "border-sky-500/30 bg-sky-500/10 text-sky-300",
  POST: "border-emerald-500/30 bg-emerald-500/10 text-emerald-300",
  PATCH: "border-amber-500/30 bg-amber-500/10 text-amber-300",
  DELETE: "border-rose-500/30 bg-rose-500/10 text-rose-300",
};

export default function DashboardPage() {
  const [health, setHealth] = React.useState<HealthResponse | null>(null);
  const [ready, setReady] = React.useState<{ status: number; body: ReadyResponse } | null>(null);
  const [live, setLive] = React.useState<string>("…");
  const [metrics, setMetrics] = React.useState<MetricsSummary | null>(null);
  const [domains, setDomains] = React.useState<DomainSpec[]>([]);
  const [worlds, setWorlds] = React.useState<WorldSummary[]>([]);
  const [errors, setErrors] = React.useState<string[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [refreshTick, setRefreshTick] = React.useState(0);

  React.useEffect(() => {
    let cancelled = false;
    async function load() {
      setLoading(true);
      const nextErrors: string[] = [];
      const settle = async <T,>(label: string, fn: () => Promise<T>): Promise<T | null> => {
        try {
          return await fn();
        } catch (error) {
          nextErrors.push(`${label}: ${error instanceof Error ? error.message : String(error)}`);
          return null;
        }
      };
      const [healthRes, liveRes, readyRes, metricsRes, domainsRes, worldsRes] = await Promise.all([
        settle("health", () => api<HealthResponse>("/health")),
        settle("livez", () => api<{ status: string }>("/livez")),
        settle("readyz", () => api<ReadyResponse>("/readyz")),
        settle("metrics", () => api<string>("/metrics")),
        settle("domains", () => api<{ domains: DomainSpec[] }>("/v1/domains")),
        settle("worlds", () => api<{ worlds: WorldSummary[] }>("/v1/worlds", { query: { limit: 5 } })),
      ]);
      if (cancelled) return;
      setHealth(healthRes);
      setLive(liveRes?.status ?? "unreachable");
      setReady(readyRes ? { status: 200, body: readyRes } : null);
      setMetrics(typeof metricsRes === "string" ? parseMetrics(metricsRes) : null);
      setDomains(domainsRes?.domains ?? []);
      setWorlds(worldsRes?.worlds ?? []);
      setErrors(nextErrors);
      setLoading(false);
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [refreshTick]);

  const counts = React.useMemo(() => {
    const map: Record<string, number> = {};
    if (!metrics) return map;
    for (const entry of metrics.entries) {
      map[entry.name] = (map[entry.name] ?? 0) + entry.value;
    }
    return map;
  }, [metrics]);

  const kernelOnline = Boolean(health) && Boolean(ready);

  return (
    <div>
      <PageHeader
        title="Observation console"
        description="A live view over the LensLab API: measurement kernel status, stored worlds, scientific domains, and every HTTP endpoint."
        icon={Gauge}
      >
        <Button variant="outline" size="sm" onClick={() => setRefreshTick((tick) => tick + 1)} disabled={loading}>
          <RefreshCw className={loading ? "size-4 animate-spin" : "size-4"} />
          Refresh
        </Button>
      </PageHeader>

      {errors.length > 0 && (
        <div className="mb-5 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-xs text-destructive">
          <div className="mb-1 font-semibold">Some backend calls failed</div>
          <ul className="list-disc space-y-1 pl-4 font-mono">
            {errors.map((error, index) => (
              <li key={index}>{error}</li>
            ))}
          </ul>
          <div className="mt-2 text-destructive/80">
            Start the API with <code className="font-mono">lenslab-api</code> or{" "}
            <code className="font-mono">scripts/dev.sh</code>, or change the URL under
            Connection settings.
          </div>
        </div>
      )}

      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <Card className={kernelOnline ? "glow-primary" : undefined}>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center gap-2">
              <HeartPulse className="size-3.5" /> Service health
            </CardDescription>
            <CardTitle className="flex items-center gap-2 text-2xl">
              {health ? "Operational" : "Unreachable"}
              {health ? (
                <CheckCircle2 className="size-5 text-emerald-400" />
              ) : (
                <CircleAlert className="size-5 text-destructive" />
              )}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            <div className="flex flex-wrap gap-1.5">
              <Badge variant="outline">version {health?.version ?? "—"}</Badge>
              <Badge variant="outline">schema v{health?.schema_version ?? "—"}</Badge>
              <Badge variant={live === "alive" ? "success" : "warning"}>livez: {live}</Badge>
            </div>
            <p className="mt-2 font-mono break-all">{health?.data_directory ?? "—"}</p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center gap-2">
              <Cpu className="size-3.5" /> Measurement kernel
            </CardDescription>
            <CardTitle className="text-2xl capitalize">{health?.kernel_backend ?? "unknown"}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            <p className="font-mono break-all">{health?.kernel_binary ?? "No binary path reported (Python fallback)"}</p>
            <p className="mt-2">
              {ready ? (
                <span className="inline-flex items-center gap-1 text-emerald-400">
                  <ShieldCheck className="size-3.5" /> readyz 200
                </span>
              ) : (
                <span className="text-amber-400">readyz not reported</span>
              )}
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center gap-2">
              <Radio className="size-3.5" /> Request metrics
            </CardDescription>
            <CardTitle className="text-2xl">{formatNumber(counts.lenslab_http_requests_total ?? 0, 0)}</CardTitle>
          </CardHeader>
          <CardContent className="grid grid-cols-2 gap-2 text-xs">
            <div>
              <div className="text-muted-foreground">Analyses</div>
              <div className="font-mono">{counts.lenslab_analyses_total ?? 0}</div>
            </div>
            <div>
              <div className="text-muted-foreground">Pipelines</div>
              <div className="font-mono">{counts.lenslab_pipelines_total ?? 0}</div>
            </div>
            <div>
              <div className="text-muted-foreground">Jobs</div>
              <div className="font-mono">
                {(counts.lenslab_analysis_jobs ?? 0) + (counts.lenslab_pipeline_jobs ?? 0)}
              </div>
            </div>
            <div>
              <div className="text-muted-foreground">Audio channels</div>
              <div className="font-mono">{counts.lenslab_audio_uploads_total ?? 0}</div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardDescription className="flex items-center gap-2">
              <Database className="size-3.5" /> Stored worlds
            </CardDescription>
            <CardTitle className="text-2xl">{worlds.length}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            <p>Latest revisions persisted in SQLite:</p>
            <ul className="mt-1 space-y-1 font-mono">
              {worlds.slice(0, 3).map((world) => (
                <li key={world.analysis_id} className="truncate">
                  {world.analysis_id} · r{world.current_revision}
                </li>
              ))}
              {worlds.length === 0 && <li>none yet</li>}
            </ul>
          </CardContent>
        </Card>
      </div>

      <div className="mt-6 grid gap-4 md:grid-cols-2 xl:grid-cols-5">
        {QUICK_LINKS.map((link) => {
          const Icon = link.icon;
          return (
            <Link
              key={link.href}
              href={link.href}
              className="group rounded-xl border bg-card p-4 transition-all hover:border-primary/40 hover:bg-card/80"
            >
              <div className="flex items-center justify-between">
                <div className="flex size-8 items-center justify-center rounded-lg bg-primary/10 text-primary">
                  <Icon className="size-4" />
                </div>
                <ArrowUpRight className="size-4 text-muted-foreground transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5" />
              </div>
              <div className="mt-3 text-sm font-medium">{link.title}</div>
              <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{link.description}</p>
            </Link>
          );
        })}
      </div>

      <div className="mt-6 grid gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Scientific domains</CardTitle>
            <CardDescription>From GET /v1/domains — operations, input columns and dispatchability.</CardDescription>
          </CardHeader>
          <CardContent>
            {domains.length === 0 ? (
              <p className="text-sm text-muted-foreground">No domains loaded.</p>
            ) : (
              <div className="space-y-3">
                {domains.map((domain) => (
                  <div key={domain.domain} className="rounded-lg border bg-background/50 p-3">
                    <div className="flex items-center justify-between">
                      <span className="font-mono text-sm font-medium">{domain.domain}</span>
                      <Badge variant="muted">{domain.operations.length} ops</Badge>
                    </div>
                    <div className="mt-2 flex flex-wrap gap-1.5">
                      {domain.operations.map((operation) => (
                        <Badge
                          key={operation.operation}
                          variant={operation.dispatchable ? "default" : "outline"}
                          title={operation.description}
                        >
                          {operation.operation}
                          {operation.dispatchable ? "" : " (API)"}
                        </Badge>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Probe outputs</CardTitle>
            <CardDescription>Raw payloads from health, readiness, and metrics endpoints.</CardDescription>
          </CardHeader>
          <CardContent>
            <Tabs defaultValue="health">
              <TabsList>
                <TabsTrigger value="health">/health</TabsTrigger>
                <TabsTrigger value="readyz">/readyz</TabsTrigger>
                <TabsTrigger value="metrics">/metrics</TabsTrigger>
              </TabsList>
              <TabsContent value="health">
                <JsonBlock value={health ?? { error: "unreachable" }} maxHeight="20rem" filename="health.json" />
              </TabsContent>
              <TabsContent value="readyz">
                <JsonBlock value={ready?.body ?? { error: "unreachable" }} maxHeight="20rem" filename="readyz.json" />
              </TabsContent>
              <TabsContent value="metrics">
                <JsonBlock value={metrics?.raw ?? "unreachable"} maxHeight="20rem" filename="metrics.txt" />
              </TabsContent>
            </Tabs>
          </CardContent>
        </Card>
      </div>

      <Card className="mt-6">
        <CardHeader>
          <CardTitle className="text-base">API surface</CardTitle>
          <CardDescription>
            Every route implemented by the FastAPI service. Each page in this console drives these endpoints interactively.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="grid gap-5 lg:grid-cols-2">
            {ENDPOINT_GROUPS.map((group) => (
              <div key={group.group}>
                <div className="mb-2 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                  {group.group}
                </div>
                <div className="overflow-hidden rounded-lg border">
                  {group.items.map((item, index) => (
                    <div
                      key={`${item.method}-${item.path}-${index}`}
                      className="flex items-start gap-2 border-b px-3 py-2 text-xs last:border-0"
                    >
                      <span
                        className={`mt-0.5 inline-block w-14 shrink-0 rounded border px-1 py-0.5 text-center font-mono text-[10px] ${METHOD_COLORS[item.method] ?? ""}`}
                      >
                        {item.method}
                      </span>
                      <div className="min-w-0">
                        <div className="font-mono break-all">{item.path}</div>
                        <div className="text-[11px] text-muted-foreground">{item.note}</div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
