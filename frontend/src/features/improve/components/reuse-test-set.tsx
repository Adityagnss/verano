/**
 * Shown when starting Improve is refused because the test set was looked at before: how often, what reusing it means
 * (at most "Better on a reused test set", never "Proven better"), and the explicit choice to start anyway.
 */
"use client"

import { useState } from "react"

import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { ApiError } from "@/lib/api/client"

import { IMPROVE_COPY } from "../copy"

const TEST_SET_USED = "test_set_used"

type Details = { uses_before?: number; warn_after?: number }

/** True for the server's refusal to start on a test set that was already looked at. */
export function isTestSetUsed(error: unknown): error is ApiError {
  return error instanceof ApiError && error.code === TEST_SET_USED
}

export function ReuseTestSet({
  error,
  pending,
  onReuse,
}: {
  error: ApiError
  pending: boolean
  onReuse: () => void
}) {
  const [agreed, setAgreed] = useState(false)
  const { uses_before: uses = 0, warn_after: warnAfter } = (error.details ?? {}) as Details
  return (
    <div
      className="bg-warning-soft text-warning-strong ring-warning/25 flex flex-col gap-2 rounded-xl p-4 text-sm ring-1"
      role="alert"
    >
      <p className="font-semibold">{IMPROVE_COPY.reuse.used(uses)}</p>
      <p>{IMPROVE_COPY.reuse.explain}</p>
      {warnAfter !== undefined && uses >= warnAfter ? <p>{IMPROVE_COPY.reuse.many}</p> : null}
      <label className="flex items-center gap-2">
        <Checkbox checked={agreed} onCheckedChange={(checked) => setAgreed(checked)} />
        {IMPROVE_COPY.reuse.checkbox}
      </label>
      <div>
        <Button variant="outline" className="min-h-10" disabled={!agreed || pending} onClick={onReuse}>
          {IMPROVE_COPY.reuse.start}
        </Button>
      </div>
    </div>
  )
}
