import { render, screen } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

const state = vi.hoisted(() => ({ savings: undefined as unknown, shadow: undefined as unknown }))
vi.mock("../hooks", () => ({
  useSavings: () => ({ data: state.savings }),
  useShadowDecisions: () => ({ data: state.shadow }),
}))

import { SavingsLine } from "./savings-line"
import { ShadowNote } from "./shadow-note"

const base = {
  reused_answers: 0,
  judge_skipped: 0,
  cached_input_tokens: 0,
  caching_used: false,
  estimated_cost: "1",
  actual_cost: "0.8",
  saved_usd: null,
}
beforeEach(() => {
  state.savings = base
  state.shadow = undefined
})

describe("SavingsLine", () => {
  it("shows calls avoided, cached tokens and estimated against actual cost", () => {
    state.savings = {
      ...base,
      reused_answers: 3,
      judge_skipped: 1,
      caching_used: true,
      cached_input_tokens: 12000,
    }
    render(<SavingsLine projectId="p" experimentId="e" />)
    expect(screen.getByText(/3 reused answers, 1 judge call skipped/)).toBeInTheDocument()
    expect(screen.getByText(/12,000 input tokens read from the cache/)).toBeInTheDocument()
    expect(screen.getByText(/Estimated \$1\.00, actual \$0\.80/)).toBeInTheDocument()
  })
  it("says no caching used, and unknown cost, honestly", () => {
    state.savings = { ...base, actual_cost: null }
    render(<SavingsLine projectId="p" experimentId="e" />)
    expect(screen.getByText("No caching used.")).toBeInTheDocument()
    expect(screen.getByText(/Cost: unknown/)).toBeInTheDocument()
    expect(screen.queryByText(/read from the cache/)).not.toBeInTheDocument()
  })
})

describe("ShadowNote", () => {
  it("lists decisions and never claims the same verdict", () => {
    state.shadow = [
      { kind: "stop_runs", subject: "Alpha", would_stop_at: 2, reason: "stable" },
      { kind: "drop_candidate", subject: "Prompt C", would_stop_at: 40, reason: "clear loser" },
    ]
    const { container } = render(<ShadowNote projectId="p" experimentId="e" />)
    expect(screen.getByText(/Could have stopped Alpha after 2 runs/)).toBeInTheDocument()
    expect(screen.getByText(/Could have dropped Prompt C after 40 cases/)).toBeInTheDocument()
    expect(container.textContent).not.toMatch(/same verdict/i)
  })
  it("says what did stop when early stopping was on, and that drops are only noted", () => {
    state.shadow = [
      { kind: "stop_runs", subject: "Alpha", would_stop_at: 2, reason: "stable" },
      { kind: "drop_candidate", subject: "Prompt C", would_stop_at: 40, reason: "clear loser" },
    ]
    render(<ShadowNote projectId="p" experimentId="e" stopping="on" />)
    expect(screen.getByText(/Stopped Alpha after 2 runs/)).toBeInTheDocument()
    expect(screen.getByText(/Prompt C fell clearly behind after 40 cases \(noted only\)/)).toBeInTheDocument()
    expect(screen.queryByText(/shadow mode/)).not.toBeInTheDocument()
  })
  it("renders nothing without decisions", () => {
    state.shadow = []
    const { container } = render(<ShadowNote projectId="p" experimentId="e" />)
    expect(container).toBeEmptyDOMElement()
  })
})
