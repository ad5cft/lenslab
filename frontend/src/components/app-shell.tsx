"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  AudioWaveform,
  Boxes,
  BrainCircuit,
  ChevronRight,
  Film,
  FlaskConical,
  Gauge,
  GitBranch,
  Layers,
  Settings2,
  SlidersHorizontal,
  Video,
  Wrench,
} from "lucide-react";
import { api, getApiBase, getApiKey, setApiBase, setApiKey } from "@/lib/api";
import type { HealthResponse } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const NAV_GROUPS: Array<{
  label: string;
  items: Array<{
    href: string;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
    hint: string;
    badge?: string;
  }>;
}> = [
  {
    label: "Observe",
    items: [
      {
        href: "/lab",
        label: "Video Lab",
        icon: Film,
        hint: "Upload a video → pick an object → see the science",
        badge: "start here",
      },
      { href: "/", label: "Overview", icon: Gauge, hint: "Health, readiness, metrics" },
      { href: "/analysis", label: "Analysis", icon: Activity, hint: "CSV, observations, video, jobs" },
      { href: "/media", label: "Media & channels", icon: Video, hint: "Videos, audio, alignment, fusion" },
    ],
  },
  {
    label: "Science",
    items: [
      { href: "/domains", label: "Domains", icon: FlaskConical, hint: "Seven scientific modules" },
      { href: "/tools", label: "Analysis tools", icon: Wrench, hint: "Models, uncertainty, experiments" },
    ],
  },
  {
    label: "World state",
    items: [
      { href: "/worlds", label: "Worlds", icon: Boxes, hint: "Revisions, entities, corrections" },
    ],
  },
];

const DEFAULT_API_BASE = process.env.NEXT_PUBLIC_LENSLAB_API_URL || "http://localhost:8000";

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [health, setHealth] = React.useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = React.useState<string | null>(null);
  const [settingsOpen, setSettingsOpen] = React.useState(false);
  const [baseInput, setBaseInput] = React.useState("");
  const [keyInput, setKeyInput] = React.useState("");
  // Mirrors the stored API base for display. It is populated in an effect so
  // server and client render the same markup on first paint (reading
  // localStorage during render causes a hydration mismatch).
  const [baseLabel, setBaseLabel] = React.useState(DEFAULT_API_BASE);
  const [mobileOpen, setMobileOpen] = React.useState(false);
  // Three states, not two: before the first probe returns we are neither
  // online nor unreachable, and claiming "unreachable" on first paint is a
  // false alarm for anyone with a healthy API.
  const [healthStatus, setHealthStatus] = React.useState<"checking" | "online" | "offline">("checking");

  React.useEffect(() => {
    setBaseInput(getApiBase());
    setKeyInput(getApiKey());
    setBaseLabel(getApiBase());
  }, []);

  const refreshHealth = React.useCallback(async () => {
    try {
      const response = await api<HealthResponse>("/health");
      setHealth(response);
      setHealthError(null);
      setHealthStatus("online");
    } catch (error) {
      setHealth(null);
      setHealthError(error instanceof Error ? error.message : String(error));
      setHealthStatus("offline");
    }
  }, []);

  React.useEffect(() => {
    void refreshHealth();
    const timer = window.setInterval(() => void refreshHealth(), 15000);
    return () => window.clearInterval(timer);
  }, [refreshHealth]);

  const applySettings = () => {
    setApiBase(baseInput);
    setApiKey(keyInput);
    const nextBase = getApiBase();
    setBaseInput(nextBase);
    setBaseLabel(nextBase);
    setSettingsOpen(false);
    void refreshHealth();
  };

  const online = healthStatus === "online";

  return (
    <div className="flex min-h-screen">
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r bg-card/85 backdrop-blur-xl transition-transform lg:static lg:translate-x-0",
          mobileOpen ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <div className="flex items-center gap-3 px-5 py-5">
          <div className="flex size-9 items-center justify-center rounded-lg bg-primary/15 text-primary ring-1 ring-primary/30">
            <BrainCircuit className="size-5" />
          </div>
          <div className="leading-tight">
            <div className="text-sm font-semibold tracking-tight">LensLab</div>
            <div className="text-[11px] text-muted-foreground">observation console</div>
          </div>
        </div>

        <nav className="flex-1 overflow-y-auto px-3 pb-4 scrollbar-thin">
          {NAV_GROUPS.map((group) => (
            <div key={group.label} className="mb-5">
              <div className="px-2 pb-2 text-[10px] font-semibold tracking-[0.14em] text-muted-foreground uppercase">
                {group.label}
              </div>
              <div className="flex flex-col gap-0.5">
                {group.items.map((item) => {
                  const active =
                    item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
                  const Icon = item.icon;
                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                      onClick={() => setMobileOpen(false)}
                      className={cn(
                        "group flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm transition-colors",
                        active
                          ? "bg-primary/12 text-foreground ring-1 ring-primary/25"
                          : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
                      )}
                    >
                      <Icon className={cn("size-4 shrink-0", active && "text-primary")} />
                      <span className="flex-1 truncate">{item.label}</span>
                      {item.badge ? (
                        <span className="shrink-0 rounded-full bg-primary/20 px-1.5 py-0.5 text-[9px] font-semibold tracking-wide text-primary uppercase">
                          {item.badge}
                        </span>
                      ) : null}
                      <ChevronRight
                        className={cn(
                          "size-3.5 opacity-0 transition-opacity",
                          active && "opacity-60",
                          "group-hover:opacity-50",
                        )}
                      />
                    </Link>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        <div className="border-t p-3">
          <div className="mb-2 flex items-center justify-between rounded-lg border bg-background/60 px-3 py-2">
            <div className="flex items-center gap-2">
              <span
                className={cn(
                  "size-2 rounded-full",
                  healthStatus === "online" && "bg-emerald-400 shadow-[0_0_8px] shadow-emerald-400/70",
                  healthStatus === "checking" && "animate-pulse bg-amber-400",
                  healthStatus === "offline" && "bg-destructive",
                )}
              />
              <div className="text-xs">
                <div className="font-medium">
                  {healthStatus === "online"
                    ? "API online"
                    : healthStatus === "checking"
                      ? "Checking API…"
                      : "API unreachable"}
                </div>
                <div className="text-[10px] text-muted-foreground">
                  {health
                    ? `v${health.version} · ${health.kernel_backend}`
                    : healthStatus === "checking"
                      ? "one moment"
                      : "start lenslab-api"}
                </div>
              </div>
            </div>
          </div>
          <Button
            variant="outline"
            size="sm"
            className="w-full justify-start"
            onClick={() => setSettingsOpen((open) => !open)}
          >
            <Settings2 className="size-4" />
            Connection settings
          </Button>
          {settingsOpen && (
            <div className="mt-2 space-y-3 rounded-lg border bg-background/80 p-3">
              <div className="space-y-1.5">
                <Label htmlFor="api-base" className="text-xs">
                  API base URL
                </Label>
                <Input
                  id="api-base"
                  value={baseInput}
                  onChange={(event) => setBaseInput(event.target.value)}
                  placeholder="http://localhost:8000"
                  className="h-8 font-mono text-xs"
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="api-key" className="text-xs">
                  X-API-Key (optional)
                </Label>
                <Input
                  id="api-key"
                  type="password"
                  value={keyInput}
                  onChange={(event) => setKeyInput(event.target.value)}
                  placeholder="not configured"
                  className="h-8 font-mono text-xs"
                />
              </div>
              <Button size="sm" className="w-full" onClick={applySettings}>
                Apply & reconnect
              </Button>
            </div>
          )}
          <div className="mt-2 flex items-center justify-between px-1 text-[10px] text-muted-foreground">
            <span className="truncate" title={baseLabel}>{baseLabel}</span>
            {health?.schema_version ? <Badge variant="muted">schema v{health.schema_version}</Badge> : null}
          </div>
        </div>
      </aside>

      {mobileOpen && (
        <button
          aria-label="Close navigation"
          className="fixed inset-0 z-30 bg-black/50 lg:hidden"
          onClick={() => setMobileOpen(false)}
        />
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 flex h-14 items-center gap-3 border-b bg-background/80 px-4 backdrop-blur lg:hidden">
          <Button variant="ghost" size="icon" onClick={() => setMobileOpen(true)} aria-label="Open navigation">
            <Layers className="size-5" />
          </Button>
          <span className="font-semibold">LensLab</span>
          <span className="ml-auto flex items-center gap-2 text-xs text-muted-foreground">
            <AudioWaveform className="size-4" />
            {online ? health?.kernel_backend : "offline"}
          </span>
        </header>
        <main className="lab-grid min-h-0 flex-1">
          <div className="mx-auto w-full max-w-[1500px] px-4 py-6 sm:px-6 lg:px-8">{children}</div>
        </main>
      </div>
    </div>
  );
}

export function PageHeader({
  title,
  description,
  icon: Icon,
  children,
}: {
  title: string;
  description?: string;
  icon?: React.ComponentType<{ className?: string }>;
  children?: React.ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div className="flex items-start gap-3">
        {Icon ? (
          <div className="mt-0.5 flex size-9 items-center justify-center rounded-lg bg-primary/10 text-primary ring-1 ring-primary/20">
            <Icon className="size-4.5" />
          </div>
        ) : null}
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
          {description ? <p className="mt-1 max-w-3xl text-sm text-muted-foreground">{description}</p> : null}
        </div>
      </div>
      {children ? <div className="flex flex-wrap items-center gap-2">{children}</div> : null}
    </div>
  );
}

export { SlidersHorizontal, GitBranch };
