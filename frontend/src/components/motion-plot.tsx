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

export interface PlotMarker {
  x: number;
  label?: string;
}

function computeBounds(all: SeriesPoint[]) {
  let xMin = Infinity;
  let xMax = -Infinity;
  let yMin = Infinity;
  let yMax = -Infinity;
  for (let i = 0; i < all.length; i++) {
    const p = all[i];
    if (p.x < xMin) xMin = p.x;
    if (p.x > xMax) xMax = p.x;
    if (p.y < yMin) yMin = p.y;
    if (p.y > yMax) yMax = p.y;
  }
  if (xMax === xMin) {
    xMin -= 1;
    xMax += 1;
  }
  if (yMax === yMin) {
    yMin -= 1;
    yMax += 1;
  }
  const xPad = (xMax - xMin) * 0.03;
  const yPad = (yMax - yMin) * 0.1;
  xMin -= xPad;
  xMax += xPad;
  yMin -= yPad;
  yMax += yPad;
  if (yMin > 0 && yMin < (yMax - yMin) * 0.65) yMin = 0;
  if (yMax < 0 && Math.abs(yMax) < (yMax - yMin) * 0.35) yMax = 0;
  return { xMin, xMax, yMin, yMax };
}

/**
 * Dependency-free multi-series SVG line chart with memoized geometry
 * and an optional click-to-seek + hover crosshair readout.
 */
export function MotionPlot({
  series,
  xLabel,
  yLabel,
  height = 250,
  markers,
  emptyText = "No data yet.",
  onSeek,
}: {
  series: MotionSeries[];
  xLabel: string;
  yLabel: string;
  height?: number;
  markers?: PlotMarker[];
  emptyText?: string;
  onSeek?: (x: number) => void;
}) {
  const [hoverX, setHoverX] = React.useState<number | null>(null);

  const width = 760;
  const pad = { top: 16, right: 18, bottom: 38, left: 60 };

  const layout = React.useMemo(() => {
    const usable = series.filter((entry) => entry.points.length >= 2);
    const all = usable.flatMap((entry) => entry.points);
    if (all.length < 2) return null;

    const { xMin, xMax, yMin, yMax } = computeBounds(all);
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;
    const sx = (v: number) => pad.left + ((v - xMin) / (xMax - xMin)) * plotW;
    const sy = (v: number) => height - pad.bottom - ((v - yMin) / (yMax - yMin)) * plotH;

    const xTicks = Array.from({ length: 5 }, (_, i) => xMin + ((xMax - xMin) * i) / 4);
    const yTicks = Array.from({ length: 4 }, (_, i) => yMin + ((yMax - yMin) * i) / 3);
    const paths = usable.map((entry) => {
      const stride = Math.max(1, Math.ceil(entry.points.length / 360));
      const segments: string[] = [];
      for (let i = 0; i < entry.points.length; i += stride) {
        const p = entry.points[i];
        segments.push(`${segments.length === 0 ? "M" : "L"}${sx(p.x).toFixed(2)},${sy(p.y).toFixed(2)}`);
      }
      const last = entry.points[entry.points.length - 1];
      if ((entry.points.length - 1) % stride !== 0) {
        segments.push(`L${sx(last.x).toFixed(2)},${sy(last.y).toFixed(2)}`);
      }
      return { name: entry.name, color: entry.color, d: segments.join(" ") };
    });

    const activeMarkers = (markers ?? []).filter(
      (marker) => Number.isFinite(marker.x) && marker.x >= xMin && marker.x <= xMax,
    );

    return { usable, paths, xMin, xMax, yMin, yMax, sx, sy, xTicks, yTicks, activeMarkers };
  }, [series, markers, height, pad.left, pad.right, pad.top, pad.bottom]);

  if (!layout) {
    return (
      <div
        className="flex items-center justify-center rounded-md border border-dashed border-border px-4 text-xs text-muted-foreground"
        style={{ height }}
      >
        {emptyText}
      </div>
    );
  }

  const { usable, paths, xMin, xMax, yMin, yMax, sx, sy, xTicks, yTicks, activeMarkers } = layout;

  const clientToDataX = (event: React.MouseEvent<SVGSVGElement>): number | null => {
    const bounds = event.currentTarget.getBoundingClientRect();
    if (bounds.width <= 0) return null;
    const localX = ((event.clientX - bounds.left) / bounds.width) * width;
    const fraction = (localX - pad.left) / (width - pad.left - pad.right);
    if (fraction < 0 || fraction > 1) return null;
    return xMin + fraction * (xMax - xMin);
  };

  return (
    <div className="rounded-md border border-border bg-background p-3">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className={onSeek ? "h-auto w-full cursor-crosshair select-none" : "h-auto w-full select-none"}
        role="img"
        aria-label={`${yLabel} against ${xLabel}`}
        onClick={(event) => {
          if (!onSeek) return;
          const xVal = clientToDataX(event);
          if (xVal !== null) onSeek(xVal);
        }}
        onMouseMove={(event) => {
          setHoverX(clientToDataX(event));
        }}
        onMouseLeave={() => setHoverX(null)}
      >
        {activeMarkers.map((marker, index) => (
          <g key={`marker-${index}`}>
            <line
              x1={sx(marker.x)}
              x2={sx(marker.x)}
              y1={pad.top}
              y2={height - pad.bottom}
              stroke="var(--signal)"
              strokeWidth={1}
              strokeDasharray="3 3"
              opacity={0.7}
            />
            {marker.label ? (
              <text
                x={sx(marker.x)}
                y={pad.top + 10}
                fontSize={9}
                fill="var(--signal)"
                textAnchor="middle"
              >
                {marker.label}
              </text>
            ) : null}
          </g>
        ))}

        {yTicks.map((tick, i) => (
          <g key={`y${i}`}>
            <line
              x1={pad.left}
              x2={width - pad.right}
              y1={sy(tick)}
              y2={sy(tick)}
              stroke="currentColor"
              opacity={0.07}
            />
            <text
              x={pad.left - 8}
              y={sy(tick) + 3}
              fontSize={10}
              fill="currentColor"
              opacity={0.55}
              textAnchor="end"
              fontFamily="var(--font-mono)"
            >
              {formatNumber(tick, 2)}
            </text>
          </g>
        ))}

        {xTicks.map((tick, i) => (
          <g key={`x${i}`}>
            <line
              x1={sx(tick)}
              x2={sx(tick)}
              y1={pad.top}
              y2={height - pad.bottom}
              stroke="currentColor"
              opacity={0.05}
            />
            <text
              x={sx(tick)}
              y={height - pad.bottom + 15}
              fontSize={10}
              fill="currentColor"
              opacity={0.55}
              textAnchor="middle"
              fontFamily="var(--font-mono)"
            >
              {formatNumber(tick, 2)}
            </text>
          </g>
        ))}

        {/* Crisp axis frame */}
        <line x1={pad.left} x2={pad.left} y1={pad.top} y2={height - pad.bottom} stroke="currentColor" opacity={0.22} />
        <line
          x1={pad.left}
          x2={width - pad.right}
          y1={height - pad.bottom}
          y2={height - pad.bottom}
          stroke="currentColor"
          opacity={0.22}
        />

        {yMin < 0 && yMax > 0 ? (
          <line
            x1={pad.left}
            x2={width - pad.right}
            y1={sy(0)}
            y2={sy(0)}
            stroke="currentColor"
            opacity={0.28}
            strokeDasharray="4 3"
          />
        ) : null}

        {paths.map((entry) => (
          <path
            key={entry.name}
            d={entry.d}
            fill="none"
            stroke={entry.color}
            strokeWidth={1.85}
            strokeLinejoin="round"
            strokeLinecap="round"
          />
        ))}

        {hoverX !== null ? (
          <line
            x1={sx(hoverX)}
            x2={sx(hoverX)}
            y1={pad.top}
            y2={height - pad.bottom}
            stroke="currentColor"
            strokeWidth={1}
            opacity={0.35}
          />
        ) : null}

        <text x={width / 2} y={height - 6} fontSize={10} fill="currentColor" opacity={0.55} textAnchor="middle">
          {xLabel}
        </text>
        <text
          x={13}
          y={height / 2}
          fontSize={10}
          fill="currentColor"
          opacity={0.55}
          textAnchor="middle"
          transform={`rotate(-90 13 ${height / 2})`}
        >
          {yLabel}
        </text>
      </svg>

      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 px-1 text-[11px] text-muted-foreground">
        <div className="flex flex-wrap items-center gap-3">
          {usable.length > 1
            ? usable.map((entry) => (
                <span key={entry.name} className="inline-flex items-center gap-1.5">
                  <span className="inline-block h-0.5 w-3.5" style={{ background: entry.color }} />
                  {entry.name}
                </span>
              ))
            : null}
        </div>
        <div className="font-mono text-[11px] tabular-nums">
          {hoverX !== null ? `x = ${formatNumber(hoverX, 3)}` : onSeek ? "Click plot to seek" : ""}
        </div>
      </div>
    </div>
  );
}

/**
 * The path an object drew, in the video's pixel frame.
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
      <div className="flex h-56 items-center justify-center rounded-md border border-dashed border-border px-4 text-center text-xs text-muted-foreground">
        No path yet.
      </div>
    );
  }
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (let i = 0; i < points.length; i++) {
    if (points[i].x > maxX) maxX = points[i].x;
    if (points[i].y > maxY) maxY = points[i].y;
  }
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
    <div className="rounded-md border border-border bg-background p-3">
      <svg viewBox={`0 0 ${boxW} ${boxH}`} className="h-auto w-full" role="img" aria-label={`${label} path`}>
        <rect x={sx(0)} y={sy(0)} width={frameW * scale} height={frameH * scale} fill="currentColor" opacity={0.04} rx={4} />
        <path d={path} fill="none" stroke="var(--signal)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
        <circle cx={sx(first.x)} cy={sy(first.y)} r={4.5} fill="var(--success)" />
        <circle cx={sx(last.x)} cy={sy(last.y)} r={4.5} fill="var(--destructive)" />
      </svg>
    </div>
  );
}
