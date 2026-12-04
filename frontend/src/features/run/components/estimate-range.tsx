/** The cost as a range, with the price list it came from and the budget held for the run. */
import Link from "next/link"

import type { ExperimentEstimate } from "@/lib/api/types"
import { LINK_CLASS } from "@/components/common/text-link"
import { formatCost } from "@/lib/format"

import { OPT_COPY } from "../copy"

export function EstimateRange({ estimate, projectId }: { estimate: ExperimentEstimate; projectId: string }) {
  if (!estimate.cost_known)
    return (
      <div className="text-xs">
        <p className="text-warning-strong">
          {OPT_COPY.unknownPrice}.{" "}
          <Link href={`/projects/${projectId}/keys`} className={`${LINK_CLASS} underline`}>
            {OPT_COPY.setPrice}
          </Link>
        </p>
        <p className="text-text-muted">{OPT_COPY.setPriceHint}</p>
      </div>
    )
  const { cost_low: low, cost_high: high } = estimate
  return (
    <div className="text-text-muted flex flex-col gap-0.5 text-xs">
      {low && high && low !== high ? (
        <p>
          {OPT_COPY.range(formatCost(low), formatCost(high))}. {OPT_COPY.rangeNote}
        </p>
      ) : null}
      {estimate.price_version ? <p>{OPT_COPY.priceList(estimate.price_version)}</p> : null}
      {estimate.reserved_budget ? (
        <p title={OPT_COPY.reservedHint}>{OPT_COPY.reserved(formatCost(estimate.reserved_budget))}</p>
      ) : null}
    </div>
  )
}
