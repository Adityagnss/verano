/** One panel of optional ways to spend less. Nothing here is on by default; Start never needs it. */
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import type { OptimizationOptions, PlannerPreview } from "@/lib/api/types"
import { formatCost, formatCount } from "@/lib/format"

import { OPT_COPY } from "../copy"

export const NO_OPTIMIZATION: OptimizationOptions = {
  reuse_answers: false,
  skip_judge_on_hard_fail: false,
  early_stopping: "shadow",
  drop_weak_candidates: false,
}

type Props = {
  advice: PlannerPreview["advice"] | undefined
  value: OptimizationOptions
  onChange: (next: OptimizationOptions) => void
  onApplyMaxTokens: (tokens: number) => void
}

function Switch({
  id,
  label,
  hint,
  checked,
  onChange,
}: {
  id: string
  label: string
  hint: string
  checked: boolean
  onChange: (v: boolean) => void
}) {
  return (
    <div className="flex items-start gap-2">
      <Checkbox id={id} checked={checked} onCheckedChange={(v) => onChange(v === true)} className="mt-0.5" />
      <label htmlFor={id} className="text-sm">
        <span className="font-medium">{label}</span>
        <span className="text-text-muted block text-xs">{hint}</span>
      </label>
    </div>
  )
}

export function RunAdvice({ advice, value, onChange, onApplyMaxTokens }: Props) {
  const set = (patch: Partial<OptimizationOptions>) => onChange({ ...value, ...patch })
  return (
    <div className="bg-subtle ring-border flex flex-col gap-3 rounded-lg p-4 ring-1">
      <div>
        <p className="text-sm font-semibold">{OPT_COPY.adviceHeading}</p>
        <p className="text-text-muted text-xs">{OPT_COPY.adviceHint}</p>
      </div>
      {advice?.suggested_max_tokens ? (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <span>{OPT_COPY.suggestedMax(formatCount(advice.suggested_max_tokens))}</span>
          <Button variant="outline" size="sm" onClick={() => onApplyMaxTokens(advice.suggested_max_tokens!)}>
            {OPT_COPY.applyMax}
          </Button>
        </div>
      ) : null}
      {advice?.repeat_warning ? (
        <p className="text-warning-strong text-sm">
          {advice.repeat_warning}
          {advice.repeat_waste_usd ? ` ${OPT_COPY.repeatCost(formatCost(advice.repeat_waste_usd))}` : ""}
        </p>
      ) : null}
      <Switch
        id="opt-reuse"
        {...OPT_COPY.reuse}
        checked={value.reuse_answers}
        onChange={(v) => set({ reuse_answers: v })}
      />
      <Switch
        id="opt-skip"
        {...OPT_COPY.skipJudge}
        checked={value.skip_judge_on_hard_fail}
        onChange={(v) => set({ skip_judge_on_hard_fail: v })}
      />
      <fieldset className="flex flex-col gap-1">
        <legend className="mb-1 text-sm font-medium">{OPT_COPY.stopping.label}</legend>
        <div className="flex gap-4 text-sm">
          {(["off", "shadow", "on"] as const).map((mode) => (
            <label key={mode} className="flex items-center gap-1.5">
              <input
                type="radio"
                name="early-stopping"
                className="accent-lagoon"
                checked={value.early_stopping === mode}
                onChange={() => set({ early_stopping: mode })}
              />
              {OPT_COPY.stopping[mode]}
            </label>
          ))}
        </div>
        <p className="text-text-muted text-xs">{OPT_COPY.stopping.hints[value.early_stopping]}</p>
      </fieldset>
      <Switch
        id="opt-drop"
        {...OPT_COPY.drop}
        checked={value.drop_weak_candidates}
        onChange={(v) => set({ drop_weak_candidates: v })}
      />
    </div>
  )
}
