"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ArrowUp,
  Box,
  Film,
  FlaskConical,
  Layers,
  LineChart,
  Loader2,
  Plus,
  Sparkles,
  Upload,
} from "lucide-react";
import { api } from "@/lib/api";
import type { VideoRecord } from "@/lib/types";
import { cn, formatTime } from "@/lib/utils";

const QUICK_LINKS = [
  { href: "/lab", label: "Video Lab", icon: Film },
  { href: "/domains", label: "Domains", icon: FlaskConical },
  { href: "/worlds", label: "3D Worlds", icon: Box },
  { href: "/knowledge", label: "Knowledge", icon: Layers },
];

const FEATURE_CARDS = [
  {
    href: "/lab",
    title: "Video Lab",
    description: "Upload a clip, box the object, and turn it into evidence-linked measurements.",
    icon: Film,
    accent: "#7db4ff",
    preview: (
      <div className="flex h-full items-center justify-center gap-1.5 px-6">
        {[36, 58, 42, 74, 50, 88, 62, 44, 70].map((height, index) => (
          <span
            key={index}
            className="w-2.5 rounded-full bg-gradient-to-t from-[#7db4ff]/20 to-[#7db4ff]"
            style={{ height: `${height}%`, opacity: 0.35 + index * 0.06 }}
          />
        ))}
      </div>
    ),
  },
  {
    href: "/lab",
    title: "Newtonian graphs",
    description: "v–t, a–t, a–s, v–s, phase portraits and energy views computed on CPU.",
    icon: LineChart,
    accent: "#5eead4",
    preview: (
      <svg viewBox="0 0 220 110" className="h-full w-full" aria-hidden="true">
        <path d="M10 92 H210 M10 92 V12" stroke="rgba(255,255,255,0.16)" strokeWidth="1" />
        <path d="M14 76 C45 12 70 12 96 60 S155 104 208 28" fill="none" stroke="#7db4ff" strokeWidth="2.2" />
        <path d="M14 62 C52 28 84 90 120 46 S166 20 208 74" fill="none" stroke="#5eead4" strokeWidth="1.8" strokeDasharray="5 4" />
        {[36, 70, 104, 138, 172].map((x) => (
          <circle key={x} cx={x} cy={x % 2 === 0 ? 34 : 70} r="2.4" fill="#fbbf24" opacity="0.8" />
        ))}
      </svg>
    ),
  },
  {
    href: "/lab",
    title: "3D reconstruction",
    description: "LingBot-Map / VGGT adapters for camera poses and point clouds, with honest scale notes.",
    icon: Box,
    accent: "#c4b5fd",
    preview: (
      <svg viewBox="0 0 220 110" className="h-full w-full" aria-hidden="true">
        <g fill="none" stroke="rgba(196,181,253,0.75)" strokeWidth="1">
          {Array.from({ length: 28 }).map((_, index) => {
            const angle = (index / 28) * Math.PI * 2;
            const radius = 20 + (index % 4) * 7;
            const x = 110 + Math.cos(angle) * radius * 1.6;
            const y = 55 + Math.sin(angle) * radius;
            return <circle key={index} cx={x} cy={y} r="1.1" fill="rgba(196,181,253,0.7)" stroke="none" />;
          })}
          <ellipse cx="110" cy="55" rx="56" ry="24" strokeDasharray="3 4" opacity="0.5" />
          <ellipse cx="110" cy="55" rx="32" ry="13" opacity="0.35" />
          <path d="M64 66 C88 34 130 32 154 58 S172 76 188 58" stroke="#5eead4" strokeWidth="1.8" />
        </g>
      </svg>
    ),
  },
  {
    href: "/domains",
    title: "Domain graphs",
    description: "Spectra, growth, decay, periodicity and other scientist-readable plots.",
    icon: FlaskConical,
    accent: "#fbbf24",
    preview: (
      <svg viewBox="0 0 220 110" className="h-full w-full" aria-hidden="true">
        <path d="M10 94 H210 M10 94 V10" stroke="rgba(255,255,255,0.16)" strokeWidth="1" />
        <path d="M18 88 C36 86 44 64 58 70 S78 24 96 22 S118 78 138 76 S160 52 182 58 S198 82 210 86" fill="none" stroke="#fbbf24" strokeWidth="2" />
        <path d="M18 88 C36 86 44 64 58 70 S78 24 96 22 S118 78 138 76 S160 52 182 58 S198 82 210 86 V94 H18 Z" fill="#fbbf24" opacity="0.08" />
      </svg>
    ),
  },
  {
    href: "/knowledge",
    title: "Knowledge substance",
    description: "Evidence, derivation DAG nodes, falsifiable claims and challenge trails.",
    icon: Layers,
    accent: "#34d399",
    preview: (
      <svg viewBox="0 0 220 110" className="h-full w-full" aria-hidden="true">
        {[["40", "30"], ["110", "22"], ["180", "38"], ["66", "78"], ["144", "80"]].map(([x, y], index) => (
          <g key={index}>
            {index > 0 ? (
              <line x1="110" y1="22" x2={x} y2={y} stroke="rgba(52,211,153,0.28)" strokeWidth="1" />
            ) : null}
            <circle cx={x} cy={y} r="6" fill="rgba(52,211,153,0.16)" stroke="#34d399" strokeWidth="1.2" />
          </g>
        ))}
        <line x1="66" y1="78" x2="144" y2="80" stroke="rgba(52,211,153,0.25)" strokeWidth="1" strokeDasharray="3 4" />
      </svg>
    ),
  },
];

export default function HomePage() {
  const router = useRouter();
  const fileInputRef = React.useRef<HTMLInputElement>(null);
  const [recentVideos, setRecentVideos] = React.useState<VideoRecord[]>([]);
  const [dragActive, setDragActive] = React.useState(false);
  const [busy, setBusy] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    api<{ videos: VideoRecord[] }>("/v1/videos", { query: { limit: 8 } })
      .then((response) => {
        if (!cancelled) setRecentVideos(response.videos ?? []);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  const openVideo = async (file: File) => {
    if (!/\.(mp4|m4v|mov|avi|mkv|webm|mpg|mpeg)$/i.test(file.name) && !file.type.startsWith("video/")) {
      setError("Choose a video file (MP4, MOV, WebM, AVI…).");
      return;
    }
    setError(null);
    setBusy(`Uploading ${file.name}…`);
    try {
      const form = new FormData();
      form.append("file", file);
      const uploaded = await api<VideoRecord>("/v1/videos", { method: "POST", formData: form });
      router.push(`/lab?video_id=${encodeURIComponent(uploaded.video_id)}`);
    } catch (caught) {
      setBusy(null);
      setError(caught instanceof Error ? caught.message : String(caught));
    }
  };

  return (
    <div className="relative mx-auto w-full max-w-5xl">
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[420px] hero-dots opacity-70" />

      <section className="relative flex flex-col items-center pt-8 text-center sm:pt-16">
        <div className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.035] px-3 py-1 text-[11px] text-white/55 backdrop-blur">
          <Sparkles className="size-3 text-[#9bb9ff]" />
          Observation → evidence → scientific claims
        </div>
        <h1 className="mt-6 bg-gradient-to-b from-white via-white to-white/55 bg-clip-text text-6xl font-semibold tracking-[-0.055em] text-transparent sm:text-7xl">
          LensLab
        </h1>
        <p className="mt-3 max-w-xl text-sm leading-relaxed text-white/45">
          Drop a video or pick a domain. Get evidence-linked measurements, real scientific graphs and an honest view of what the data can and cannot establish.
        </p>

        <div
          onDragOver={(event) => {
            event.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={() => setDragActive(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragActive(false);
            const file = event.dataTransfer.files?.[0];
            if (file) void openVideo(file);
          }}
          className={cn(
            "relative mt-9 w-full max-w-3xl rounded-[26px] border bg-[#19191c]/90 p-3 text-left shadow-[0_28px_80px_-36px_rgba(0,0,0,0.9)] backdrop-blur-xl transition-all",
            dragActive
              ? "border-[#7db4ff]/60 ring-2 ring-[#7db4ff]/15"
              : "border-white/[0.09] hover:border-white/[0.15]",
          )}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept="video/*,.avi,.mkv,.mov,.m4v,.webm"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) void openVideo(file);
              event.target.value = "";
            }}
          />
          <div className="flex min-h-[92px] flex-col justify-between gap-3 px-2 pb-1 pt-2">
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              className="flex flex-1 items-start text-left text-[15px] text-white/45 transition-colors hover:text-white/65"
            >
              {busy ? (
                <span className="inline-flex items-center gap-2 text-white/70">
                  <Loader2 className="size-4 animate-spin text-[#9bb9ff]" /> {busy}
                </span>
              ) : (
                "Drop a video here, or click to choose a file to analyze…"
              )}
            </button>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={Boolean(busy)}
                  className="inline-flex size-8 items-center justify-center rounded-full border border-white/[0.08] bg-white/[0.04] text-white/65 transition-colors hover:border-white/20 hover:text-white disabled:opacity-40"
                  aria-label="Choose video file"
                >
                  <Plus className="size-4" />
                </button>
                {QUICK_LINKS.map((item) => {
                  const Icon = item.icon;
                  return (
                    <Link
                      key={item.label}
                      href={item.href}
                      className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.07] bg-white/[0.025] px-3 py-1.5 text-[11px] text-white/55 transition-colors hover:border-white/[0.16] hover:bg-white/[0.05] hover:text-white"
                    >
                      <Icon className="size-3" />
                      {item.label}
                    </Link>
                  );
                })}
              </div>
              <Link
                href="/lab"
                className="inline-flex items-center gap-1.5 rounded-full bg-[#7db4ff] px-4 py-2 text-[12px] font-medium text-[#0c1424] transition-colors hover:bg-[#99c4ff]"
              >
                Open Video Lab
                <ArrowUp className="size-3.5 rotate-45" />
              </Link>
            </div>
          </div>
        </div>

        {error ? (
          <div className="mt-3 w-full max-w-3xl rounded-xl border border-rose-400/25 bg-rose-400/10 px-4 py-2 text-left text-xs text-rose-200">
            {error}
          </div>
        ) : null}

        <div className="mt-4 flex flex-wrap items-center justify-center gap-2 text-[11px] text-white/35">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.06] bg-white/[0.02] px-2.5 py-1">
            <Upload className="size-3" /> MP4 · MOV · WebM · AVI
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.06] bg-white/[0.02] px-2.5 py-1">
            OpenRouter vision routing with fallbacks
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.06] bg-white/[0.02] px-2.5 py-1">
            Estimates stay labelled as estimates
          </span>
        </div>
      </section>

      <section className="relative mt-14">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURE_CARDS.map((card, index) => {
            const Icon = card.icon;
            const wide = index === 0;
            return (
              <Link
                key={card.title}
                href={card.href}
                className={cn(
                  "group relative overflow-hidden rounded-[22px] border border-white/[0.07] bg-[#18181b] transition-all hover:-translate-y-0.5 hover:border-white/[0.15] hover:bg-[#1c1c20]",
                  wide && "sm:col-span-2 lg:col-span-1",
                )}
              >
                <div className="relative h-36 overflow-hidden border-b border-white/[0.06] bg-[#111114]">
                  <div
                    className="absolute inset-0 opacity-50"
                    style={{
                      background: `radial-gradient(ellipse 70% 70% at 50% 50%, ${card.accent}22, transparent 72%)`,
                    }}
                  />
                  <div className="relative h-full w-full pt-3">{card.preview}</div>
                </div>
                <div className="p-4">
                  <div className="flex items-center gap-2">
                    <Icon className="size-4" style={{ color: card.accent }} />
                    <h2 className="text-sm font-medium text-white/90">{card.title}</h2>
                  </div>
                  <p className="mt-1.5 text-[11px] leading-relaxed text-white/40">{card.description}</p>
                </div>
              </Link>
            );
          })}
        </div>
      </section>

      {recentVideos.length > 0 ? (
        <section className="relative mt-10 pb-6">
          <div className="mb-2 text-[10px] font-medium uppercase tracking-[0.16em] text-white/30">Recent observations</div>
          <div className="flex flex-wrap gap-2">
            {recentVideos.map((video) => (
              <Link
                key={video.video_id}
                href={`/lab?video_id=${encodeURIComponent(video.video_id)}`}
                className="max-w-[260px] truncate rounded-full border border-white/[0.07] bg-white/[0.025] px-3 py-1.5 text-[11px] text-white/50 transition-colors hover:border-white/[0.16] hover:text-white/85"
              >
                {video.original_filename || video.video_id}
                {video.duration_s ? <span className="ml-1.5 text-white/25">{formatTime(video.duration_s)}</span> : null}
              </Link>
            ))}
          </div>
        </section>
      ) : null}
    </div>
  );
}
