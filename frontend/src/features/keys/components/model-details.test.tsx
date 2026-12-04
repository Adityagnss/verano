import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import type { ModelProfileOut } from "@/lib/api/types"

import { ModelDetails } from "./model-details"

const model = (o: object) =>
  ({
    caching_style: "none",
    price_source: "provider",
    context_window: 128000,
    ...o,
  }) as unknown as ModelProfileOut

describe("ModelDetails", () => {
  it("labels the caching styles", () => {
    const { rerender } = render(<ModelDetails model={model({})} />)
    expect(screen.getByText(/No caching/)).toBeInTheDocument()
    rerender(<ModelDetails model={model({ caching_style: "automatic", cache_read_price_per_mtok: "0.5" })} />)
    expect(screen.getByText(/Caches automatically/)).toBeInTheDocument()
    rerender(<ModelDetails model={model({ caching_style: "marked", cache_read_price_per_mtok: "0.3" })} />)
    expect(screen.getByText(/Caching needs marking/)).toBeInTheDocument()
  })
  it("shows unknown prices and window as unknown, never $0", () => {
    const { container } = render(
      <ModelDetails
        model={model({ caching_style: "automatic", price_source: "unknown", context_window: null })}
      />,
    )
    expect(container).toHaveTextContent("cache prices unknown")
    expect(container).toHaveTextContent("window unknown")
    expect(container).toHaveTextContent("price unknown")
    expect(container.textContent).not.toContain("$0")
  })
})
