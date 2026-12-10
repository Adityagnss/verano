import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import type { VerdictEvidence } from "@/lib/api/types"

import { VerdictCard, verdictKind } from "./verdict-card"

const EVIDENCE: VerdictEvidence = {
  achieved_power: null,
  cases: 40,
  comparisons: 40,
  difference: null,
  effect_size_dz: null,
  high: null,
  label: "proven_better",
  level: 0.95,
  low: null,
  lower_trust: false,
  mcnemar_p: null,
  min_effect: 0.03,
  more_cases_needed: null,
  pass_rate_difference: null,
  plan: {
    aggregation: "mean",
    alpha: 0.05,
    metric: "quality",
    min_effect: 0.03,
    planned_cases: 40,
    power: 0.8,
    spread: 0.2,
    spread_source: "assumed",
    version: 1,
  },
  planned_cases: 40,
  reused: false,
  test_set_uses_before: 0,
}

describe("verdict card", () => {
  it("maps verdict labels to three looks", () => {
    expect(verdictKind("proven_better")).toBe("better")
    expect(verdictKind("worse")).toBe("worse")
    expect(verdictKind("better_on_reused_test_set")).toBe("not_proven")
  })

  it("shows the label and the test-set numbers", () => {
    render(<VerdictCard evidence={EVIDENCE} before={0.5} after={0.8} />)
    expect(screen.getByText("Proven better")).toBeInTheDocument()
    expect(screen.getByText(/Test set: 50% before, 80% now/)).toBeInTheDocument()
    expect(screen.getByText("40 of 40 planned cases")).toBeInTheDocument()
  })

  it("says the label of a result that is not proven when the numbers are missing", () => {
    render(
      <VerdictCard evidence={{ ...EVIDENCE, label: "not_enough_data" }} before={null} after={undefined} />,
    )
    expect(screen.getByText("Not enough data")).toBeInTheDocument()
    expect(screen.getByText(/n\/a before, n\/a now/)).toBeInTheDocument()
  })
})
