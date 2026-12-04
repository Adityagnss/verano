/** Spent, held and left for one experiment, and a note while calls wait on an unknown outcome. */
import type { ExperimentOut } from "@/lib/api/types"
import { formatCost } from "@/lib/format"

import { OPT_COPY } from "../copy"

export function BudgetLine({ experiment }: { experiment: ExperimentOut }) {
  const spent = experiment.progress.reduce((n, m) => n + Number(m.cost), 0)
  const reserved = (experiment.estimate as { reserved_budget?: string | null } | null)?.reserved_budget
  const cap = experiment.budget_cap
  const left = cap !== null ? Math.max(0, Number(cap) - spent) : null
  return (
    <div className="text-text-secondary text-xs">
      <p>
        {OPT_COPY.budgetLine(
          formatCost(spent),
          reserved ? formatCost(reserved) : null,
          left !== null ? formatCost(left) : null,
        )}
      </p>
      {experiment.status === "paused" && cap !== null ? (
        <p className="text-warning-strong">{OPT_COPY.heldNote}</p>
      ) : null}
    </div>
  )
}
