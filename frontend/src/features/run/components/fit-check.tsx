/** Before Start: whether the whole request fits each model, and what blocks Start. */
import type { PlannerPreview } from "@/lib/api/types"
import { formatCount } from "@/lib/format"

import { OPT_COPY } from "../copy"

export function FitCheck({ preview }: { preview: PlannerPreview }) {
  if (preview.fit.length === 0 && preview.blockers.length === 0) return null
  return (
    <div className="flex flex-col gap-2 text-sm">
      <p className="font-medium">{OPT_COPY.fitHeading}</p>
      <ul className="flex flex-col gap-1.5">
        {preview.fit.map((f) => (
          <li key={f.model_profile_id}>
            <span className="font-medium">{f.display_name}: </span>
            {f.fits === false ? (
              <span className="text-danger-strong">
                {OPT_COPY.tooBig(f.display_name, formatCount(f.over_by ?? 0))}
              </span>
            ) : f.fits === null || f.context_window === null ? (
              <span className="text-warning-strong">{OPT_COPY.windowUnknown}</span>
            ) : (
              <span>{OPT_COPY.fits(formatCount(f.tokens_needed), formatCount(f.context_window))}</span>
            )}
            {f.fits === false && f.suggested_models.length > 0 ? (
              <span className="text-text-muted block text-xs">
                {OPT_COPY.suggested(f.suggested_models.join(", "))}
              </span>
            ) : null}
          </li>
        ))}
      </ul>
      {preview.blockers.length > 0 ? (
        <div role="alert" className="text-danger-strong text-xs">
          <p className="font-medium">{OPT_COPY.blockedHeading}</p>
          {preview.blockers.map((b) => (
            <p key={b}>{b}</p>
          ))}
        </div>
      ) : null}
    </div>
  )
}
