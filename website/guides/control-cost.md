# Control cost before and during a run

Verano shows what a run will cost before it spends anything, and keeps a budget cap even when many calls run at once. This page walks through the **Run the test** page in order: prices, the prompt, the cost preview, the fit check, the ways to spend less, the budget cap, and what the run saved.

## Where prices come from

Every cost starts from a model's price. On the **Connect models** page, each model shows one line with its caching, cache prices, window and the source of its price.

| You see | It means |
|---|---|
| price from the built-in list | The price list bundled with LiteLLM, the library Verano calls providers through. It never changes with the network. |
| price from the provider | The provider's own model list gave the price. |
| price set by you | The server owner set it in `model_overrides.yaml`. |
| price unknown | No source has it. Estimates for this model are unknown, never $0. |
| Caches automatically | The provider caches a repeated prompt start on its own. |
| Caching needs marking | The provider caches only what Verano marks. See [Prompt caching](#prompt-caching). |
| No caching | Every call pays the full input price. |

There is no price field in the app. If a price is missing or wrong, the server owner adds it to `model_overrides.yaml` ([how](/guides/add-a-provider#a-openai-compatible-providers-most-of-them)). When a price is missing, the cost preview says **Unknown** and its **How prices are set** link opens this page. **Connect models** shows which models lack a price.

## Write a prompt that caches

A provider can cache the start of a prompt when it is the same for every test case. The **Prompt check** panel on **Write your prompt** has a **Caching** part that says how much that is, for example "62% of this prompt is the same for every case."

- Put case variables such as `{{ question }}` near the end, not at the top.
- For models that show **Caching needs marking**, keep case variables out of the system prompt. The system prompt is cached only when it is the same for every case.

When a variable is placed badly, the panel says which one and how much more could be cached. This is advice only: moving a variable changes the prompt you are testing.

## Read the cost preview

The **Settings and cost** section of **Run the test** shows the estimate as you change settings:

- the number of calls and test cases,
- **Model calls** (the answers) and **Scoring (N judge calls)**,
- **Estimated total**,
- a range such as "$0.40 to $0.55. Lower when caching or reused answers apply.",
- "Prices from list …", the price list the estimate used,
- "Budget held for this run: …", the most the run could cost.

The high end assumes no caching. The low end counts the cached part of the prompt at the cache read price and leaves out calls that will reuse a stored answer.

`--max-cost` in the command line, the GitHub Action and `verano mcp` compares with the high end.

## Does the request fit each model?

Under **Does the request fit each model?** Verano checks the largest test case plus the room kept for the answer against each model's window:

- "Fits (… of … tokens)"
- "Too big for … by … tokens", with "Models that fit: …"
- "Size limit unknown, so this cannot be checked"

A request that is too big shows **Start is blocked** with the reason, and **Start experiment** stays off. A lower **Max reply tokens** (under **Expert settings**) keeps less room for the answer, which can make it fit.

Start is also blocked when a budget cap is set and a model's price is unknown, because the cap could not be kept. Remove the cap, or have the price added.

## Ways to spend less

The **Ways to spend less** panel lists options. "None of these is on unless you switch it on. Start works without them."

| Option | What it does |
|---|---|
| A reply limit of N tokens, **Use this limit** | Shown when earlier answers for this prompt were shorter than the current limit. Applies that **Max reply tokens** to every model that accepts it. |
| Repeat warning | Shown when a model runs more than once at temperature 0. Runs 2 and later will probably repeat run 1, and the panel says what they would cost. The default settings (3 answers per test case, **Repeatable**) show it. Use 1 run, or a temperature above 0. |
| **Reuse earlier answers** | If the same model, prompt, test case and settings were answered before in this project, that answer is used with no model call. Run 1 is never reused as run 2. Reused answers are scored like any other. |
| **Skip the judge after a failed hard check** | A reply that already failed a rule or code check is not sent to the judge. Those checks show as **Not judged**, never as a pass. |
| **Early stopping**: **Off**, **Shadow**, **On** | **Shadow** is the default: everything runs, and Verano notes where it could have stopped. **On** stops a model's extra runs once its answers agree. |
| **Drop clearly weaker prompts and models** | Today this is recorded only. After scoring, Verano lists where a clearly weaker prompt or model could have been dropped. It does not skip any calls yet. |

Early stopping never decides on thin data. It needs at least 2 runs and 20 test cases, and a 95% confidence, by default.

## Set a budget cap

Enter an amount in **Budget cap (USD, optional)**. Before each answer call is sent, Verano holds the most that call could cost: the whole input at the full price plus the largest possible answer. After the call, only the real cost is kept and the rest is released. So calls that run at the same time cannot pass the cap together.

- A lower **Max reply tokens** holds less per call. Without one, Verano holds the model's own maximum answer size.
- A call whose outcome is unknown, such as a timeout, stays held for up to 15 minutes, or until its outcome is recorded.
- A call that cannot be held is not sent. The run pauses at the cap instead.

## During the run

The progress card shows "Spent …, held …, … left".

- **Stop** ends the run and keeps finished answers.
- **Pause** stops sending new calls.
- At the cap, the run pauses. Enter a **New budget cap ($)** and press **Resume**. It carries on where it stopped and repeats no call.
- A workspace can also have a monthly spending limit ([Self-hosting](/self-hosting/#teams-sign-in-and-the-audit-log)). When it is reached, runs stop and say why.

## Prompt caching

Verano uses a provider's cache when it pays off. Nothing has to be switched on.

- It needs a model that caches, a shared prompt start of at least about 1,024 tokens (or the model's own minimum), at least 3 planned calls, and a known cache price that makes cached reads cheaper.
- For models that show **Caching needs marking**, Verano marks the system prompt only when it is the same for every case. A system prompt with a case variable would pay the cache write price on every call and never be read, so it is not marked.
- The first call of a group goes alone. The others wait for it, then read the cache. No extra call is made.

## After the run: what it saved

On **Compare results**, the **Summary** tab has a short block, **What this run saved**:

- "Calls avoided: 12 reused answers, 4 judge calls skipped."
- "… input tokens read from the cache.", or "No caching used."
- "Estimated …, actual …. About … saved."

The saving counts caching and reused answers. A run that reused every answer shows $0 spent.

With early stopping on **Shadow**, **Early stopping (shadow mode)** lists the places Verano could have stopped, for example "Could have stopped … after 2 runs." Read these before you switch early stopping **On**. With it **On**, the block is called **Early stopping** and says where extra runs stopped, for example "Stopped … after 2 runs." A prompt or model that fell behind is only noted.

## For server owners

These are in `.env.example`, under "Cost planner".

| Setting | Default | What it does |
|---|---|---|
| `VERANO_LITELLM_USE_BUILTIN_PRICES` | `true` | Prices from the bundled list, never a download. |
| `VERANO_MODEL_OVERRIDES_PATH` | the shipped file | Your own `model_overrides.yaml`, with prices and cache prices. |
| `VERANO_ANSWER_CACHE_ENABLED` | `true` | `false` turns off **Reuse earlier answers** for everyone. |
| `VERANO_CACHE_SHARE_ADVICE_THRESHOLD` | `0.5` | Below this cached share, the prompt check suggests moving a variable. |
| `VERANO_MAX_TOKENS_SUGGESTION_MARGIN` | `1.25` | The suggested reply limit is the longest earlier answer times this. |
| `VERANO_ENGINE_RESERVATION_DEFAULT_OUTPUT_TOKENS` | `4096` | Answer room held when neither the run nor the model sets one. |
| `VERANO_ENGINE_AMBIGUOUS_HOLD_S` | `900` | How long a call with an unknown outcome stays held, in seconds. |
| `VERANO_FIT_ABUSE_CEILING_TOKENS` | `4000000` | No request may be larger, whatever the model's window. |
| `VERANO_STOPPING_MIN_RUNS`, `VERANO_STOPPING_MIN_CASES`, `VERANO_STOPPING_CONFIDENCE` | `2`, `20`, `0.95` | Early stopping never decides below these. |

In the [API](/reference/api/), the experiment request takes an `optimization` object: `reuse_answers`, `skip_judge_on_hard_fail`, `early_stopping` (`off`, `shadow` or `on`) and `drop_weak_candidates`. The command line and `verano mcp` do not set it, so their runs use the defaults: early stopping in shadow mode, everything else off.
