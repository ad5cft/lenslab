"use client";

import * as React from "react";
import { formatNumber } from "@/lib/utils";

export interface SeriesPoint {
  x: number;
  y: number;
}

export interface MotionSeries {
  name: string;
  color: string;
  points: SeriesPoint[];
}

/**
 * Small dependency-free multi-series line chart.
 *
 * The console ships no charting library, and the science here is a handful of
 * sampled series (position, speed, acceleration) — an SVG plot keeps the bundle
 * flat and lets us label axes in plain units (s, px, px/s, px/s²).
 */
export function MotionPlot({
  series,
  xLabel,
  yLabel,
  height = 240,
  emptyText = "Not enough measurements to draw this graph.",
}: {
  series: MotionSeries[];
  xLabel: string;
  yLabel: string;
  height?: number;
  emptyText?: string;
}) {
  const usable = series.filter((entry) => entry.points.length >= 2);
  const all = usable.flatMap((entry) => entry.points);

  if (all.length < 2) {
    return (
      <div
        className="flex items-center justify-center rounded-lg border border-dashed px-4 text-center text-sm text-muted-foreground"
        style={{ height }}
      >
        {emptyText}
      </div>
    );
  }

  const width = 760;
  const pad = { top: 14, right: 18, bottom: 40, left: 62 };
  let xMin = Math.min(...all.map((p) => p.x));
  let xMax = Math.max(...all.map((p) => p.x));
  let yMin = Math.min(...all.map((p) => p.y));
  let yMax = Math.max(...all.map((p) => p.y));
  if (xMax === xMin) {
    xMin -= 1;
    xMax += 1;
  }
  if (yMax === yMin) {
    yMin -= 1;
    yMax += 1;
  }
  const xPad = (xMax - xMin) * 0.04;
  const yPad = (yMax - yMin) * 0.1;
  xMin -= xPad;
  xMax += xPad;
  yMin -= yPad;
  yMax += yPad;

  // Keep zero visible when the series straddles it (velocity/acceleration do).
  if (yMin > 0 && yMin < (yMax - yMin) * 0.6) yMin = 0;
  if (yMax < 0 && Math.abs(yMax) < (yMax - yMin) * -0.6) yMax = 0;

  const sx = (v: number) => pad.left + ((v - xMin) / (xMax - xMin)) * (width - pad.left - pad.right);
  const sy = (v: number) => height - pad.bottom - ((v - yMin) / (yMax - yMin)) * (height - pad.top - pad.bottom);

  const xTicks = Array.from({ length: 5 }, (_, i) => xMin + ((xMax - xMin) * i) / 4);
  const yTicks = Array.from({ length: 5 }, (_, i) => yMin + ((yMax - yMin) * i) / 4);

  return (
    <div className="rounded-lg border bg-background/60 p-3">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="h-auto w-full"
        role="img"
        aria-label={`${yLabel} against ${xLabel}`}
      >
        {yMin < 0 && yMax > 0 ? (
          <line x1={pad.left} x2={width - pad.right} y1={sy(0)} y2={sy(0)} stroke="currentColor" opacity={0.3} strokeDasharray="4 3" />
        ) : null}
        {xTicks.map((tick, i) => (
          <g key={`x${i}`}>
            <line x1={sx(tick)} x2={sx(tick)} y1={pad.top} y2={height - pad.bottom} stroke="currentColor" opacity={0.07} />
            <text x={sx(tick)} y={height - pad.bottom + 15} fontSize={10} fill="currentColor" opacity={0.55} textAnchor="middle">
              {formatNumber(tick, 2)}
            </text>
          </g>
        ))}
        {yTicks.map((tick, i) => (
          <g key={`y${i}`}>
            <line x1={pad.left} x2={width - pad.right} y1={sy(tick)} y2={sy(tick)} stroke="currentColor" opacity={0.07} />
            <text x={pad.left - 8} y={sy(tick) + 3} fontSize={10} fill="currentColor" opacity={0.55} textAnchor="end">
              {formatNumber(tick, 2)}
            </text>
          </g>
        ))}
        <line x1={pad.left} x2={pad.left} y1={pad.top} y2={height - pad.bottom} stroke="currentColor" opacity={0.25} />
        <line x1={pad.left} x2={width - pad.right} y1={height - pad.bottom} y2={height - pad.bottom} stroke="currentColor" opacity={0.25} />
        {usable.map((entry) => {
          const stride = Math.max(1, Math.ceil(entry.points.length / 300));
          const d = entry.points
            .filter((_, i) => i % stride === 0)
            .map((p, i) => `${i === 0 ? "M" : "L"}${sx(p.x).toFixed(2)},${sy(p.y).toFixed(2)}`)
            .join(" ");
          return <path key={entry.name} d={d} fill="none" stroke={entry.color} strokeWidth={1.9} strokeLinejoin="round" strokeLinecap="round" />;
        })}
        <text x={width / 2} y={height - 6} fontSize={11} fill="currentColor" opacity={0.65} textAnchor="middle">
          {xLabel}
        </text>
        <text x={13} y={height / 2} fontSize={11} fill="currentColor" opacity={0.65} textAnchor="middle" transform={`rotate(-90 13 ${height / 2})`}>
          {yLabel}
        </text>
      </svg>
      <div className="mt-1 flex flex-wrap items-center justify-between gap-2 px-1 text-[11px] text-muted-foreground">
        <span className="flex flex-wrap items-center gap-3">
          {usable.map((entry) => (
            <span key={entry.name} className="inline-flex items-center gap-1.5">
              <span className="inline-block h-0.5 w-4 rounded-full" style={{ background: entry.color }} />
              {entry.name}
            </span>
          ))}
        </span>
        <span>{all.length} measurements</span>
      </div>
    </div>
  );
}

/**
 * The path the object drew, in the video's own pixel frame — start and end
 * marked so the direction of travel reads at a glance.
 */
export function TrajectoryMap({
  points,
  width: naturalWidth,
  height: naturalHeight,
  label,
}: {
  points: SeriesPoint[];
  width?: number;
  height?: number;
  label: string;
}) {
  if (points.length < 2) {
    return (
      <div className="flex h-56 items-center justify-center rounded-lg border border-dashed px-4 text-center text-sm text-muted-foreground">
        Not enough positions to draw a path.
      </div>
    );
  }
  const xs = points.map((p) => p.x);
  const ys = points.map((p) => p.y);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const spanX = Math.max(maxX - minX, 1);
  const spanY = Math.max(maxY - minY, 1);
  // Fit inside a fixed box while preserving the video's aspect ratio, so the
  // path keeps the shape it has on screen.
  const boxW = 760;
  const boxH = 300;
  const frameW = naturalWidth && naturalHeight ? naturalWidth : Math.max(maxX, 1);
  const frameH = naturalWidth && naturalHeight ? naturalHeight : Math.max(maxY, 1);
  const scale = Math.min(boxW / frameW, boxH / frameH);
  const offX = (boxW - frameW * scale) / 2;
  const offY = (boxH - frameH * scale) / 2;
  const sx = (v: number) => offX + v * scale;
  const sy = (v: number) => offY + v * scale;

  const stride = Math.max(1, Math.ceil(points.length / 400));
  const path = points
    .filter((_, i) => i % stride === 0 || i === points.length - 1)
    .map((p, i) => `${i === 0 ? "M" : "L"}${sx(p.x).toFixed(2)},${sy(p.y).toFixed(2)}`)
    .join(" ");
  const first = points[0];
  const last = points[points.length - 1];

  return (
    <div className="rounded-lg border bg-background/60 p-3">
      <svg viewBox={`0 0 ${boxW} ${boxH}`} className="h-auto w-full" role="img" aria-label={`${label} path`}>
        <rect x={sx(0)} y={sy(0)} width={frameW * scale} height={frameH * scale} fill="currentColor" opacity={0.04} rx={6} />
        <path d={path} fill="none" stroke="oklch(0.75 0.15 200)" strokeWidth={2.2} strokeLinejoin="round" strokeLinecap="round" opacity={0.9} />
        <circle cx={sx(first.x)} cy={sy(first.y)} r={6} fill="oklch(0.75 0.17 150)" stroke="black" strokeOpacity={0.35} />
        <circle cx={sx(last.x)} cy={sy(last.y)} r={6} fill="oklch(0.72 0.19 25)" stroke="black" strokeOpacity={0.35} />
        <text x={sx(first.x) + 10} y={sy(first.y) + 4} fontSize={11} fill="currentColor" opacity={0.8}>
          start
        </text>
        <text x={sx(last.x) + 10} y={sy(last.y) + 4} fontSize={11} fill="currentColor" opacity={0.8}>
          end
        </text>
      </svg>
      <div className="mt-1 flex flex-wrap items-center justify-between gap-2 px-1 text-[11px] text-muted-foreground">
        <span>
          {points.length} positions · x ∈ [{formatNumber(minX, 1)}, {formatNumber(maxX, 1)}] · y ∈ [{formatNumber(minY, 1)},{" "}
          {formatNumber(maxY, 1)}] px
        </span>
        <span>Green = start, orange = end.</span>
      </div>
    </div>
  );
}
