"use client";

import * as React from "react";
import {
  Atom,
  Beaker,
  BrainCircuit,
  Dna,
  FlaskConical,
  Globe2,
  Layers,
  Loader2,
  Play,
  Telescope,
} from "lucide-react";
import { api } from "@/lib/api";
import { DOMAIN_SAMPLES } from "@/lib/samples";
import type { DomainResult, Measurement } from "@/lib/types";
import { MotionPlot, type MotionSeries } from "@/components/motion-plot";
import { PageOcean } from "@/components/page-ocean";
import { cn, formatNumber } from "@/lib/utils";

const DOMAINS = [
  { id: "chemistry", label: "Chemistry", blurb: "Light spectra & concentrations", icon: Beaker, tint: "text-amber-300", glow: "from-amber-400/15" },
  { id: "biology", label: "Biology", blurb: "Growth curves & enzyme speed", icon: Dna, tint: "text-emerald-300", glow: "from-emerald-400/15" },
  { id: "physics", label: "Physics", blurb: "Decay, oscillation & diffusion", icon: Atom, tint: "text-sky-300", glow: "from-sky-400/15" },
  { id: "astronomy", label: "Astronomy", blurb: "Periodic star brightness", icon: Telescope, tint: "text-violet-300", glow: "from-violet-400/15" },
  { id: "materials", label: "Materials", blurb: "Stress vs strain strength", icon: Layers, tint: "text-orange-300", glow: "from-orange-400/15" },
  { id: "earth", label: "Earth", blurb: "Seasonal CO₂ trend", icon: Globe2, tint: "text-teal-300", glow: "from-teal-400/15" },
  { id: "neuroscience", label: "Neuroscience", blurb: "Neuron spike rates", icon: BrainCircuit, tint: "text-pink-300", glow: "from-pink-400/15" },
];

const OP_LABELS: Record<string, string> = {
  spectrum: "Light spectrum",
  calibration: "Concentration",
  growth: "Growth curve",
  michaelis_menten: "Enzyme speed",
  decay: "Radioactive decay",
  oscillation: "Oscillation",
  diffusion: "Diffusion",
  periodicity: "Star brightness",
  stress_strain: "Material strength",
  seasonal_trend: "CO₂ trend",
  spike_rate: "Brain spikes",
};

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
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [result, setResult] = React.useState<DomainResult | null>(null);
  const requestRef = React.useRef(0);

  const samples = DOMAIN_SAMPLES[domain] ?? {};
  const operations = React.useMemo(() => Object.keys(samples), [samples]);
  const sample = samples[operation];

  const previewPoints = React.useMemo(() => parseSampleSeries(sample?.csv ?? ""), [sample]);

  const run = React.useCallback(async (nextDomain: string, nextOperation: string) => {
    const nextSample = DOMAIN_SAMPLES[nextDomain]?.[nextOperation];
    if (!nextSample) return;
    const requestId = ++requestRef.current;
    setLoading(true);
    setError(null);
    try {
      const response = await api<DomainResult>(`/v1/domains/${nextDomain}/${nextOperation}`, {
        method: "POST",
        body: {
          analysis_id: `ui-${nextDomain}-${nextOperation}`,
          input: { type: "csv", csv_text: nextSample.csv },
          parameters: nextSample.parameters,
        },
      });
      if (requestId === requestRef.current) setResult(response);
    } catch (caught) {
      if (requestId === requestRef.current) {
        setResult(null);
        setError(caught instanceof Error ? caught.message : String(caught));
      }
    } finally {
      if (requestId === requestRef.current) setLoading(false);
    }
  }, []);

  React.useEffect(() => {
    void run(domain, operation);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [domain, operation]);

  const selectDomain = (nextDomain: string) => {
    const firstOp = Object.keys(DOMAIN_SAMPLES[nextDomain] ?? {})[0] ?? "";
    setDomain(nextDomain);
    setOperation(firstOp);
  };

  const activeDomain = DOMAINS.find((item) => item.id === domain) ?? DOMAINS[0];
  const ActiveIcon = activeDomain.icon;

  const series = React.useMemo<MotionSeries[]>(() => {
    if (!result) {
      if (previewPoints.length < 2) return [];
      return [{ name: "Sample data", color: "#7db4ff", points: previewPoints }];
    }
    const points = (result.observations ?? [])
      .map((observation) => ({ x: Number(observation.x), y: Number(observation.y) }))
      .filter((point) => Number.isFinite(point.x) && Number.isFinite(point.y));
    return [{ name: OP_LABELS[operation] ?? operation, color: "#7db4ff", points: points.length > 1 ? points : previewPoints }];
  }, [result, previewPoints, operation]);

  const measurements = React.useMemo(() => {
    if (!result) return [];
    const seen = new Set<string>();
    return (result.measurements ?? []).filter((item) => {
      if (seen.has(item.id)) return false;
      seen.add(item.id);
      const raw = Array.isArray(item.value) ? item.value[0] : item.value;
      return typeof raw === "number" && Number.isFinite(raw);
    }).slice(0, 6);
  }, [result]);

  return (
    <div className="relative min-h-[calc(100vh-96px)] pb-2">
      <PageOcean opacity={0.14} />
      <div className="relative z-10 mx-auto w-full max-w-6xl">
        <div className="mb-5 flex flex-wrap items-end justify-between gap-3 animate-fade-up">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-white">Science examples</h1>
            <p className="mt-1 text-xs text-white/45">Pick a science. We load a real example and show the result instantly.</p>
          </div>
          <span className="rounded-full border border-white/[0.07] bg-white/[0.025] px-3 py-1 text-[10px] text-white/40">
            No data entry needed
          </span>
        </div>

        <div className="grid gap-4 lg:grid-cols-[minmax(0,360px)_minmax(0,1fr)]">
          <div className="grid grid-cols-2 gap-2.5 content-start">
            {DOMAINS.map((item, index) => {
              const Icon = item.icon;
              const active = domain === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => selectDomain(item.id)}
                  className={cn(
                    "card-lift group relative overflow-hidden rounded-2xl border p-3.5 text-left backdrop-blur transition-all animate-fade-up",
                    `stagger-${Math.min(index + 1, 5)}`,
                    active
                      ? "border-[#7db4ff]/45 bg-[#1b1e25]/90 shadow-[0_0_40px_-24px_rgba(125,180,255,0.7)]"
                      : "border-white/[0.07] bg-[#18181b]/80 hover:border-white/[0.15] hover:bg-[#1c1c20]",
                  )}
                >
                  <div className={cn("pointer-events-none absolute inset-0 bg-gradient-to-br to-transparent opacity-50", item.glow)} />
                  <div className="relative flex items-center gap-2.5">
                    <span className="flex size-8 items-center justify-center rounded-xl border border-white/[0.08] bg-black/30">
                      <Icon className={cn("size-4", item.tint)} />
                    </span>
                    <span className="text-[13px] font-medium text-white/90">{item.label}</span>
                  </div>
                  <p className="relative mt-2.5 text-[10.5px] leading-snug text-white/40">{item.blurb}</p>
                </button>
              );
            })}
            <div className="rounded-2xl border border-dashed border-white/[0.07] bg-white/[0.015] p-3.5 text-[10px] leading-relaxed text-white/30">
              7 ready-made examples. Each runs on real sample measurements.
            </div>
          </div>

          <div className="rounded-[22px] border border-white/[0.07] bg-[#161619]/90 p-5 backdrop-blur animate-fade-up stagger-2">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex items-center gap-3">
                <div className="flex size-10 items-center justify-center rounded-xl border border-white/[0.08] bg-white/[0.03]">
                  <ActiveIcon className={cn("size-4.5", activeDomain.tint)} />
                </div>
                <div>
                  <h2 className="text-[15px] font-medium text-white">{activeDomain.label}</h2>
                  <p className="text-[11px] text-white/40">{activeDomain.blurb}</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => void run(domain, operation)}
                disabled={loading}
                className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.1] bg-white/[0.04] px-3 py-1.5 text-[11px] text-white/70 transition-colors hover:border-white/[0.2] hover:text-white disabled:opacity-50"
              >
                {loading ? <Loader2 className="size-3.5 animate-spin" /> : <Play className="size-3.5" />}
                Run again
              </button>
            </div>

            {operations.length > 1 ? (
              <div className="mt-3 flex flex-wrap gap-1.5">
                {operations.map((item) => (
                  <button
                    key={item}
                    type="button"
                    onClick={() => setOperation(item)}
                    className={cn(
                      "rounded-full border px-3 py-1 text-[11px] transition-colors",
                      operation === item
                        ? "border-[#7db4ff]/45 bg-[#7db4ff]/10 text-[#b7d0ff]"
                        : "border-white/[0.07] bg-white/[0.02] text-white/45 hover:text-white/80",
                    )}
                  >
                    {OP_LABELS[item] ?? humanize(item)}
                  </button>
                ))}
              </div>
            ) : null}

            {error ? (
              <div className="mt-3 rounded-xl border border-rose-400/25 bg-rose-400/10 px-3 py-2 text-[11px] text-rose-200">{error}</div>
            ) : null}

            <div className="mt-4 rounded-2xl border border-white/[0.06] bg-[#111114] p-2">
              {series.length > 0 ? (
                <MotionPlot
                  series={series}
                  xLabel={result?.input_summary ? "measurement" : "input"}
                  yLabel={OP_LABELS[operation] ?? operation}
                  height={210}
                />
              ) : (
                <div className="flex h-[210px] items-center justify-center text-[11px] text-white/30">
                  {loading ? <Loader2 className="size-4 animate-spin" /> : "No plot for this example"}
                </div>
              )}
            </div>

            <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3">
              {loading && measurements.length === 0 ? (
                Array.from({ length: 3 }).map((_, index) => (
                  <div key={index} className="h-[68px] rounded-xl border border-white/[0.05] bg-white/[0.02] shimmer" />
                ))
              ) : measurements.length > 0 ? (
                measurements.map((measurement) => (
                  <div key={measurement.id} className="rounded-xl border border-white/[0.06] bg-white/[0.025] px-3 py-2.5">
                    <div className="truncate text-[9.5px] uppercase tracking-wide text-white/35">{humanize(measurement.quantity || measurement.id)}</div>
                    <div className="mt-0.5 truncate text-lg font-semibold tabular-nums text-white/90">
                      {measurementValue(measurement)}
                      <span className="ml-1 text-[10px] font-normal text-white/35">{measurement.unit}</span>
                    </div>
                  </div>
                ))
              ) : (
                <div className="col-span-full rounded-xl border border-dashed border-white/[0.07] px-3 py-4 text-center text-[11px] text-white/30">
                  {loading ? "Computing…" : "Run an example to see values."}
                </div>
              )}
            </div>

            {result ? (
              <details className="mt-3 text-[10px] text-white/35">
                <summary className="cursor-pointer select-none hover:text-white/60">
                  How this was computed
                </summary>
                <div className="mt-2 space-y-1.5 rounded-xl border border-white/[0.05] bg-black/20 p-2.5 leading-relaxed">
                  <div>Method: {humanize(result.operation)} · domain {result.domain}</div>
                  {(result.limitations ?? []).slice(0, 3).map((item) => (
                    <div key={item}>• {item}</div>
                  ))}
                </div>
              </details>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
}
