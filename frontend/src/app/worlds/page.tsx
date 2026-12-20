"use client";

import * as React from "react";
import {
  Boxes,
  Database,
  GitBranch,
  RefreshCw,
  Save,
  Trash2,
  Users,
  Wrench,
} from "lucide-react";
import { api } from "@/lib/api";
import { useAsync, parseJsonObject } from "@/lib/hooks";
import {
  CORRECTION_EXAMPLES,
  SAMPLE_ENVELOPE,
  WORLD_QUERY_EXAMPLE,
} from "@/lib/samples";
import type { EntityRecord, WorldRecord, WorldSummary } from "@/lib/types";
import { PageHeader } from "@/components/app-shell";
import { ErrorNotice, LoadingInline } from "@/components/api-feedback";
import { JsonBlock } from "@/components/json-block";
import { CopyRequestButton } from "@/components/copy-request";
import { ResultExplorer } from "@/components/result-explorer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { formatTime, readNumericFields } from "@/lib/utils";

/** Parse JSON leniently for the cURL body preview; keep raw text on failure. */
function looseJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

export default function WorldsPage() {
  const [worlds, setWorlds] = React.useState<WorldSummary[]>([]);
  const [worldsBusy, setWorldsBusy] = React.useState<string | null>(null);
  const [worldsError, setWorldsError] = React.useState<string | null>(null);
  const [selectedId, setSelectedId] = React.useState("");
  const [world, setWorld] = React.useState<WorldRecord | null>(null);
  const [tab, setTab] = React.useState("revisions");

  const [importText, setImportText] = React.useState(JSON.stringify(SAMPLE_ENVELOPE, null, 2));
  const [importReason, setImportReason] = React.useState("console import");
  const [importMetadata, setImportMetadata] = React.useState("{}");
  const [importResult, setImportResult] = React.useState<unknown>(null);

  const loadWorlds = React.useCallback(async () => {
    setWorldsBusy("list");
    setWorldsError(null);
    try {
      const response = await api<{ worlds: WorldSummary[] }>("/v1/worlds", { query: { limit: 100 } });
      setWorlds(response.worlds);
    } catch (error) {
      setWorldsError(error instanceof Error ? error.message : String(error));
    } finally {
      setWorldsBusy(null);
    }
  }, []);

  const loadWorld = React.useCallback(async (analysisId = selectedId) => {
    if (!analysisId.trim()) return;
    setWorldsBusy("world");
    setWorldsError(null);
    try {
      const record = await api<WorldRecord>(`/v1/worlds/${analysisId.trim()}`);
      setWorld(record);
      setSelectedId(analysisId.trim());
    } catch (error) {
      setWorldsError(error instanceof Error ? error.message : String(error));
    } finally {
      setWorldsBusy(null);
    }
  }, [selectedId]);

  React.useEffect(() => {
    void loadWorlds();
  }, [loadWorlds]);

  // Opening this page with data already stored should show something useful
  // immediately rather than "Select a world first".
  React.useEffect(() => {
    if (selectedId || worlds.length === 0) return;
    const first = worlds[0].analysis_id;
    setSelectedId(first);
    void loadWorld(first);
  }, [worlds, selectedId, loadWorld]);

  const importWorld = async () => {
    const parsed = parseJsonObject(importText, "result envelope");
    if (parsed.error) {
      setWorldsError(parsed.error);
      return;
    }
    const metadata = parseJsonObject(importMetadata, "metadata");
    if (metadata.error) {
      setWorldsError(metadata.error);
      return;
    }
    setWorldsBusy("import");
    setWorldsError(null);
    try {
      const saved = await api<WorldRecord>("/v1/worlds", {
        body: { result: parsed.value, reason: importReason || "console import", metadata: metadata.value ?? {} },
      });
      setImportResult(saved);
      if (saved?.analysis_id) {
        setSelectedId(saved.analysis_id);
        setWorld(saved);
      }
      await loadWorlds();
    } catch (error) {
      setWorldsError(error instanceof Error ? error.message : String(error));
    } finally {
      setWorldsBusy(null);
    }
  };

  const deleteWorld = async (analysisId: string) => {
    setWorldsBusy("delete");
    setWorldsError(null);
    try {
      await api(`/v1/worlds/${analysisId}`, { method: "DELETE" });
      if (selectedId === analysisId) {
        setSelectedId("");
        setWorld(null);
      }
      await loadWorlds();
    } catch (error) {
      setWorldsError(error instanceof Error ? error.message : String(error));
    } finally {
      setWorldsBusy(null);
    }
  };

  // ---------------- revisions & graph ----------------
  const [revisions, setRevisions] = React.useState<Array<Record<string, unknown>>>([]);
  const [revisionRecord, setRevisionRecord] = React.useState<unknown>(null);
  const [revisionNumber, setRevisionNumber] = React.useState("");
  const [graph, setGraph] = React.useState<unknown>(null);
  const [graphRevision, setGraphRevision] = React.useState("");

  const loadRevisions = React.useCallback(async () => {
    if (!selectedId) return;
    setWorldsBusy("revisions");
    setWorldsError(null);
    try {
      const response = await api<{ revisions: Array<Record<string, unknown>> }>(`/v1/worlds/${selectedId}/revisions`);
      setRevisions(response.revisions);
    } catch (error) {
      setWorldsError(error instanceof Error ? error.message : String(error));
    } finally {
      setWorldsBusy(null);
    }
  }, [selectedId]);

  const loadRevision = async () => {
    if (!selectedId || !revisionNumber.trim()) return;
    setWorldsError(null);
    try {
      setRevisionRecord(await api<unknown>(`/v1/worlds/${selectedId}/revisions/${revisionNumber.trim()}`));
    } catch (error) {
      setWorldsError(error instanceof Error ? error.message : String(error));
    }
  };

  const loadGraph = async () => {
    if (!selectedId) return;
    setWorldsError(null);
    try {
      setGraph(
        await api<unknown>(`/v1/worlds/${selectedId}/graph`, {
          query: { revision: graphRevision || undefined },
        }),
      );
    } catch (error) {
      setWorldsError(error instanceof Error ? error.message : String(error));
    }
  };

  React.useEffect(() => {
    if (tab === "revisions" && selectedId) void loadRevisions();
  }, [tab, selectedId, loadRevisions]);

  // ---------------- corrections ----------------
  const [correctionKind, setCorrectionKind] = React.useState("observation_correction");
  const [correctionText, setCorrectionText] = React.useState(
    JSON.stringify(CORRECTION_EXAMPLES.observation_correction, null, 2),
  );
  const [correctionReason, setCorrectionReason] = React.useState("");
  const correctionAction = useAsync<WorldRecord>();

  React.useEffect(() => {
    if (CORRECTION_EXAMPLES[correctionKind]) {
      setCorrectionText(JSON.stringify(CORRECTION_EXAMPLES[correctionKind], null, 2));
    }
  }, [correctionKind]);

  const applyCorrection = async () => {
    if (!selectedId) return;
    const parsed = parseJsonObject(correctionText, "correction");
    if (parsed.error) {
      correctionAction.setError(parsed.error);
      return;
    }
    const saved = await correctionAction.execute(() =>
      api<WorldRecord>(`/v1/worlds/${selectedId}/corrections`, {
        body: { correction: parsed.value, reason: correctionReason || undefined },
      }),
    );
    if (saved) {
      setWorld(saved);
      void loadRevisions();
    }
  };

  // ---------------- query ----------------
  const [queryText, setQueryText] = React.useState(JSON.stringify(WORLD_QUERY_EXAMPLE, null, 2));
  const queryAction = useAsync<Record<string, unknown>>();
  const runQuery = async () => {
    if (!selectedId) return;
    const parsed = parseJsonObject(queryText, "query");
    if (parsed.error) {
      queryAction.setError(parsed.error);
      return;
    }
    await queryAction.execute(() =>
      api<Record<string, unknown>>(`/v1/worlds/${selectedId}/query`, { body: parsed.value }),
    );
  };

  // ---------------- world entities ----------------
  const [worldEntities, setWorldEntities] = React.useState<Array<Record<string, unknown>>>([]);
  const [resolveMappingsText, setResolveMappingsText] = React.useState(
    JSON.stringify(
      [{ entity_id: "track-1", canonical_id: "demo::track-1", label: "Imported track 1" }],
      null,
      2,
    ),
  );
  const resolveAction = useAsync<Record<string, unknown>>();

  const loadWorldEntities = React.useCallback(async () => {
    if (!selectedId) return;
    setWorldsError(null);
    try {
      const response = await api<{ entities: Array<Record<string, unknown>> }>(`/v1/worlds/${selectedId}/entities`);
      setWorldEntities(response.entities);
    } catch (error) {
      setWorldsError(error instanceof Error ? error.message : String(error));
    }
  }, [selectedId]);

  const resolveWorldEntities = async () => {
    if (!selectedId) return;
    let mappings: unknown;
    try {
      mappings = JSON.parse(resolveMappingsText);
    } catch (error) {
      resolveAction.setError(error instanceof Error ? error.message : String(error));
      return;
    }
    await resolveAction.execute(() =>
      api<Record<string, unknown>>(`/v1/worlds/${selectedId}/entities/resolve`, { body: { mappings } }),
    );
    void loadWorldEntities();
  };

  React.useEffect(() => {
    if (tab === "entities" && selectedId) void loadWorldEntities();
  }, [tab, selectedId, loadWorldEntities]);

  // ---------------- global entity catalog ----------------
  const [catalog, setCatalog] = React.useState<EntityRecord[]>([]);
  const [entityId, setEntityId] = React.useState("");
  const [entityCreateText, setEntityCreateText] = React.useState(
    JSON.stringify(
      { canonical_id: "demo::ball", entity_type: "tracked_object", label: "Demo ball", aliases: ["ball-a"], metadata: {} },
      null,
      2,
    ),
  );
  const [entityPatchText, setEntityPatchText] = React.useState(
    JSON.stringify({ label: "Renamed ball", add_aliases: ["ball-primary"] }, null, 2),
  );
  const [entityResolveRef, setEntityResolveRef] = React.useState("ball-a");
  const entityAction = useAsync<unknown>();
  const resolveEntityAction = useAsync<unknown>();

  const loadCatalog = React.useCallback(async () => {
    try {
      const response = await api<{ entities: EntityRecord[] }>("/v1/entities", { query: { limit: 100 } });
      setCatalog(response.entities);
    } catch (error) {
      setWorldsError(error instanceof Error ? error.message : String(error));
    }
  }, []);

  React.useEffect(() => {
    if (tab === "entities") void loadCatalog();
  }, [tab, loadCatalog]);

  const createEntity = async () => {
    const parsed = parseJsonObject(entityCreateText, "entity");
    if (parsed.error) {
      entityAction.setError(parsed.error);
      return;
    }
    await entityAction.execute(() => api("/v1/entities", { body: parsed.value }));
    void loadCatalog();
  };

  const getEntity = async () => {
    if (!entityId.trim()) return;
    await entityAction.execute(() => api(`/v1/entities/${entityId.trim()}`));
  };

  const patchEntity = async () => {
    if (!entityId.trim()) return;
    const parsed = parseJsonObject(entityPatchText, "patch");
    if (parsed.error) {
      entityAction.setError(parsed.error);
      return;
    }
    await entityAction.execute(() => api(`/v1/entities/${entityId.trim()}`, { method: "PATCH", body: parsed.value }));
    void loadCatalog();
  };

  const deleteEntity = async () => {
    if (!entityId.trim()) return;
    await entityAction.execute(() => api(`/v1/entities/${entityId.trim()}`, { method: "DELETE" }));
    void loadCatalog();
  };

  const resolveEntity = async () => {
    if (!entityResolveRef.trim()) return;
    await resolveEntityAction.execute(() =>
      api("/v1/entities/resolve", { body: { reference: entityResolveRef.trim() } }),
    );
  };

  // ---------------- advice & budget ----------------
  const [advice, setAdvice] = React.useState<unknown>(null);
  const [budget, setBudget] = React.useState<unknown>(null);
  const [budgetInputs, setBudgetInputs] = React.useState({
    calibration_relative_uncertainty: "0.01",
    timing_uncertainty_s: "0.004",
    tracking_position_uncertainty: "1.5",
    tracking_correlation_time_s: "0.2",
    confidence_level: "0.95",
  });

  const getAdvice = async () => {
    if (!selectedId) return;
    setWorldsError(null);
    try {
      setAdvice(await api(`/v1/worlds/${selectedId}/advice`));
    } catch (error) {
      setWorldsError(error instanceof Error ? error.message : String(error));
    }
  };

  const getBudget = async () => {
    if (!selectedId) return;
    const numbers = readNumericFields([
      { label: "calibration_relative_uncertainty", raw: budgetInputs.calibration_relative_uncertainty },
      { label: "timing_uncertainty_s", raw: budgetInputs.timing_uncertainty_s },
      { label: "tracking_position_uncertainty", raw: budgetInputs.tracking_position_uncertainty },
      { label: "tracking_correlation_time_s", raw: budgetInputs.tracking_correlation_time_s },
      { label: "confidence_level", raw: budgetInputs.confidence_level },
    ]);
    if (numbers.error) {
      setWorldsError(numbers.error);
      return;
    }
    const [calibration, timing, tracking, correlation, confidenceLevel] = numbers.values;
    setWorldsError(null);
    try {
      setBudget(
        await api(`/v1/worlds/${selectedId}/uncertainty-budget`, {
          query: {
            calibration_relative_uncertainty: calibration,
            timing_uncertainty_s: timing,
            tracking_position_uncertainty: tracking,
            tracking_correlation_time_s: correlation,
            confidence_level: confidenceLevel,
          },
        }),
      );
    } catch (error) {
      setWorldsError(error instanceof Error ? error.message : String(error));
    }
  };

  return (
    <div>
      <PageHeader
        title="Worlds"
        description="A world is a stored analysis with an immutable revision history: correct it, query it, resolve its entities, and audit every change. Select a stored world or import the sample envelope to explore."
        icon={Boxes}
      >
        {worldsBusy && <LoadingInline label={worldsBusy} />}
        <Button variant="outline" size="sm" onClick={() => void loadWorlds()} disabled={worldsBusy === "list"}>
          <RefreshCw className={worldsBusy === "list" ? "size-4 animate-spin" : "size-4"} /> Refresh list
        </Button>
      </PageHeader>

      <ErrorNotice message={worldsError} className="mb-4" />

      <div className="grid gap-4 xl:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-base">
                <Database className="size-4" /> Stored worlds
              </CardTitle>
              <CardDescription>Every stored analysis. Select one to inspect it in the panels below.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="flex gap-2">
                <Input
                  value={selectedId}
                  onChange={(event) => setSelectedId(event.target.value)}
                  placeholder="analysis_id"
                  className="font-mono text-xs"
                />
                <Button variant="outline" onClick={() => void loadWorld()} disabled={worldsBusy === "world"}>
                  Load
                </Button>
              </div>
              <div className="max-h-[320px] space-y-2 overflow-y-auto pr-1 scrollbar-thin">
                {worlds.map((entry) => (
                  <div
                    key={entry.analysis_id}
                    className={`rounded-lg border p-3 text-xs transition-colors ${
                      selectedId === entry.analysis_id ? "border-primary/40 bg-primary/5" : ""
                    }`}
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        className="font-mono font-medium break-all hover:text-primary"
                        onClick={() => {
                          setSelectedId(entry.analysis_id);
                          void loadWorld(entry.analysis_id);
                        }}
                      >
                        {entry.analysis_id}
                      </button>
                      <Badge variant="muted">rev {entry.current_revision}</Badge>
                      <span className="ml-auto text-[11px] text-muted-foreground">{formatTime(entry.updated_at)}</span>
                    </div>
                    {entry.source ? (
                      <div className="mt-1 text-[11px] text-muted-foreground">source: {String(entry.source)}</div>
                    ) : null}
                    <div className="mt-2 flex gap-1.5">
                      <Button size="sm" variant="outline" onClick={() => { setSelectedId(entry.analysis_id); void loadWorld(entry.analysis_id); }}>
                        Inspect
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => void deleteWorld(entry.analysis_id)}>
                        <Trash2 className="size-3.5" /> Delete
                      </Button>
                    </div>
                  </div>
                ))}
                {worlds.length === 0 && (
                  <p className="rounded-lg border border-dashed p-4 text-center text-xs text-muted-foreground">
                    No worlds stored yet. Run an analysis or import a sample envelope.
                  </p>
                )}
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="text-base">Import a result envelope</CardTitle>
              <CardDescription>
                A new import is saved as revision 0. Re-importing under an existing analysis_id appends the next revision —
                nothing is ever overwritten.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="flex flex-wrap gap-2">
                <Button variant="outline" size="sm" onClick={() => setImportText(JSON.stringify(SAMPLE_ENVELOPE, null, 2))}>
                  Reset sample envelope
                </Button>
              </div>
              <Textarea
                value={importText}
                onChange={(event) => setImportText(event.target.value)}
                className="min-h-[190px] text-xs"
                spellCheck={false}
              />
              <div className="grid gap-2 sm:grid-cols-2">
                <div className="space-y-1">
                  <Label className="text-xs">reason</Label>
                  <Input value={importReason} onChange={(event) => setImportReason(event.target.value)} />
                </div>
                <div className="space-y-1">
                  <Label className="text-xs">metadata (JSON)</Label>
                  <Input value={importMetadata} onChange={(event) => setImportMetadata(event.target.value)} className="font-mono text-xs" />
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button onClick={() => void importWorld()} disabled={worldsBusy === "import"}>
                  <Save className="size-4" /> {worldsBusy === "import" ? "Importing…" : "Import world"}
                </Button>
                <CopyRequestButton
                  path="/v1/worlds"
                  build={() => ({
                    result: looseJson(importText),
                    reason: importReason || "console import",
                    metadata: looseJson(importMetadata) ?? {},
                  })}
                />
              </div>
              {importResult ? <JsonBlock value={importResult} maxHeight="16rem" actions={false} /> : null}
            </CardContent>
          </Card>
        </div>

        <div className="space-y-4">
          <Card>
            <CardHeader className="flex-row flex-wrap items-center justify-between gap-2">
              <div>
                <CardTitle className="text-base">Selected world</CardTitle>
                <CardDescription>The latest revision of the selected world, with its full result envelope.</CardDescription>
              </div>
              {world && (
                <Button variant="destructive" size="sm" onClick={() => void deleteWorld(world.analysis_id)}>
                  <Trash2 className="size-3.5" /> Delete world
                </Button>
              )}
            </CardHeader>
            <CardContent className="space-y-3">
              {world ? (
                <>
                  <div className="flex flex-wrap items-center gap-1.5 text-xs">
                    <Badge variant="default">{world.analysis_id}</Badge>
                    <Badge variant="muted">revision {world.revision}</Badge>
                    <span className="text-muted-foreground">parent: {String(world.parent_revision ?? "—")}</span>
                    <span className="text-muted-foreground">· {world.reason}</span>
                  </div>
                  <ResultExplorer value={world.result} title="Latest result envelope" />
                  {world.changes && world.changes.length > 0 && (
                    <div>
                      <div className="mb-1 text-xs font-medium text-muted-foreground">Revision audit changes</div>
                      <JsonBlock value={world.changes} maxHeight="12rem" actions={false} />
                    </div>
                  )}
                  <JsonBlock value={world} maxHeight="20rem" filename={`world-${world.analysis_id}-r${world.revision}.json`} />
                </>
              ) : (
                <p className="rounded-lg border border-dashed p-6 text-center text-xs text-muted-foreground">
                  Select a stored world or import the sample envelope to begin.
                </p>
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      <div className="mt-6">
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList className="flex-wrap">
            <TabsTrigger value="revisions"><GitBranch className="size-3.5" /> Revisions & graph</TabsTrigger>
            <TabsTrigger value="corrections"><Wrench className="size-3.5" /> Corrections</TabsTrigger>
            <TabsTrigger value="query"><Boxes className="size-3.5" /> Query</TabsTrigger>
            <TabsTrigger value="entities"><Users className="size-3.5" /> Entities</TabsTrigger>
            <TabsTrigger value="advice">Advice & error budget</TabsTrigger>
          </TabsList>

          <TabsContent value="revisions">
            {!selectedId ? (
              <EmptySelection />
            ) : (
              <div className="grid gap-4 xl:grid-cols-2">
                <Card>
                  <CardHeader className="flex-row items-end justify-between gap-2">
                    <div>
                      <CardTitle className="text-base">Revision history</CardTitle>
                      <CardDescription>Every saved revision. Older revisions stay readable and are never overwritten.</CardDescription>
                    </div>
                    <Button variant="outline" size="sm" onClick={() => void loadRevisions()}>
                      <RefreshCw className="size-4" /> Load
                    </Button>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <div className="flex flex-wrap gap-2">
                      <Input
                        value={revisionNumber}
                        onChange={(event) => setRevisionNumber(event.target.value)}
                        placeholder="revision number"
                        className="w-40 font-mono text-xs"
                      />
                      <Button variant="outline" onClick={() => void loadRevision()}>View revision</Button>
                    </div>
                    <div className="space-y-2">
                      {revisions.map((revision) => (
                        <div key={String(revision.revision)} className="flex flex-wrap items-center gap-2 rounded-lg border p-2 text-xs">
                          <Badge variant="muted">r{String(revision.revision)}</Badge>
                          <span className="font-mono">{String(revision.reason ?? "—")}</span>
                          <span className="text-muted-foreground">{formatTime(Number(revision.created_at))}</span>
                          <Button
                            size="sm"
                            variant="outline"
                            className="ml-auto"
                            onClick={() => {
                              setRevisionNumber(String(revision.revision));
                              void api<unknown>(`/v1/worlds/${selectedId}/revisions/${String(revision.revision)}`).then(setRevisionRecord);
                            }}
                          >
                            View
                          </Button>
                        </div>
                      ))}
                    </div>
                    {revisionRecord !== null && <JsonBlock value={revisionRecord} maxHeight="22rem" />}
                  </CardContent>
                </Card>

                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">World graph</CardTitle>
                    <CardDescription>The world as a typed graph of entities, measurements and their evidence links.</CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <div className="flex flex-wrap gap-2">
                      <Input
                        value={graphRevision}
                        onChange={(event) => setGraphRevision(event.target.value)}
                        placeholder="revision (optional)"
                        className="w-44 font-mono text-xs"
                      />
                      <Button variant="outline" onClick={() => void loadGraph()}>Build graph</Button>
                    </div>
                    {graph !== null ? (
                      <JsonBlock value={graph} maxHeight="26rem" filename="world-graph.json" />
                    ) : (
                      <p className="text-xs text-muted-foreground">Load revisions and graph for the selected world.</p>
                    )}
                  </CardContent>
                </Card>
              </div>
            )}
          </TabsContent>

          <TabsContent value="corrections">
            {!selectedId ? (
              <EmptySelection />
            ) : (
              <div className="grid gap-4 xl:grid-cols-2">
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Apply a correction</CardTitle>
                    <CardDescription>
                      Corrections are stored as a new revision with an audited change list — the previous one remains intact.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <div className="grid gap-2 sm:grid-cols-2">
                      <div className="space-y-1.5">
                        <Label>correction kind</Label>
                        <Select value={correctionKind} onChange={(event) => setCorrectionKind(event.target.value)}>
                          {Object.keys(CORRECTION_EXAMPLES).map((kind) => (
                            <option key={kind} value={kind}>{kind}</option>
                          ))}
                          <option value="custom">custom JSON</option>
                        </Select>
                      </div>
                      <div className="space-y-1.5">
                        <Label>reason (optional)</Label>
                        <Input value={correctionReason} onChange={(event) => setCorrectionReason(event.target.value)} />
                      </div>
                    </div>
                    <Textarea
                      value={correctionText}
                      onChange={(event) => setCorrectionText(event.target.value)}
                      className="min-h-[230px] text-xs"
                      spellCheck={false}
                    />
                    <ErrorNotice message={correctionAction.error} />
                    <Button onClick={() => void applyCorrection()} disabled={correctionAction.loading}>
                      <Wrench className="size-4" /> {correctionAction.loading ? "Applying…" : "Apply correction"}
                    </Button>
                  </CardContent>
                </Card>
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Correction result</CardTitle>
                    <CardDescription>
                      New revision record, changes list, and recomputed envelope.
                    </CardDescription>
                  </CardHeader>
                  <CardContent>
                    {correctionAction.data ? (
                      <div className="space-y-3">
                        <div className="flex flex-wrap gap-1.5 text-xs">
                          <Badge variant="muted">revision {correctionAction.data.revision}</Badge>
                          <Badge variant="muted">parent {String(correctionAction.data.parent_revision ?? "—")}</Badge>
                          {correctionAction.data.reason ? (
                            <Badge variant="outline">reason: {String(correctionAction.data.reason)}</Badge>
                          ) : null}
                        </div>
                        <JsonBlock value={correctionAction.data} maxHeight="28rem" />
                      </div>
                    ) : (
                      <p className="text-xs text-muted-foreground">
                        Choose a correction kind, edit its JSON, and apply. Recomputes follow the documented correction contract.
                      </p>
                    )}
                  </CardContent>
                </Card>
              </div>
            )}
          </TabsContent>

          <TabsContent value="query">
            {!selectedId ? (
              <EmptySelection />
            ) : (
              <div className="grid gap-4 xl:grid-cols-2">
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Query the world</CardTitle>
                    <CardDescription>
                      Filter this world&apos;s observations, measurements and events by time range, status, quantity,
                      event type or evidence id.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <Textarea
                      value={queryText}
                      onChange={(event) => setQueryText(event.target.value)}
                      className="min-h-[160px] text-xs"
                      spellCheck={false}
                    />
                    <Button onClick={() => void runQuery()} disabled={queryAction.loading}>
                      <Boxes className="size-4" /> {queryAction.loading ? "Querying…" : "Run query"}
                    </Button>
                    <ErrorNotice message={queryAction.error} />
                  </CardContent>
                </Card>
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Query result</CardTitle>
                  </CardHeader>
                  <CardContent>
                    {queryAction.data ? (
                      <JsonBlock value={queryAction.data} maxHeight="30rem" filename="world-query.json" />
                    ) : (
                      <p className="text-xs text-muted-foreground">Run a query to see matching observations, measurements, events, relationships, and evidence links.</p>
                    )}
                  </CardContent>
                </Card>
              </div>
            )}
          </TabsContent>

          <TabsContent value="entities">
            <div className="grid gap-4 xl:grid-cols-2">
              <div className="space-y-4">
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Entities in this world</CardTitle>
                    <CardDescription>
                      Objects the world tracks, and their links to the shared canonical catalog.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    {selectedId ? (
                      <>
                        <div className="flex items-center gap-2">
                          <Button variant="outline" size="sm" onClick={() => void loadWorldEntities()}>Load entities</Button>
                          <Badge variant="muted">{worldEntities.length} entities</Badge>
                        </div>
                        <div className="space-y-2">
                          {worldEntities.map((entity, index) => (
                            <div key={String(entity.id ?? index)} className="flex flex-wrap items-center gap-2 rounded-lg border p-2 text-xs">
                              <span className="font-mono font-medium break-all">{String(entity.id ?? "—")}</span>
                              <Badge variant="outline">{String(entity.entity_type ?? "—")}</Badge>
                              <span>{String(entity.label ?? "")}</span>
                              {entity.canonical_id ? (
                                <Badge variant="success">→ {String(entity.canonical_id)}</Badge>
                              ) : (
                                <Badge variant="muted">unresolved</Badge>
                              )}
                            </div>
                          ))}
                        </div>
                        <Textarea
                          value={resolveMappingsText}
                          onChange={(event) => setResolveMappingsText(event.target.value)}
                          className="min-h-[120px] text-xs"
                          spellCheck={false}
                        />
                        <Button onClick={() => void resolveWorldEntities()} disabled={resolveAction.loading}>
                          Resolve mappings
                        </Button>
                        <ErrorNotice message={resolveAction.error} />
                        {resolveAction.data && <JsonBlock value={resolveAction.data} maxHeight="18rem" />}
                      </>
                    ) : (
                      <EmptySelection />
                    )}
                  </CardContent>
                </Card>
              </div>

              <div className="space-y-4">
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Canonical entity catalog</CardTitle>
                    <CardDescription>Entities shared across all worlds. Create, update, resolve or delete them here.</CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <div className="flex flex-wrap gap-1.5">
                      {catalog.map((entity) => (
                        <button
                          key={entity.canonical_id}
                          type="button"
                          onClick={() => setEntityId(entity.canonical_id)}
                          className={`rounded-full border px-2 py-0.5 font-mono text-[11px] ${
                            entityId === entity.canonical_id ? "border-primary/40 bg-primary/15 text-primary" : "text-muted-foreground hover:bg-muted"
                          }`}
                        >
                          {entity.canonical_id}
                        </button>
                      ))}
                      {catalog.length === 0 && <span className="text-xs text-muted-foreground">Catalog empty.</span>}
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <Input
                        value={entityId}
                        onChange={(event) => setEntityId(event.target.value)}
                        placeholder="canonical_id"
                        className="max-w-[220px] font-mono text-xs"
                      />
                      <Button variant="outline" size="sm" onClick={() => void getEntity()}>Load</Button>
                      <Button variant="outline" size="sm" onClick={() => void patchEntity()} disabled={entityAction.loading}>Update</Button>
                      <Button variant="outline" size="sm" onClick={() => void deleteEntity()} disabled={entityAction.loading}>
                        <Trash2 className="size-3.5" /> Delete
                      </Button>
                    </div>
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div className="space-y-1.5">
                        <Label className="text-xs">New entity (JSON)</Label>
                        <Textarea
                          value={entityCreateText}
                          onChange={(event) => setEntityCreateText(event.target.value)}
                          className="min-h-[150px] text-xs"
                        />
                        <Button size="sm" onClick={() => void createEntity()} disabled={entityAction.loading}>Save entity</Button>
                      </div>
                      <div className="space-y-1.5">
                        <Label className="text-xs">Update body (JSON)</Label>
                        <Textarea
                          value={entityPatchText}
                          onChange={(event) => setEntityPatchText(event.target.value)}
                          className="min-h-[110px] text-xs"
                        />
                        <Label className="text-xs">Resolve a reference</Label>
                        <div className="flex gap-2">
                          <Input value={entityResolveRef} onChange={(event) => setEntityResolveRef(event.target.value)} />
                          <Button size="sm" variant="outline" onClick={() => void resolveEntity()} disabled={resolveEntityAction.loading}>
                            Resolve
                          </Button>
                        </div>
                        {resolveEntityAction.data !== null && (
                          <JsonBlock value={resolveEntityAction.data} maxHeight="12rem" actions={false} />
                        )}
                      </div>
                    </div>
                    <ErrorNotice message={entityAction.error ?? resolveEntityAction.error} />
                    {entityAction.data !== null && <JsonBlock value={entityAction.data} maxHeight="16rem" actions={false} />}
                  </CardContent>
                </Card>
              </div>
            </div>
          </TabsContent>

          <TabsContent value="advice">
            {!selectedId ? (
              <EmptySelection />
            ) : (
              <div className="grid gap-4 xl:grid-cols-2">
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">What to observe next</CardTitle>
                    <CardDescription>Recommendations for tightening this world&apos;s weakest measurements.</CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <Button onClick={() => void getAdvice()}>Fetch advice</Button>
                    {advice !== null && <JsonBlock value={advice} maxHeight="30rem" filename="advice.json" />}
                  </CardContent>
                </Card>
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Uncertainty budget</CardTitle>
                    <CardDescription>
                      How each error source — calibration, timing, tracking — contributes to the total uncertainty.
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-3">
                    <div className="grid gap-2 sm:grid-cols-2">
                      {(
                        [
                          ["calibration_relative_uncertainty", "calibration_relative_uncertainty"],
                          ["timing_uncertainty_s", "timing_uncertainty_s"],
                          ["tracking_position_uncertainty", "tracking_position_uncertainty"],
                          ["tracking_correlation_time_s", "tracking_correlation_time_s"],
                          ["confidence_level", "confidence_level"],
                        ] as const
                      ).map(([key, label]) => (
                        <div key={key} className="space-y-1">
                          <Label className="text-xs">{label}</Label>
                          <Input
                            value={budgetInputs[key]}
                            onChange={(event) =>
                              setBudgetInputs((current) => ({ ...current, [key]: event.target.value }))
                            }
                          />
                        </div>
                      ))}
                    </div>
                    <Button onClick={() => void getBudget()}>Compute error budget</Button>
                    {budget !== null && <JsonBlock value={budget} maxHeight="30rem" filename="uncertainty-budget.json" />}
                  </CardContent>
                </Card>
              </div>
            )}
          </TabsContent>
        </Tabs>
      </div>
    </div>
  );
}

function EmptySelection() {
  return (
    <div className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
      Select or import a world first.
    </div>
  );
}
