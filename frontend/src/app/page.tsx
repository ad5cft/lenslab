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
  Loader2,
  Plus,
  Sparkles,
  Upload,
} from "lucide-react";
import { api } from "@/lib/api";
import type { VideoRecord } from "@/lib/types";
import { cn } from "@/lib/utils";
import { SharkOcean } from "@/components/shark-ocean";

const QUICK_LINKS = [
  { href: "/lab", label: "Video Lab", icon: Film },
  { href: "/domains", label: "Domains", icon: FlaskConical },
  { href: "/worlds", label: "3D Worlds", icon: Box },
  { href: "/knowledge", label: "Knowledge", icon: Layers },
];

export default function HomePage() {
  const router = useRouter();
  const fileInputRef = React.useRef<HTMLInputElement>(null);
  const [dragActive, setDragActive] = React.useState(false);
  const [busy, setBusy] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);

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
    <>
      <div className="pointer-events-none fixed inset-0 z-0 overflow-hidden">
        <div className="absolute inset-0 opacity-[0.68]">
          <SharkOcean className="h-full w-full" />
        </div>
        <div className="absolute inset-0 bg-[radial-gradient(ellipse_72%_58%_at_50%_36%,rgba(11,11,13,0.66)_0%,rgba(11,11,13,0.32)_55%,rgba(11,11,13,0.82)_100%)]" />
        <div className="absolute inset-x-0 bottom-0 h-44 bg-gradient-to-t from-[#0b0b0d] via-[#0b0b0d]/60 to-transparent" />
      </div>
    <div className="relative z-10 mx-auto w-full max-w-4xl pb-10">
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

    </div>
    </>
  );
}
