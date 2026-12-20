"use client";

import * as React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  ChevronDown,
  Code2,
  Compass,
  Film,
  History as HistoryIcon,
  Home,
  Menu,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Settings2,
  X,
} from "lucide-react";
import { api, getApiBase, getApiKey, setApiBase, setApiKey } from "@/lib/api";
import type { HealthResponse, SavedAnalysisSummary } from "@/lib/types";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const NAV: Array<{
  href: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  accent?: boolean;
}> = [
  { href: "/", label: "Home", icon: Home },
  { href: "/lab", label: "Analyze", icon: Film, accent: true },
  { href: "/history", label: "History", icon: HistoryIcon },
  { href: "/explore", label: "Explore", icon: Compass },
  { href: "/developers", label: "Developers", icon: Code2 },
];

const DEFAULT_API_BASE = process.env.NEXT_PUBLIC_LENSLAB_API_URL || "http://localhost:8000";

const MODE_TINT: Record<string, string> = {
  motion: "bg-sky-400",
  growth: "bg-emerald-400",
  color: "bg-violet-400",
  particles: "bg-amber-400",
  photometry: "bg-rose-400",
};

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [health, setHealth] = React.useState<HealthResponse | null>(null);
  const [healthStatus, setHealthStatus] = React.useState<"checking" | "online" | "offline">("checking");
  const [settingsOpen, setSettingsOpen] = React.useState(false);
  const [baseInput, setBaseInput] = React.useState("");
  const [keyInput, setKeyInput] = React.useState("");
  const [baseLabel, setBaseLabel] = React.useState(DEFAULT_API_BASE);
  const [mobileOpen, setMobileOpen] = React.useState(false);
  const [collapsed, setCollapsed] = React.useState(false);
  const [historyOpen, setHistoryOpen] = React.useState(false);
  const [recent, setRecent] = React.useState<SavedAnalysisSummary[]>([]);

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

  const refreshRecent = React.useCallback(async () => {
    try {
      const response = await api<{ analyses: SavedAnalysisSummary[] }>("/v1/lab/analyses", {
        query: { limit: 6 },
      });
      setRecent(response.analyses ?? []);
    } catch {
      setRecent([]);
    }
  }, []);

  React.useEffect(() => {
    void refreshHealth();
    const timer = window.setInterval(() => void refreshHealth(), 15000);
    return () => window.clearInterval(timer);
  }, [refreshHealth]);

  React.useEffect(() => {
    void refreshRecent();
  }, [pathname, refreshRecent]);

  React.useEffect(() => {
    const handler = () => void refreshRecent();
    window.addEventListener("lenslab:analyses-updated", handler);
    return () => window.removeEventListener("lenslab:analyses-updated", handler);
  }, [refreshRecent]);

  React.useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

  const applySettings = () => {
    setApiBase(baseInput);
    setApiKey(keyInput);
    const nextBase = getApiBase();
    setBaseInput(nextBase);
    setBaseLabel(nextBase);
    setSettingsOpen(false);
    void refreshHealth();
    void refreshRecent();
  };

  const isActive = (href: string) => {
    if (href === "/") return pathname === "/";
    if (href === "/lab") return pathname === "/lab";
    if (href === "/history") return pathname === "/history";
    return pathname === href || pathname.startsWith(`${href}/`);
  };

  return (
    <div className="flex min-h-screen bg-[#0b0b0d] text-foreground">
      <aside
        className={cn(
          "fixed inset-y-0 left-0 z-40 flex flex-col border-r border-white/[0.06] bg-[#0f0f11] transition-all duration-200 lg:static lg:translate-x-0",
          collapsed ? "w-[72px]" : "w-[236px]",
          mobileOpen ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <div className={cn("flex items-center py-4", collapsed ? "justify-center px-2" : "justify-between px-4")}>
          <Link href="/" className="flex items-center gap-2.5" onClick={() => setMobileOpen(false)}>
            <div className="flex size-8 items-center justify-center rounded-[10px] bg-gradient-to-br from-[#8fb4ff] to-[#5a7df0] text-[15px] font-bold tracking-tight text-[#0b0f1d] shadow-[0_0_22px_-6px] shadow-[#6f98ff]/60">
              L
            </div>
            {!collapsed ? (
              <div className="leading-none">
                <div className="text-[15px] font-semibold tracking-tight text-white">LensLab</div>
                <div className="mt-1 text-[10px] tracking-wide text-white/40">observation studio</div>
              </div>
            ) : null}
          </Link>
          {!collapsed ? (
            <button
              type="button"
              onClick={() => setCollapsed(true)}
              className="hidden size-7 items-center justify-center rounded-lg text-white/35 transition-colors hover:bg-white/[0.06] hover:text-white/80 lg:flex"
              aria-label="Collapse sidebar"
            >
              <PanelLeftClose className="size-4" />
            </button>
          ) : null}
        </div>

        {collapsed ? (
          <button
            type="button"
            onClick={() => setCollapsed(false)}
            className="mx-auto mb-3 hidden size-9 items-center justify-center rounded-xl text-white/45 transition-colors hover:bg-white/[0.06] hover:text-white lg:flex"
            aria-label="Expand sidebar"
          >
            <PanelLeftOpen className="size-4" />
          </button>
        ) : null}

        <div className="mb-4 px-3">
          <Link
            href="/lab"
            onClick={() => setMobileOpen(false)}
            className={cn(
              "flex items-center gap-2.5 rounded-xl border border-white/[0.08] bg-white/[0.035] text-[13px] font-medium text-white/90 transition-colors hover:border-white/[0.16] hover:bg-white/[0.07]",
              collapsed ? "justify-center px-2 py-2.5" : "px-3 py-2.5",
            )}
          >
            <Plus className="size-4 shrink-0 text-[#9bb9ff]" />
            {!collapsed ? "New analysis" : null}
          </Link>
        </div>

        <nav className="scrollbar-thin flex-1 overflow-y-auto px-3 pb-4">
          <div className="flex flex-col gap-0.5">
            {NAV.map((item) => {
              const active = isActive(item.href);
              const Icon = item.icon;
              if (item.href === "/history") {
                return (
                  <div key={item.href}>
                    <div
                      className={cn(
                        "group flex items-center rounded-xl transition-colors",
                        active
                          ? "bg-white/[0.075] text-white"
                          : "text-white/58 hover:bg-white/[0.045] hover:text-white/90",
                      )}
                    >
                      <Link
                        href="/history"
                        onClick={() => setMobileOpen(false)}
                        title={collapsed ? item.label : undefined}
                        className={cn(
                          "flex flex-1 items-center rounded-xl px-2.5 py-2 text-[13px]",
                          collapsed ? "justify-center" : "gap-2.5",
                        )}
                      >
                        <Icon
                          className={cn(
                            "size-4 shrink-0",
                            active ? "text-[#9bb9ff]" : "text-white/45 group-hover:text-white/75",
                          )}
                        />
                        {!collapsed ? <span className="truncate">{item.label}</span> : null}
                        {!collapsed && recent.length > 0 ? (
                          <span className="ml-auto rounded-md bg-white/[0.06] px-1.5 py-0.5 text-[9px] text-white/45">
                            {recent.length}
                          </span>
                        ) : null}
                      </Link>
                      {!collapsed ? (
                        <button
                          type="button"
                          aria-label="Toggle recent analyses"
                          onClick={() => setHistoryOpen((open) => !open)}
                          className="mr-1.5 rounded-lg p-1.5 text-white/35 transition-colors hover:bg-white/[0.06] hover:text-white/80"
                        >
                          <ChevronDown
                            className={cn("size-3.5 transition-transform duration-200", historyOpen && "rotate-180")}
                          />
                        </button>
                      ) : null}
                    </div>
                    {!collapsed && historyOpen ? (
                      <div className="ml-4 mt-1 space-y-0.5 border-l border-white/[0.08] pl-2.5">
                        {recent.length === 0 ? (
                          <p className="px-2 py-1.5 text-[11px] text-white/30">No saved analyses yet</p>
                        ) : (
                          recent.map((entry) => (
                            <Link
                              key={entry.analysis_id}
                              href={`/lab?analysis_id=${encodeURIComponent(entry.analysis_id)}`}
                              onClick={() => setMobileOpen(false)}
                              className="flex items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[11px] text-white/50 transition-colors hover:bg-white/[0.05] hover:text-white"
                              title={entry.filename}
                            >
                              <span
                                className={cn(
                                  "size-1.5 shrink-0 rounded-full",
                                  MODE_TINT[entry.mode] ?? "bg-white/40",
                                )}
                              />
                              <span className="min-w-0 flex-1 truncate">{entry.filename}</span>
                            </Link>
                          ))
                        )}
                        <Link
                          href="/history"
                          onClick={() => setMobileOpen(false)}
                          className="block px-2 py-1.5 text-[10px] font-medium text-[#9bb9ff]/75 transition-colors hover:text-[#9bb9ff]"
                        >
                          View all history →
                        </Link>
                      </div>
                    ) : null}
                  </div>
                );
              }
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={() => setMobileOpen(false)}
                  title={collapsed ? item.label : undefined}
                  className={cn(
                    "group flex items-center rounded-xl px-2.5 py-2 text-[13px] transition-colors",
                    collapsed ? "justify-center" : "gap-2.5",
                    active
                      ? "bg-white/[0.075] text-white"
                      : "text-white/58 hover:bg-white/[0.045] hover:text-white/90",
                  )}
                >
                  <Icon
                    className={cn(
                      "size-4 shrink-0",
                      active
                        ? item.accent
                          ? "text-emerald-300"
                          : "text-[#9bb9ff]"
                        : "text-white/45 group-hover:text-white/75",
                    )}
                  />
                  {!collapsed ? <span className="truncate">{item.label}</span> : null}
                </Link>
              );
            })}
          </div>
        </nav>

        <div className="border-t border-white/[0.06] p-2.5">
          {settingsOpen && !collapsed ? (
            <div className="mb-2 space-y-3 rounded-xl border border-white/[0.08] bg-[#151518] p-3">
              <div className="space-y-1">
                <Label htmlFor="api-base" className="text-[10px] text-white/55">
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
                <Label htmlFor="api-key" className="text-[10px] text-white/55">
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
              <div className="truncate font-mono text-[9px] text-white/35" title={baseLabel}>
                {baseLabel}
              </div>
            </div>
          ) : null}
          <div
            className={cn(
              "flex items-center rounded-xl px-1.5 py-1.5",
              collapsed ? "flex-col gap-2" : "justify-between gap-2",
            )}
          >
            <div className={cn("flex min-w-0 items-center gap-2", collapsed && "flex-col")}>
              <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-white/[0.08] text-[11px] font-semibold text-white/75">
                R
              </span>
              {!collapsed ? (
                <div className="min-w-0">
                  <div className="truncate text-[11px] font-medium text-white/80">Researcher</div>
                  <div className="flex items-center gap-1.5 text-[10px] text-white/38">
                    <span
                      className={cn(
                        "size-1.5 rounded-full",
                        healthStatus === "online" && "bg-emerald-400",
                        healthStatus === "checking" && "animate-pulse bg-amber-400",
                        healthStatus === "offline" && "bg-rose-400",
                      )}
                    />
                    {healthStatus === "online"
                      ? `API · ${health?.kernel_backend ?? "ready"}`
                      : healthStatus === "checking"
                        ? "Checking API"
                        : "API offline"}
                  </div>
                </div>
              ) : null}
            </div>
            <button
              type="button"
              onClick={() => {
                if (collapsed) setCollapsed(false);
                setSettingsOpen((open) => !open);
              }}
              className="flex size-7 shrink-0 items-center justify-center rounded-lg text-white/35 transition-colors hover:bg-white/[0.06] hover:text-white/80"
              aria-label="Connection settings"
            >
              <Settings2 className="size-3.5" />
            </button>
          </div>
        </div>
      </aside>

      {mobileOpen ? (
        <div className="fixed inset-0 z-30 bg-black/60 lg:hidden" onClick={() => setMobileOpen(false)} />
      ) : null}

      <div className="relative flex min-h-screen min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-2 border-b border-white/[0.06] bg-[#0b0b0d]/85 px-4 py-2.5 backdrop-blur lg:hidden">
          <Button variant="ghost" size="icon" onClick={() => setMobileOpen(true)} aria-label="Open navigation">
            {mobileOpen ? <X className="size-5" /> : <Menu className="size-5" />}
          </Button>
          <span className="text-sm font-semibold">LensLab</span>
        </header>
        <main className="relative min-h-0 flex-1">
          <div className="relative z-10 mx-auto w-full max-w-[1400px] px-4 py-5 sm:px-6 lg:px-8 lg:py-7">{children}</div>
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
      <div className="flex items-start gap-3">
        {Icon ? (
          <div className="mt-0.5 flex size-9 items-center justify-center rounded-xl border border-white/[0.08] bg-white/[0.04] text-[#9bb9ff]">
            <Icon className="size-4" />
          </div>
        ) : null}
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-white">{title}</h1>
          {description ? (
            <p className="mt-1 max-w-3xl text-xs leading-relaxed text-white/45">{description}</p>
          ) : null}
        </div>
      </div>
      {children ? <div className="flex flex-wrap items-center gap-2">{children}</div> : null}
    </div>
  );
}

export { Layers } from "lucide-react";
