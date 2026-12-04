/** How much of the prompt is the same for every case, from the planner. Advice only; shows nothing without an answer. */
"use client"

import { useModels } from "@/features/keys/hooks"
import { usePlannerPreview } from "@/features/run/hooks"
import type { ExperimentCreate } from "@/lib/api/types"

import { CACHE_COPY } from "../copy"

export function CacheShare({ projectId }: { projectId: string }) {
  const models = useModels(projectId)
  const chosen = (models.data ?? []).filter((m) => m.is_selected)
  const body: ExperimentCreate | null =
    chosen.length === 0
      ? null
      : {
          models: chosen.map((m) => ({ model_profile_id: m.id, runs: 1, params: {}, overrides: {} })),
          budget_cap: null,
          split_scope: "all",
          param_sets: [],
          response_format: "text",
          optimization: {
            reuse_answers: false,
            skip_judge_on_hard_fail: false,
            early_stopping: "shadow",
            drop_weak_candidates: false,
          },
        }
  const share = usePlannerPreview(projectId, body).data?.advice.cache_share
  if (!share || share.cacheable_fraction === null || share.cacheable_fraction === undefined) return null
  const percent = Math.round(share.cacheable_fraction * 100)
  return (
    <div className="flex flex-col gap-1 text-sm">
      <h4 className="text-text-secondary font-medium">{CACHE_COPY.heading}</h4>
      <p>{share.advice ? CACHE_COPY.little(percent) : CACHE_COPY.mostly(percent)}</p>
      {share.advice ? (
        <>
          <p>{share.advice}</p>
          <p className="text-text-muted text-xs">{CACHE_COPY.advice}</p>
        </>
      ) : null}
    </div>
  )
}
