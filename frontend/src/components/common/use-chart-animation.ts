/**
 * Recharts animation props for "draw once": the series animate on the chart's first mount
 * (400ms, ease-out) and never again, so a refetch or a filter just swaps the data. Off under
 * reduced motion.
 *
 *   const anim = useChartAnimation()
 *   <Line {...anim} dataKey="x" />
 */
"use client"

import { useReducedMotion } from "motion/react"
import { useEffect, useState } from "react"

const DRAW_MS = 400

export function useChartAnimation() {
  const reduced = useReducedMotion()
  const [first, setFirst] = useState(true)
  useEffect(() => {
    const timer = window.setTimeout(() => setFirst(false), DRAW_MS + 50)
    return () => window.clearTimeout(timer)
  }, [])
  return {
    isAnimationActive: first && !reduced,
    animationDuration: DRAW_MS,
    animationEasing: "ease-out" as const,
  }
}
