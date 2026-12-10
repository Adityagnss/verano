import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import type { VerdictEvidence as Evidence } from "@/lib/api/types"

import { VerdictEvidence } from "./verdict-evidence"

const PLAN = {
  aggregation: "mean",
  alpha: 0.05,
  metric: "quality",
  min_effect: 0.03,
  planned_cases: 120,
  power: 0.8,
  spread: 0.2,
  spread_source: "assumed",
  version: 1,
} as const

const EVIDENCE: Evidence = {
  achieved_power: 0.62,
  cases: 90,
  comparisons: 90,
  difference: 0.05,
  effect_size_dz: 0.31,
  high: 0.09,
  label: "better_but_small",
  level: 0.95,
  low: 0.01,
  lower_trust: false,
  mcnemar_p: 0.0123,
  min_effect: 0.03,
  more_cases_needed: 30,
  pass_rate_difference: 0.04,
  plan: PLAN,
  planned_cases: 120,
  reused: false,
  test_set_uses_before: 0,
}

describe("verdict evidence", () => {
  it("shows the label, the interval, cases against planned and the lower-trust label", () => {
    render(<VerdictEvidence evidence={{ ...EVIDENCE, lower_trust: true }} />)
    expect(screen.getByText("Better, but small")).toBeInTheDocument()
    expect(screen.getByText("Difference 5% (95% interval 1% to 9%)")).toBeInTheDocument()
    expect(screen.getByText("90 of 120 planned cases")).toBeInTheDocument()
    expect(screen.getByText("30 more cases needed to detect 3%")).toBeInTheDocument()
    expect(screen.getByText("lower trust: no separate test set")).toBeInTheDocument()
    expect(screen.getByText("Fresh test set: never looked at before")).toBeInTheDocument()
  })

  it("a reused test set says how many times it was looked at and never shows Proven better", () => {
    render(
      <VerdictEvidence
        evidence={{
          ...EVIDENCE,
          label: "better_on_reused_test_set",
          reused: true,
          test_set_uses_before: 3,
          difference: null,
          more_cases_needed: null,
        }}
      />,
    )
    expect(screen.getByText("Better on a reused test set")).toBeInTheDocument()
    expect(
      screen.getByText("Reused test set, looked at 3 times before: not an independent check."),
    ).toBeInTheDocument()
    expect(screen.queryByText("Proven better")).not.toBeInTheDocument()
    expect(screen.queryByText(/interval/)).not.toBeInTheDocument()
  })
})
