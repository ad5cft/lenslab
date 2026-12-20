"use client";

import * as React from "react";
import { Boxes, BrainCircuit, Calculator, FlaskConical, Gavel, Lightbulb, Play, Star, Wrench } from "lucide-react";
import { api } from "@/lib/api";
import { useAsync, parseJsonObject } from "@/lib/hooks";
import { SAMPLE_ENVELOPE, TOOL_SAMPLES } from "@/lib/samples";
import { PageHeader } from "@/components/app-shell";
import { ErrorNotice, LoadingInline } from "@/components/api-feedback";
import { JsonBlock } from "@/components/json-block";
import { CopyRequestButton } from "@/components/copy-request";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { formatNumber, readNumericFields } from "@/lib/utils";

type SourceMode = "analysis_id" | "envelope";

function ModelCompareView({ data }: { data: Record<string, unknown> }) {
  const models = Array.isArray(data.models) ? (data.models as Array<Record<string, unknown>>) : [];
  const ranking = Array.isArray(data.ranking) ? (data.ranking as string[]) : [];
  const plausible = Array.isArray(data.plausible_models) ? (data.plausible_models as string[]) : [];
  const warnings = Array.isArray(data.warnings) ? (data.warnings as unknown[]) : [];
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Best model</CardDescription>
            <CardTitle className="text-xl">{String(data.best_model ?? "—")}</CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">
            criterion: {String(data.selection_criterion ?? "—")}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Ranking</CardDescription>
            <CardTitle className="text-sm font-medium">{ranking.join(" > ") || "—"}</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-1">
            {plausible.map((name) => (
              <Badge key={name} variant="outline">{name}</Badge>
            ))}
          </CardContent>
        </Card>
        <Card>
          <CardHeader className="pb-2">
            <CardDescription>Weights</CardDescription>
            <CardTitle className="text-sm font-medium">
              sum = {String(data.weights_sum_to_one ?? "—")}
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-muted-foreground">ΔAICc/AICc and ΔBIC weights per candidate.</CardContent>
        </Card>
      </div>
      {warnings.length > 0 && (
        <div className="rounded-md border border-warning/30 bg-warning/10 p-3 text-xs text-warning">
          {warnings.map((warning, index) => (
            <div key={index}>{String(warning)}</div>
          ))}
        </div>
      )}
      <div className="overflow-hidden rounded-lg border">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Model</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>k</TableHead>
              <TableHead>SSE</TableHead>
              <TableHead>RMSE</TableHead>
              <TableHead>R²</TableHead>
              <TableHead>AICc</TableHead>
              <TableHead>BIC</TableHead>
              <TableHead>Weight</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {models.map((model) => (
              <TableRow key={String(model.name)}>
                <TableCell className="font-mono text-xs">{String(model.name)}</TableCell>
                <TableCell>
                  <Badge variant={model.fit_status === "ok" ? "success" : "warning"}>{String(model.fit_status)}</Badge>
                </TableCell>
                <TableCell className="font-mono text-xs">{String(model.parameter_count ?? "—")}</TableCell>
                <TableCell className="font-mono text-xs">{formatNumber(model.sse, 3)}</TableCell>
                <TableCell className="font-mono text-xs">{formatNumber(model.rmse, 4)}</TableCell>
                <TableCell className="font-mono text-xs">{formatNumber(model.r_squared, 4)}</TableCell>
                <TableCell className="font-mono text-xs">{formatNumber(model.aicc, 2)}</TableCell>
                <TableCell className="font-mono text-xs">{formatNumber(model.bic, 2)}</TableCell>
                <TableCell className="font-mono text-xs">{formatNumber(model.weight, 3)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}

function EnvelopeSource({
  mode,
  setMode,
  analysisId,
  setAnalysisId,
  envelopeText,
  setEnvelopeText,
  placeholderId = "stored world analysis_id",
}: {
  mode: SourceMode;
  setMode: (mode: SourceMode) => void;
  analysisId: string;
  setAnalysisId: (value: string) => void;
  envelopeText: string;
  setEnvelopeText: (value: string) => void;
  placeholderId?: string;
}) {
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-end gap-3">
        <div className="space-y-1.5">
          <Label className="text-xs">source</Label>
          <Select value={mode} onChange={(event) => setMode(event.target.value as SourceMode)} className="w-40">
            <option value="analysis_id">stored analysis_id</option>
            <option value="envelope">inline envelope</option>
          </Select>
        </div>
        {mode === "analysis_id" ? (
          <div className="min-w-[220px] flex-1 space-y-1.5">
            <Label className="text-xs">analysis_id</Label>
            <Input value={analysisId} onChange={(event) => setAnalysisId(event.target.value)} placeholder={placeholderId} className="font-mono text-xs" />
          </div>
        ) : (
          <Button variant="outline" size="sm" onClick={() => setEnvelopeText(JSON.stringify(SAMPLE_ENVELOPE, null, 2))}>
            Reset sample envelope
          </Button>
        )}
      </div>
      {mode === "envelope" && (
        <Textarea
          value={envelopeText}
          onChange={(event) => setEnvelopeText(event.target.value)}
          className="min-h-[150px] text-xs"
          spellCheck={false}
        />
      )}
    </div>
  );
}

function buildEnvelopeSource(
  mode: SourceMode,
  analysisId: string,
  envelopeText: string,
): { payload: Record<string, unknown> | null; error: string | null } {
  if (mode === "analysis_id") {
    if (!analysisId.trim()) return { payload: null, error: "analysis_id is required for stored-world mode" };
    return { payload: { analysis_id: analysisId.trim() }, error: null };
  }
  const parsed = parseJsonObject(envelopeText, "result envelope");
  if (parsed.error) return { payload: null, error: parsed.error };
  if (!parsed.value?.world_model) return { payload: null, error: "envelope must contain a world_model" };
  return { payload: { result: parsed.value }, error: null };
}

/** Parse JSON leniently for the cURL body preview; the raw text is kept when it
 *  does not parse so the copied command still reflects what is on screen. */
function looseJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

/** Parse a textarea that must hold a JSON array, with a readable failure. */
function safeJsonArray(text: string, label: string): { value: unknown[] | null; error: string | null } {
  try {
    const parsed = JSON.parse(text);
    if (!Array.isArray(parsed)) return { value: null, error: `${label} must be a JSON array of numbers` };
    return { value: parsed, error: null };
  } catch (error) {
    return { value: null, error: `${label}: ${error instanceof Error ? error.message : String(error)}` };
  }
}

export default function ToolsPage() {
  const [tab, setTab] = React.useState("compare");

  // ---- model comparison ----
  const [compareInput, setCompareInput] = React.useState(JSON.stringify(TOOL_SAMPLES.compare.input, null, 2));
  const [compareParams, setCompareParams] = React.useState(JSON.stringify(TOOL_SAMPLES.compare.parameters, null, 2));
  const [compareId, setCompareId] = React.useState("compare-demo");
  const compareAction = useAsync<Record<string, unknown>>();
  const runCompare = async () => {
    const input = parseJsonObject(compareInput, "input");
    if (input.error) return compareAction.setError(input.error);
    const params = parseJsonObject(compareParams, "parameters");
    if (params.error) return compareAction.setError(params.error);
    await compareAction.execute(() =>
      api<Record<string, unknown>>("/v1/models/compare", {
        body: { analysis_id: compareId || undefined, input: input.value, parameters: params.value },
      }),
    );
  };

  // ---- uncertainty ----
  const [uncMode, setUncMode] = React.useState<SourceMode>("envelope");
  const [uncAnalysisId, setUncAnalysisId] = React.useState("");
  const [uncEnvelope, setUncEnvelope] = React.useState(JSON.stringify(SAMPLE_ENVELOPE, null, 2));
  const [uncInputs, setUncInputs] = React.useState({
    calibration_relative_uncertainty: "0.01",
    timing_uncertainty_s: "0.004",
    tracking_position_uncertainty: "1.5",
    tracking_correlation_time_s: "0.2",
    confidence_level: "0.95",
  });
  const uncertaintyAction = useAsync<Record<string, unknown>>();
  const runUncertainty = async () => {
    const source = buildEnvelopeSource(uncMode, uncAnalysisId, uncEnvelope);
    if (source.error || !source.payload) return uncertaintyAction.setError(source.error);
    const numbers = readNumericFields([
      { label: "calibration_relative_uncertainty", raw: uncInputs.calibration_relative_uncertainty },
      { label: "timing_uncertainty_s", raw: uncInputs.timing_uncertainty_s },
      { label: "tracking_position_uncertainty", raw: uncInputs.tracking_position_uncertainty },
      { label: "tracking_correlation_time_s", raw: uncInputs.tracking_correlation_time_s },
      { label: "confidence_level", raw: uncInputs.confidence_level },
    ]);
    if (numbers.error) return uncertaintyAction.setError(numbers.error);
    const [calibration, timing, tracking, correlation, confidenceLevel] = numbers.values;
    await uncertaintyAction.execute(() =>
      api<Record<string, unknown>>("/v1/uncertainties/propagate", {
        body: {
          ...source.payload,
          uncertainty: {
            calibration_relative_uncertainty: calibration,
            timing_uncertainty_s: timing,
            tracking_position_uncertainty: tracking,
            tracking_correlation_time_s: correlation,
            confidence_level: confidenceLevel,
          },
        },
      }),
    );
  };

  // ---- advice ----
  const [adviceMode, setAdviceMode] = React.useState<SourceMode>("envelope");
  const [adviceAnalysisId, setAdviceAnalysisId] = React.useState("");
  const [adviceEnvelope, setAdviceEnvelope] = React.useState(JSON.stringify(SAMPLE_ENVELOPE, null, 2));
  const [adviceTiming, setAdviceTiming] = React.useState(JSON.stringify(TOOL_SAMPLES.advice.timing, null, 2));
  const [adviceCalibration, setAdviceCalibration] = React.useState(JSON.stringify(TOOL_SAMPLES.advice.calibration, null, 2));
  const adviceAction = useAsync<Record<string, unknown>>();
  const runAdvice = async () => {
    const source = buildEnvelopeSource(adviceMode, adviceAnalysisId, adviceEnvelope);
    if (source.error || !source.payload) return adviceAction.setError(source.error);
    const timing = parseJsonObject(adviceTiming, "timing");
    if (timing.error) return adviceAction.setError(timing.error);
    const calibration = parseJsonObject(adviceCalibration, "calibration");
    if (calibration.error) return adviceAction.setError(calibration.error);
    await adviceAction.execute(() =>
      api<Record<string, unknown>>("/v1/advice", {
        body: { ...source.payload, timing: timing.value, calibration: calibration.value },
      }),
    );
  };

  // ---- experiment planning ----
  const [planMode, setPlanMode] = React.useState("parameter_estimation");
  const [planExistingX, setPlanExistingX] = React.useState(JSON.stringify(TOOL_SAMPLES.plan.existing_x));
  const [planModel, setPlanModel] = React.useState("linear");
  const [planBudget, setPlanBudget] = React.useState("2");
  const [planObjective, setPlanObjective] = React.useState("D");
  const [planTarget, setPlanTarget] = React.useState("slope");
  const [planSigma, setPlanSigma] = React.useState("1.0");
  const [planCandidates, setPlanCandidates] = React.useState("120");
  const [planDiscX, setPlanDiscX] = React.useState("[0,0.5,1,1.5,2,2.5,3,3.5,4]");
  const [planDiscY, setPlanDiscY] = React.useState("[1.02,1.21,1.42,1.55,1.73,1.88,2.01,2.17,2.31]");
  const [planModelA, setPlanModelA] = React.useState("linear");
  const [planModelB, setPlanModelB] = React.useState("quadratic");
  const [planSourceMode, setPlanSourceMode] = React.useState<SourceMode>("envelope");
  const [planAnalysisId, setPlanAnalysisId] = React.useState("");
  const [planEnvelope, setPlanEnvelope] = React.useState(JSON.stringify(SAMPLE_ENVELOPE, null, 2));
  const [planBudgetInputs, setPlanBudgetInputs] = React.useState({
    calibration_relative_uncertainty: "0.01",
    timing_uncertainty_s: "0.004",
    tracking_position_uncertainty: "1.5",
    tracking_correlation_time_s: "0.2",
    confidence_level: "0.95",
  });
  const planAction = useAsync<Record<string, unknown>>();

  const runPlan = async () => {
    const planNumbers = readNumericFields([
      { label: "budget", raw: planBudget, integer: true },
      { label: "candidate_count", raw: planCandidates, integer: true },
      { label: "noise_sigma", raw: planSigma },
    ]);
    if (planNumbers.error) return planAction.setError(planNumbers.error);
    const [budget, candidateCount, noiseSigma] = planNumbers.values;

    let payload: Record<string, unknown>;
    if (planMode === "parameter_estimation") {
      const parsedX = safeJsonArray(planExistingX, "existing_x");
      if (parsedX.error) return planAction.setError(parsedX.error);
      payload = {
        mode: "parameter_estimation",
        existing_x: parsedX.value,
        model: planModel,
        budget,
        objective: planObjective,
        target_parameter: planTarget,
        noise_sigma: noiseSigma,
        candidate_count: candidateCount,
      };
    } else if (planMode === "model_discrimination") {
      const parsedX = safeJsonArray(planDiscX, "x");
      if (parsedX.error) return planAction.setError(parsedX.error);
      const parsedY = safeJsonArray(planDiscY, "y");
      if (parsedY.error) return planAction.setError(parsedY.error);
      payload = {
        mode: "model_discrimination",
        x: parsedX.value,
        y: parsedY.value,
        model_a: planModelA,
        model_b: planModelB,
        budget,
        candidate_count: candidateCount,
      };
    } else {
      const source = buildEnvelopeSource(planSourceMode, planAnalysisId, planEnvelope);
      if (source.error || !source.payload) return planAction.setError(source.error);
      const driverNumbers = readNumericFields([
        { label: "calibration_relative_uncertainty", raw: planBudgetInputs.calibration_relative_uncertainty },
        { label: "timing_uncertainty_s", raw: planBudgetInputs.timing_uncertainty_s },
        { label: "tracking_position_uncertainty", raw: planBudgetInputs.tracking_position_uncertainty },
        { label: "tracking_correlation_time_s", raw: planBudgetInputs.tracking_correlation_time_s },
        { label: "confidence_level", raw: planBudgetInputs.confidence_level },
      ]);
      if (driverNumbers.error) return planAction.setError(driverNumbers.error);
      const [calibration, timing, tracking, correlation, confidenceLevel] = driverNumbers.values;
      payload = {
        ...source.payload,
        calibration_relative_uncertainty: calibration,
        timing_uncertainty_s: timing,
        tracking_position_uncertainty: tracking,
        tracking_correlation_time_s: correlation,
        confidence_level: confidenceLevel,
      };
    }
    await planAction.execute(() => api<Record<string, unknown>>("/v1/experiments/plan", { body: payload }));
  };

  // ---- validation ----
  const [validateModel, setValidateModel] = React.useState("linear");
  const [validateTrials, setValidateTrials] = React.useState("80");
  const [validateBudget, setValidateBudget] = React.useState("2");
  const [validateSeed, setValidateSeed] = React.useState("11");
  const [validateSigma, setValidateSigma] = React.useState("0.05");
  const validateAction = useAsync<Record<string, unknown>>();
  const runValidate = async () => {
    const numbers = readNumericFields([
      { label: "trials", raw: validateTrials, integer: true },
      { label: "budget", raw: validateBudget, integer: true },
      { label: "seed", raw: validateSeed, integer: true },
      { label: "noise_sigma", raw: validateSigma },
    ]);
    if (numbers.error) return validateAction.setError(numbers.error);
    const [trials, budget, seed, noiseSigma] = numbers.values;
    await validateAction.execute(() =>
      api<Record<string, unknown>>("/v1/experiments/validate", {
        body: {
          model: validateModel,
          trials,
          budget,
          seed,
          noise_sigma: noiseSigma,
        },
      }),
    );
  };

  // ---- world view utility ----
  const [wvText, setWvText] = React.useState(JSON.stringify(SAMPLE_ENVELOPE, null, 2));
  const [wvWrap, setWvWrap] = React.useState(true);
  const worldViewAction = useAsync<Record<string, unknown>>();
  const runWorldView = async () => {
    const parsed = parseJsonObject(wvText, "envelope");
    if (parsed.error) return worldViewAction.setError(parsed.error);
    const body = wvWrap ? { result: parsed.value } : parsed.value;
    await worldViewAction.execute(() => api<Record<string, unknown>>("/v1/world-view", { body }));
  };

  return (
    <div>
      <PageHeader
        title="Analysis tools"
        description="Model selection, error budgets, active-observation advice, optimal experiment planning, prospective validation, and world-view projection."
        icon={Wrench}
      />

      <Tabs value={tab} onValueChange={setTab}>
        <TabsList className="flex-wrap">
          <TabsTrigger value="compare"><FlaskConical className="size-3.5" /> Model compare</TabsTrigger>
          <TabsTrigger value="uncertainty"><Calculator className="size-3.5" /> Uncertainty</TabsTrigger>
          <TabsTrigger value="advice"><Lightbulb className="size-3.5" /> Advice</TabsTrigger>
          <TabsTrigger value="plan"><BrainCircuit className="size-3.5" /> Experiment plan</TabsTrigger>
          <TabsTrigger value="validate"><Gavel className="size-3.5" /> Validate</TabsTrigger>
          <TabsTrigger value="worldview"><Boxes className="size-3.5" /> World view</TabsTrigger>
        </TabsList>

        <TabsContent value="compare">
          <div className="grid gap-4 xl:grid-cols-[minmax(0,0.95fr)_minmax(0,1.05fr)]">
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Compare models</CardTitle>
                <CardDescription>
                  Fits linear, quadratic, exponential, power-law, and sinusoid candidates with AIC/AICc/BIC, weights, residual diagnostics.{" "}
                  <span className="font-mono text-[11px]">POST /v1/models/compare</span>
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="space-y-1.5">
                  <Label>analysis_id</Label>
                  <Input value={compareId} onChange={(event) => setCompareId(event.target.value)} />
                </div>
                <div className="space-y-1.5">
                  <Label>input (CSV or series JSON)</Label>
                  <Textarea
                    value={compareInput}
                    onChange={(event) => setCompareInput(event.target.value)}
                    className="min-h-[150px] text-xs"
                    spellCheck={false}
                  />
                </div>
                <div className="space-y-1.5">
                  <Label>parameters</Label>
                  <Textarea
                    value={compareParams}
                    onChange={(event) => setCompareParams(event.target.value)}
                    className="min-h-[80px] text-xs"
                    spellCheck={false}
                  />
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Button onClick={() => void runCompare()} disabled={compareAction.loading}>
                    <Play className="size-4" /> {compareAction.loading ? "Fitting…" : "Compare models"}
                  </Button>
                  <CopyRequestButton
                    path="/v1/models/compare"
                    build={() => ({
                      analysis_id: compareId || undefined,
                      input: looseJson(compareInput),
                      parameters: looseJson(compareParams),
                    })}
                  />
                </div>
                <ErrorNotice message={compareAction.error} />
              </CardContent>
            </Card>
            <div className="space-y-4">
              {compareAction.data ? (
                <>
                  <Card>
                    <CardHeader>
                      <CardTitle className="text-base">Model comparison</CardTitle>
                    </CardHeader>
                    <CardContent>
                      <ModelCompareView data={compareAction.data} />
                    </CardContent>
                  </Card>
                  <Card>
                    <CardHeader>
                      <CardTitle className="text-base">Raw response</CardTitle>
                    </CardHeader>
                    <CardContent>
                      <JsonBlock value={compareAction.data} maxHeight="30rem" filename="model-comparison.json" />
                    </CardContent>
                  </Card>
                </>
              ) : (
                <EmptyTool icon={FlaskConical} text="Compare candidate models to see rankings, weights, and residual diagnostics." />
              )}
            </div>
          </div>
        </TabsContent>

        <TabsContent value="uncertainty">
          <div className="grid gap-4 xl:grid-cols-[minmax(0,0.95fr)_minmax(0,1.05fr)]">
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Propagate uncertainty</CardTitle>
                <CardDescription>
                  First-order statistical/calibration/timing/correlated-tracking components in quadrature with explicit assumptions.{" "}
                  <span className="font-mono text-[11px]">POST /v1/uncertainties/propagate</span>
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <EnvelopeSource
                  mode={uncMode}
                  setMode={setUncMode}
                  analysisId={uncAnalysisId}
                  setAnalysisId={setUncAnalysisId}
                  envelopeText={uncEnvelope}
                  setEnvelopeText={setUncEnvelope}
                />
                <div className="grid gap-2 sm:grid-cols-2">
                  {(Object.keys(uncInputs) as Array<keyof typeof uncInputs>).map((key) => (
                    <div key={key} className="space-y-1">
                      <Label className="text-xs">{key}</Label>
                      <Input
                        value={uncInputs[key]}
                        onChange={(event) => setUncInputs((current) => ({ ...current, [key]: event.target.value }))}
                      />
                    </div>
                  ))}
                </div>
                <Button onClick={() => void runUncertainty()} disabled={uncertaintyAction.loading}>
                  <Calculator className="size-4" /> {uncertaintyAction.loading ? "Propagating…" : "Propagate uncertainty"}
                </Button>
                <ErrorNotice message={uncertaintyAction.error} />
              </CardContent>
            </Card>
            <div className="space-y-4">
              {uncertaintyAction.data ? (
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Error budget report</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <JsonBlock value={uncertaintyAction.data} maxHeight="34rem" filename="error-budget.json" />
                  </CardContent>
                </Card>
              ) : (
                <EmptyTool icon={Calculator} text="Provide a stored analysis_id or an inline envelope, plus uncertainty inputs." />
              )}
            </div>
          </div>
        </TabsContent>

        <TabsContent value="advice">
          <div className="grid gap-4 xl:grid-cols-[minmax(0,0.95fr)_minmax(0,1.05fr)]">
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Observation advice</CardTitle>
                <CardDescription>
                  Quality diagnostics, evidence gaps, prioritized recommendations with heuristic expected information gain.{" "}
                  <span className="font-mono text-[11px]">POST /v1/advice</span>
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <EnvelopeSource
                  mode={adviceMode}
                  setMode={setAdviceMode}
                  analysisId={adviceAnalysisId}
                  setAnalysisId={setAdviceAnalysisId}
                  envelopeText={adviceEnvelope}
                  setEnvelopeText={setAdviceEnvelope}
                />
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <Label className="text-xs">timing (optional JSON)</Label>
                    <Textarea
                      value={adviceTiming}
                      onChange={(event) => setAdviceTiming(event.target.value)}
                      className="min-h-[120px] text-xs"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <Label className="text-xs">calibration (optional JSON)</Label>
                    <Textarea
                      value={adviceCalibration}
                      onChange={(event) => setAdviceCalibration(event.target.value)}
                      className="min-h-[120px] text-xs"
                    />
                  </div>
                </div>
                <Button onClick={() => void runAdvice()} disabled={adviceAction.loading}>
                  <Lightbulb className="size-4" /> {adviceAction.loading ? "Building advice…" : "Get advice"}
                </Button>
                <ErrorNotice message={adviceAction.error} />
              </CardContent>
            </Card>
            <div className="space-y-4">
              {adviceAction.data ? (
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Advice report</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <JsonBlock value={adviceAction.data} maxHeight="34rem" filename="advice.json" />
                  </CardContent>
                </Card>
              ) : (
                <EmptyTool icon={Lightbulb} text="Advice is a planning aid, not calibrated probabilities or conclusions." />
              )}
            </div>
          </div>
        </TabsContent>

        <TabsContent value="plan">
          <div className="grid gap-4 xl:grid-cols-[minmax(0,0.95fr)_minmax(0,1.05fr)]">
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Plan the next experiment</CardTitle>
                <CardDescription>
                  Dispatches by mode: parameter_estimation, model_discrimination, or uncertainty drivers when an envelope/analysis_id is supplied.{" "}
                  <span className="font-mono text-[11px]">POST /v1/experiments/plan</span>
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <Label>mode</Label>
                    <Select value={planMode} onChange={(event) => setPlanMode(event.target.value)}>
                      <option value="parameter_estimation">parameter_estimation</option>
                      <option value="model_discrimination">model_discrimination</option>
                      <option value="uncertainty_drivers">uncertainty_drivers (envelope/analysis_id)</option>
                    </Select>
                  </div>
                  <div className="space-y-1.5">
                    <Label>budget</Label>
                    <Input value={planBudget} onChange={(event) => setPlanBudget(event.target.value)} />
                  </div>
                </div>

                {planMode === "parameter_estimation" && (
                  <>
                    <div className="grid gap-3 sm:grid-cols-3">
                      <div className="space-y-1.5">
                        <Label>model</Label>
                        <Select value={planModel} onChange={(event) => setPlanModel(event.target.value)}>
                          <option value="linear">linear</option>
                          <option value="quadratic">quadratic</option>
                        </Select>
                      </div>
                      <div className="space-y-1.5">
                        <Label>objective</Label>
                        <Select value={planObjective} onChange={(event) => setPlanObjective(event.target.value)}>
                          <option value="D">D</option>
                          <option value="A">A</option>
                          <option value="c">c</option>
                        </Select>
                      </div>
                      <div className="space-y-1.5">
                        <Label>target_parameter</Label>
                        <Select value={planTarget} onChange={(event) => setPlanTarget(event.target.value)}>
                          <option value="intercept">intercept</option>
                          <option value="slope">slope</option>
                          <option value="curvature">curvature</option>
                        </Select>
                      </div>
                    </div>
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div className="space-y-1.5">
                        <Label>noise_sigma</Label>
                        <Input value={planSigma} onChange={(event) => setPlanSigma(event.target.value)} />
                      </div>
                      <div className="space-y-1.5">
                        <Label>candidate_count</Label>
                        <Input value={planCandidates} onChange={(event) => setPlanCandidates(event.target.value)} />
                      </div>
                    </div>
                    <div className="space-y-1.5">
                      <Label>existing_x (JSON array)</Label>
                      <Textarea
                        value={planExistingX}
                        onChange={(event) => setPlanExistingX(event.target.value)}
                        className="min-h-[80px] text-xs"
                      />
                    </div>
                  </>
                )}

                {planMode === "model_discrimination" && (
                  <>
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div className="space-y-1.5">
                        <Label>model_a</Label>
                        <Select value={planModelA} onChange={(event) => setPlanModelA(event.target.value)}>
                          {["linear", "quadratic", "exponential", "power_law", "sinusoid"].map((name) => (
                            <option key={name} value={name}>{name}</option>
                          ))}
                        </Select>
                      </div>
                      <div className="space-y-1.5">
                        <Label>model_b</Label>
                        <Select value={planModelB} onChange={(event) => setPlanModelB(event.target.value)}>
                          {["linear", "quadratic", "exponential", "power_law", "sinusoid"].map((name) => (
                            <option key={name} value={name}>{name}</option>
                          ))}
                        </Select>
                      </div>
                      <div className="space-y-1.5">
                        <Label>candidate_count</Label>
                        <Input value={planCandidates} onChange={(event) => setPlanCandidates(event.target.value)} />
                      </div>
                    </div>
                    <div className="grid gap-3 sm:grid-cols-2">
                      <div className="space-y-1.5">
                        <Label>x (JSON array)</Label>
                        <Textarea value={planDiscX} onChange={(event) => setPlanDiscX(event.target.value)} className="min-h-[100px] text-xs" />
                      </div>
                      <div className="space-y-1.5">
                        <Label>y (JSON array)</Label>
                        <Textarea value={planDiscY} onChange={(event) => setPlanDiscY(event.target.value)} className="min-h-[100px] text-xs" />
                      </div>
                    </div>
                  </>
                )}

                {planMode === "uncertainty_drivers" && (
                  <>
                    <EnvelopeSource
                      mode={planSourceMode}
                      setMode={setPlanSourceMode}
                      analysisId={planAnalysisId}
                      setAnalysisId={setPlanAnalysisId}
                      envelopeText={planEnvelope}
                      setEnvelopeText={setPlanEnvelope}
                    />
                    <div className="grid gap-2 sm:grid-cols-2">
                      {(Object.keys(planBudgetInputs) as Array<keyof typeof planBudgetInputs>).map((key) => (
                        <div key={key} className="space-y-1">
                          <Label className="text-xs">{key}</Label>
                          <Input
                            value={planBudgetInputs[key]}
                            onChange={(event) =>
                              setPlanBudgetInputs((current) => ({ ...current, [key]: event.target.value }))
                            }
                          />
                        </div>
                      ))}
                    </div>
                  </>
                )}

                <Button onClick={() => void runPlan()} disabled={planAction.loading}>
                  <BrainCircuit className="size-4" /> {planAction.loading ? "Planning…" : "Plan experiment"}
                </Button>
                <ErrorNotice message={planAction.error} />
              </CardContent>
            </Card>
            <div className="space-y-4">
              {planAction.data ? (
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Experiment plan report</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <JsonBlock value={planAction.data} maxHeight="34rem" filename="experiment-plan.json" />
                  </CardContent>
                </Card>
              ) : (
                <EmptyTool icon={BrainCircuit} text="Plan optimal next observations for parameter precision or model discrimination." />
              )}
            </div>
          </div>
        </TabsContent>

        <TabsContent value="validate">
          <div className="grid gap-4 xl:grid-cols-[minmax(0,0.9fr)_minmax(0,1.1fr)]">
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Validate prospectively</CardTitle>
                <CardDescription>
                  Prospective planned-vs-random validation with checks and limitations.{" "}
                  <span className="font-mono text-[11px]">POST /v1/experiments/validate</span>
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="space-y-1.5">
                    <Label>model</Label>
                    <Select value={validateModel} onChange={(event) => setValidateModel(event.target.value)}>
                      <option value="linear">linear</option>
                      <option value="quadratic">quadratic</option>
                    </Select>
                  </div>
                  <div className="space-y-1.5">
                    <Label>trials</Label>
                    <Input value={validateTrials} onChange={(event) => setValidateTrials(event.target.value)} />
                  </div>
                  <div className="space-y-1.5">
                    <Label>budget</Label>
                    <Input value={validateBudget} onChange={(event) => setValidateBudget(event.target.value)} />
                  </div>
                  <div className="space-y-1.5">
                    <Label>seed</Label>
                    <Input value={validateSeed} onChange={(event) => setValidateSeed(event.target.value)} />
                  </div>
                  <div className="space-y-1.5">
                    <Label>noise_sigma</Label>
                    <Input value={validateSigma} onChange={(event) => setValidateSigma(event.target.value)} />
                  </div>
                </div>
                <Button onClick={() => void runValidate()} disabled={validateAction.loading}>
                  <Gavel className="size-4" /> {validateAction.loading ? "Simulating…" : "Validate planning"}
                </Button>
                <ErrorNotice message={validateAction.error} />
              </CardContent>
            </Card>
            <div className="space-y-4">
              {validateAction.data ? (
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">Validation report</CardTitle>
                    {validateAction.data.summary !== undefined && (
                      <CardDescription>
                        summary: {JSON.stringify(validateAction.data.summary).slice(0, 180)}
                      </CardDescription>
                    )}
                  </CardHeader>
                  <CardContent>
                    <JsonBlock value={validateAction.data} maxHeight="34rem" filename="experiment-validation.json" />
                  </CardContent>
                </Card>
              ) : (
                <EmptyTool icon={Gavel} text="Run prospective validation to check planned designs against random sampling." />
              )}
            </div>
          </div>
        </TabsContent>

        <TabsContent value="worldview">
          <div className="grid gap-4 xl:grid-cols-[minmax(0,0.95fr)_minmax(0,1.05fr)]">
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Project a world view</CardTitle>
                <CardDescription>
                  Projects a result envelope into segments, hypothesis groups, evidence links, and counts. Body may be {"{result: envelope}"} or
                  the envelope itself.
                </CardDescription>
              </CardHeader>
              <CardContent className="space-y-3">
                <div className="flex flex-wrap items-center gap-3">
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={wvWrap}
                      onChange={(event) => setWvWrap(event.target.checked)}
                      className="size-4 accent-[var(--primary)]"
                    />
                    wrap as {"{ result: ... }"}
                  </label>
                  <Button variant="outline" size="sm" onClick={() => setWvText(JSON.stringify(SAMPLE_ENVELOPE, null, 2))}>
                    Reset sample
                  </Button>
                </div>
                <Textarea value={wvText} onChange={(event) => setWvText(event.target.value)} className="min-h-[260px] text-xs" spellCheck={false} />
                <Button onClick={() => void runWorldView()} disabled={worldViewAction.loading}>
                  <Star className="size-4" /> {worldViewAction.loading ? "Projecting…" : "Build world view"}
                </Button>
                <ErrorNotice message={worldViewAction.error} />
              </CardContent>
            </Card>
            <div className="space-y-4">
              {worldViewAction.data ? (
                <Card>
                  <CardHeader>
                    <CardTitle className="text-base">World view</CardTitle>
                  </CardHeader>
                  <CardContent>
                    <JsonBlock value={worldViewAction.data} maxHeight="34rem" filename="world-view.json" />
                  </CardContent>
                </Card>
              ) : (
                <EmptyTool icon={Boxes} text="Inspect ordered segments, grouped event hypotheses, and evidence links for any result envelope." />
              )}
            </div>
          </div>
        </TabsContent>
      </Tabs>
    </div>
  );
}

function EmptyTool({
  icon: Icon,
  text,
}: {
  icon: React.ComponentType<{ className?: string }>;
  text: string;
}) {
  return (
    <Card>
      <CardContent className="flex h-64 flex-col items-center justify-center gap-2 p-6 text-center text-sm text-muted-foreground">
        <Icon className="size-8 opacity-50" />
        {text}
      </CardContent>
    </Card>
  );
}
