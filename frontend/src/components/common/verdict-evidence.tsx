/**
 * The evidence behind one verdict: the label, the interval, the effect size, the pass rate, the cases against the
 * planned number, how often the test set was looked at, and the lower-trust badge when there was no separate test
 * set. A line is shown only when the server sent its value; `showLabel` is off where the label is already the
 * headline.
 */
import { StatusBadge, type Tone } from "@/components/common/status-badge"
import type { VerdictEvidence as Evidence } from "@/lib/api/types"

import { VERDICT_COPY, VERDICT_KIND } from "./verdict-copy"

const TONE: Record<(typeof VERDICT_KIND)[Evidence["label"]], Tone> = {
  better: "success",
  worse: "danger",
  not_proven: "warning",
}

function lines(e: Evidence): string[] {
  const { difference, low, high } = e
  const out: (string | null)[] = [
    difference !== null && low !== null && high !== null
      ? VERDICT_COPY.difference({ ...e, difference, low, high })
      : null,
    e.effect_size_dz !== null ? VERDICT_COPY.effectSize(e.effect_size_dz) : null,
    e.pass_rate_difference !== null && e.mcnemar_p !== null
      ? VERDICT_COPY.passRate(e.pass_rate_difference, e.mcnemar_p)
      : null,
    VERDICT_COPY.cases(e.cases, e.planned_cases),
    e.more_cases_needed !== null ? VERDICT_COPY.moreCases(e.more_cases_needed, e.min_effect) : null,
    e.reused
      ? VERDICT_COPY.reused(e.test_set_uses_before)
      : e.test_set_uses_before === 0
        ? VERDICT_COPY.fresh
        : VERDICT_COPY.looked(e.test_set_uses_before),
    e.achieved_power !== null ? VERDICT_COPY.power(e.min_effect, e.achieved_power) : null,
  ]
  return out.filter((line): line is string => line !== null)
}

export function VerdictEvidence({ evidence, showLabel = true }: { evidence: Evidence; showLabel?: boolean }) {
  return (
    <div className="flex flex-col gap-1.5" data-testid="verdict-evidence">
      <div className="flex flex-wrap items-center gap-2">
        {showLabel ? (
          <StatusBadge tone={TONE[VERDICT_KIND[evidence.label]]}>
            {VERDICT_COPY.labels[evidence.label]}
          </StatusBadge>
        ) : null}
        {evidence.lower_trust ? <StatusBadge tone="warning">{VERDICT_COPY.lowerTrust}</StatusBadge> : null}
      </div>
      <ul className="text-text-secondary flex flex-col gap-0.5 text-xs">
        {lines(evidence).map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </div>
  )
}
