/**
 * Holds a screen's single primary action, always in the same place: a flush bar stuck to the
 * bottom of the window (DEVELOPMENT.md C1). Optional secondary content (a summary line, usually
 * why the action is disabled) sits to its left. One row at every width (64px at most on
 * phones): the summary shares the row with the button (not clamped: it can carry an error or a
 * warning that must stay readable), and the button is full width only when there is no summary. Render it as the last element of the page: it is part of the flow, so at the end
 * of the page it sits below the last field instead of covering it.
 */
import type { ReactNode } from "react"

import { cn } from "@/lib/utils"

export function PageActions({ summary, children }: { summary?: ReactNode; children: ReactNode }) {
  return (
    <div
      data-slot="page-actions"
      className="border-border bg-background/90 sticky bottom-0 z-10 -mx-4 mt-2 -mb-6 flex flex-row items-center justify-end gap-3 border-t px-4 py-3 backdrop-blur sm:-mx-6 sm:gap-4 sm:px-6 lg:-mx-10 lg:-mb-8 lg:px-10"
    >
      {summary ? (
        <div className="text-text-secondary min-w-0 flex-1 text-xs sm:text-sm">{summary}</div>
      ) : null}
      <div
        className={cn(
          "flex shrink-0 items-center gap-2",
          !summary && "w-full sm:w-auto [&>*]:flex-1 sm:[&>*]:flex-none",
        )}
      >
        {children}
      </div>
    </div>
  )
}
