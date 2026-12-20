"use client";

import * as React from "react";
import {
  Atom,
  Beaker,
  BrainCircuit,
  ChevronDown,
  Dna,
  FlaskConical,
  Globe2,
  Layers,
  Play,
  RefreshCw,
  Telescope,
} from "lucide-react";
import { api } from "@/lib/api";
import { DOMAIN_SAMPLES } from "@/lib/samples";
import type { DomainResult, DomainSpec, Measurement } from "@/lib/types";
import { MotionPlot, type MotionSeries } from "@/components/motion-plot";
import { ScientificPlot } from "@/components/scientific-plot";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn, formatNumber } from "@/lib/utils";

interface DomainMeta {
  id: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}

const DOMAIN_META: DomainMeta[] = [
  { id: "chemistry", label: "Chemistry", icon: Beaker },
  { id: "biology", label: "Biology", icon: Dna },
  { id: "physics", label: "Physics", icon: Atom },
  { id: "astronomy", label: "Astronomy", icon: Telescope },
  { id: "materials", label: "Materials", icon: Layers },
  { id: "earth", label: "Earth", icon: Globe2 },
  { id: "neuroscience", label: "Neuroscience", icon: BrainCircuit },
];

function parseSampleSeries(csv: string): Array<{ x: number; y: number }> {
  const points: Array<{ x: number; y: number }> = [];
  const lines = csv.trim().split(/\r?\n/);
  for (let index = 1; index < lines.length; index += 1) {
    const cells = lines[index].split(/[,;\t]/).map((cell) => cell.trim());
    if (cells.length < 2) continue;
    const x = Number(cells[0]);
    const y = Number(cells[1]);
    if (Number.isFinite(x) && Number.isFinite(y)) points.push({ x, y });
  }
  return points;
}

function humanize(value: string): string {
  const text = value.replace(/[-_]+/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function measurementValue(measurement: Measurement): string {
  const raw = Array.isArray(measurement.value) ? measurement.value[0] : measurement.value;
  if (typeof raw !== "number" || !Number.isFinite(raw)) return "—";
  const magnitude = Math.abs(raw);
  if (magnitude >= 100000 || (magnitude > 0 && magnitude < 0.001)) return raw.toExponential(2);
  return formatNumber(raw, magnitude >= 100 ? 1 : magnitude >= 1 ? 3 : 4);
}

export default function DomainsPage() {
  const [domain, setDomain] = React.useState("chemistry");
  const [operation, setOperation] = React.useState("spectrum");
  const [catalog, setCatalog] = React.useState<DomainSpec[]>([]);
  const [csvText, setCsvText] = React.useState("");
  const [parametersText, setParametersText] = React.useState("{}");
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [result, setResult] = React.useState<DomainResult | null>(null);

  const samples = DOMAIN_SAMPLES[domain] ?? {};
  const operations = React.useMemo(() => Object.keys(samples), [samples]);

  React.useEffect(() => {
    api<{ domains: DomainSpec[] }>("/v1/domains")
      .then((response) => setCatalog(response.domains ?? []))
      .catch(() => undefined);
  }, []);

  const loadSample = React.useCallback((nextDomain: string, nextOperation: string) => {
    const sample = DOMAIN_SAMPLES[nextDomain]?.[nextOperation];
    setCsvText(sample?.csv ?? "");
    setParametersText(JSON.stringify(sample?.parameters ?? {}, null, 2));
    setResult(null);
    setError(null);
  }, []);

  React.useEffect(() => {
    loadSample(domain, operation);
  }, [domain, operation, loadSample]);

  const preview = React.useMemo(() => {
    const points = parseSampleSeries(csvText);
    return points;
  }, [csvText]);

  const previewLabels = React.useMemo(() => {
    const header = (csvText.trim().split(/\r?\n/)[0] ?? "").split(/[,;\t]/).map((cell) => cell.trim());
    return {
      xLabel: header[0] || "x",
      yLabel: header[1] || "y",
    };
  }, [csvText]);

  const previewSeries = React.useMemo<MotionSeries[]>(() => {
    if (preview.length < 2) return [];
    return [{ name: `${domain}.${operation}`, color: "#5eead4", points: preview }];
  }, [preview, domain, operation]);

  const selectDomain = (nextDomain: string) => {
    setDomain(nextDomain);
    const nextOperations = Object.keys(DOMAIN_SAMPLES[nextDomain] ?? {});
    setOperation(nextOperations[0] ?? "");
  };

  const run = async () => {
    let parameters: Record<string, unknown> = {};
    try {
      const parsed = JSON.parse(parametersText || "{}");
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("parameters must be a JSON object");
      parameters = parsed as Record<string, unknown>;
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
      return;
    }
    if (!csvText.trim()) {
      setError("Data is empty.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const response = await api<DomainResult>(`/v1/domains/${domain}/${operation}`, {
        method: "POST",
        body: {
          analysis_id: `ui-${domain}-${operation}`,
          input: { type: "csv", csv_text: csvText },
          parameters,
        },
      });
      setResult(response);
    } catch (caught) {
      setResult(null);
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setLoading(false);
    }
  };

  const resultSeries = React.useMemo<MotionSeries[]>(() => {
    if (!result) return [];
    const points = (result.observations ?? [])
      .map((observation) => ({ x: Number(observation.x), y: Number(observation.y) }))
      .filter((point) => Number.isFinite(point.x) && Number.isFinite(point.y));
    if (points.length < 2) return [];
    return [{ name: `${domain}.${operation}`, color: "#7dd3fc", points }];
  }, [result, domain, operation]);

  const activeMeta = DOMAIN_META.find((item) => item.id === domain) ?? DOMAIN_META[0];
  const ActiveIcon = activeMeta.icon;
  const catalogDomain = catalog.find((item) => item.domain === domain);
  const catalogOperation = catalogDomain?.operations.find((item) => item.operation === operation);

  return (
    <div className="mx-auto w-full max-w-6xl space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <div className="flex size-9 items-center justify-center rounded-xl bg-primary/12 text-primary ring-1 ring-primary/25">
            <FlaskConical className="size-4.5" />
          </div>
          <div>
            <h1 className="text-lg font-semibold tracking-tight">Domains</h1>
            <p className="text-[11px] text-muted-foreground">One contract, seven sciences.</p>
          </div>
        </div>
        <Button variant="ghost" size="sm" onClick={() => loadSample(domain, operation)}>
          <RefreshCw className="size-4" /> Reset sample
        </Button>
      </div>

      <div className="flex flex-wrap gap-1.5">
        {DOMAIN_META.map((item) => {
          const Icon = item.icon;
          const active = domain === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => selectDomain(item.id)}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition-colors",
                active
                  ? "border-primary/50 bg-primary/12 text-primary"
                  : "border-border/70 bg-card/30 text-muted-foreground hover:text-foreground",
              )}
            >
              <Icon className="size-3.5" />
              {item.label}
            </button>
          );
        })}
      </div>

      {operations.length > 1 ? (
        <div className="flex flex-wrap gap-1.5">
          {operations.map((item) => (
            <button
              key={item}
              type="button"
              onClick={() => setOperation(item)}
              className={cn(
                "rounded-full border px-2.5 py-1 text-[11px] transition-colors",
                operation === item
                  ? "border-primary/40 bg-primary/10 text-primary"
                  : "border-transparent bg-background/30 text-muted-foreground hover:text-foreground",
              )}
            >
              {item}
            </button>
          ))}
        </div>
      ) : null}

      {error ? (
        <div className="rounded-xl border border-destructive/35 bg-destructive/8 px-4 py-3 text-xs text-destructive">
          {error}
        </div>
      ) : null}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <div className="space-y-3">
          <div className="rounded-2xl border bg-card/45 p-4">
            <div className="mb-3 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-sm font-medium">
                <ActiveIcon className="size-4 text-primary" />
                <span className="capitalize">{domain}</span>
                <span className="text-muted-foreground">/</span>
                <span className="font-mono text-xs text-muted-foreground">{operation}</span>
              </div>
              <Badge variant={catalogOperation ? (catalogOperation.dispatchable ? "success" : "warning") : "muted"}>
                {catalogOperation ? (catalogOperation.dispatchable ? "ready" : "API") : "sample"}
              </Badge>
            </div>
            <MotionPlot
              series={previewSeries}
              xLabel={previewLabels.xLabel}
              yLabel={previewLabels.yLabel}
              height={240}
            />
            <Button className="mt-3 w-full" size="lg" onClick={() => void run()} disabled={loading}>
              {loading ? (
                <>
                  <RefreshCw className="size-4 animate-spin" /> Computing…
                </>
              ) : (
                <>
                  <Play className="size-4" /> Run {operation.replace("_", " ")}
                </>
              )}
            </Button>
          </div>

          <details className="group rounded-2xl border bg-card/25 px-4 py-3 text-xs text-muted-foreground">
            <summary className="flex cursor-pointer list-none items-center gap-2">
              <ChevronDown className="size-3.5 transition-transform group-open:rotate-180" />
              Data &amp; parameters
            </summary>
            <div className="mt-3 space-y-3">
              <div>
                <div className="mb-1 flex items-center justify-between text-[10px] font-semibold uppercase tracking-wide text-foreground/75">
                  <span>CSV</span>
                  <label className="cursor-pointer rounded-full border border-border/70 px-2 py-0.5 text-[10px] font-normal normal-case tracking-normal text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground">
                    Load file
                    <input
                      type="file"
                      accept=".csv,.tsv,.txt"
                      className="hidden"
                      onChange={async (event) => {
                        const file = event.target.files?.[0];
                        if (file) {
                          setCsvText(await file.text());
                          setResult(null);
                          setError(null);
                        }
                        event.target.value = "";
                      }}
                    />
                  </label>
                </div>
                <textarea
                  value={csvText}
                  onChange={(event) => {
                    setCsvText(event.target.value);
                    setResult(null);
                  }}
                  spellCheck={false}
                  className="min-h-[150px] w-full rounded-xl border border-input bg-background/60 p-3 font-mono text-[11px] text-foreground outline-none focus:border-primary/60"
                />
              </div>
              <div>
                <div className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-foreground/75">
                  Parameters JSON
                </div>
                <textarea
                  value={parametersText}
                  onChange={(event) => setParametersText(event.target.value)}
                  spellCheck={false}
                  className="min-h-[90px] w-full rounded-xl border border-input bg-background/60 p-3 font-mono text-[11px] text-foreground outline-none focus:border-primary/60"
                />
              </div>
            </div>
          </details>
        </div>

        <div className="space-y-3">
          {result ? (
            <>
              <div className="rounded-2xl border bg-card/45 p-4">
                <div className="mb-3 flex items-center justify-between">
                  <div className="text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                    Measurements
                  </div>
                  <Badge variant="outline">{result.measurements.length} values</Badge>
                </div>
                <div className="grid grid-cols-2 gap-2.5">
                  {result.measurements.map((measurement) => (
                    <div key={measurement.id} className="rounded-xl border border-border/70 bg-background/45 p-3">
                      <div className="text-[10px] uppercase tracking-wide text-muted-foreground">
                        {humanize(measurement.id)}
                      </div>
                      <div className="mt-0.5 break-words text-xl font-semibold tabular-nums leading-tight">
                        {measurementValue(measurement)}
                      </div>
                      <div className="mt-0.5 text-[10px] text-muted-foreground">
                        {measurement.unit || "—"}
                        {Array.isArray(measurement.uncertainty) && typeof measurement.uncertainty[0] === "number"
                          ? ` · ±${formatNumber(measurement.uncertainty[0], 3)}`
                          : ""}
                      </div>
                    </div>
                  ))}
                </div>
                {result.warnings.length > 0 ? (
                  <div className="mt-3 space-y-1 text-[11px] text-amber-300/90">
                    {result.warnings.map((warning, index) => (
                      <div key={`${warning}-${index}`}>{warning}</div>
                    ))}
                  </div>
                ) : null}
              </div>
              {result.graphs && result.graphs.length > 0 ? (
                <div className="space-y-3">
                  {result.graphs.map((graph) => (
                    <ScientificPlot
                      key={`${graph.recipe_id}-${graph.title}`}
                      graph={graph}
                      height={280}
                    />
                  ))}
                </div>
              ) : resultSeries.length > 0 ? (
                <div className="rounded-2xl border bg-card/45 p-4">
                  <div className="mb-3 text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground">
                    Result
                  </div>
                  <MotionPlot
                    series={resultSeries}
                    xLabel={String(result.input_summary?.x_label ?? "x")}
                    yLabel={String(result.input_summary?.y_label ?? "y")}
                    height={240}
                  />
                </div>
              ) : null}
              <details className="rounded-2xl border bg-card/25 px-4 py-3 text-xs text-muted-foreground">
                <summary className="cursor-pointer select-none">Method, limitations &amp; raw result</summary>
                <ul className="mt-3 list-disc space-y-1 pl-4 leading-relaxed">
                  {result.limitations.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
                <pre className="scrollbar-thin mt-3 max-h-72 overflow-auto rounded-xl border bg-background/60 p-3 font-mono text-[10px] leading-relaxed">
                  {JSON.stringify(result, null, 2)}
                </pre>
              </details>
            </>
          ) : (
            <div className="flex min-h-[300px] flex-col items-center justify-center rounded-2xl border border-dashed border-border/70 bg-background/20 p-8 text-center">
              <ActiveIcon className="size-8 text-muted-foreground/40" />
              <div className="mt-3 text-sm text-muted-foreground">
                Sample preloaded. Press run.
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
