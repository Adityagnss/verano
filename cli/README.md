# verano, the command-line tool

Connect your own codebase to a [Verano](../README.md) server. `verano init` finds the prompts in
your code, `verano push` sets them up in Verano, and `verano run` tests them on your examples and
prints a table. In a pull request, `verano run --ci` fails the build when quality drops.

It only uses Verano's public API, so every model call still goes through Verano's gateway, with its
cost, tokens and retries recorded. Nothing is sent anywhere until you run `push` or `run`.

## Install

You need Python 3.10 or newer, and a running Verano (`make up` in the repository, then open
http://localhost:8080 and create an account).

```bash
uvx verano --help             # run it without installing, once it is published
pipx install verano           # or install it (also: pip install verano)
uv tool install ./cli         # from a clone of this repository, today
```

## The two minutes

```bash
cd my-app
verano init           # signs you in through the browser if needed, scans the code (Python,
                      #   TypeScript, JavaScript and eight more languages) and writes
                      #   verano.yaml. Look for TODO and fill them in.
verano validate       # checks the file and shows what push would set up
verano push --dry-run # what would be created on your server; nothing changes
verano push           # creates the project, adds your key, picks the models, uploads your examples
verano run            # shows the cost first, asks, runs, prints results and a link
verano status         # the latest results again
```

A complete, runnable example is in [`examples/support-triage`](../examples/support-triage/).

## Commands

| Command | What it does |
|---------|--------------|
| `verano login` | Sign in with a password; keeps a 90-day token (`--days`), not the password. `--token` saves one you already have. |
| `verano logout` | Revokes the saved token and deletes it from this machine. |
| `verano whoami` | Who you are, which server, and where the sign-in comes from. |
| `verano token create --name ci` | A token for CI, printed once on its own line. `--read-only` can look and fetch prompts but change nothing; `-p <project>` limits it to one project; `--days` or `--never-expires` set its life. `list` and `revoke` manage them. |
| `verano init [folder]` | Signs you in through the browser if you aren't yet (the server comes from `--url`, `VERANO_URL`, your last server, then http://localhost:8080), then scans the code and writes `verano.yaml`. `--no-connect` skips signing in, `--no-browser` prints the link instead of opening it; `--print`, `--yes`, `--force` as before. |
| `verano validate` | Checks `verano.yaml` with line numbers and "did you mean" hints. Sends nothing. |
| `verano push [name]` | Makes Verano match the file: project, keys, models, prompt, test cases. Safe to repeat. `--dry-run`, `--no-data`, `--replace-draft`, `--label staging` (point a label at the pushed version), `--prune` (delete prompts an earlier push made that the file no longer lists). A changed key is rotated in Verano. |
| `verano run [name]` | Runs each prompt on its test cases. `--yes` skips the question, `--max-cost 2` refuses a dearer run, `--json` prints one JSON document (each model carries `vs_best`, its comparison with the best model), `--ci` is for pipelines, `--baseline <run id>` compares with one chosen earlier run, `--markdown-file results.md` also writes the results table, `--security` also runs the approved security pack and gates on it (`--security-min 0.8`). |
| `verano status [name]` | The latest finished run of each prompt. |
| `verano app list`, `add`, `test` | Connect your own app over HTTP and test it. `test` sends one test case and shows what was sent, what came back and how the reply was read. |
| `verano traffic import <file> -p <project>` | Imports traces from an OpenTelemetry, HAR, Langfuse, Phoenix or LangSmith export (`--format auto` looks at the file). Personal data is removed first. `traffic list` shows stored traces. |
| `verano reproduce <bundle> -p <project>` | Imports an experiment bundle, runs it again, and prints what changed (models the provider reported, price list, judge, checks, analysis plan, Verano version) and whether the verdict still holds. `--against` adds the bundle it was compared with, `--yes`, `--max-cost`, `--timeout`. |
| `verano mcp` | A local MCP server on standard input and output, so an AI agent can use Verano with your token. Read-only unless started with `--allow-write`; `--max-cost` caps a run the agent starts. |

Use `-f other.yaml` on `validate`, `push`, `run` and `status` to use a different file.

## verano.yaml

```yaml
version: 1
project: support-bot               # each prompt below becomes the Verano project "support-bot · <name>"
keys:
  openai: env:OPENAI_API_KEY       # the NAME of an environment variable, never the key itself
  ollama: none                     # a provider that needs no key
prompts:
  - name: classify-ticket
    source: {file: app/triage.py, line: 17}   # where it came from; push reports changes against it
    system: |                      # or system_file: prompts/triage.txt
      You are a support triage assistant...
    user: "Ticket: {{ attachment }}"          # or user_file; {{ attachment }} is each test case's input
    params: {temperature: 0, max_tokens: 5}   # temperature 0 and seed 42 are filled in for models that accept them
    task:
      type: classification         # classification, extraction, summarization, question_answering,
      goal: Route each ticket to a team        #   generation, transformation, conversation
      allowed_outputs: [billing, shipping, technical]   # required for classification
    data:
      cases: {file: data/tickets.csv, input: ticket, expected: expected}   # one test case per row
      # or your own files:  inputs: ["tickets/*.txt"]  golden: answers.csv  columns: {input_file: file, expected_output: answer}
    models: [gpt-4o-mini, claude-haiku]       # names as Verano lists them; provider/model if two keys offer one
    judge: gpt-4o                  # a model that scores answers, when the task needs one
    runs: 2                        # 1 to 5; more runs show how steady a model is
    budget: 1.00                   # dollars; the run stops when spent
    gate: {min_quality: 0.85, min_pass_rate: 0.9, max_drop: 0.05}   # what --ci demands (0 to 1)
    #  cost and speed can be gated too: max_cost_per_call, max_latency_ms, max_cost_increase (0.2 = 20% more than the baseline)
    #  baseline: <run id> pins the comparison to one earlier run instead of the latest comparable run
```

Prompt text can be in the file or in files next to it. Every file named must stay inside the
folder of `verano.yaml`. `data.cases` takes CSV, TSV, JSON or JSONL with up to 500 usable rows.

## In a pull request

```yaml
- run: pipx install verano
- run: verano push && verano run --ci
  env:
    VERANO_URL: https://verano.example.com
    VERANO_API_TOKEN: ${{ secrets.VERANO_API_TOKEN }}   # from `verano token create --name ci`
    OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}
```

The same job as a ready-made action, which also posts the results table as a pull request comment
and fails the job when a gate fails (`.github/actions/verano-run` in this repository; it is built
but has not been run in a real GitHub job yet, and is not published):

```yaml
- uses: <owner>/<repo>/.github/actions/verano-run@<tag>
  with:
    server-url: https://verano.example.com
    token: ${{ secrets.VERANO_API_TOKEN }}   # a full token limited to one project; a read-only token cannot start a run
```

`--ci` never asks a question. Exit codes: **0** done (and the gate passed), **1** an error,
**2** the quality gate failed. A run that stopped early (budget, error) fails its gate. `max_drop`
compares with the last completed run of the same models and settings on the same test cases.

## Reproduce an experiment

A bundle is one finished experiment in one JSON file. `verano reproduce` runs it again and tells you what is different.

Export a bundle from the API (`GET /api/v1/projects/<project>/experiments/<experiment>/bundle`):

- `?include_cases=false` keeps only the fingerprints of the test cases, not their text.
- `?against=<experiment id>` adds the verdict of this experiment compared with that one.

A bundle holds the test cases with a split for each, the prompt, the models and their settings, the model each provider reported, the checks and the judge, the analysis plan, the seeds, Verano's version and the results. It never holds keys or credential ids.

```bash
verano reproduce bundle.json -p support-bot --yes
verano reproduce bundle.json -p support-bot --against other.json --max-cost 2
```

- The project needs the same models and the same judge connected. A model it does not have stops the import with a message.
- A bundle with a verdict is a comparison of two experiments, so pass the other experiment's bundle with `--against`. Both are run again. Without it, the rerun is compared on the setup only.
- An experiment that was run on a sample of its cases imports without running, because a rerun would pick other cases.
- The significance seed comes from the two experiment ids, so a rerun resamples with another seed. The numbers may move a little. The question is whether the verdict holds.
- The rerun costs real money on real providers. It shows the number of calls and asks first; `--yes` skips the question, and a script with nobody to ask must pass it. `--max-cost` stops each run at that many dollars.
- Exit codes: **0** reproduced (changes to the setup are listed but still exit 0), **1** an error, **2** the verdict no longer holds.

## What leaves your machine

| When | What is sent, and where |
|------|-------------------------|
| `init` scan, `validate` | Nothing. |
| `init` sign-in (only when you are not signed in) | A request for a sign-in code to your Verano server; you approve it in the browser, and the token comes back to this machine. No password is typed in the terminal. |
| `login`, `token create` | Your email and password, once, to your Verano server. |
| `push` | Prompt text, task, test cases and the provider keys named under `keys:`, to your Verano server only. The CLI never prints or saves a key. |
| `run` | A request to start the run. The model calls are made by your Verano server. |

## How `init` signs you in

When you are not signed in, `init` looks for your server in this order: `--url`, `VERANO_URL`, the server of your last sign-in, then http://localhost:8080.
It asks that server for a sign-in code, shows it in the terminal and opens the page where you approve it.
Approve only if the code on the page is the same as the one in your terminal.
The token is saved the way `verano login` saves it, and a sign-in that fails never stops the scan.
The code expires after `VERANO_CLI_AUTH_REQUEST_TTL_S` seconds.

## How `init` reads your code

| Level | Languages | How | Accuracy |
|-------|-----------|-----|----------|
| Full | Python, TypeScript, JavaScript | A real syntax tree: follows constants, f-strings, template literals, `.format()` | High |
| Broad | Java, Go, C#, Ruby, PHP, Rust, Kotlin, Swift | Finds model names, SDK imports, API addresses and long instruction-like text near them | Medium: never ticked for you |

In Java code that uses **Spring AI** or **LangChain4j**, the prompt is read from the message calls
(`defaultSystem(...)`, `.user(...)`, `new SystemMessage(...)`, `UserMessage.from(...)`): strings,
`static final` constants and `"text" + value` joins, where each value becomes a `{{ variable }}`.
Those libraries keep the model in configuration, so set `models:` yourself.

It always says what it could not read (a prompt built by a function call, messages passed in from
elsewhere) instead of guessing. Prompts kept in text files, and unusual frameworks, are for a later
`init --deep`; write those into `verano.yaml` by hand.

## Good to know

- **One project per prompt.** Verano tests one prompt per project: its examples, task, models and
  keys belong to it. A `verano.yaml` with three prompts makes three projects.
- **Real examples arrive as one input.** Test cases from your own files reach the prompt as
  `{{ attachment }}` (or as the user message of a system-only prompt). A prompt with several
  variables, like `{{ ticket }}` and `{{ tone }}`, can't run on them yet; `init` offers it unticked
  and `push` explains the fix.
- **Changing the examples or the task makes a new dataset version**, so old runs keep the data
  they ran on. Rewording the prompt does not.

## Troubleshooting

| You see | Do this |
|---------|---------|
| `Can't reach Verano at ...` | Start it (`make up`), or pass `--url` / set `VERANO_URL` to the address you open in the browser. |
| `No Verano server answered at ...` | Start it (`make up`), or run `verano init --url <the address you open in the browser>`. |
| `doesn't look like a Verano server` | The address is a web page, not Verano's. Use the one from the browser. |
| `The environment variable OPENAI_API_KEY ... is not set` | `export` it, or remove that line under `keys:`. |
| `No model called ...` | Add that provider's key under `keys:`; the message lists the models that exist. |
| `Not starting without your confirmation` | You're in a script: add `--yes` (or `--ci`). |
| `... unapproved test cases that are not in verano.yaml` | They came from the web app. Review them there, or `verano push --replace-draft`. |

`VERANO_DEBUG=1 verano ...` shows the details of an unexpected error.
