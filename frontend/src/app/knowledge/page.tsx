"use client";

import * as React from "react";
import { GitBranch, Layers, RefreshCw, ShieldAlert, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import { PageHeader } from "@/components/app-shell";
import { ErrorNotice } from "@/components/api-feedback";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

interface ClaimRecord {
  id: string;
  analysis_id?: string;
  claim_type: string;
  statement: string;
  status: string;
  effective_status?: string;
  evidence_ids: string[];
  measurement_ids: string[];
  derivation_node_ids: string[];
  assumptions: string[];
  alternatives: Array<{ hypothesis: string; status: string; discriminator?: string }>;
  falsifiers: string[];
  validation: string[];
  uncertainty?: Record<string, unknown>;
  challenges?: Array<{ reason: string; actor?: string; created_at?: number }>;
  recomputation_required?: boolean;
}

interface KnowledgeSummary {
  analysis_id: string;
  revision: number;
  source_kind: string;
  domain: string | null;
  operation: string | null;
  updated_at: number;
  counts: { claims: number; challenged_claims: number; derivation_nodes: number };
}

interface KnowledgeRecord {
  analysis_id: string;
  revision: number;
  source_kind: string;
  domain: string | null;
  operation: string | null;
  common_evidence: Record<string, unknown>;
  derivation: {
    nodes: Array<Record<string, unknown>>;
    edges: Array<Record<string, unknown>>;
    validation: Record<string, unknown>;
  };
  claims: ClaimRecord[];
}

function statusTone(status: string): string {
  if (status === "supported_under_assumptions") return "border-emerald-400/30 bg-emerald-400/10 text-emerald-300";
  if (status === "challenged") return "border-rose-400/30 bg-rose-400/10 text-rose-300";
  if (status === "indeterminate") return "border-amber-400/30 bg-amber-400/10 text-amber-300";
  return "border-sky-400/30 bg-sky-400/10 text-sky-300";
}

export default function KnowledgePage() {
  const [records, setRecords] = React.useState<KnowledgeSummary[]>([]);
  const [selectedId, setSelectedId] = React.useState("");
  const [record, setRecord] = React.useState<KnowledgeRecord | null>(null);
  const [busy, setBusy] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [challengeReason, setChallengeReason] = React.useState("");
  const [challengeClaimId, setChallengeClaimId] = React.useState("");

  const loadRecord = React.useCallback(async (analysisId: string) => {
    if (!analysisId) return;
    setBusy("record");
    setError(null);
    try {
      const next = await api<KnowledgeRecord>(`/v1/knowledge/records/${analysisId}`);
      setRecord(next);
      setSelectedId(analysisId);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  }, []);

  const loadRecords = React.useCallback(async () => {
    setBusy("list");
    setError(null);
    try {
      const response = await api<{ records: KnowledgeSummary[] }>("/v1/knowledge/records", { query: { limit: 100 } });
      setRecords(response.records);
      const queryId = new URLSearchParams(window.location.search).get("analysis_id");
      const first = queryId || selectedId || response.records[0]?.analysis_id || "";
      if (first) await loadRecord(first);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  }, [loadRecord, selectedId]);

  React.useEffect(() => {
    void loadRecords();
    // Run once on mount; subsequent refreshes are explicit.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const submitChallenge = async (claimId: string) => {
    if (!challengeReason.trim()) return;
    setBusy("challenge");
    setError(null);
    try {
      await api(`/v1/claims/${encodeURIComponent(claimId)}/challenges`, {
        method: "POST",
        body: { reason: challengeReason.trim(), actor: "researcher" },
      });
      setChallengeReason("");
      setChallengeClaimId("");
      await loadRecord(selectedId);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  };

  const invalidate = async (nodeId: string) => {
    if (!selectedId) return;
    setBusy("invalidate");
    setError(null);
    try {
      await api(`/v1/knowledge/records/${selectedId}/invalidate`, {
        method: "POST",
        body: { node_id: nodeId },
      });
      await loadRecord(selectedId);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-5">
      <PageHeader
        title="Knowledge"
        description="Evidence, derivation DAGs and falsifiable scientific claims."
      >
        <Button size="sm" variant="outline" onClick={() => void loadRecords()} disabled={busy === "list"}>
          <RefreshCw className={busy === "list" ? "size-4 animate-spin" : "size-4"} /> Refresh
        </Button>
      </PageHeader>
      {error ? <ErrorNotice message={error} /> : null}

      <div className="grid gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
        <Card>
          <CardHeader>
            <CardTitle className="text-sm">Records</CardTitle>
            <CardDescription>{records.length} persisted analyses</CardDescription>
          </CardHeader>
          <CardContent className="space-y-1.5">
            {records.length === 0 ? (
              <p className="text-xs text-muted-foreground">Run a Video Lab analysis or domain operation to create a record.</p>
            ) : null}
            {records.map((item) => (
              <button
                key={item.analysis_id}
                type="button"
                onClick={() => void loadRecord(item.analysis_id)}
                className={`w-full rounded-lg border px-2.5 py-2 text-left text-xs transition-colors ${
                  selectedId === item.analysis_id
                    ? "border-primary/50 bg-primary/10"
                    : "border-border/60 bg-background/30 hover:border-primary/35"
                }`}
              >
                <div className="truncate font-medium">{item.analysis_id}</div>
                <div className="mt-1 flex flex-wrap gap-1 text-[10px] text-muted-foreground">
                  <span>{item.domain || item.source_kind}</span>
                  <span>·</span>
                  <span>{item.operation || "analysis"}</span>
                  <span>·</span>
                  <span>{item.counts.claims} claims</span>
                </div>
              </button>
            ))}
          </CardContent>
        </Card>

        <div className="space-y-4">
          {record ? (
            <>
              <Card>
                <CardHeader>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <CardTitle className="flex items-center gap-2 text-sm">
                        <Sparkles className="size-4 text-primary" /> {record.analysis_id}
                      </CardTitle>
                      <CardDescription>
                        revision {record.revision} · {record.source_kind} · {record.domain} / {record.operation}
                      </CardDescription>
                    </div>
                    <Badge variant="outline">{record.claims.length} claims</Badge>
                  </div>
                </CardHeader>
                <CardContent className="space-y-3">
                  {record.claims.length === 0 ? (
                    <p className="text-xs text-muted-foreground">No claims were compiled for this record.</p>
                  ) : null}
                  {record.claims.map((claim) => (
                    <div key={claim.id} className="rounded-xl border border-border/70 bg-background/35 p-3">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="text-xs font-medium leading-relaxed">{claim.statement}</div>
                        <span className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] ${statusTone(claim.effective_status || claim.status)}`}>
                          {(claim.effective_status || claim.status).replace(/_/g, " ")}
                        </span>
                      </div>
                      <div className="mt-1.5 flex flex-wrap gap-1.5 text-[10px] text-muted-foreground">
                        <Badge variant="outline">{claim.claim_type}</Badge>
                        <span>{claim.evidence_ids.length} evidence refs</span>
                        <span>·</span>
                        <span>{claim.derivation_node_ids.length} derivation nodes</span>
                        {claim.recomputation_required ? (
                          <span className="text-amber-300">· recomputation required</span>
                        ) : null}
                      </div>
                      {claim.assumptions.length > 0 ? (
                        <details className="mt-2 text-[10px] text-muted-foreground">
                          <summary className="cursor-pointer">Assumptions, alternatives &amp; falsifiers</summary>
                          <div className="mt-1.5 space-y-1.5">
                            <div><span className="text-foreground/80">Assumptions:</span> {claim.assumptions.join("; ")}</div>
                            {claim.alternatives.map((alt) => (
                              <div key={alt.hypothesis}>
                                <span className="text-foreground/80">Alternative:</span> {alt.hypothesis} ({alt.status})
                                {alt.discriminator ? ` — discriminator: ${alt.discriminator}` : ""}
                              </div>
                            ))}
                            <div><span className="text-foreground/80">Falsifiers:</span> {claim.falsifiers.join("; ")}</div>
                            <div><span className="text-foreground/80">Validation:</span> {claim.validation.join("; ")}</div>
                          </div>
                        </details>
                      ) : null}
                      {claim.challenges && claim.challenges.length > 0 ? (
                        <div className="mt-2 space-y-1 rounded-lg border border-rose-400/20 bg-rose-400/5 p-2 text-[10px] text-rose-200/90">
                          {claim.challenges.map((entry, index) => (
                            <div key={index}><ShieldAlert className="mr-1 inline size-3" />{entry.reason}</div>
                          ))}
                        </div>
                      ) : null}
                      {challengeClaimId === claim.id ? (
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          <input
                            value={challengeReason}
                            onChange={(event) => setChallengeReason(event.target.value)}
                            placeholder="Reason for challenging this claim"
                            className="min-w-[220px] flex-1 rounded-md border border-input bg-background/70 px-2 py-1 text-[11px] outline-none focus:border-primary/60"
                          />
                          <Button size="sm" variant="secondary" disabled={busy === "challenge" || !challengeReason.trim()} onClick={() => void submitChallenge(claim.id)}>
                            Submit
                          </Button>
                          <Button size="sm" variant="ghost" onClick={() => setChallengeClaimId("")}>Cancel</Button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => { setChallengeClaimId(claim.id); setChallengeReason(""); }}
                          className="mt-2 rounded-md border border-border/70 px-2 py-1 text-[10px] text-muted-foreground hover:border-rose-400/40 hover:text-rose-200"
                        >
                          Challenge claim
                        </button>
                      )}
                    </div>
                  ))}
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle className="flex items-center gap-2 text-sm">
                    <GitBranch className="size-4 text-primary" /> Derivation DAG
                  </CardTitle>
                  <CardDescription>
                    {record.derivation.nodes.length} nodes · {record.derivation.edges.length} edges · validation{" "}
                    {String(record.derivation.validation?.valid ?? "unknown")}
                  </CardDescription>
                </CardHeader>
                <CardContent className="space-y-2">
                  <div className="max-h-[420px] space-y-1.5 overflow-y-auto pr-1">
                    {record.derivation.nodes.slice().reverse().map((node) => {
                      const nodeId = String(node.id ?? "");
                      const kind = String(node.kind ?? "node");
                      return (
                        <details key={nodeId} className="rounded-lg border border-border/60 bg-background/30 px-2.5 py-2">
                          <summary className="flex cursor-pointer list-none items-center justify-between gap-2 text-[11px]">
                            <span className="truncate font-mono">{nodeId}</span>
                            <span className="shrink-0 rounded-full border border-border/70 px-1.5 py-0.5 text-[9px] text-muted-foreground">{kind}</span>
                          </summary>
                          <div className="mt-2 space-y-1 text-[10px] text-muted-foreground">
                            <div><span className="text-foreground/80">operation:</span> {String(node.operation ?? "")} · v{String(node.algorithm_version ?? "")}</div>
                            <div><span className="text-foreground/80">inputs:</span> <span className="font-mono">{JSON.stringify(node.inputs ?? [])}</span></div>
                            <div><span className="text-foreground/80">outputs:</span> <span className="font-mono">{JSON.stringify(node.outputs ?? [])}</span></div>
                            <div><span className="text-foreground/80">software:</span> <span className="font-mono">{JSON.stringify(node.software ?? {})}</span></div>
                            {kind === "measurement" || kind === "scientific_claim" ? (
                              <Button size="sm" variant="ghost" className="mt-1 h-6 px-2 text-[10px]" disabled={busy === "invalidate"} onClick={() => void invalidate(nodeId)}>
                                Invalidate downstream
                              </Button>
                            ) : null}
                          </div>
                        </details>
                      );
                    })}
                  </div>
                </CardContent>
              </Card>
            </>
          ) : (
            <Card>
              <CardHeader>
                <CardTitle className="flex items-center gap-2 text-sm">
                  <Layers className="size-4 text-primary" /> Select a record
                </CardTitle>
                <CardDescription>Inspect its evidence, derivation DAG and scientific claims.</CardDescription>
              </CardHeader>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
