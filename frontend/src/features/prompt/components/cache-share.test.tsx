import { render, screen } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

const state = vi.hoisted(() => ({ share: undefined as unknown }))
vi.mock("@/features/keys/hooks", () => ({ useModels: () => ({ data: [{ id: "m", is_selected: true }] }) }))
vi.mock("@/features/run/hooks", () => ({
  usePlannerPreview: () => ({
    data: state.share === undefined ? undefined : { advice: { cache_share: state.share } },
  }),
}))

import { CacheShare } from "./cache-share"

beforeEach(() => {
  state.share = undefined
})

describe("CacheShare", () => {
  it("shows the positive line for a high share", () => {
    state.share = { cacheable_fraction: 0.82, advice: null }
    render(<CacheShare projectId="p" />)
    expect(
      screen.getByText(/82% of this prompt is the same for every case and can be cached/),
    ).toBeInTheDocument()
  })
  it("shows the move-the-variable advice with its line number for a low share", () => {
    state.share = {
      cacheable_fraction: 0.1,
      first_variable_line: 3,
      advice: "Move {{q}} on line 3 to the end.",
    }
    render(<CacheShare projectId="p" />)
    expect(screen.getByText(/10% of this prompt is the same/)).toBeInTheDocument()
    expect(screen.getByText(/line 3/)).toBeInTheDocument()
  })
  it("renders nothing, never 0%, without a share", () => {
    for (const s of [undefined, {}, { cacheable_fraction: null }]) {
      state.share = s
      const { container, unmount } = render(<CacheShare projectId="p" />)
      expect(container).toBeEmptyDOMElement()
      unmount()
    }
  })
})
