"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  Boxes,
  Film,
  FlaskConical,
  Gauge,
  Layers,
  Menu,
  Moon,
  Settings2,
  Sun,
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
    hint?: string;
    icon: React.ComponentType<{ className?: string }>;
  }>;
}> = [
  {
    label: "Workspace",
    items: [
      { href: "/lab",      label: "Video Lab",  hint: "Measure motion, growth, colour, particles", icon: Film },
      { href: "/domains",  label: "Domains",    hint: "Fit models to lab data in seven sciences",  icon: FlaskConical },
      { href: "/media",    label: "Media",      hint: "Uploaded videos and audio",                 icon: Video },
      { href: "/worlds",   label: "Worlds",     hint: "Stored results and revision history",       icon: Boxes },
      { href: "/analysis", label: "Analyses",   hint: "Run analyses and video pipelines",          icon: Activity },
      { href: "/tools",    label: "Tools",      hint: "Model comparison, uncertainty, planning",   icon: Wrench },
    ],
  },
  {
    label: "System",
    items: [
      { href: "/overview", label: "Overview",   hint: "Backend status, tour, API reference",       icon: Gauge },
    ],
  },
];

const DEFAULT_API_BASE = process.env.NEXT_PUBLIC_LENSLAB_API_URL || "http://localhost:8000";
const THEME_KEY = "lenslab.theme";

/** Geometric optical reticle mark. */
function LensLabMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} fill="none" aria-hidden="true">
      <rect x="2.5" y="2.5" width="19" height="19" rx="3.5" stroke="currentColor" strokeWidth="1.4" opacity="0.4" />
      <circle cx="12" cy="12" r="5.25" stroke="currentColor" strokeWidth="1.6" />
      <line x1="12" y1="3.5" x2="12" y2="6.75" stroke="currentColor" strokeWidth="1.5" />
      <line x1="12" y1="17.25" x2="12" y2="20.5" stroke="currentColor" strokeWidth="1.5" />
      <line x1="3.5" y1="12" x2="6.75" y2="12" stroke="currentColor" strokeWidth="1.5" />
      <line x1="17.25" y1="12" x2="20.5" y2="12" stroke="currentColor" strokeWidth="1.5" />
      <circle cx="12" cy="12" r="1.5" fill="var(--signal)" />
    </svg>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [health, setHealth] = React.useState<HealthResponse | null>(null);
  const [healthStatus, setHealthStatus] = React.useState<"checking" | "online" | "offline">("checking");
  const [settingsOpen, setSettingsOpen] = React.useState(false);
  const [baseInput, setBaseInput] = React.useState("");
  const [keyInput, setKeyInput] = React.useState("");
  const [baseLabel, setBaseLabel] = React.useState(DEFAULT_API_BASE);
  const [mobileOpen, setMobileOpen] = React.useState(false);
  const [theme, setTheme] = React.useState<"dark" | "light">("dark");

  React.useEffect(() => {
    setBaseInput(getApiBase());
    setKeyInput(getApiKey());
    setBaseLabel(getApiBase());
    const saved = window.localStorage.getItem(THEME_KEY);
    const next = saved === "light" ? "light" : "dark";
    setTheme(next);
    document.documentElement.classList.toggle("dark", next === "dark");
  }, []);

  const toggleTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    window.localStorage.setItem(THEME_KEY, next);
    document.documentElement.classList.toggle("dark", next === "dark");
  };

  const refreshHealth = React.useCallback(async () => {
    if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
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
    const timer = window.setInterval(() => void refreshHealth(), 30000);
    const onVisibility = () => {
      if (document.visibilityState === "visible") void refreshHealth();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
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
    <div className="flex min-h-screen bg-background text-foreground">
      {/* ── Sidebar ───────────────────────────────────────── */}
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex w-58 shrink-0 flex-col border-r border-border bg-card/95 backdrop-blur-sm transition-transform duration-300 lg:sticky lg:top-0 lg:h-screen lg:translate-x-0",
          mobileOpen ? "translate-x-0 shadow-2xl" : "-translate-x-full",
        )}
        style={{ width: "14.5rem" }}
      >
        {/* Logo */}
        <div className="flex h-14 items-center justify-between border-b border-border px-4">
          <Link
            href="/"
            className="flex items-center gap-2.5 group"
            onClick={() => setMobileOpen(false)}
          >
            <LensLabMark className="size-6 text-foreground transition-transform duration-500 group-hover:rotate-12 animate-float" />
            <div className="leading-none">
              <div className="text-[13px] font-semibold tracking-tight">LensLab</div>
              <div className="mt-0.5 text-[10px] text-muted-foreground">Measure video &amp; lab data</div>
            </div>
          </Link>
          <button
            type="button"
            onClick={toggleTheme}
            className="flex size-7 items-center justify-center rounded-lg text-muted-foreground transition-all duration-200 hover:bg-accent hover:text-foreground hover:scale-110"
            aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
          >
            {theme === "dark" ? <Sun className="size-3.5" /> : <Moon className="size-3.5" />}
          </button>
        </div>

        {/* Nav */}
        <nav className="flex-1 overflow-y-auto scrollbar-thin px-2 py-4">
          {NAV_GROUPS.map((group, gi) => (
            <div key={group.label} className={cn("mb-5", gi > 0 && "border-t border-border/50 pt-4")}>
              <div className="px-2.5 pb-2 text-[10px] font-semibold uppercase tracking-[0.14em] text-muted-foreground/70">
                {group.label}
              </div>
              <div className="flex flex-col gap-0.5">
                {group.items.map((item, idx) => {
                  const active = isActive(item.href);
                  const Icon = item.icon;
                  return (
                    <Link
                      key={item.href}
                      href={item.href}
                      onClick={() => setMobileOpen(false)}
                      style={{ animationDelay: `${(gi * 6 + idx) * 40}ms` }}
                      className={cn(
                        "relative flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium",
                        "transition-all duration-200 group animate-slide-in-left",
                        active
                          ? "bg-accent text-foreground shadow-sm"
                          : "text-muted-foreground hover:bg-accent/60 hover:text-foreground",
                      )}
                    >
                      {/* active indicator */}
                      <span
                        className={cn(
                          "absolute inset-y-2 left-0 w-0.5 rounded-full bg-signal transition-all duration-300",
                          active ? "opacity-100 scale-y-100" : "opacity-0 scale-y-0",
                        )}
                      />
                      <Icon
                        className={cn(
                          "size-4 shrink-0 transition-all duration-200",
                          active ? "text-signal" : "opacity-60 group-hover:opacity-100",
                        )}
                      />
                      <span className="leading-tight min-w-0">
                        {item.label}
                        {item.hint ? (
                          <span className="block text-[10px] font-normal text-muted-foreground/70 truncate">
                            {item.hint}
                          </span>
                        ) : null}
                      </span>
                    </Link>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        {/* Footer / connection */}
        <div className="border-t border-border p-2.5">
          <div className="flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 hover:bg-accent/40 transition-colors duration-200">
            <div className="flex min-w-0 items-center gap-2 text-[11px]">
              <span
                className={cn(
                  "size-1.5 shrink-0 rounded-full",
                  healthStatus === "online"   && "bg-success status-pulse",
                  healthStatus === "checking" && "bg-warning animate-pulse",
                  healthStatus === "offline"  && "bg-destructive",
                )}
              />
              <span
                className="truncate text-muted-foreground"
                title={health?.kernel_backend ? `Backend: ${health.kernel_backend}` : undefined}
              >
                {healthStatus === "online" ? "Connected" : healthStatus === "checking" ? "Connecting…" : "Not connected"}
              </span>
            </div>
            <button
              type="button"
              onClick={() => setSettingsOpen((o) => !o)}
              className={cn(
                "flex size-7 shrink-0 items-center justify-center rounded-lg text-muted-foreground",
                "transition-all duration-200 hover:bg-accent hover:text-foreground",
                settingsOpen && "bg-accent text-foreground rotate-45",
              )}
              aria-label="Connection settings"
            >
              <Settings2 className="size-3.5 transition-transform duration-300" />
            </button>
          </div>

          {settingsOpen ? (
            <div className="mt-2 space-y-2.5 rounded-xl border border-border bg-background p-3 animate-scale-in">
              <div className="space-y-1">
                <Label htmlFor="api-base" className="font-mono text-[9px] uppercase tracking-wider text-muted-foreground">
                  API base
                </Label>
                <Input
                  id="api-base"
                  value={baseInput}
                  onChange={(e) => setBaseInput(e.target.value)}
                  placeholder="http://localhost:8000"
                  className="h-7 font-mono text-[11px]"
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="api-key" className="font-mono text-[9px] uppercase tracking-wider text-muted-foreground">
                  API key
                </Label>
                <Input
                  id="api-key"
                  type="password"
                  value={keyInput}
                  onChange={(e) => setKeyInput(e.target.value)}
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

      {/* Mobile overlay */}
      {mobileOpen ? (
        <div
          className="fixed inset-0 z-30 bg-black/60 backdrop-blur-sm lg:hidden animate-fade-in"
          onClick={() => setMobileOpen(false)}
        />
      ) : null}

      {/* ── Main content ─────────────────────────────────── */}
      <div className="flex min-h-screen min-w-0 flex-1 flex-col">
        {/* Mobile header */}
        <header className="flex h-12 items-center justify-between border-b border-border bg-card/80 backdrop-blur-sm px-3 lg:hidden">
          <div className="flex items-center gap-2">
            <Button variant="ghost" size="icon" className="size-8" onClick={() => setMobileOpen(true)} aria-label="Open navigation">
              {mobileOpen ? <X className="size-4" /> : <Menu className="size-4" />}
            </Button>
            <LensLabMark className="size-5 text-foreground" />
            <span className="text-sm font-semibold tracking-tight">LensLab</span>
          </div>
          <button
            type="button"
            onClick={toggleTheme}
            className="flex size-8 items-center justify-center rounded-lg text-muted-foreground hover:bg-accent hover:text-foreground transition-colors"
            aria-label="Toggle theme"
          >
            {theme === "dark" ? <Sun className="size-4" /> : <Moon className="size-4" />}
          </button>
        </header>

        {/* Page */}
        <main className="min-h-0 flex-1">
          <div className="mx-auto w-full max-w-[1440px] px-4 py-5 sm:px-6 lg:px-8 animate-fade-up">
            {children}
          </div>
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
    <div className="mb-6 flex flex-col gap-3 border-b border-border pb-5 sm:flex-row sm:items-end sm:justify-between animate-fade-up">
      <div className="flex items-start gap-3">
        {Icon ? (
          <div className="mt-0.5 flex size-9 shrink-0 items-center justify-center rounded-xl border border-border bg-accent text-muted-foreground shadow-sm">
            <Icon className="size-4" />
          </div>
        ) : null}
        <div>
          <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
          {description ? (
            <p className="mt-1 max-w-3xl text-sm leading-relaxed text-muted-foreground">{description}</p>
          ) : null}
        </div>
      </div>
      {children ? <div className="flex flex-wrap items-center gap-2">{children}</div> : null}
    </div>
  );
}

export { Layers };
