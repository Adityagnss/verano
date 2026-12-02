import { render, screen } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

import type { CaseResultOut } from "@/lib/api/types"

vi.mock("@/features/keys/hooks", () => ({ useModels: () => ({ data: [] }) }))
vi.mock("./app-calls", () => ({ AppCalls: () => null }))
vi.mock("./evidence-panel", () => ({ EvidencePanel: () => null }))
vi.mock("./judge-calls", () => ({ JudgeCalls: () => null }))
vi.mock("./label-bar", () => ({ LabelBar: () => null }))

import { CaseView } from "./case-view"

const item = {
  category: "normal",
  source: "golden",
  split: null,
  inputs: { q: "hi" },
  expected_output: null,
  agreement: [],
  outputs: [
    {
      test_case_run_id: "r1",
      model: "alpha",
      model_profile_id: "m",
      run_number: 1,
      hidden: false,
      judged: false,
      passed: false,
      output: "answer",
      scores: [
        { evaluator_name: "valid_json", status: "scored", passed: false, reason: "not valid JSON" },
        {
          evaluator_name: "quality_judge",
          status: "unscored",
          passed: false,
          reason: "not judged: failed valid_json",
        },
      ],
    },
  ],
} as unknown as CaseResultOut

describe("CaseView", () => {
  it("labels a skipped judge as not judged, never as a pass", () => {
    const { container } = render(<CaseView item={item} projectId="p" experimentId="e" />)
    expect(screen.getByText(/not judged: failed valid_json/)).toBeInTheDocument()
    expect(screen.getByText(/1 not judged/)).toBeInTheDocument()
    expect(screen.queryByText("all passed")).not.toBeInTheDocument()
    const line = screen.getByText(/not judged: failed valid_json/).closest("li")!
    expect(line).not.toHaveTextContent("✓")
    expect(container.textContent).not.toMatch(/quality judge: .*✓/)
  })
})
