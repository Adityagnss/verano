/** Text for the blind review switch, the "clearly better" and "proven" explanation, and recorded app calls. */
export const BLIND_COPY = {
  label: "Blind review",
  explain:
    "Blind review hides the judge's pass or fail and its scores, so you can label each answer on its own merits without being swayed. Your labels are still saved. Turn it off to see the scores again.",
  hidden: "Judge's verdict hidden",
}

export const PROOF_COPY = {
  heading: "What “clearly better” and “proven” mean",
  clearly: (n: number) =>
    `Clearly better: two prompts or models were compared on at least ${n} test cases that both were judged on, and the gap is larger than chance would explain. With fewer cases the result says “too few cases to tell”.`,
  proven: (n: number) =>
    `Proven: an improvement is only called proven when it also wins on at least ${n} test-set cases, which Improve never looked at while it was writing or choosing the new prompt. A win on cases it practised on is not proof.`,
  difference:
    "So “clearly better” is a statement about one comparison, and “proven” asks for fresh cases as well. A prompt can be clearly better without being proven yet.",
  fallback: "Loading the exact numbers…",
}

/** What a case's split is called on screen. */
export const SPLIT_NAMES: Record<string, string> = {
  holdout: "test set",
  validate: "validation",
  optimize: "improve",
}

/** What a run's scope is called on screen. */
export const SCOPE_NAMES: Record<string, string> = {
  all: "All approved cases",
  optimize: "Improve part only",
  validate: "Validation part only",
  holdout: "Test set only",
}

export const CALLS_COPY = {
  heading: "What was sent to your app",
  open: "Show the app's recorded calls",
  close: "Hide the calls",
  loading: "Loading the recorded calls…",
  none: "No call to your app was recorded for this answer.",
  turn: (n: number) => `Turn ${n}`,
  sent: "Sent",
  received: "Reply",
  status: (code: number | null) => (code === null ? "No reply" : `Status ${code}`),
  latency: (ms: number | null) => (ms === null ? "time unknown" : `${ms} ms`),
  truncated: "The reply was longer than the storage limit and was cut.",
  failed: "The call failed",
}
