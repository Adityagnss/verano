/** One line under a model: caching style, cache prices, context window and where the price came from. */
import type { ModelProfileOut } from "@/lib/api/types"
import { formatTokens } from "@/lib/format"

import { KEYS_COPY } from "../copy"

const usd = (v: string | null | undefined) => (v === null || v === undefined ? null : `$${Number(v)}`)

export function ModelDetails({ model }: { model: ModelProfileOut }) {
  const read = usd(model.cache_read_price_per_mtok)
  const write = usd(model.cache_write_price_per_mtok)
  const caches = model.caching_style !== "none"
  const parts = [
    KEYS_COPY.caching[model.caching_style],
    caches ? (read ? KEYS_COPY.cachePrices(read, write ?? "unknown") : KEYS_COPY.cachePricesUnknown) : null,
    model.context_window ? `${formatTokens(model.context_window)} window` : "window unknown",
    KEYS_COPY.priceSource[model.price_source],
  ].filter(Boolean)
  return <div className="text-muted-foreground truncate text-xs">{parts.join(", ")}</div>
}
