/**
 * A small "?" next to a term (a column header, a metric label) that opens a short explanation.
 * A popover, not a hover tooltip, so it works with a tap and with the keyboard.
 *
 *   <TermHint term="How consistent" hint="Same pass/fail across repeated runs. Needs 2+ runs." />
 */
"use client"

import { CircleHelp } from "lucide-react"

import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover"

export function TermHint({ term, hint }: { term: string; hint: string }) {
  return (
    <Popover>
      <PopoverTrigger
        aria-label={`What “${term}” means`}
        className="text-text-muted hover:text-foreground focus-visible:ring-ring/50 relative inline-flex size-5 shrink-0 items-center justify-center rounded-full align-middle outline-none after:absolute after:-inset-2.5 focus-visible:ring-3"
      >
        <CircleHelp className="size-3.5" aria-hidden />
      </PopoverTrigger>
      <PopoverContent className="w-72 text-xs leading-relaxed font-normal">{hint}</PopoverContent>
    </Popover>
  )
}
