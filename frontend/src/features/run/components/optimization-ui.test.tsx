import { fireEvent, render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

import type { ExperimentEstimate, OptimizationOptions, PlannerPreview } from "@/lib/api/types"

import { toBody } from "../settings"
import { EstimateRange } from "./estimate-range"
import { FitCheck } from "./fit-check"
import { NO_OPTIMIZATION, RunAdvice } from "./run-advice"

const est = (o: Partial<ExperimentEstimate>) => ({ cost_known: true, ...o }) as unknown as ExperimentEstimate

describe("EstimateRange", () => {
  it("shows a range, the price list and the held budget", () => {
    render(
      <EstimateRange
        estimate={est({
          cost_low: "1.30",
          cost_high: "1.60",
          price_version: "2026-11",
          reserved_budget: "2",
        })}
      />,
    )
    expect(screen.getByText(/\$1\.30 to \$1\.60/)).toBeInTheDocument()
    expect(screen.getByText(/2026-11/)).toBeInTheDocument()
    expect(screen.getByText(/Budget held for this run: \$2\.00/)).toBeInTheDocument()
  })
  it("says unknown, never $0, when the price is missing", () => {
    const { container } = render(<EstimateRange estimate={est({ cost_known: false })} />)
    expect(screen.getByText(/Unknown/)).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "How prices are set" })).toHaveAttribute(
      "href",
      "https://adityagnss.github.io/verano/guides/control-cost",
    )
    expect(container.textContent).not.toContain("$0")
  })
  it("shows no range when low equals high", () => {
    render(<EstimateRange estimate={est({ cost_low: "1", cost_high: "1" })} />)
    expect(screen.queryByText(/ to \$/)).not.toBeInTheDocument()
  })
})

const fit = (o: object) => ({ model_profile_id: "m", display_name: "Alpha", suggested_models: [], ...o })
const preview = (fits: object[], blockers: string[] = []) =>
  ({ fit: fits, blockers, can_start: blockers.length === 0 }) as unknown as PlannerPreview

describe("FitCheck", () => {
  it("says fits, too big with suggestions, and unknown window honestly", () => {
    render(
      <FitCheck
        preview={preview([
          fit({ fits: true, tokens_needed: 48000, context_window: 200000 }),
          fit({
            display_name: "Beta",
            model_profile_id: "b",
            fits: false,
            tokens_needed: 9000,
            context_window: 8000,
            over_by: 1000,
            suggested_models: ["Gamma"],
          }),
          fit({
            display_name: "Delta",
            model_profile_id: "d",
            fits: null,
            tokens_needed: 5,
            context_window: null,
          }),
        ])}
      />,
    )
    expect(screen.getByText("Fits (48,000 of 200,000 tokens)")).toBeInTheDocument()
    expect(screen.getByText("Too big for Beta by 1,000 tokens")).toBeInTheDocument()
    expect(screen.getByText(/Models that fit: Gamma/)).toBeInTheDocument()
    expect(screen.getByText(/Size limit unknown/)).toBeInTheDocument()
    expect(screen.getAllByText(/^Fits \(/)).toHaveLength(1)
  })
  it("lists blockers", () => {
    render(<FitCheck preview={preview([], ["Beta cannot fit"])} />)
    expect(screen.getByRole("alert")).toHaveTextContent("Beta cannot fit")
  })
})

describe("RunAdvice", () => {
  it("applies the suggested reply limit", () => {
    const apply = vi.fn()
    render(
      <RunAdvice
        advice={{ suggested_max_tokens: 800 }}
        value={NO_OPTIMIZATION}
        onChange={vi.fn()}
        onApplyMaxTokens={apply}
      />,
    )
    fireEvent.click(screen.getByRole("button", { name: "Use this limit" }))
    expect(apply).toHaveBeenCalledWith(800)
  })
  it("shows the repeat warning with and without a cost", () => {
    const { rerender } = render(
      <RunAdvice
        advice={{ repeat_warning: "Temperature 0 repeats.", repeat_waste_usd: "0.5" }}
        value={NO_OPTIMIZATION}
        onChange={vi.fn()}
        onApplyMaxTokens={vi.fn()}
      />,
    )
    expect(screen.getByText(/Temperature 0 repeats\. .*\$0\.50/)).toBeInTheDocument()
    rerender(
      <RunAdvice
        advice={{ repeat_warning: "Temperature 0 repeats.", repeat_waste_usd: null }}
        value={NO_OPTIMIZATION}
        onChange={vi.fn()}
        onApplyMaxTokens={vi.fn()}
      />,
    )
    expect(screen.getByText("Temperature 0 repeats.")).toBeInTheDocument()
    expect(screen.queryByText(/\$/)).not.toBeInTheDocument()
  })
  it("reports each switch through onChange", () => {
    const seen: OptimizationOptions[] = []
    render(
      <RunAdvice
        advice={undefined}
        value={NO_OPTIMIZATION}
        onChange={(v) => seen.push(v)}
        onApplyMaxTokens={vi.fn()}
      />,
    )
    fireEvent.click(screen.getByRole("checkbox", { name: /Reuse earlier answers/ }))
    fireEvent.click(screen.getByRole("checkbox", { name: /Skip the judge/ }))
    fireEvent.click(screen.getByRole("checkbox", { name: /Drop clearly weaker/ }))
    fireEvent.click(screen.getByLabelText("Off"))
    fireEvent.click(screen.getByLabelText("On"))
    expect(
      seen.map((s) => [s.reuse_answers, s.skip_judge_on_hard_fail, s.drop_weak_candidates, s.early_stopping]),
    ).toEqual([
      [true, false, false, "shadow"],
      [false, true, false, "shadow"],
      [false, false, true, "shadow"],
      [false, false, false, "off"],
      [false, false, false, "on"],
    ])
  })
})

describe("default optimization", () => {
  it("is all off with early stopping in shadow, as the backend default", () => {
    const m = { id: "m", parameters: {} } as never
    expect(toBody([m], {}, "")?.optimization).toEqual({
      reuse_answers: false,
      skip_judge_on_hard_fail: false,
      early_stopping: "shadow",
      drop_weak_candidates: false,
    })
    expect(NO_OPTIMIZATION.early_stopping).toBe("shadow")
  })
})
