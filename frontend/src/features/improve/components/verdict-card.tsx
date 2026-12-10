/** The verdict in plain words, with the test-set evidence behind it: the label, the numbers and how much to trust it. */
import { CircleAlert, CircleCheck, CircleX } from "lucide-react"
import type { ReactNode } from "react"

import { VERDICT_COPY, VERDICT_KIND } from "@/components/common/verdict-copy"
import { VerdictEvidence } from "@/components/common/verdict-evidence"
import type { VerdictEvidence as Evidence, VerdictLabel } from "@/lib/api/types"
import { cn } from "@/lib/utils"

import { IMPROVE_COPY } from "../copy"

export type VerdictKind = "better" | "worse" | "not_proven"

/** Maps the verdict label to one of the three looks a person needs. */
export function verdictKind(label: VerdictLabel): VerdictKind {
  return VERDICT_KIND[label]
}

const LOOK: Record<VerdictKind, { box: string; Icon: typeof CircleCheck }> = {
  better: { box: "bg-success-soft text-success-strong ring-success/25", Icon: CircleCheck },
  worse: { box: "bg-danger-soft text-danger-strong ring-danger/20", Icon: CircleX },
  not_proven: { box: "bg-warning-soft text-warning-strong ring-warning/25", Icon: CircleAlert },
}

const pct = (value: number | null | undefined) => (value == null ? "n/a" : `${Math.round(value * 100)}%`)

type Props = {
  evidence: Evidence
  before: number | null | undefined
  after: number | null | undefined
  children?: ReactNode
}

export function VerdictCard({ evidence, before, after, children }: Props) {
  const { box, Icon } = LOOK[verdictKind(evidence.label)]
  return (
    <div className={cn("flex flex-col gap-2 rounded-xl p-4 ring-1", box)} data-testid="verdict-card">
      <div className="flex items-start gap-3">
        <Icon className="mt-0.5 size-5 shrink-0" aria-hidden />
        <div className="flex min-w-0 flex-col gap-1">
          <p className="text-base font-semibold">{VERDICT_COPY.labels[evidence.label]}</p>
          <p className="text-sm">{IMPROVE_COPY.verdictNumbers(pct(before), pct(after))}</p>
          <VerdictEvidence evidence={evidence} showLabel={false} />
        </div>
      </div>
      {children}
    </div>
  )
}
