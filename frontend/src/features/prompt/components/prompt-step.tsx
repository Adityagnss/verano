/**
 * Write your prompt: two optional text areas (at least one filled) with the {{ variables }} hint
 * right above them, model settings in a collapsed "optional" disclosure, and a live check on the
 * right. Saving always creates a new version; the previous ones stay.
 */
"use client"

import { useRouter } from "next/navigation"
import { useMemo, useState } from "react"
import { toast } from "sonner"

import { ErrorMessage } from "@/components/common/error-message"
import { PageActions } from "@/components/common/page-actions"
import { Section } from "@/components/common/section"
import { DiffView } from "@/components/common/diff-view"
import { StatusBadge } from "@/components/common/status-badge"
import { PageIntro } from "@/components/common/page-intro"
import { useBreakpoint } from "@/components/common/use-breakpoint"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { Summary } from "@/components/common/text-link"
import { useModels } from "@/features/keys/hooks"
import { useFirstCase } from "@/features/tests/hooks"
import type { PromptVersionOut } from "@/lib/api/types"
import { diffCounts, lineDiff, promptText } from "@/lib/diff"
import { ALL_PROJECT_PAGES, docsUrl } from "@/lib/nav"
import { useDebounced } from "@/lib/use-debounced"

import { PROMPT_COPY } from "../copy"
import { autoReason, promptName } from "../domain"
import {
  type Draft,
  defaultParams,
  useCurrentPrompt,
  useInspect,
  usePromptVersions,
  useSavePrompt,
} from "../hooks"
import { PromptCheck } from "./prompt-check"
import { PromptDrafter } from "./prompt-drafter"

const EMPTY: Draft = {
  name: "",
  system_template: "",
  user_template: "",
  temperature: "",
  max_tokens: "",
  change_reason: "",
}

function fromVersion(name: string, version: PromptVersionOut): Draft {
  const params = version.default_params as Record<string, unknown>
  return {
    name,
    system_template: version.system_template ?? "",
    user_template: version.user_template ?? "",
    temperature: params.temperature === undefined ? "" : String(params.temperature),
    max_tokens: params.max_tokens === undefined ? "" : String(params.max_tokens),
    change_reason: "",
  }
}

function sameAsSaved(draft: Draft, saved: Draft | null): boolean {
  if (!saved) return false
  return (
    draft.system_template === saved.system_template &&
    draft.user_template === saved.user_template &&
    JSON.stringify(defaultParams(draft)) === JSON.stringify(defaultParams(saved))
  )
}

const PAGE = ALL_PROJECT_PAGES.find((p) => p.key === "prompt")!

export function PromptStep({ projectId }: { projectId: string }) {
  const router = useRouter()
  const { atLeast } = useBreakpoint()
  const wide = atLeast("lg")
  const current = useCurrentPrompt(projectId)
  const models = useModels(projectId)
  const firstCase = useFirstCase(projectId)
  const saved = useMemo(
    () => (current.data ? fromVersion(current.data.name, current.data.latest_version) : null),
    [current.data],
  )
  const [edits, setDraft] = useState<Draft | null>(null)
  const [loaded, setLoaded] = useState<number | null>(null)
  const draft = edits ?? saved ?? EMPTY
  const versions = usePromptVersions(projectId, current.data?.id ?? null)
  const latestNumber = current.data?.latest_version.version ?? 0

  const selectedIds = useMemo(
    () => (models.data ?? []).filter((m) => m.is_selected).map((m) => m.id),
    [models.data],
  )
  const settled = useDebounced(draft, 400)
  const inspect = useInspect(projectId, settled, selectedIds, firstCase.data?.inputs ?? null)
  const save = useSavePrompt(projectId, current.data?.id ?? null)

  const set = (field: keyof Draft) => (event: { target: { value: string } }) =>
    setDraft({ ...draft, [field]: event.target.value })
  const empty = !draft.system_template.trim() && !draft.user_template.trim()
  const unchanged = sameAsSaved(draft, saved) && (loaded === null || loaded === latestNumber)

  async function submit() {
    const latest = current.data?.latest_version
    const version = await save.mutateAsync({
      ...draft,
      name: draft.name.trim() || promptName(draft.system_template, draft.user_template),
      change_reason:
        draft.change_reason.trim() ||
        (latest
          ? autoReason(latest, {
              system_template: draft.system_template.trim() ? draft.system_template : null,
              user_template: draft.user_template.trim() ? draft.user_template : null,
            })
          : ""),
    })
    setLoaded(null)
    setDraft(null)
    toast.success(PROMPT_COPY.version(version.version))
    router.push(`/projects/${projectId}/data`)
  }

  return (
    <div className="mx-auto flex w-full max-w-6xl min-w-0 flex-col gap-6">
      <PageIntro
        storageKey="prompt"
        title={PAGE.label}
        what={PROMPT_COPY.intro.what}
        whenToUse={PROMPT_COPY.intro.whenToUse}
        youGet={PROMPT_COPY.intro.youGet}
        learnMore="prompt"
        hasContent={current.data !== undefined && current.data !== null}
      />
      <ErrorMessage error={current.error} />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <Section
          number={1}
          title={PROMPT_COPY.editorHeading}
          description={PROMPT_COPY.editorHint}
          badge={
            current.data ? (
              <StatusBadge tone="neutral">
                {PROMPT_COPY.versionBadge(current.data.latest_version.version)}
              </StatusBadge>
            ) : null
          }
          action={
            <Sheet>
              <SheetTrigger render={<Button variant="outline" className="min-h-10" />}>
                {PROMPT_COPY.helpButton}
              </SheetTrigger>
              <SheetContent className="overflow-y-auto p-4">
                <SheetHeader>
                  <SheetTitle>{PROMPT_COPY.helpButton}</SheetTitle>
                  <SheetDescription>{PROMPT_COPY.variablesLine}</SheetDescription>
                </SheetHeader>
                <ul className="flex list-disc flex-col gap-2 pl-5 text-sm">
                  {PROMPT_COPY.howItWorks.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
                <a
                  href={`/projects/${projectId}/guide`}
                  className="text-lagoon-strong min-h-10 text-sm font-medium underline"
                >
                  {PROMPT_COPY.openGuide}
                </a>
                <a
                  href={docsUrl("prompt")}
                  target="_blank"
                  rel="noreferrer"
                  className="text-lagoon-strong min-h-10 text-sm underline"
                >
                  Learn more
                </a>
              </SheetContent>
            </Sheet>
          }
        >
          <PromptDrafter
            projectId={projectId}
            onUse={(written) =>
              setDraft({
                ...draft,
                system_template: written.system_template,
                user_template: written.user_template,
              })
            }
          />
          {current.data ? null : (
            <div className="flex max-w-xl flex-col gap-1.5">
              <Label htmlFor="name">{PROMPT_COPY.name}</Label>
              <Input
                id="name"
                value={draft.name}
                onChange={set("name")}
                placeholder={PROMPT_COPY.namePlaceholder}
              />
            </div>
          )}
          <p className="bg-subtle text-text-secondary rounded-lg px-3 py-2 text-xs">
            {PROMPT_COPY.variablesLine}
          </p>
          {(["system_template", "user_template"] as const).map((field) => (
            <div key={field} className="flex flex-col gap-1.5">
              <Label htmlFor={field}>
                {field === "system_template" ? PROMPT_COPY.system : PROMPT_COPY.user}
              </Label>
              <p className="text-muted-foreground text-xs">
                {field === "system_template" ? PROMPT_COPY.systemHint : PROMPT_COPY.userHint}
              </p>
              <Textarea
                id={field}
                value={draft[field]}
                onChange={set(field)}
                rows={field === "system_template" ? 14 : 6}
                className="font-mono"
                spellCheck={false}
              />
            </div>
          ))}
          <details open={Boolean(draft.temperature || draft.max_tokens) || undefined}>
            <Summary className="min-h-10 text-sm">{PROMPT_COPY.parameters}</Summary>
            <fieldset className="grid max-w-xl gap-3 pt-2 sm:grid-cols-2">
              <legend className="sr-only">{PROMPT_COPY.parameters}</legend>
              <p className="text-text-secondary text-xs sm:col-span-2">{PROMPT_COPY.parametersHint}</p>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="temperature">{PROMPT_COPY.temperature}</Label>
                <Input
                  id="temperature"
                  type="number"
                  step="0.1"
                  min={0}
                  max={2}
                  value={draft.temperature}
                  onChange={set("temperature")}
                />
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="max_tokens">{PROMPT_COPY.maxTokens}</Label>
                <Input
                  id="max_tokens"
                  type="number"
                  min={1}
                  value={draft.max_tokens}
                  onChange={set("max_tokens")}
                />
              </div>
            </fieldset>
          </details>
          {current.data ? (
            <div className="flex max-w-xl flex-col gap-1.5">
              <Label htmlFor="change_reason">{PROMPT_COPY.changeReason}</Label>
              <Input id="change_reason" value={draft.change_reason} onChange={set("change_reason")} />
            </div>
          ) : null}
          {current.data && (versions.data?.length ?? 0) > 1 ? (
            <div className="border-border flex flex-col gap-2 border-t pt-4">
              <h3 className="text-sm font-medium">{PROMPT_COPY.versionsHeading}</h3>
              <p className="text-muted-foreground text-xs">{PROMPT_COPY.versionsHint}</p>
              <ul className="border-border divide-border divide-y rounded-lg border">
                {(versions.data ?? []).map((v) => {
                  const showing = (loaded ?? latestNumber) === v.version
                  const all = versions.data ?? []
                  const parent =
                    all.find((x) => x.id === v.parent_version_id) ??
                    all.find((x) => x.version === v.version - 1)
                  const changes = parent ? lineDiff(promptText(parent), promptText(v)) : null
                  const counts = changes ? diffCounts(changes) : null
                  return (
                    <li key={v.id} className="flex flex-col gap-2 px-3 py-2 text-sm">
                      <div className="flex items-center gap-3">
                        <span className="w-10 font-semibold tabular-nums">V{v.version}</span>
                        <span className="text-text-secondary min-w-0 flex-1 truncate">
                          {v.change_reason || PROMPT_COPY.noReason}
                        </span>
                        <span className="text-text-muted hidden text-xs sm:inline">
                          {new Date(v.created_at).toLocaleString()}
                        </span>
                        {v.version === latestNumber ? (
                          <StatusBadge tone="neutral">{PROMPT_COPY.latest}</StatusBadge>
                        ) : null}
                        {showing ? (
                          <span className="text-text-muted w-28 text-right text-xs">
                            {PROMPT_COPY.loaded}
                          </span>
                        ) : (
                          <Button
                            variant="outline"
                            size="sm"
                            className="w-28"
                            onClick={() => {
                              setDraft(fromVersion(current.data?.name ?? "", v))
                              setLoaded(v.version)
                            }}
                          >
                            {PROMPT_COPY.load}
                          </Button>
                        )}
                      </div>
                      {changes && counts ? (
                        <details className="text-xs">
                          <Summary>
                            {PROMPT_COPY.whatChanged(parent?.version ?? 0, counts.added, counts.removed)}
                          </Summary>
                          <div className="mt-2">
                            <DiffView lines={changes} />
                          </div>
                        </details>
                      ) : null}
                    </li>
                  )
                })}
              </ul>
            </div>
          ) : null}
        </Section>
        {wide ? (
          <Section
            number={2}
            title={PROMPT_COPY.review}
            description={PROMPT_COPY.reviewHint}
            className="h-fit lg:sticky lg:top-20 lg:max-h-[calc(100vh-6.5rem)] lg:overflow-y-auto"
          >
            <PromptCheck
              projectId={projectId}
              result={empty ? undefined : inspect.data}
              error={empty ? null : inspect.error}
            />
          </Section>
        ) : null}
      </div>
      <PageActions
        summary={
          <div className="flex flex-col gap-1">
            {wide ? null : (
              <Sheet>
                <SheetTrigger render={<Button variant="outline" className="min-h-10 self-start" />}>
                  {PROMPT_COPY.review}
                </SheetTrigger>
                <SheetContent side="bottom" className="max-h-[80vh] overflow-y-auto p-4">
                  <SheetHeader>
                    <SheetTitle>{PROMPT_COPY.review}</SheetTitle>
                    <SheetDescription>{PROMPT_COPY.reviewHint}</SheetDescription>
                  </SheetHeader>
                  <PromptCheck
                    projectId={projectId}
                    result={empty ? undefined : inspect.data}
                    error={empty ? null : inspect.error}
                  />
                </SheetContent>
              </Sheet>
            )}
            {unchanged && current.data ? (
              <span>{PROMPT_COPY.unchangedHint(latestNumber, latestNumber + 1)}</span>
            ) : loaded !== null && loaded !== latestNumber ? (
              <span>{PROMPT_COPY.startedFrom(loaded, latestNumber + 1)}</span>
            ) : null}
            <ErrorMessage error={save.error} />
          </div>
        }
      >
        {unchanged ? (
          <Button size="lg" onClick={() => router.push(`/projects/${projectId}/data`)}>
            {PROMPT_COPY.next}
          </Button>
        ) : (
          <Button
            size="lg"
            onClick={() => void submit().catch(() => undefined)}
            disabled={empty || save.isPending}
          >
            {save.isPending ? PROMPT_COPY.saving : current.data ? PROMPT_COPY.saveVersion : PROMPT_COPY.save}
          </Button>
        )}
      </PageActions>
    </div>
  )
}
