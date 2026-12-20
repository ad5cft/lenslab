"use client";

import * as React from "react";
import { Check, Copy, Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { prettyJson } from "@/lib/utils";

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
  const [copied, setCopied] = React.useState(false);
  const text = typeof value === "string" ? value : prettyJson(value);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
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
            {copied ? <Check className="size-3.5 text-emerald-400" /> : <Copy className="size-3.5" />}
          </Button>
          <Button variant="outline" size="icon" className="size-7" onClick={download} aria-label="Download JSON">
            <Download className="size-3.5" />
          </Button>
        </div>
      ) : null}
      <pre
        className="scrollbar-thin overflow-auto p-4 pr-20 font-mono text-xs leading-relaxed text-muted-foreground"
        style={{ maxHeight }}
      >
        {text}
      </pre>
    </div>
  );
}
