/**
 * Pure rules for project Home: which guided steps are done, which one is current, and the single
 * best next step. The steps are the sidebar's (`STEPS` from `src/lib/steps.ts`), so Home and the
 * sidebar always show the same seven, with the same names. "Add examples" is optional: it is
 * never the current step, only done or optional.
 */
import { STEPS, type StepKey } from "@/lib/steps"

export type NodeKey = StepKey
export type NodeState = "done" | "current" | "todo" | "optional"

export type Completion = {
  keys: boolean
  prompt: boolean
  data: boolean
  tests: boolean
  run: boolean
  results: boolean
  improve: boolean
}

/** Steps that can be skipped. */
export const OPTIONAL_STEPS: ReadonlySet<StepKey> = new Set<StepKey>(["data"])

export const PIPELINE: { key: NodeKey; label: string; segment: string; optional: boolean }[] = STEPS.map(
  (step) => ({
    key: step.key,
    label: step.label,
    segment: step.segment,
    optional: OPTIONAL_STEPS.has(step.key),
  }),
)

export const EMPTY_COMPLETION: Completion = {
  keys: false,
  prompt: false,
  data: false,
  tests: false,
  run: false,
  results: false,
  improve: false,
}

/** The first unfinished required step is current; later ones are to do; optional ones stay optional. */
export function nodeStates(done: Completion): Record<NodeKey, NodeState> {
  let currentTaken = false
  const out = {} as Record<NodeKey, NodeState>
  for (const node of PIPELINE) {
    if (done[node.key]) out[node.key] = "done"
    else if (node.optional) out[node.key] = "optional"
    else if (!currentTaken) {
      out[node.key] = "current"
      currentTaken = true
    } else out[node.key] = "todo"
  }
  return out
}

export type NextStep = { segment: string; title: string; why: string; action: string }

const NEXT: Record<Exclude<NodeKey, "data">, NextStep> = {
  keys: {
    segment: "keys",
    title: "Connect a model provider",
    why: "Verano needs a key to call the models you want to compare. Keys are stored encrypted.",
    action: "Connect models",
  },
  prompt: {
    segment: "prompt",
    title: "Write your prompt",
    why: "The prompt is what every model will be tested on.",
    action: "Write your prompt",
  },
  tests: {
    segment: "tests",
    title: "Approve your test cases",
    why: "Test cases are the inputs and answers the models are scored on. Check them before you run.",
    action: "Approve test cases",
  },
  run: {
    segment: "run",
    title: "Run the test",
    why: "Run every model on your test cases to see quality, cost and speed.",
    action: "Run the test",
  },
  results: {
    segment: "results",
    title: "Wait for the run to finish",
    why: "Results appear as soon as one run has finished and been scored.",
    action: "See the run",
  },
  improve: {
    segment: "improve",
    title: "Improve the prompt",
    why: "Find what fails and test better versions. A version only counts as better when it wins on cases it has not seen.",
    action: "Improve the prompt",
  },
}

export function nextStep(done: Completion): NextStep | null {
  const current = PIPELINE.find((n) => !n.optional && !done[n.key])
  return current ? NEXT[current.key as Exclude<NodeKey, "data">] : null
}

export const DONE_STEP: NextStep = {
  segment: "improve",
  title: "Keep improving",
  why: "Every step is done. Try another prompt version, or watch how your models trend over time.",
  action: "Improve the prompt again",
}

export type CardState = "not started" | "ready" | "in progress"
