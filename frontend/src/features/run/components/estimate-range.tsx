/** The cost as a range, with the price list it came from and the budget held for the run. */
import type { ExperimentEstimate } from "@/lib/api/types"
import { LINK_CLASS } from "@/components/common/text-link"
import { formatCost } from "@/lib/format"
import { docsUrl } from "@/lib/nav"

import { OPT_COPY } from "../copy"

export function EstimateRange({ estimate }: { estimate: ExperimentEstimate }) {
  if (!estimate.cost_known)
    return (
      <div className="text-xs">
        <p className="text-warning-strong">
          {OPT_COPY.unknownPrice}.{" "}
          <a href={docsUrl("run")} target="_blank" rel="noreferrer" className={`${LINK_CLASS} underline`}>
            {OPT_COPY.setPrice}
          </a>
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
