"use client";

import * as React from "react";
import { AlertTriangle, Check, Terminal } from "lucide-react";
import { Button } from "@/components/ui/button";
import { buildCurl } from "@/lib/api";
import { cn, copyToClipboard } from "@/lib/utils";

/**
 * Copies the API request behind a form as a ready-to-run cURL command.
 *
 * `body` is used verbatim when given; otherwise `build()` is called at click
 * time so the command always reflects the current form state (and never has
 * to parse JSON on every render).
 */
export function CopyRequestButton({
  path,
  method,
  query,
  body,
  build,
  label = "Copy as cURL",
  className,
  disabled,
}: {
  path: string;
  method?: string;
  query?: Record<string, string | number | boolean | null | undefined>;
  body?: unknown;
  build?: () => unknown;
  label?: string;
  className?: string;
  disabled?: boolean;
}) {
  const [state, setState] = React.useState<"idle" | "copied" | "failed">("idle");

  const onClick = async () => {
    let payload: unknown;
    if (build) {
      try {
        payload = build();
      } catch {
        payload = undefined;
      }
    } else {
      payload = body;
    }
    const ok = await copyToClipboard(buildCurl(path, { method, query, body: payload }));
    setState(ok ? "copied" : "failed");
    window.setTimeout(() => setState("idle"), 2000);
  };

  return (
    <Button variant="outline" size="sm" className={cn("gap-1.5", className)} onClick={() => void onClick()} disabled={disabled}>
      {state === "copied" ? (
        <Check className="size-3.5 text-success" />
      ) : state === "failed" ? (
        <AlertTriangle className="size-3.5 text-warning" />
      ) : (
        <Terminal className="size-3.5" />
      )}
      {state === "copied" ? "Copied" : state === "failed" ? "Copy failed" : label}
    </Button>
  );
}
