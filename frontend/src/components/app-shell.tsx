"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  Boxes,
  BrainCircuit,
  Film,
  FlaskConical,
  Gauge,
  Layers,
  Menu,
  Settings2,
  Video,
  Wrench,
  X,
} from "lucide-react";
import { api, getApiBase, getApiKey, setApiBase, setApiKey } from "@/lib/api";
import type { HealthResponse } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const NAV_GROUPS: Array<{
  label: string;
  items: Array<{
    href: string;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
  }>;
}> = [
  {
    label: "Lab",
    items: [
      { href: "/lab", label: "Video Lab", icon: Film },
      { href: "/domains", label: "Domains", icon: FlaskConical },
      { href: "/media", label: "Media", icon: Video },
      { href: "/worlds", label: "Worlds", icon: Boxes },
      { href: "/knowledge", label: "Knowledge", icon: Layers },
    ],
  },
  {
    label: "Systems",
    items: [
      { href: "/overview", label: "API overview", icon: Gauge },
      { href: "/analysis", label: "Analysis", icon: Activity },
      { href: "/tools", label: "Tools", icon: Wrench },
    ],
  },
];

const DEFAULT_API_BASE = process.env.NEXT_PUBLIC_LENSLAB_API_URL || "http://localhost:8000";

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [health, setHealth] = React.useState<HealthResponse | null>(null);
  const [healthStatus, setHealthStatus] = React.useState<"checking" | "online" | "offline">("checking");
  const [settingsOpen, setSettingsOpen] = React.useState(false);
  const [baseInput, setBaseInput] = React.useState("");
  const [keyInput, setKeyInput] = React.useState("");
  const [baseLabel, setBaseLabel] = React.useState(DEFAULT_API_BASE);
  const [mobileOpen, setMobileOpen] = React.useState(false);

  React.useEffect(() => {
    setBaseInput(getApiBase());
    setKeyInput(getApiKey());
    setBaseLabel(getApiBase());
  }, []);

  const refreshHealth = React.useCallback(async () => {
    try {
      const response = await api<HealthResponse>("/health");
      setHealth(response);
      setHealthStatus("online");
    } catch {
      setHealth(null);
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

  const isActive = (href: string) => {
    if (href === "/lab") return pathname === "/" || pathname === "/lab";
    return pathname === href || pathname.startsWith(`${href}/`);
  };

  return (
    <div className="flex min-h-screen">
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex w-56 flex-col border-r border-border/70 bg-card/60 backdrop-blur-xl transition-transform lg:static lg:translate-x-0",
          mobileOpen ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <div className="flex items-center gap-2.5 px-4 py-5">
          <Link href="/" className="flex items-center gap-2.5" onClick={() => setMobileOpen(false)}>
            <div className="flex size-8 items-center justify-center rounded-lg bg-primary/15 text-primary ring-1 ring-primary/25">
              <BrainCircuit className="size-4.5" />
            </div>
            <div className="leading-none">
              <div className="text-sm font-semibold tracking-tight">LensLab</div>
              <div className="mt-1 text-[10px] tracking-wide text-muted-foreground">observation studio</div>
            </div>
          </Link>
        </div>

        <nav className="flex-1 overflow-y-auto px-2.5 pb-4">
          {NAV_GROUPS.map((group) => (
            <div key={group.label} className="mb-5">
              <div className="px-2 pb-1.5 text-[9px] font-semibold uppercase tracking-[0.16em] text-muted-foreground/70">
                {group.label}
              </div>
              <div className="flex flex-col gap-0.5">
                {group.items.map((item) => {
                  const active = isActive(item.href);
                  const Icon = item.icon;
                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                      onClick={() => setMobileOpen(false)}
                      className={cn(
                        "flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] transition-colors",
                        active
                          ? "bg-primary/12 text-foreground ring-1 ring-primary/20"
                          : "text-muted-foreground hover:bg-background/40 hover:text-foreground",
                      )}
                    >
                      <Icon className={cn("size-4 shrink-0", active && "text-primary")} />
                      {item.label}
                    </Link>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        <div className="border-t border-border/70 p-2.5">
          <div className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5">
            <div className="flex min-w-0 items-center gap-2 text-[11px]">
              <span
                className={cn(
                  "size-1.5 shrink-0 rounded-full",
                  healthStatus === "online" && "bg-emerald-400 shadow-[0_0_8px] shadow-emerald-400/70",
                  healthStatus === "checking" && "animate-pulse bg-amber-400",
                  healthStatus === "offline" && "bg-destructive",
                )}
              />
              <span className="truncate text-muted-foreground">
                {healthStatus === "online"
                  ? `API · ${health?.kernel_backend ?? "ready"}`
                  : healthStatus === "checking"
                    ? "Checking API"
                    : "API offline"}
              </span>
            </div>
            <button
              type="button"
              onClick={() => setSettingsOpen((open) => !open)}
              className="flex size-7 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-background/60 hover:text-foreground"
              aria-label="Connection settings"
            >
              <Settings2 className="size-3.5" />
            </button>
          </div>

          {settingsOpen ? (
            <div className="mt-2 space-y-3 rounded-lg border bg-background/90 p-3">
              <div className="space-y-1">
                <Label htmlFor="api-base" className="text-[10px]">
                  API base
                </Label>
                <Input
                  id="api-base"
                  value={baseInput}
                  onChange={(event) => setBaseInput(event.target.value)}
                  placeholder="http://localhost:8000"
                  className="h-7 font-mono text-[11px]"
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="api-key" className="text-[10px]">
                  API key
                </Label>
                <Input
                  id="api-key"
                  type="password"
                  value={keyInput}
                  onChange={(event) => setKeyInput(event.target.value)}
                  placeholder="optional"
                  className="h-7 font-mono text-[11px]"
                />
              </div>
              <Button size="sm" className="h-7 w-full text-xs" onClick={applySettings}>
                Apply
              </Button>
              <div className="truncate font-mono text-[9px] text-muted-foreground" title={baseLabel}>
                {baseLabel}
              </div>
            </div>
          ) : null}
        </div>
      </aside>

      {mobileOpen ? (
        <div className="fixed inset-0 z-30 bg-black/50 lg:hidden" onClick={() => setMobileOpen(false)} />
      ) : null}

      <div className="flex min-h-screen min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-2 border-b border-border/60 px-4 py-2.5 lg:hidden">
          <Button variant="ghost" size="icon" onClick={() => setMobileOpen(true)} aria-label="Open navigation">
            {mobileOpen ? <X className="size-5" /> : <Menu className="size-5" />}
          </Button>
          <span className="text-sm font-semibold">LensLab</span>
        </header>
        <main className="min-h-0 flex-1">
          <div className="mx-auto w-full max-w-[1400px] px-4 py-5 sm:px-6 lg:px-8">{children}</div>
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
    <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div className="flex items-start gap-2.5">
        {Icon ? (
          <div className="mt-0.5 flex size-8 items-center justify-center rounded-lg bg-primary/10 text-primary ring-1 ring-primary/20">
            <Icon className="size-4" />
          </div>
        ) : null}
        <div>
          <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
          {description ? (
            <p className="mt-1 max-w-3xl text-xs leading-relaxed text-muted-foreground">{description}</p>
          ) : null}
        </div>
      </div>
      {children ? <div className="flex flex-wrap items-center gap-2">{children}</div> : null}
    </div>
  );
}

export { Layers };
