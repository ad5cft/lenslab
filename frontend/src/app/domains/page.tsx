"use client";

import * as React from "react";
import { BookOpen, FlaskConical, Play, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { useAsync, parseJsonObject } from "@/lib/hooks";
import { DOMAIN_SAMPLES } from "@/lib/samples";
import type { DomainResult, DomainSpec } from "@/lib/types";
import { PageHeader } from "@/components/app-shell";
import { ErrorNotice } from "@/components/api-feedback";
import { JsonBlock } from "@/components/json-block";
import { ResultExplorer } from "@/components/result-explorer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";

export default function DomainsPage() {
  const [domains, setDomains] = React.useState<DomainSpec[]>([]);
  const [loadingDomains, setLoadingDomains] = React.useState(true);
  const [loadError, setLoadError] = React.useState<string | null>(null);
  const [domain, setDomain] = React.useState("chemistry");
  const [operation, setOperation] = React.useState("spectrum");
  const [inputMode, setInputMode] = React.useState<"csv" | "series">("csv");
  const [csvText, setCsvText] = React.useState("");
  const [xText, setXText] = React.useState("[]");
  const [yText, setYText] = React.useState("[]");
  const [parametersText, setParametersText] = React.useState("{}");
  const [analysisId, setAnalysisId] = React.useState("");
  const [formError, setFormError] = React.useState<string | null>(null);
  const [domainSpec, setDomainSpec] = React.useState<DomainSpec | null>(null);
  const [domainSpecError, setDomainSpecError] = React.useState<string | null>(null);
  const action = useAsync<DomainResult>();

  const fetchDomains = React.useCallback(async () => {
    setLoadingDomains(true);
    setLoadError(null);
    try {
      const response = await api<{ domains: DomainSpec[] }>("/v1/domains");
      setDomains(response.domains);
      if (response.domains.length && !response.domains.some((entry) => entry.domain === domain)) {
        setDomain(response.domains[0].domain);
        setOperation(response.domains[0].operations[0]?.operation ?? "");
      }
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : String(error));
    } finally {
      setLoadingDomains(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  React.useEffect(() => {
    void fetchDomains();
  }, [fetchDomains]);

  const currentDomain = React.useMemo(
    () => domains.find((entry) => entry.domain === domain) ?? null,
    [domains, domain],
  );
  const currentOperation = React.useMemo(
    () => currentDomain?.operations.find((entry) => entry.operation === operation) ?? null,
    [currentDomain, operation],
  );

  const loadSample = React.useCallback((domainName: string, operationName: string) => {
    const sample = DOMAIN_SAMPLES[domainName]?.[operationName];
    if (sample) {
      setCsvText(sample.csv);
      setParametersText(JSON.stringify(sample.parameters, null, 2));
      setInputMode("csv");
      const lines = sample.csv.trim().split("\n");
      if (lines.length > 1) {
        const xs: number[] = [];
        const ys: number[] = [];
        for (const line of lines.slice(1)) {
          const [left, right] = line.split(",");
          const x = Number(left);
          const y = Number(right);
          if (Number.isFinite(x) && Number.isFinite(y)) {
            xs.push(x);
            ys.push(y);
          }
        }
        if (xs.length) {
          setXText(JSON.stringify(xs));
          setYText(JSON.stringify(ys));
        }
      }
    } else {
      setCsvText("");
      setParametersText("{}");
      setXText("[]");
      setYText("[]");
    }
  }, []);

  React.useEffect(() => {
    if (!domain || !operation) return;
    loadSample(domain, operation);
    setDomainSpec(null);
    setDomainSpecError(null);
    let cancelled = false;
    api<DomainSpec>(`/v1/domains/${domain}`)
      .then((value) => {
        if (!cancelled) setDomainSpec(value);
      })
      .catch((error) => {
        if (!cancelled) setDomainSpecError(error instanceof Error ? error.message : String(error));
      });
    return () => {
      cancelled = true;
    };
  }, [domain, operation, loadSample]);

  const selectDomain = (nextDomain: string) => {
    setDomain(nextDomain);
    const entry = domains.find((item) => item.domain === nextDomain);
    setOperation(entry?.operations[0]?.operation ?? "");
    setFormError(null);
    action.clear();
  };

  const run = async () => {
    if (!currentOperation?.dispatchable) return;
    const parsedParams = parseJsonObject(parametersText, "parameters");
    if (parsedParams.error) {
      setFormError(parsedParams.error);
      return;
    }
    let input: Record<string, unknown>;
    if (inputMode === "csv") {
      if (!csvText.trim()) {
        setFormError("CSV text is required");
        return;
      }
      input = { type: "csv", csv_text: csvText };
    } else {
      let xs: unknown;
      let ys: unknown;
      try {
        xs = JSON.parse(xText);
        ys = JSON.parse(yText);
      } catch (error) {
        setFormError(`series arrays must be valid JSON: ${error instanceof Error ? error.message : String(error)}`);
        return;
      }
      if (!Array.isArray(xs) || !Array.isArray(ys)) {
        setFormError("x and y must both be JSON arrays of numbers");
        return;
      }
      input = { type: "series", x: xs, y: ys };
    }
    const payload: Record<string, unknown> = { input, parameters: parsedParams.value ?? {} };
    if (analysisId.trim()) payload.analysis_id = analysisId.trim();
    setFormError(null);
    await action.execute(() => api<DomainResult>(`/v1/domains/${domain}/${operation}`, { body: payload }));
  };

  return (
    <div>
      <PageHeader
        title="Scientific domains"
        description="Each module returns evidence-linked measurements with units, uncertainty intervals, assumptions, and limitations. CSV, series, or confined path inputs are accepted."
        icon={FlaskConical}
      >
        <Button variant="outline" size="sm" onClick={() => void fetchDomains()} disabled={loadingDomains}>
          <RefreshCw className={loadingDomains ? "size-4 animate-spin" : "size-4"} /> Refresh catalog
        </Button>
      </PageHeader>

      <ErrorNotice message={loadError} className="mb-4" />

      <div className="grid gap-4 xl:grid-cols-[minmax(0,0.95fr)_minmax(0,1.05fr)]">
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Domain & operation</CardTitle>
              <CardDescription>GET /v1/domains and GET /v1/domains/&#123;domain&#125;</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <Label>domain</Label>
                  {/* A <select> whose value matches no option renders blank, so
                      give the empty/loading states an explicit placeholder. */}
                  <Select
                    value={domains.length > 0 ? domain : ""}
                    onChange={(event) => selectDomain(event.target.value)}
                  >
                    {domains.length === 0 && (
                      <option value="" disabled>
                        {loadingDomains ? "Loading domains…" : "No domains available"}
                      </option>
                    )}
                    {domains.map((entry) => (
                      <option key={entry.domain} value={entry.domain}>{entry.domain}</option>
                    ))}
                  </Select>
                </div>
                <div className="space-y-1.5">
                  <Label>operation</Label>
                  <Select
                    value={currentDomain && currentDomain.operations.length > 0 ? operation : ""}
                    onChange={(event) => {
                      setOperation(event.target.value);
                      action.clear();
                      setFormError(null);
                    }}
                  >
                    {(!currentDomain || currentDomain.operations.length === 0) && (
                      <option value="" disabled>
                        {loadingDomains ? "Loading…" : "No operations"}
                      </option>
                    )}
                    {currentDomain?.operations.map((entry) => (
                      <option key={entry.operation} value={entry.operation}>
                        {entry.operation}{entry.dispatchable ? "" : " (API elsewhere)"}
                      </option>
                    ))}
                  </Select>
                </div>
              </div>

              <div className="flex flex-wrap gap-1.5">
                {domains.flatMap((entry) =>
                  entry.operations.map((item) => (
                    <button
                      key={`${entry.domain}.${item.operation}`}
                      type="button"
                      onClick={() => {
                        setDomain(entry.domain);
                        setOperation(item.operation);
                        action.clear();
                        setFormError(null);
                      }}
                      className={`rounded-full border px-2 py-0.5 text-[11px] transition-colors ${
                        entry.domain === domain && item.operation === operation
                          ? "border-primary/40 bg-primary/15 text-primary"
                          : "text-muted-foreground hover:bg-muted"
                      } ${item.dispatchable ? "" : "line-through opacity-70"}`}
                    >
                      {entry.domain}.{item.operation}
                    </button>
                  )),
                )}
              </div>

              <div className="rounded-lg border bg-background/60 p-3 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge
                    variant={
                      currentOperation ? (currentOperation.dispatchable ? "success" : "warning") : "muted"
                    }
                  >
                    {!currentOperation
                      ? loadingDomains
                        ? "loading…"
                        : "no operation"
                      : currentOperation.dispatchable
                        ? "dispatchable"
                        : "served by analysis API"}
                  </Badge>
                  <span className="font-mono text-muted-foreground">
                    POST /v1/domains/{domain}/{operation}
                  </span>
                </div>
                <p className="mt-2 leading-relaxed text-muted-foreground">
                  {currentOperation?.description ?? "Select an operation."}
                </p>
                <p className="mt-2 font-mono text-[11px] break-words text-muted-foreground">
                  inputs: {currentOperation?.input_columns ?? "—"}
                </p>
                {currentOperation?.api && (
                  <p className="mt-1 font-mono text-[11px] text-primary">
                    use instead: {currentOperation.api.join(", ")}
                  </p>
                )}
              </div>
            </CardContent>
          </Card>

          {currentOperation ? (
            currentOperation.dispatchable ? (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Request</CardTitle>
                <CardDescription>Sample data is preloaded where available; every field is editable.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex flex-wrap items-end gap-3">
                  <div className="space-y-1.5">
                    <Label>input mode</Label>
                    <Select value={inputMode} onChange={(event) => setInputMode(event.target.value as "csv" | "series")} className="w-36">
                      <option value="csv">csv</option>
                      <option value="series">series</option>
                    </Select>
                  </div>
                  <div className="space-y-1.5">
                    <Label>analysis_id</Label>
                    <Input value={analysisId} onChange={(event) => setAnalysisId(event.target.value)} placeholder="auto" className="w-48" />
                  </div>
                  <Button variant="outline" size="sm" onClick={() => loadSample(domain, operation)}>
                    Reset to sample
                  </Button>
                </div>

                {inputMode === "csv" ? (
                  <div className="space-y-1.5">
                    <Label htmlFor="domain-csv">csv_text</Label>
                    <Textarea
                      id="domain-csv"
                      value={csvText}
                      onChange={(event) => setCsvText(event.target.value)}
                      className="min-h-[180px] text-xs"
                      spellCheck={false}
                    />
                  </div>
                ) : (
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="space-y-1.5">
                      <Label>x array</Label>
                      <Textarea value={xText} onChange={(event) => setXText(event.target.value)} className="min-h-[140px] text-xs" />
                    </div>
                    <div className="space-y-1.5">
                      <Label>y array</Label>
                      <Textarea value={yText} onChange={(event) => setYText(event.target.value)} className="min-h-[140px] text-xs" />
                    </div>
                  </div>
                )}

                <div className="space-y-1.5">
                  <Label htmlFor="domain-params">parameters (JSON object)</Label>
                  <Textarea
                    id="domain-params"
                    value={parametersText}
                    onChange={(event) => setParametersText(event.target.value)}
                    className="min-h-[110px] text-xs"
                    spellCheck={false}
                  />
                </div>

                <ErrorNotice message={formError ?? action.error} />
                <Button onClick={() => void run()} disabled={action.loading}>
                  <Play className="size-4" />
                  {action.loading ? "Analyzing…" : `POST /v1/domains/${domain}/${operation}`}
                </Button>
              </CardContent>
            </Card>
          ) : (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-base">
                  <BookOpen className="size-4" /> Mechanics guidance
                </CardTitle>
                <CardDescription>Video-based mechanics is served by the existing analysis/pipeline endpoints.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                <p className="text-muted-foreground">
                  Use <span className="font-mono text-xs">POST /v1/analyses</span> with CSV, observations, or an uploaded video, or
                  run <span className="font-mono text-xs">POST /v1/pipeline</span> for tracking plus derived mechanics. Both are
                  available in the Analysis page.
                </p>
                <Button asChild variant="outline" size="sm">
                  <a href="/analysis">Open analysis workspace</a>
                </Button>
              </CardContent>
            </Card>
          )
          ) : (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">
                  {loadingDomains ? "Loading the domain catalog…" : "No operation selected"}
                </CardTitle>
                <CardDescription>
                  {loadingDomains
                    ? "Fetching GET /v1/domains from the API."
                    : loadError
                      ? "The catalog could not be loaded — fix the connection above, then press Refresh catalog."
                      : "Choose a domain and operation above to build a request."}
                </CardDescription>
              </CardHeader>
            </Card>
          )}

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Domain specification payload</CardTitle>
              <CardDescription>GET /v1/domains/{domain}</CardDescription>
            </CardHeader>
            <CardContent>
              {domainSpecError ? (
                <ErrorNotice message={domainSpecError} />
              ) : domainSpec ? (
                <JsonBlock value={domainSpec} maxHeight="18rem" filename={`domain-${domain}.json`} />
              ) : (
                <p className="text-xs text-muted-foreground">Loading…</p>
              )}
            </CardContent>
          </Card>
        </div>

        <div className="space-y-4">
          {action.data ? (
            <>
              <ResultExplorer value={action.data} title={`${action.data.domain}.${action.data.operation} result`} />
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">Raw domain response</CardTitle>
                </CardHeader>
                <CardContent>
                  <JsonBlock value={action.data} maxHeight="30rem" filename={`${action.data.domain}-${action.data.operation}.json`} />
                </CardContent>
              </Card>
            </>
          ) : (
            <Card>
              <CardContent className="flex h-72 flex-col items-center justify-center gap-2 p-6 text-center text-sm text-muted-foreground">
                <FlaskConical className="size-8 opacity-50" />
                Pick a domain operation and run it to see measurements, fitted models, events, and limitations.
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
