"use client";

import * as React from "react";
import { AlertTriangle, Check, Copy, Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { copyToClipboard, prettyJson } from "@/lib/utils";

/**
 * Hard cap on how much JSON is painted into the DOM.
 *
 * A result envelope with tens of thousands of observations serialises to
 * megabytes of text; feeding that to a single <pre> can lock the tab for
 * seconds. The full payload stays available through Copy and Download.
 */
const MAX_RENDER_CHARS = 400_000;

export function JsonBlock({
  value,
  maxHeight = "28rem",
  filename = "lenslab-response.json",
  actions = true,
}: {
  value: unknown;
  maxHeight?: string;
  filename?: string;
  actions?: boolean;
}) {
  const [copyState, setCopyState] = React.useState<"idle" | "copied" | "failed">("idle");
  const text = React.useMemo(() => (typeof value === "string" ? value : prettyJson(value)), [value]);
  const truncated = text.length > MAX_RENDER_CHARS;
  const shown = React.useMemo(() => (truncated ? text.slice(0, MAX_RENDER_CHARS) : text), [text, truncated]);

  const copy = async () => {
    const ok = await copyToClipboard(text);
    setCopyState(ok ? "copied" : "failed");
    window.setTimeout(() => setCopyState("idle"), 2000);
  };

  const download = () => {
    const blob = new Blob([text], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = filename;
    anchor.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="relative overflow-hidden rounded-lg border bg-background/70">
      {actions ? (
        <div className="absolute top-2 right-2 z-10 flex gap-1">
          <Button variant="outline" size="icon" className="size-7" onClick={copy} aria-label="Copy JSON">
            {copyState === "copied" ? (
              <Check className="size-3.5 text-success" />
            ) : copyState === "failed" ? (
              <AlertTriangle className="size-3.5 text-warning" />
            ) : (
              <Copy className="size-3.5" />
            )}
          </Button>
          <Button variant="outline" size="icon" className="size-7" onClick={download} aria-label="Download JSON">
            <Download className="size-3.5" />
          </Button>
        </div>
      ) : null}
      {copyState === "failed" ? (
        <div className="border-b border-warning/30 bg-warning/10 px-4 py-1.5 pr-24 text-[11px] text-warning">
          Copy was blocked by the browser — use Download instead.
        </div>
      ) : null}
      {truncated ? (
        <div className="border-b border-border bg-muted px-4 py-1.5 pr-24 text-[11px] text-muted-foreground">
          Showing the first {Math.round(MAX_RENDER_CHARS / 1000)} KB of{" "}
          {Math.round(text.length / 1000)} KB to keep the page responsive. Copy and Download still give the full payload.
        </div>
      ) : null}
      <pre
        className="scrollbar-thin overflow-auto p-4 font-mono text-xs leading-relaxed text-muted-foreground"
        style={{ maxHeight, paddingRight: actions ? "5rem" : undefined }}
      >
        {shown}
      </pre>
    </div>
  );
}
