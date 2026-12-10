/** The words for a verdict: the six labels, the lower-trust label and the lines that show the evidence behind it. */
import type { VerdictEvidence, VerdictLabel } from "@/lib/api/types"

const pct = (value: number) => `${Math.round(value * 100)}%`
const times = (count: number) => `${count} ${count === 1 ? "time" : "times"}`

export const VERDICT_COPY = {
  labels: {
    proven_better: "Proven better",
    better_on_reused_test_set: "Better on a reused test set",
    better_but_small: "Better, but small",
    no_clear_difference: "No clear difference",
    worse: "Worse",
    not_enough_data: "Not enough data",
  } as Record<VerdictLabel, string>,
  lowerTrust: "lower trust: no separate test set",
  difference: (e: VerdictEvidence & { difference: number; low: number; high: number }) =>
    `Difference ${pct(e.difference)} (${pct(e.level)} interval ${pct(e.low)} to ${pct(e.high)})`,
  effectSize: (dz: number) => `Effect size d_z ${dz.toFixed(2)}`,
  passRate: (difference: number, p: number) => `Pass rate ${pct(difference)}, McNemar p = ${p.toFixed(3)}`,
  cases: (cases: number, planned: number) => `${cases} of ${planned} planned cases`,
  moreCases: (more: number, minEffect: number) => `${more} more cases needed to detect ${pct(minEffect)}`,
  fresh: "Fresh test set: never looked at before",
  looked: (uses: number) => `Test set looked at ${times(uses)} before`,
  reused: (uses: number) => `Reused test set, looked at ${times(uses)} before: not an independent check.`,
  power: (minEffect: number, power: number) => `Achieved power for ${pct(minEffect)}: ${pct(power)}`,
}

/** Which of the three looks a label gets: the one good word, the one bad word, or "not proven". */
export const VERDICT_KIND: Record<VerdictLabel, "better" | "worse" | "not_proven"> = {
  proven_better: "better",
  better_on_reused_test_set: "not_proven",
  better_but_small: "not_proven",
  no_clear_difference: "not_proven",
  worse: "worse",
  not_enough_data: "not_proven",
}
