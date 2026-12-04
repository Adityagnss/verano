/** User-facing text for the Run step. */
export const RUN_COPY = {
  overall: (done: number, total: number) => `${done} of ${total} answers received`,
  overallLabel: (pct: number) => `${pct}% of answers received`,
  latest: "Latest updates",
  what: "Send every approved test case to every model you chose and score the answers.",
  whenToUse: "your test cases are approved and you are ready to compare models",
  youGet: "answers, scores, cost and speed for each model, ready to compare",
  settingsHeading: "Settings and cost",
  settingsHint:
    "The defaults are fine for most tests. Nothing is spent until you press Start experiment, which starts the test run.",
  title: "Run your test cases on each model",
  subtitle:
    "Every test case is sent to every chosen model. Run a model more than once to see how consistent it is. You see the cost before anything starts.",
  howItWorks: [
    "Every approved test case is sent to every model you include.",
    "Run a model 2+ times to see how consistent it is.",
    "Check the cost preview and set a budget cap if you like.",
    "Results are scored automatically when the run finishes.",
    "You set the model, prompt, test cases and settings. Verano locks and records the versions, a fingerprint of the configuration, cost, tokens and time. The provider controls the model snapshot, hardware and routing, which Verano records but cannot guarantee.",
    "Runs set up the same way get the same fingerprint, so Results can tell you when two test runs are replicable. That is not a promise of identical answers.",
  ],
  modelsHeading: "Choose models and settings",
  versionLabel: "Prompt version to test",
  versionLatest: (n: number) => `Version ${n} (latest)`,
  versionOption: (n: number, note: string | null | undefined) => `Version ${n}${note ? `: ${note}` : ""}`,
  versionHint: "Test any saved version on the same test cases, then compare them on the Dashboard.",
  randomnessLabel: "Randomness",
  randomness: {
    repeatable: {
      label: "Repeatable",
      hint: "Temperature 0 and a fixed seed, where the model accepts them. Best for comparing models and prompt versions.",
    },
    default: {
      label: "Model's own default",
      hint: "The provider's usual settings: more varied answers, closer to how a chat app behaves.",
    },
    custom: "Set by hand per model below.",
  },
  replicabilityHint:
    "Repeatable makes answers as alike as the provider allows, but it is not a guarantee. To check: after the run, open Results and press Re-run with same settings; it compares the answers call by call.",
  modelsHint: "The models you ticked in Connect models. Untick any you want to leave out of this run.",
  previewHint: "Nothing is spent until you press Start experiment, which starts the test run.",
  runningHint: "Updates live while the models answer.",
  notApproved: "The models are tested on approved test cases. Check and approve them first.",
  noModels: "Pick the models to compare first, on Connect models.",
  columns: { model: "Model", runs: "Runs", temperature: "Temperature", maxTokens: "Max reply tokens" },
  modelsHint2:
    "Temperature 0 and a fixed seed are filled in where a model accepts them, so a run can be repeated. Clear a box to use the provider's own default.",
  include: "Include",
  advanced: "Advanced",
  runsAll: "Answers per test case, for every model",
  runsAllHint:
    "Each model answers each case this many times, so the pass rate and how consistent it is can be compared fairly. 1 to 5.",
  expert: "Expert settings: prompt version, judge, randomness, and settings model by model",
  summaryHeading: "What will run",
  summary: (cases: number, models: string, version: string, judge: string | null) =>
    `${cases} test cases on ${models}, with ${version}${judge ? `, judged by ${judge}` : ""}.`,
  advancedSet: (count: number) => (count === 0 ? "Advanced" : `Advanced (${count} set)`),
  advancedHint:
    "Only settings this model accepts are shown. Leave a box empty to use the provider's default.",
  fields: {
    seed: {
      label: "Seed",
      hint: "Makes repeats more likely to match, but providers don't guarantee it. With several runs, run 2 uses seed + 1, run 3 seed + 2, and so on, so repeating the test run sends every run the same seed again.",
    },
    top_p: {
      label: "Top P",
      hint: "Only the most likely words that add up to this share are considered (0 to 1).",
    },
    top_k: { label: "Top K", hint: "Only this many of the most likely words are considered." },
    frequency_penalty: {
      label: "Frequency penalty",
      hint: "Discourages repeating the same words (-2 to 2).",
    },
    presence_penalty: { label: "Presence penalty", hint: "Encourages new topics (-2 to 2)." },
    stop: {
      label: "Stop sequences",
      hint: "One per line, up to 4. The reply ends where one appears. Write \\n for a new line. Careful: they can cut a JSON answer short.",
    },
  },
  unsupported: "Not supported by this model",
  budget: "Budget cap (USD, optional)",
  budgetHint: "The run stops when it has spent this much. Finished results are kept.",
  previewHeading: "Cost preview",
  calls: (calls: number, cases: number) => `${calls} calls (${cases} test cases)`,
  generation: "Model calls",
  judge: (calls: number) => `Scoring (${calls} judge calls)`,
  judgeModel: (name: string) => `Judge: ${name}`,
  scoringShare: (percent: number) =>
    `Scoring is about ${percent}% of this run. Identical answers are judged only once.`,
  total: "Estimated total",
  unknown: "Price unknown",
  busy: "A test run is still running. Start another when it has finished.",
  start: "Start experiment",
  starting: "Starting…",
  runningHeading: "Latest test run",
  status: {
    draft: "Draft",
    planned: "Planned",
    running: "Running",
    paused: "Paused",
    evaluating: "Scoring",
    completed: "Finished",
    cancelled: "Stopped",
    failed: "Failed",
  } as Record<string, string>,
  progress: (done: number, total: number) => `${done} / ${total}`,
  failedCalls: (count: number) => `${count} failed`,
  cancel: "Stop",
  scoringBar: "Scoring the answers",
  scoringDone: (done: number, total: number) => `${done} of ${total} answers`,
  timeLeft: (seconds: number) =>
    seconds < 90 ? `about ${seconds} s left` : `about ${Math.round(seconds / 60)} min left`,
  results: "See results",
}

/** Text for the cost-saving parts of the Run step (ADR 0042). */
export const OPT_COPY = {
  range: (low: string, high: string) => `${low} to ${high}`,
  rangeNote: "Lower when caching or reused answers apply.",
  priceList: (version: string) => `Prices from list ${version}`,
  reserved: (amount: string) => `Budget held for this run: ${amount}`,
  reservedHint: "The most the run could cost. Whatever is not spent is released.",
  unknownPrice: "Unknown",
  setPrice: "How prices are set",
  setPriceHint:
    "Verano has no price for this model. Whoever runs this Verano can add one in model_overrides.yaml. Without a price, a budget cap cannot be kept.",
  fitHeading: "Does the request fit each model?",
  fits: (needed: string, window: string) => `Fits (${needed} of ${window} tokens)`,
  tooBig: (name: string, over: string) => `Too big for ${name} by ${over} tokens`,
  windowUnknown: "Size limit unknown, so this cannot be checked",
  suggested: (names: string) => `Models that fit: ${names}`,
  blockedHeading: "Start is blocked",
  adviceHeading: "Ways to spend less",
  adviceHint: "None of these is on unless you switch it on. Start works without them.",
  suggestedMax: (n: string) =>
    `Answers in earlier runs were shorter. A reply limit of ${n} tokens would cover them.`,
  applyMax: "Use this limit",
  maxApplied: "Limit applied",
  repeatCost: (usd: string) => `Runs after the first may repeat run 1. They would cost about ${usd}.`,
  reuse: {
    label: "Reuse earlier answers",
    hint: "If the same model, prompt, test case and settings were answered before, use that answer. No extra model call. The first run is never reused as a later run.",
  },
  skipJudge: {
    label: "Skip the judge after a failed hard check",
    hint: "A reply that already failed a rule or code check is not sent to the judge. Those checks show as not judged, never as a pass.",
  },
  stopping: {
    label: "Early stopping",
    off: "Off",
    shadow: "Shadow",
    on: "On",
    hints: {
      off: "Every run and every prompt is tested in full.",
      shadow: "Everything still runs. Verano notes where it could have stopped, so you can check it first.",
      on: "Extra runs stop once answers are stable. Clearly weaker prompts and models can also be noted, below.",
    },
  },
  drop: {
    label: "Drop clearly weaker prompts and models",
    hint: "After a sample of cases, Verano notes which prompts and models fell clearly behind. Every case still runs.",
  },
  budgetLine: (spent: string, reserved: string | null, left: string | null) =>
    `Spent ${spent}${reserved ? `, held ${reserved}` : ""}${left ? `, ${left} left` : ""}`,
  heldNote:
    "Some calls were sent but have not answered yet. Their cost is held back until the outcome is known.",
}
