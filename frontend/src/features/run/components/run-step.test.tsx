import { fireEvent, render, screen } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

const s = vi.hoisted(() => ({
  preview: undefined as unknown,
  start: vi.fn(),
}))

const model = {
  id: "m1",
  display_name: "Alpha",
  provider: "openai",
  is_selected: true,
  parameters: { temperature: { min: 0, max: 2 }, max_tokens: {} },
}
const estimate = {
  calls: 3,
  cases: 1,
  generation_cost: "0.01",
  judge_cost: "0.01",
  judge_calls: 1,
  total_cost: "0.02",
  cost_known: true,
}

vi.mock("@/features/keys/hooks", () => ({ useModels: () => ({ data: [model] }) }))
vi.mock("@/features/prompt/hooks", () => ({
  useCurrentPrompt: () => ({ data: { id: "pr" } }),
  usePromptVersions: () => ({ data: [] }),
}))
vi.mock("@/features/tests/hooks", () => ({
  useCurrentVersion: () => ({ data: { status: "approved", item_count: 1 } }),
}))
vi.mock("@/features/prompts-choice/prompt-chooser", () => ({ PromptChooser: () => null }))
vi.mock("@/features/results/components/judge-picker", () => ({
  JudgePicker: () => null,
  useChosenJudge: () => undefined,
}))
vi.mock("@/components/common/dataset-warnings", () => ({ DatasetWarnings: () => null }))
vi.mock("@/components/common/page-intro", () => ({ PageIntro: () => null }))
vi.mock("./run-extras", () => ({ RunExtrasPanel: () => null }))
vi.mock("./update-checks", () => ({ UpdateChecks: () => null }))
vi.mock("./progress-card", () => ({ ProgressCard: () => null }))
vi.mock("../hooks", () => ({
  useExperiments: () => ({ data: [] }),
  useStartExperiment: () => ({ mutate: s.start, isPending: false, error: null }),
  useCancelExperiment: () => ({ mutate: vi.fn(), isPending: false }),
  useExperimentEstimate: (_p: string, body: unknown) => ({ data: body ? estimate : undefined }),
  usePlannerPreview: () => ({ data: s.preview }),
}))

import { RunStep } from "./run-step"

const advice = {}
const startButton = () => screen.getByRole("button", { name: /Start experiment/ })

beforeEach(() => {
  s.start.mockClear()
})

describe("RunStep start button", () => {
  it("is blocked when the planner says the run cannot start", async () => {
    s.preview = {
      can_start: false,
      blockers: ["Alpha cannot fit the request"],
      fit: [],
      advice,
    }
    render(<RunStep projectId="p" />)
    expect(await screen.findByText("Alpha cannot fit the request")).toBeInTheDocument()
    expect(startButton()).toBeDisabled()
  })
  it("is blocked for an unknown price with a cap", async () => {
    s.preview = {
      can_start: false,
      blockers: ["A budget cap needs a price for Alpha"],
      fit: [],
      advice,
    }
    render(<RunStep projectId="p" />)
    expect(await screen.findByText(/needs a price/)).toBeInTheDocument()
    expect(startButton()).toBeDisabled()
  })
  it("starts with one click, sending the default optimization", async () => {
    s.preview = { can_start: true, blockers: [], fit: [], advice }
    render(<RunStep projectId="p" />)
    await vi.waitFor(() => expect(startButton()).toBeEnabled())
    fireEvent.click(startButton())
    expect(s.start).toHaveBeenCalledTimes(1)
    expect(s.start.mock.calls[0][0].optimization).toEqual({
      reuse_answers: false,
      skip_judge_on_hard_fail: false,
      early_stopping: "shadow",
      drop_weak_candidates: false,
    })
  })
})
