/** User-facing text for the Prompt step. */
export const PROMPT_COPY = {
  title: "Write your prompt",
  intro: {
    what: "The instructions you want to test. Write a system prompt, a user prompt, or both.",
    whenToUse: "you are starting, or want to try a new wording",
    youGet: "a saved version you can test, compare and go back to",
  },
  helpButton: "Help with writing",
  variablesLine: "Put anything that changes per test case in {{ double braces }}, for example {{ ticket }}.",
  openGuide: "Open the Prompting guide",
  subtitle:
    "Fill in a system prompt, a user prompt, or both. Use {{ name }} for anything that changes per test case, for example {{ ticket }}.",
  howItWorks: [
    "Write the instructions (system prompt), the message per case (user prompt), or both.",
    "Put anything that changes per case in {{ double braces }}, e.g. {{ ticket }}.",
    "The prompt check shows what each case needs and if it fits each model.",
    "Saving keeps every version, so you can always compare or go back.",
  ],
  editorHeading: "Your prompt",
  editorHint: "At least one of the two boxes must be filled.",
  versionBadge: (n: number) => `Version ${n}`,
  versionsHeading: "Versions",
  versionsHint: "Every save is kept. Load one into the editor to start from it; saving makes a new version.",
  latest: "Latest",
  load: "Load into editor",
  loaded: "In the editor",
  whatChanged: (from: number, added: number, removed: number) =>
    `What changed since V${from}: +${added} −${removed} lines`,
  noReason: "No note",
  startedFrom: (n: number, next: number) =>
    `The editor shows version ${n}. Change it and save to make version ${next}, or save it as it is to make it the latest again.`,
  unchangedHint: (n: number, next: number) =>
    `This is version ${n}. Edit the text above to save version ${next}. To test a version, pick it on the Run step.`,
  reviewHint: "Updates as you type.",
  name: "Prompt name (optional)",
  namePlaceholder: "Taken from the first line of the prompt if left empty",
  system: "System prompt",
  systemHint: "Instructions for the model. Optional if you write a user prompt.",
  user: "User prompt",
  userHint:
    "The message sent for each test case, with its {{ variables }}. Optional if you write a system prompt.",
  parameters: "Model settings (optional)",
  parametersHint: "Leave empty to use each model's own defaults.",
  temperature: "Temperature",
  maxTokens: "Max reply tokens",
  changeReason: "What changed (optional, written for you if left empty)",
  review: "Prompt check",
  reviewEmpty: "Start writing and the checks appear here.",
  shape: {
    system_and_user: "System and user prompt: each test case fills the variables.",
    system_only: "System prompt only: each test case is sent as the user message.",
    user_only: "User prompt only: each test case fills the variables, no system message.",
  } as Record<string, string>,
  variables: (names: string[]) => (names.length ? `Variables: ${names.join(", ")}` : "No variables"),
  inputsNeeded: (names: string[]) =>
    names.length === 1 && names[0] === "user_message"
      ? "Each input file is sent to the model as the user message."
      : `Each test case needs: ${names.join(", ")}. An input file fills {{ attachment }}.`,
  fits: (model: string, tokens: number) => `Fits ${model} (about ${tokens.toLocaleString()} tokens)`,
  fitsAll: (count: number, tokens: number) =>
    `Fits all ${count} selected models (about ${tokens.toLocaleString()} tokens)`,
  showAll: "Show all",
  showLess: "Show less",
  characters: (count: number) => `${count.toLocaleString()} characters`,
  tooLong: (model: string, tokens: number) =>
    `Too long for ${model} (about ${tokens.toLocaleString()} tokens)`,
  unknownWindow: (model: string) => `${model}: context size unknown`,
  noModels: "Select models in Connect models to check the context size.",
  preview: "Preview with your first test case",
  version: (n: number) => `Saved as version ${n}`,
  save: "Save prompt",
  saveVersion: "Save new version",
  saving: "Saving…",
  unchanged: "No changes since the last version.",
  next: "Next: your data",
}

/** Text for the cacheable-share advice in the prompt check. */
export const CACHE_COPY = {
  heading: "Caching",
  mostly: (percent: number) => `${percent}% of this prompt is the same for every case and can be cached.`,
  little: (percent: number) => `${percent}% of this prompt is the same for every case.`,
  line: (n: number) => `The first changing part is on line ${n}.`,
  advice: "Advice only. Moving it changes the prompt you are testing.",
}
