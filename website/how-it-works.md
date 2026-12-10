# How it works

A short overview of the parts. It describes the system as built. For a picture of how the services connect, see the [architecture overview](/get-started/architecture).

<Diagram name="loop" caption="The loop, from your prompt to Proven or Not proven." />

```text
Browser ─▶ Caddy (the single entry point) ─┬─ /api ─▶ FastAPI ─┬─ PostgreSQL
verano CLI, libraries, your app's spans ──▶ │                   ├─ Valkey ◀─▶ Celery workers
                                            └─ UI ───▶ Next.js └─ LLM gateway ─▶ LiteLLM ─▶ providers
                                                                   └─ your app (HTTP, guarded) · code-check sandbox
```

- **One backend, organised by feature.** A modular monolith: one FastAPI service and Celery workers running the same code, a Next.js web app, PostgreSQL for all data, Valkey for queues, rate limits and progress. Caddy is the only service that publishes a port.
- **One path to every model.** Test runs, generation, judges and the Improve assistant all call models through one gateway. It filters parameters a model does not accept, rate-limits per key, retries, marks the shared system prompt for caching where a provider needs that, prices the call and records it. That is how cost can be shown before a run and added up after it ([guide](/guides/control-cost)).
- **Providers through LiteLLM.** OpenAI, Anthropic, Gemini, Groq, xAI, Mistral, Together, OpenRouter and Ollama, plus a built-in mock provider for tests. Adding an OpenAI-compatible provider is one YAML entry ([guide](/guides/add-a-provider)).
- **The command line uses only the public API.** It adds no second path to a model ([API reference](/reference/api/)).
- **Your own app is called through a guarded client.** It refuses internal addresses unless the server owner allows the host ([guide](/guides/test-your-own-app)).
- **Custom code checks run in a separate sandbox service that can reach nothing.** No internet, no database, no backend: a small gate passes check requests in and drops anything the sandbox sends out. Every change is tested for it.
- **Runs survive trouble.** A run that loses its worker is picked up again, can be paused and resumed, and stops at its budget. Money is held before each call is sent, so calls running at once cannot pass the budget cap together.
- **Keys are encrypted** with a master key you control (see [Self-hosting](/self-hosting/#secrets)).

## How a result is decided

1. **Three parts.** Approving your cases splits them into a part to improve on, a validation part to choose between candidates, and a test set that decides the result. The shares are set by `VERANO_DATASET_HOLDOUT_RATIO` (test set) and `VERANO_DATASET_VALIDATE_RATIO` (validation). With too few cases for three parts, the split falls back to two, the test set sized by `VERANO_DATASET_TWO_SPLIT_HOLDOUT_RATIO`. Every verdict from a two-part split is labelled *lower trust: no separate test set*, because the same cases both choose and check.
2. **A plan before the run.** The analysis plan is stored before anything runs: the quality metric, the smallest improvement worth proving, the confidence level (`VERANO_ANALYSIS_ALPHA`), the power (`VERANO_ANALYSIS_POWER`), an assumed spread of the scores (`VERANO_ANALYSIS_ASSUMED_SPREAD`) until a measured one is available, and from them the number of test cases a verdict needs, never fewer than `VERANO_ANALYSIS_MIN_CASES`. The smallest improvement worth proving is set per project (**Settings** on the project card) and starts at `VERANO_ANALYSIS_MIN_EFFECT`.
3. **Answers are scored** by rule checks, optionally code checks, and a judge model you choose.
4. **Rounds choose on validation.** Improve writes candidate prompts from the improve part and tests them. Each round picks its winner on the validation part, comparing the candidates with the round's starting prompt and correcting the p-values for the number of candidates (Holm's correction). A round's winner is shown as *Chosen on validation*; a candidate that is not clearly better is *Not better on validation*.
5. **One look at the test set.** Only the final prompt is run on the test set, once per session, against your original prompt. Rounds never see it.
6. **Fresh test data for every session.** A test set that an earlier session already looked at is not fresh. Improve refuses to start on it unless you choose to reuse it, and then the best possible verdict is *Better on a reused test set*, never *Proven better*. `VERANO_TEST_SET_REUSE_WARNING_AFTER` sets how many earlier looks add a stronger warning; it warns and never blocks.

<Diagram name="proof" caption="Candidates are tested on the improve part, chosen on validation, and only the final prompt is checked on the test set." />

### The six verdicts

| Verdict | What it means |
| --- | --- |
| **Proven better** | The test set shows a gain whose interval stays above the smallest improvement worth proving, on a fresh test set. |
| **Better on a reused test set** | A gain, but the test set was looked at before, so it is not an independent check. |
| **Better, but small** | The gain is real but its lower end is below the smallest improvement worth proving. |
| **No clear difference** | The difference is within chance. |
| **Worse** | The final prompt scored lower than the original. |
| **Not enough data** | Fewer cases were judged than the plan needs. The verdict says how many more. |

Every verdict shows the same evidence: the difference with its interval, the effect size, the pass rate with the exact test, the cases judged against the cases planned, how often the test set was looked at before, and the power reached. A two-part split adds the lower-trust label. **Accept** saves the final prompt as a version only when its verdict is one of the labels in `VERANO_VERDICT_ACCEPTABLE_LABELS`; any prompt can still be saved as a version to keep.

Comparisons shown on the Run and Results pages are not Improve sessions. A comparison that is not on the test split is treated as reused and labelled that way.

The source is on [GitHub](https://github.com/Adityagnss/verano).
