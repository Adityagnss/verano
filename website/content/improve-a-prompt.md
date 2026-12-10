# Improve a prompt

Improve looks at the test cases your prompt gets wrong, writes better versions of the prompt, tests them, and tells you
whether the best one is really better. It calls a new prompt proven only when that is shown on a test set it never saw
while writing or choosing it. If nothing wins, it says which of six results you got and shows the numbers.

<Diagram name="proof" caption="How Improve decides: candidates are tested on the improve part, chosen on validation, and only the final prompt is checked on the test set." />

## Prerequisites

- A finished run on your approved test cases, with its answers scored. Improve starts from that run.
- Enough approved test cases for the plan. Before a run Verano stores an analysis plan: from the project's smallest
  improvement worth proving it works out how many test-set cases a verdict needs, never fewer than
  `VERANO_ANALYSIS_MIN_CASES`. With fewer, Improve still runs but the verdict is *Not enough data* and says how many more
  cases are needed. See [How a result is decided](/how-it-works#how-a-result-is-decided).
- A test set that no earlier Improve session has looked at. If it was looked at before, Improve asks first (see
  [Reusing a test set](#reusing-a-test-set)).
- A model to write the improvements. By default it is the judge model of the run you start from.

## Basic workflow

1. Open **Improve the prompt** in the project, after **Compare results**.
2. Press **Find what's failing and suggest fixes**. Verano shows a rough cost first.
3. Wait for the verdict. A finished session shows, for each round, the candidates, their scores and the one it kept.

What happens behind that button:

1. The failing cases from the **improve** part of your data are grouped by why they fail.
2. Several candidate prompts are written (4 per round by default).
3. Each candidate gets a **quick check** on a small fixed sample. Only the best two get the full test on the improve part.
4. The finalists are run on the **validation** part and compared with the round's starting prompt; the p-values are
   corrected for the number of candidates (Holm's correction). The winner is shown as **Chosen on validation**, the
   others as **Not better on validation**.
5. After the last round, only the final prompt is run, once, on the **test set** and compared, case by case, with your
   original prompt. The result is one of six labels, with the evidence behind it.

If the verdict is **Proven better**, a dialog, **A better prompt is ready**, offers **Save as new version**, **Save and
test it now** or **Reject**. The **Accept and test on all cases** button on the page saves the candidate as the next
version and tests it on all your test cases. If you use labels, accepting can move a label such as `production` to it.

**Accept** is available only for the final prompt, and only when its verdict is one of the labels in
`VERANO_VERDICT_ACCEPTABLE_LABELS`. For any other verdict the button stays off and the server explains why. You can still
save any candidate as a prompt version to try it yourself.

## Reusing a test set

A test set is fresh until one Improve session has looked at it. Starting Improve on a test set that was looked at before
shows how many times, and refuses until you tick **Reuse the test set** and press **Start with the reused test set**.
Reusing is fine while you explore, but the best possible verdict is then **Better on a reused test set**, never **Proven
better**. For a real check, add new cases and approve a new version. After `VERANO_TEST_SET_REUSE_WARNING_AFTER` earlier
looks the screen adds a stronger warning: treat any gain as a hint. It is a warning only and never blocks you. The session
shows **Test set: fresh** or how many times it was looked at before.

## Rounds

A session runs up to 3 rounds by default (at most 6). Each round starts from the best prompt so far and chooses its winner
on the validation part. Only the final prompt is run on the test set, once, against your original prompt, so a long search
cannot talk itself into a result.

## Control the cost

- Verano shows a rough cost before the session starts. It covers the writing, the tests and the judging.
- **Stop** ends the session and keeps what has been done.
- A session can carry a spending cap (`budget_cap` in the API). A test that reaches it pauses, finished answers are kept,
  and you can resume it on the **Run the test** page: enter a **New budget cap ($)** and press **Resume**.
- The API also takes `rounds` (1 to 6), `population` (candidates per round, 2 to 8), `quick_check` (on by default) and
  `target_effect` (the gain worth detecting, 0.1 by default). With the quick check off, every candidate gets the full test,
  which costs more.

## Reading the verdict

The verdict is one of six labels: **Proven better**, **Better on a reused test set**, **Better, but small**, **No clear
difference**, **Worse** and **Not enough data**. "Proven better" needs the interval of the gain to stay above the smallest
improvement worth proving, on a fresh test set, with at least the cases the plan calls for. Every verdict shows the same
evidence: the difference with its interval, the effect size, the pass rate with the exact test, the cases judged against
the cases planned (and how many more are needed), how often the test set was looked at before, and the power reached. A
small gain is shown as **Better, but small**, not hidden: the numbers are on screen so you can judge for yourself. If the
data had no separate test set, the verdict also says *lower trust: no separate test set*.

> **Note:** a prompt that is clearly better on one comparison is not necessarily proven. "Clearly better" compares two
> prompts or models on cases both were judged on. "Proven" also asks for a fresh test set the writer never saw.

## Use it from an AI agent

The `verano mcp` server offers `propose_improvement`, `get_improvement` and `accept_improvement`. The first and the last
change things, so the server must be started with `--allow-write`. See [the command line](../../cli/README.md).

<Diagram name="mcp" caption="An AI agent reaches Verano through verano mcp." />

## Practical guidance

- Approve at least as many cases as the plan asks for. The test set is what makes "proven" possible, and it has to be
  large enough for the gain you care about.
- Put hard cases in your data, not only easy ones. Improve can only fix what the cases show.
- Use a judge model at least as capable as the models you test, and read a few judged answers yourself.
- Do not accept a prompt because it is new. Accept it because the test-set result is clear.
- If the verdict is not **Proven better**, add cases and approve a new version, then run again. A new test set is also
  what turns a reused result into a real check. A larger smallest improvement worth proving (project **Settings**)
  needs fewer cases.

> **Note:** so far Verano's own checks of this loop have run on a test provider and free models, not on a paid model. Treat
> your first real-model run as part of the evidence.
