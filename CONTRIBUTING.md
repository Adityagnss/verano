# Contributing to Verano

Thanks for helping. Verano is built to be easy to extend and hard to break; the rules
below are what keep it that way.

## Set up

```bash
make env        # .env with fresh secrets (local HTTP mode)
make install    # uv sync --frozen (backend and cli) + npm ci, exactly the locked versions
make hooks      # pre-commit checks on staged files
make up         # the whole stack at http://localhost:8080
```

No paid API key is needed: tests use a mock provider and recorded provider responses;
manual testing uses local Ollama models (`make models`).

Where things live: `backend/` (API and workers), `frontend/` (the web app), `cli/` (the
`verano` command-line tool, its own package), `sdk/` (Python and TypeScript libraries), `website/` (this
project's website and docs), `examples/`.

## Before you open a pull request

- `make ci` passes. It is the one gate, locally and in any hosted CI, and it covers the
  backend, the CLI, the frontend, the images and the sandbox's isolation. The backend tests run in 4 workers,
  each with its own databases (`TEST_WORKERS=8 make ci` for more, `0` for none); tests that measure speed are
  marked `timing` and run alone afterwards.
- The change follows the code around it: no hardcoded values, one header docstring per file and no
  line comments, registries instead of `if/elif` chains, files in their module's standard place.
- New behavior has one precise test named as a sentence; no redundant tests. A test that
  starts a background job drains it before it ends.
- Model changes come with an Alembic migration (`make migration name="..."`); API changes
  with a regenerated client (`make api-client`).
- A change to how the CLI talks to the API is also run once against a real stack, because
  the fake servers in its tests are only our reading of the API.
- **Docs move with the code.** If a command, page, screen label or setting changed, update the page
  for it: hand-written pages are in `website/` (`get-started/`, `guides/`, `how-it-works.md`), the sources
  of generated pages are in `website/content/` and the READMEs (see [`website/README.md`](website/README.md)).
  Run `make integrations` if you touched `integrations/registry.yaml`.
- Keep commits small, with a message that says what changed and why.

## How a change reaches `main`

`main` is protected: nobody pushes to it directly, not even maintainers.

1. Work on a branch (`git switch -c what-it-does`).
2. Run `make ci` and fix what it finds.
3. Push the branch and open a pull request against `main`. The `ci` check (lint, backend in shards,
   frontend, images, the same `make ci-*` targets) must pass before it can merge.
4. Pull requests are squash-merged, so `main` gets one commit per pull request, titled like the pull request.
5. After the merge, update your local `main` (`git switch main && git pull --ff-only`) and delete the branch.

## Browser tests

`make e2e` runs the browser tests against the stack started from your checkout, with the mock provider
on. The tests create projects in that stack's database, so run them on a stack you don't mind filling
with test data. Only Chromium is needed to start; `npx playwright install webkit firefox` adds the rest.

## The website

The site at [`website/`](website/) is built with VitePress (`npm --prefix website run dev`, then
<http://localhost:5173/verano/>). `npm run build` fails on any dead link, so run it before you push.

The site looks like the app on purpose. If you change the app's look, change the site with it:

| In the app | In the site |
|---|---|
| Colours, `frontend/src/styles/tokens.css` | Copied into `website/.vitepress/theme/custom.css` (light and dark) |
| Fonts, Instrument Sans and JetBrains Mono from npm | The same packages, imported in `website/.vitepress/theme/index.ts` |
| Motion, the `--ease-*` and `--duration-*` tokens in `frontend/src/app/globals.css` | The same values in `custom.css`, used by `polish.css` |

Headings, sidebar groups and table headers use sentence case in both, and every animation stops for
reduced motion.

## Behind a company proxy

If your network re-signs HTTPS, `uv` fails with `invalid peer certificate: UnknownIssuer`. Run it
with `UV_NATIVE_TLS=1` (for example `UV_NATIVE_TLS=1 make ci`) so it trusts your system's certificates.
For the Docker images, `make base-images` passes the proxy's root certificate to the builder when it is
saved in `.cache/certs/` (see [Self-hosting](website/content/self-hosting.md)).

## Working on the CLI

```bash
cd cli
uv run pytest -q        # no network: the tests use fake servers
uv run ruff check . && uv run mypy src tests
uv run verano --help
```

`make lint` and `make ci` run these for you. See [`cli/README.md`](cli/README.md) for what the
tool does and [`examples/support-triage`](examples/support-triage/) for a runnable example.

## Common extensions

- [Add a provider](website/content/add-a-provider.md): usually one YAML entry.
- [Add a language to `verano init`](website/content/add-a-scanner-language.md): one table entry for
  a clue-based (Broad level) scan.
- Add an evaluator: one plugin class (`evaluation/plugins/`) plus one line in the evaluator
  catalog (`evaluation/config/catalog.yaml`); a written guide is still to do.
