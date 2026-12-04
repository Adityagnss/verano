/**
 * Step 5, Run: the chosen models with runs and one parameter set each (controls a model
 * doesn't support are disabled), a budget cap, the cost preview, then "Start experiment"
 * and live progress.
 */
"use client"

import { Fragment, useMemo, useState } from "react"

import { GateState } from "@/components/common/gate-state"
import { ErrorMessage } from "@/components/common/error-message"
import { PageActions } from "@/components/common/page-actions"
import { Section } from "@/components/common/section"
import { PageIntro } from "@/components/common/page-intro"
import { Summary } from "@/components/common/text-link"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { NativeSelect } from "@/components/ui/select"
import { Textarea } from "@/components/ui/textarea"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useModels } from "@/features/keys/hooks"
import { useCurrentPrompt, usePromptVersions } from "@/features/prompt/hooks"
import { PromptChooser } from "@/features/prompts-choice/prompt-chooser"
import { JudgePicker, useChosenJudge } from "@/features/results/components/judge-picker"
import { DatasetWarnings } from "@/components/common/dataset-warnings"
import { useCurrentVersion } from "@/features/tests/hooks"
import type { ModelProfileOut, OptimizationOptions } from "@/lib/api/types"
import { formatCost } from "@/lib/format"
import { ALL_PROJECT_PAGES } from "@/lib/nav"
import { useDebounced } from "@/lib/use-debounced"

import { RUN_COPY } from "../copy"
import {
  useCancelExperiment,
  useExperimentEstimate,
  useExperiments,
  usePlannerPreview,
  useStartExperiment,
} from "../hooks"
import {
  ADVANCED,
  advancedCount,
  DEFAULT_RUNS,
  defaultRow,
  problems,
  supports,
  toBody,
  warning,
  MAX_RUNS,
  type Row,
  randomnessOf,
  withRandomness,
} from "../settings"
import { extrasBody, NO_EXTRAS, type RunExtras } from "../extras"
import { EstimateRange } from "./estimate-range"
import { FitCheck } from "./fit-check"
import { ProgressCard } from "./progress-card"
import { NO_OPTIMIZATION, RunAdvice } from "./run-advice"
import { RunExtrasPanel } from "./run-extras"
import { UpdateChecks } from "./update-checks"

const PAGE = ALL_PROJECT_PAGES.find((p) => p.key === "run")!

function Money({ value }: { value: string | null | undefined }) {
  return value === null || value === undefined ? (
    <span className="text-warning-strong">{RUN_COPY.unknown}</span>
  ) : (
    <span>{formatCost(value)}</span>
  )
}

function AdvancedFields({
  model,
  row,
  wrong,
  onChange,
}: {
  model: ModelProfileOut
  row: Row
  wrong: Partial<Record<string, string>>
  onChange: (field: Exclude<keyof Row, "include">, value: string) => void
}) {
  const shown = ADVANCED.filter((name) => supports(model, name))
  if (shown.length === 0) return <p className="text-text-muted text-xs">{RUN_COPY.unsupported}</p>
  return (
    <div className="flex flex-col gap-3">
      <p className="text-text-muted text-xs">{RUN_COPY.advancedHint}</p>
      <div className="grid items-start gap-x-6 gap-y-5 md:grid-cols-2">
        {shown.map((name) => {
          const id = `${model.id}-${name}`
          const { label, hint } = RUN_COPY.fields[name]
          return (
            <div key={name} className="flex min-w-0 flex-col gap-1.5">
              <Label htmlFor={id}>{label}</Label>
              {name === "stop" ? (
                <Textarea
                  id={id}
                  rows={2}
                  value={row.stop}
                  aria-invalid={wrong.stop ? true : undefined}
                  onChange={(e) => onChange("stop", e.target.value)}
                />
              ) : (
                <Input
                  id={id}
                  type="number"
                  step={name === "top_p" || name.endsWith("penalty") ? "0.1" : "1"}
                  min={model.parameters?.[name]?.min ?? undefined}
                  max={model.parameters?.[name]?.max ?? undefined}
                  value={row[name]}
                  aria-invalid={wrong[name] ? true : undefined}
                  onChange={(e) => onChange(name, e.target.value)}
                />
              )}
              <p className="text-text-muted text-xs">{hint}</p>
            </div>
          )
        })}
      </div>
    </div>
  )
}

/** Whole-number share of the estimated cost that is scoring; null when a price is missing or the cost is nothing. */
function scoringShare(generation: string | null, judge: string | null): number | null {
  if (generation === null || judge === null) return null
  const total = Number(generation) + Number(judge)
  return total > 0 && Number(judge) > 0 ? Math.round((Number(judge) / total) * 100) : null
}

export function RunStep({ projectId }: { projectId: string }) {
  const models = useModels(projectId)
  const version = useCurrentVersion(projectId)
  const experiments = useExperiments(projectId)
  const start = useStartExperiment(projectId)
  const cancel = useCancelExperiment(projectId)
  const [rows, setRows] = useState<Record<string, Row>>({})
  const [budget, setBudget] = useState("")
  const [extras, setExtras] = useState<RunExtras>(NO_EXTRAS)
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const [pickedJudge, setPickedJudge] = useState("")
  const [pickedVersion, setPickedVersion] = useState("")
  const [pickedPrompt, setPickedPrompt] = useState("")
  const [optimization, setOptimization] = useState<OptimizationOptions>(NO_OPTIMIZATION)
  const prompt = useCurrentPrompt(projectId)
  const versions = usePromptVersions(projectId, pickedPrompt || (prompt.data?.id ?? null))
  const judge = useChosenJudge(projectId, pickedJudge)
  const selected = useMemo(() => (models.data ?? []).filter((m) => m.is_selected), [models.data])
  const approved = version.data?.status === "approved"
  const extra = extrasBody(extras)
  const base = approved ? toBody(selected, rows, budget) : null
  const plan = base && extra ? { ...base, ...extra } : null
  const promptVersion = pickedVersion || null
  const body = useDebounced(
    plan
      ? {
          ...plan,
          ...(judge ? { judge } : {}),
          optimization,
          prompt_version_id: promptVersion,
          ...(pickedPrompt ? { prompt_id: pickedPrompt } : {}),
        }
      : plan,
    300,
  )
  const randomness = randomnessOf(selected, rows)
  function chooseRandomness(mode: "repeatable" | "default") {
    setRows(
      Object.fromEntries(selected.map((m) => [m.id, withRandomness(m, rows[m.id] ?? defaultRow(m), mode)])),
    )
  }
  const estimate = useExperimentEstimate(projectId, body)
  const preview = usePlannerPreview(projectId, body)
  const latest = experiments.data?.find((e) => e.origin === "manual")
  const busy = Boolean(latest && ["planned", "running", "evaluating"].includes(latest.status))

  const intro = (hasContent: boolean) => (
    <PageIntro
      storageKey="run"
      title={PAGE.label}
      what={RUN_COPY.what}
      whenToUse={RUN_COPY.whenToUse}
      youGet={RUN_COPY.youGet}
      learnMore="run"
      hasContent={hasContent}
    />
  )
  const gate =
    version.data !== undefined && !approved
      ? { blockedBy: "tests", description: RUN_COPY.notApproved }
      : models.data && selected.length === 0
        ? { blockedBy: "keys", description: RUN_COPY.noModels }
        : null
  if (gate)
    return (
      <div className="mx-auto flex w-full max-w-[96rem] min-w-0 flex-col gap-6">
        {intro(false)}
        <GateState projectId={projectId} blockedBy={gate.blockedBy} description={gate.description} />
      </div>
    )

  const setAllRuns = (value: string) =>
    setRows(
      Object.fromEntries(selected.map((m) => [m.id, { ...(rows[m.id] ?? defaultRow(m)), runs: value }])),
    )
  const runsAll = selected.length ? (rows[selected[0].id] ?? defaultRow(selected[0])).runs : DEFAULT_RUNS
  const anyWrong = selected.some((m) => Object.keys(problems(m, rows[m.id] ?? defaultRow(m))).length > 0)
  const set = (m: ModelProfileOut, field: keyof Row, value: string | boolean) =>
    setRows({ ...rows, [m.id]: { ...(rows[m.id] ?? defaultRow(m)), [field]: value } })
  return (
    <div className="mx-auto flex w-full max-w-[96rem] min-w-0 flex-col gap-6">
      {intro(Boolean(latest))}
      <ErrorMessage error={models.error ?? version.error ?? experiments.error} />
      <DatasetWarnings projectId={projectId} />
      <div className="bg-subtle ring-border rounded-xl p-4 text-sm ring-1">
        <p className="font-semibold">{RUN_COPY.summaryHeading}</p>
        <p>
          {RUN_COPY.summary(
            version.data?.item_count ?? 0,
            selected.map((m) => m.display_name).join(", "),
            versions.data?.find((v) => v.id === pickedVersion)
              ? `V${versions.data?.find((v) => v.id === pickedVersion)?.version}`
              : `V${versions.data?.[0]?.version ?? 1} (latest)`,
            estimate.data?.judge_model ?? null,
          )}{" "}
          {estimate.data?.total_cost ? <Money value={estimate.data.total_cost} /> : null}
        </p>
      </div>
      <Section number={1} title={RUN_COPY.settingsHeading} description={RUN_COPY.settingsHint}>
        <div className="grid gap-6 md:grid-cols-2">
          <div className="flex flex-col gap-4">
            <div className="flex w-full flex-col gap-1.5 sm:max-w-xs">
              <Label htmlFor="runs-all">{RUN_COPY.runsAll}</Label>
              <Input
                id="runs-all"
                type="number"
                min={1}
                max={MAX_RUNS}
                value={runsAll}
                onChange={(e) => setAllRuns(e.target.value)}
              />
              <p className="text-text-muted text-xs">{RUN_COPY.runsAllHint}</p>
            </div>
            <div className="flex w-full flex-col gap-1.5 sm:max-w-xs">
              <Label htmlFor="budget">{RUN_COPY.budget}</Label>
              <Input
                id="budget"
                type="number"
                min={0}
                step="0.01"
                value={budget}
                onChange={(e) => setBudget(e.target.value)}
              />
              <p className="text-text-muted text-xs">{RUN_COPY.budgetHint}</p>
            </div>
          </div>
          <div className="bg-subtle ring-border rounded-lg p-4 ring-1" aria-live="polite">
            <div className="flex flex-col gap-1.5 text-sm">
              <ErrorMessage error={estimate.error} />
              {estimate.data ? (
                <>
                  <p>{RUN_COPY.calls(estimate.data.calls, estimate.data.cases)}</p>
                  <p className="flex justify-between">
                    {RUN_COPY.generation} <Money value={estimate.data.generation_cost} />
                  </p>
                  {estimate.data.judge_model ? (
                    <p className="text-text-muted text-xs">
                      {RUN_COPY.judgeModel(estimate.data.judge_model)}
                    </p>
                  ) : null}
                  <p className="flex justify-between">
                    {RUN_COPY.judge(estimate.data.judge_calls)} <Money value={estimate.data.judge_cost} />
                  </p>
                  {scoringShare(estimate.data.generation_cost, estimate.data.judge_cost) !== null ? (
                    <p className="text-text-muted text-xs">
                      {RUN_COPY.scoringShare(
                        scoringShare(estimate.data.generation_cost, estimate.data.judge_cost)!,
                      )}
                    </p>
                  ) : null}
                  <p className="border-border flex justify-between border-t pt-1.5 text-base font-semibold">
                    {RUN_COPY.total} <Money value={estimate.data.total_cost} />
                  </p>
                  <EstimateRange estimate={estimate.data} projectId={projectId} />
                </>
              ) : null}
              {preview.data ? <FitCheck preview={preview.data} /> : null}
            </div>
          </div>
        </div>
        <RunAdvice
          advice={preview.data?.advice}
          value={optimization}
          onChange={setOptimization}
          onApplyMaxTokens={(n) =>
            setRows(
              Object.fromEntries(
                selected.map((m) => [
                  m.id,
                  supports(m, "max_tokens")
                    ? { ...(rows[m.id] ?? defaultRow(m)), max_tokens: String(n) }
                    : (rows[m.id] ?? defaultRow(m)),
                ]),
              ),
            )
          }
        />
        <details open={anyWrong || undefined} className="group">
          <Summary className="min-h-10 py-2 text-sm">{RUN_COPY.expert}</Summary>
          <div className="mt-3 flex flex-col gap-6">
            <div className="grid gap-5 md:grid-cols-2">
              <PromptChooser
                projectId={projectId}
                value={pickedPrompt}
                onChange={(id) => {
                  setPickedPrompt(id)
                  setPickedVersion("")
                }}
              />
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="prompt-version">{RUN_COPY.versionLabel}</Label>
                <NativeSelect
                  id="prompt-version"
                  value={pickedVersion}
                  onChange={(e) => setPickedVersion(e.target.value)}
                  className="h-9 max-w-md"
                >
                  {(versions.data ?? []).map((v, i) => (
                    <option key={v.id} value={i === 0 ? "" : v.id}>
                      {i === 0
                        ? RUN_COPY.versionLatest(v.version)
                        : RUN_COPY.versionOption(v.version, v.change_reason)}
                    </option>
                  ))}
                </NativeSelect>
                <p className="text-text-muted text-xs">{RUN_COPY.versionHint}</p>
              </div>
              <fieldset className="flex flex-col gap-1.5">
                <legend className="mb-1.5 text-sm font-medium">{RUN_COPY.randomnessLabel}</legend>
                {(["repeatable", "default"] as const).map((mode) => (
                  <label key={mode} className="flex items-start gap-2 text-sm">
                    <input
                      type="radio"
                      name="randomness"
                      className="accent-lagoon mt-1"
                      checked={randomness === mode}
                      onChange={() => chooseRandomness(mode)}
                    />
                    <span>
                      <span className="font-medium">{RUN_COPY.randomness[mode].label}</span>
                      <span className="text-text-muted block text-xs">{RUN_COPY.randomness[mode].hint}</span>
                    </span>
                  </label>
                ))}
                {randomness === "custom" ? (
                  <p className="text-text-muted text-xs">{RUN_COPY.randomness.custom}</p>
                ) : null}
                <p className="text-text-muted text-xs">{RUN_COPY.replicabilityHint}</p>
              </fieldset>
            </div>
            <div className="flex flex-col gap-4">
              <JudgePicker projectId={projectId} id="judge" picked={pickedJudge} onPick={setPickedJudge} />
              <RunExtrasPanel
                projectId={projectId}
                chosen={selected.filter((m) => (rows[m.id] ?? defaultRow(m)).include).map((m) => m.id)}
                value={extras}
                onChange={setExtras}
              />
              {version.data?.evaluator_set_version_id ? (
                <UpdateChecks
                  projectId={projectId}
                  versionId={extras.evaluatorVersionId ?? version.data.evaluator_set_version_id}
                  onApplied={(id) => setExtras({ ...extras, evaluatorVersionId: id })}
                />
              ) : null}
            </div>
            <div className="overflow-x-auto">
              <div className="mt-3">
                <div className="border-border overflow-hidden rounded-lg border">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead className="w-16">{RUN_COPY.include}</TableHead>
                        <TableHead>{RUN_COPY.columns.model}</TableHead>
                        <TableHead className="w-24">{RUN_COPY.columns.runs}</TableHead>
                        <TableHead className="w-32">{RUN_COPY.columns.temperature}</TableHead>
                        <TableHead className="w-36">{RUN_COPY.columns.maxTokens}</TableHead>
                        <TableHead className="w-44">{RUN_COPY.advanced}</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {selected.map((m) => {
                        const row = rows[m.id] ?? defaultRow(m)
                        const wrong = problems(m, row)
                        const heads = warning(m, row)
                        const count = advancedCount(m, row)
                        return (
                          <Fragment key={m.id}>
                            <TableRow>
                              <TableCell>
                                <Checkbox
                                  checked={row.include}
                                  onCheckedChange={(checked) => set(m, "include", checked)}
                                  aria-label={m.display_name}
                                />
                              </TableCell>
                              <TableCell>{m.display_name}</TableCell>
                              <TableCell>
                                <Input
                                  type="number"
                                  min={1}
                                  max={MAX_RUNS}
                                  value={row.runs}
                                  aria-label={`${RUN_COPY.columns.runs} ${m.display_name}`}
                                  aria-invalid={wrong.runs ? true : undefined}
                                  title={wrong.runs}
                                  onChange={(e) => set(m, "runs", e.target.value)}
                                />
                              </TableCell>
                              {(["temperature", "max_tokens"] as const).map((name) => (
                                <TableCell key={name}>
                                  <Input
                                    type="number"
                                    step={name === "temperature" ? "0.1" : "1"}
                                    min={m.parameters?.[name]?.min ?? undefined}
                                    max={m.parameters?.[name]?.max ?? undefined}
                                    disabled={!supports(m, name)}
                                    title={supports(m, name) ? wrong[name] : RUN_COPY.unsupported}
                                    aria-label={`${RUN_COPY.columns[name === "temperature" ? "temperature" : "maxTokens"]} ${m.display_name}`}
                                    aria-invalid={wrong[name] ? true : undefined}
                                    value={row[name]}
                                    onChange={(e) => set(m, name, e.target.value)}
                                  />
                                </TableCell>
                              ))}
                              <TableCell>
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  aria-expanded={open[m.id] ?? false}
                                  onClick={() => setOpen({ ...open, [m.id]: !open[m.id] })}
                                >
                                  {RUN_COPY.advancedSet(count)} {open[m.id] ? "▴" : "▾"}
                                </Button>
                              </TableCell>
                            </TableRow>
                            {open[m.id] ? (
                              <TableRow>
                                <TableCell colSpan={6} className="bg-subtle whitespace-normal">
                                  <AdvancedFields
                                    model={m}
                                    row={row}
                                    wrong={wrong}
                                    onChange={(f, v) => set(m, f, v)}
                                  />
                                </TableCell>
                              </TableRow>
                            ) : null}
                            {Object.keys(wrong).length > 0 || heads ? (
                              <TableRow>
                                <TableCell colSpan={6} className="py-1 text-xs">
                                  {Object.entries(wrong).map(([field, message]) => (
                                    <p key={field} className="text-danger-strong">
                                      {m.display_name}: {field.replaceAll("_", " ")} — {message}
                                    </p>
                                  ))}
                                  {heads ? <p className="text-warning-strong">{heads}</p> : null}
                                </TableCell>
                              </TableRow>
                            ) : null}
                          </Fragment>
                        )
                      })}
                    </TableBody>
                  </Table>
                </div>
              </div>
            </div>
          </div>
        </details>
      </Section>
      {latest ? (
        <Section number={2} title={RUN_COPY.runningHeading} description={RUN_COPY.runningHint}>
          <ProgressCard
            projectId={projectId}
            experiment={latest}
            onCancel={() => cancel.mutate(latest.id)}
            cancelling={cancel.isPending}
          />
        </Section>
      ) : null}
      <PageActions
        summary={
          <>
            <ErrorMessage error={start.error ?? cancel.error} />
            {estimate.data ? (
              <span className="font-medium">
                {RUN_COPY.total}: <Money value={estimate.data.total_cost} />{" "}
              </span>
            ) : null}
            {busy ? <span>{RUN_COPY.busy}</span> : null}
          </>
        }
      >
        <Button
          size="lg"
          disabled={!body || start.isPending || !estimate.data || busy || preview.data?.can_start === false}
          onClick={() => body && start.mutate(body)}
        >
          {start.isPending ? RUN_COPY.starting : RUN_COPY.start}
        </Button>
      </PageActions>
    </div>
  )
}
