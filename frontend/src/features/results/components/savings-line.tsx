/** One short block under the summary: calls avoided, cached tokens, estimated against actual cost. */
"use client"

import { formatCost, formatCount } from "@/lib/format"

import { SAVINGS_COPY as C } from "../copy"
import { useSavings } from "../hooks"

export function SavingsLine({ projectId, experimentId }: { projectId: string; experimentId: string }) {
  const { data: s } = useSavings(projectId, experimentId)
  if (!s) return null
  const avoided = C.avoided(s.reused_answers, s.judge_skipped)
  return (
    <section aria-labelledby="savings-title" className="flex flex-col gap-1 text-sm">
      <h3 id="savings-title" className="text-[1.05rem] font-semibold">
        {C.heading}
      </h3>
      {avoided ? <p>{avoided}</p> : null}
      <p>{s.caching_used ? C.cached(formatCount(s.cached_input_tokens)) : C.none}</p>
      <p className="text-text-secondary">
        {s.estimated_cost !== null && s.actual_cost !== null
          ? C.cost(formatCost(s.estimated_cost), formatCost(s.actual_cost))
          : C.costUnknown}
        {s.saved_usd ? ` ${C.saved(formatCost(s.saved_usd))}` : ""}
      </p>
    </section>
  )
}
