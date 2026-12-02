/**
 * One part of a step, on a white bordered panel: an optional position in the step's order,
 * a title, one line on what it's for, an optional state badge and action on the right, then
 * its content. Numbers are shown only where the parts really are done in order. The title is an
 * `h2` (the page `h1` comes from PageIntro); sub-blocks inside a Section use `h3`.
 */
import type { ReactNode } from "react"

import { cn } from "@/lib/utils"

export function Section({
  number,
  title,
  description,
  badge,
  action,
  children,
  className,
  muted = false,
}: {
  number?: number
  title: string
  description?: string
  badge?: ReactNode
  action?: ReactNode
  children?: ReactNode
  className?: string
  muted?: boolean
}) {
  return (
    <section
      className={cn(
        "bg-card border-border flex flex-col gap-4 rounded-xl border p-4 sm:p-6",
        muted && "opacity-55",
        className,
      )}
    >
      <div className="flex flex-wrap items-start gap-3">
        {number !== undefined ? (
          <span className="border-border-strong text-text-secondary mt-px flex size-6 shrink-0 items-center justify-center rounded-full border text-xs font-semibold tabular-nums">
            {number}
          </span>
        ) : null}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold">{title}</h2>
            {badge}
          </div>
          {description ? <p className="text-text-secondary mt-0.5 text-sm">{description}</p> : null}
        </div>
        {action ? <div className="flex shrink-0 flex-wrap items-center gap-3">{action}</div> : null}
      </div>
      {children}
    </section>
  )
}
