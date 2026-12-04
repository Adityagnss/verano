/** Shadow-mode early stopping: lists what would have stopped or been dropped. Never claims the verdict would match. */
"use client"

import { SAVINGS_COPY as C } from "../copy"
import { useShadowDecisions } from "../hooks"

export function ShadowNote({ projectId, experimentId }: { projectId: string; experimentId: string }) {
  const { data } = useShadowDecisions(projectId, experimentId)
  if (!data || data.length === 0) return null
  return (
    <section aria-labelledby="shadow-title" className="flex flex-col gap-1 text-sm">
      <h3 id="shadow-title" className="text-[1.05rem] font-semibold">
        {C.shadowHeading}
      </h3>
      <p className="text-text-muted text-xs">{C.shadowHint}</p>
      <ul className="flex flex-col gap-0.5">
        {data.map((d) => (
          <li key={`${d.kind}-${d.subject}`}>
            {C.shadowDecision(d.kind, d.subject, d.would_stop_at)}{" "}
            <span className="text-text-secondary">{d.reason}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}
