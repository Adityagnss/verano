# What is Verano

Verano tests prompts and models on your own test cases. You give it your API keys, a prompt and a few examples. It builds the evaluation, runs the models you choose, shows the quality, cost and speed tradeoffs, explains why a prompt fails, and suggests better prompts. It calls a new prompt better only when that is proven on cases it never saw.

## What makes it different

- **Cost is shown first.** Every run, generation and Improve session shows its estimated cost before it starts. A run shows a cost range and checks that the request fits each model. Generation and runs have a budget cap and a stop button, and nothing paid starts without your say-so. See [Control cost before and during a run](/guides/control-cost).
- **Proof, or a plain reason why not.** A new prompt is built from one part of the data, chosen on a validation part and confirmed once on a test set. "Proven better" needs a clear difference on the number of test cases the analysis plan calls for (set by `VERANO_ANALYSIS_MIN_CASES` and the project's smallest improvement worth proving). Otherwise Verano names the result, for example *No clear difference* or *Not enough data*, and shows the numbers.
- **A judge you choose, and can read.** The model that scores answers is picked on purpose, its criteria are editable, every request it received can be read, and an answer it could not score is shown as unscored, never as a pass.
- **Consistency is a metric.** Each model runs each case several times, so you see how predictable it is, not just how good it was once.
- **Reproducible, and honest about it.** Every run records its configuration as a fingerprint. A fixed seed is shown as a setting, never as a guarantee.
- **Free to try.** It runs on local models through Ollama, with no provider account and no API key.

## Ways to use it

| You want to | Go to |
|---|---|
| See which situation is yours | [User journeys](/get-started/user-journeys) |
| Try it in the browser | [Quickstart](/get-started/quickstart) |
| Test a prompt that lives in your code | [The command line](/reference/cli) |
| Test an app you already run | [Test your own app](/guides/test-your-own-app) |
| Fail a pull request when quality drops | [Use Verano in CI](/guides/use-in-ci) |
| Run it for a team on a server | [Self-hosting](/self-hosting/) |

## Where it stands

The whole loop is built: models, prompt, your data, test cases, run, results, improve. It is tested on a built-in mock provider, recorded responses, free local models and, in small runs, real Claude models, where the recorded cost matched the provider's prices and prompt caching and answer reuse worked. **No improved prompt has been proven on a paid model yet**: those runs were too small for the test set the plan needs. The `verano` command-line tool and the Python and TypeScript libraries are not on PyPI or npm, so you install them from a clone of the repository. There is no hosted cloud: you run Verano yourself.

The [integrations page](/reference/integrations) lists what has been checked against real third-party tools and what has only been tested with stand-ins.
