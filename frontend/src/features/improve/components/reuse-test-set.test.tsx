import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, expect, it, vi } from "vitest"

import { ApiError } from "@/lib/api/client"

import { isTestSetUsed, ReuseTestSet } from "./reuse-test-set"

describe("reuse test set", () => {
  it("a used test set offers reuse with its warning", async () => {
    const error = new ApiError(409, "test_set_used", "Used.", { uses_before: 4, warn_after: 3 })
    const onReuse = vi.fn()
    render(<ReuseTestSet error={error} pending={false} onReuse={onReuse} />)
    expect(isTestSetUsed(error)).toBe(true)
    expect(screen.getByText("This test set was looked at 4 times before.")).toBeInTheDocument()
    expect(screen.getByText(/never “Proven better”/)).toBeInTheDocument()
    expect(screen.getByText(/treat any gain as a hint, not a result/)).toBeInTheDocument()
    const start = screen.getByRole("button", { name: "Start with the reused test set" })
    expect(start).toBeDisabled()
    await userEvent.click(screen.getByRole("checkbox", { name: "Reuse the test set" }))
    await userEvent.click(start)
    expect(onReuse).toHaveBeenCalledOnce()
  })
})
