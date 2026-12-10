# Operate Verano: metrics, alerts and drills

Verano exports its own metrics on `/metrics` in Prometheus format, and can send traces over OTLP/HTTP to a collector you run. This page lists the service levels Verano aims for, what each metric tells you, the alert rules that ship with it, and the failure drills that are run as tests. For how to reach `/metrics` and turn traces on, see [Metrics and traces](/self-hosting/#metrics-and-traces) in Self-hosting.

## Service levels

| Service level | Target | How it is measured |
|---|---|---|
| Gateway overhead | p95 under 20 ms per call, one call at a time | `backend/benchmarks/gateway_overhead.py`; under load, `verano_gateway_overhead_seconds` |
| Time to first result | p95 under 10 s from Start to the first saved answer (includes one model call) | `verano_time_to_first_result_seconds` |
| API response time | p95 under 300 ms, except the routes listed below | `verano_http_request_duration_seconds` |

Measured results are added here once the load test has run on a full install; until then these are targets, not results.

The PromQL for each p95 is the same expression the alert rules use:

```text
histogram_quantile(0.95, sum by (le) (rate(verano_gateway_overhead_seconds_bucket[10m])))
histogram_quantile(0.95, sum by (le) (rate(verano_time_to_first_result_seconds_bucket[30m])))
histogram_quantile(0.95, sum by (le) (rate(verano_http_request_duration_seconds_bucket{route!~"<routes below>"}[10m])))
```

The routes left out of the API response time are slow by nature: uploads, live event streams, exports and experiment bundles. In the route labels they carry the API prefix (`/api/v1`).

| Route template | Why it is left out |
|---|---|
| `/projects/{project_id}/input-files` | uploads a file (the list on the same path is left out too) |
| `/projects/{project_id}/traffic/import` | uploads a file |
| `/projects/{project_id}/input-files/{file_id}/events` | live event stream |
| `/projects/{project_id}/dataset-versions/{version_id}/generation/events` | live event stream |
| `/projects/{project_id}/experiments/{experiment_id}/events` | live event stream |
| `/projects/{project_id}/experiments/{experiment_id}/export.csv` | export |
| `/projects/{project_id}/logbook/answers.csv` | export |
| `/organizations/{organization_id}/audit-log/export` | export |
| `/projects/{project_id}/experiments/{experiment_id}/bundle` | experiment bundle |
| `/projects/{project_id}/bundles` | experiment bundle import |

## What to watch

| Metric | Labels | What it tells you |
|---|---|---|
| `verano_llm_calls_total` | `provider`, `purpose`, `outcome` | Model calls by outcome: succeeded, failed or circuit_open. |
| `verano_llm_retries_total` | `provider`, `error` | Attempts retried after a passing provider error. |
| `verano_llm_rate_limited_total` | `provider` | 429 answers from providers. |
| `verano_llm_cost_dollars_total` | `provider`, `purpose` | Cost of calls with a known price, in dollars. |
| `verano_gateway_overhead_seconds` | `provider` | Time a call spent in Verano itself: the whole call minus provider time, rate-limit waits and retry backoff. |
| `verano_rate_limit_wait_seconds` | `provider` | Time an attempt waited for a rate-limit slot. |
| `verano_breaker_opened_total` | `provider` | Times a provider's circuit opened. |
| `verano_breaker_open` | `provider` | Processes whose circuit for this provider is open now. |
| `verano_queue_depth` | `queue` | Jobs waiting in each background queue. |
| `verano_lease_expiries_total` | `kind` | Work returned to pending because its worker's lease ran out. |
| `verano_time_to_first_result_seconds` | none | Time from starting a run to its first saved answer. |
| `verano_http_request_duration_seconds` | `method`, `route`, `status` | API request time by route template and status class. |

The four histograms (gateway overhead, rate-limit wait, time to first result and request time) have `_bucket`, `_sum` and `_count` series, as Prometheus histograms do. Counters live in Valkey, so one scrape of the API shows every worker too.

## Alerts

The rules are in `infra/observability/verano-alerts.yml`. To use them, copy the file next to your Prometheus configuration and list it there:

```yaml
rule_files:
  - verano-alerts.yml
```

The rules assume your scrape job is called `verano`. The thresholds are the service levels above and can be edited. Alerts marked page need someone now; alerts marked ticket can wait for working hours.

| Alert | Fires when | What it means | What to do |
|---|---|---|---|
| `VeranoDown` (page) | Prometheus cannot read `/metrics` for 5 minutes | The API is down or unreachable from Prometheus | Run `docker compose ps` and `docker compose logs backend`; check that Prometheus is on the same network as the backend |
| `VeranoGatewayOverheadHigh` (ticket) | p95 gateway overhead above 20 ms for 15 minutes | Verano itself, not the provider, is slowing model calls | Look for a busy database or Valkey, or too few CPUs for the number of workers |
| `VeranoApiSlow` (ticket) | p95 API response above 300 ms for 15 minutes, leaving out the routes above | Pages and API calls feel slow | Check the load on Postgres and the backend container |
| `VeranoFirstResultSlow` (ticket) | p95 time to first result above 10 s for 30 minutes | Runs take long to show a first answer | Check `verano_queue_depth` and provider speed; a backlog or a slow provider is the usual cause |
| `VeranoProviderCircuitOpen` (page) | A provider's circuit has been open for 1 minute | The provider kept failing, so calls to it are paused for `VERANO_BREAKER_OPEN_SECONDS`. Runs pause instead of failing | Check the provider's status page; resume the runs once the provider is back |
| `VeranoRateLimitStorm` (ticket) | More than one 429 per second from a provider for 10 minutes | The provider is refusing calls; Verano slows its own rate but your limit may be too low | Raise the limit on the provider account or run fewer calls at once |
| `VeranoCallsFailing` (page) | More than 5 percent of a provider's calls failed over 10 minutes | Something is wrong with the key, the model name or the provider | Check the provider key and the model name, and look at `verano_llm_retries_total` by `error` |
| `VeranoQueueBacklog` (ticket) | More than 1,000 jobs waiting in one queue for 15 minutes | Workers are too few, too slow or stopped | Check `docker compose logs worker`; add workers |
| `VeranoWorkersDying` (ticket) | Any lease expired in the last 15 minutes | Work went back to pending because a worker stopped renewing its lease. It runs again, but something is stopping workers | Check `docker compose logs worker` and the container's memory limit |

## Traces

Traces are off until you set `VERANO_OTEL_TRACES_ENDPOINT` to an OTLP/HTTP traces URL such as `http://otel-collector:4318/v1/traces`. `VERANO_OTEL_SERVICE_NAME` (default `verano`) names the service in your trace tool. Verano creates its own spans only; nothing is instrumented automatically.

| Span | When | What is on it |
|---|---|---|
| One span per API request | every request | method, route template and response status |
| `llm.call` | every model call | provider, model, purpose, number of attempts, rate-limit wait, response model, cost and the call's id; a `retry` event for each retried attempt (attempt, error, backoff) and a `circuit_open` event when the call is refused because the circuit is open |
| `lease.sweep` | every pass of the lease sweeper | how much work of each kind it returned to pending |

## Failure drills

These run as tests, so a change that breaks one is caught before it ships. Paths are relative to `backend/tests/`.

| Drill | What happens | Demonstrated by |
|---|---|---|
| Provider outage | The provider's circuit opens, other providers keep working, and a trial call closes it again. The open circuit shows on `/metrics` until then | `integration/gateway/test_breaker.py::test_the_circuit_opens_other_providers_continue_and_a_probe_closes_it` and `integration/gateway/test_gateway_metrics.py::test_an_open_circuit_shows_on_the_metrics_page_until_a_probe_closes_it` |
| 429 storm | The call rate for that key falls, and answered calls bring it back up step by step to its ceiling | `integration/gateway/test_gateway_drills.py::test_a_429_storm_cuts_the_rate_and_answered_calls_bring_it_back_to_the_ceiling` |
| Worker killed mid-run | The dead worker's lease runs out, the sweeper returns its calls to pending, the run finishes, no call is made twice, and `verano_lease_expiries_total{kind="calls"}` counts it | `integration/engine/test_engine_drills.py::test_a_worker_killed_mid_run_loses_its_lease_the_run_resumes_and_no_call_is_made_twice` |
| Database restart | A run cut by a Postgres restart finishes afterwards, each call made once | `integration/core/test_restarts.py::test_a_run_cut_by_a_postgres_restart_finishes_afterwards_with_each_call_made_once` |
| Valkey restart | Calls keep going through and `/metrics` keeps answering | `integration/core/test_restarts.py::test_after_a_valkey_restart_calls_go_through_and_rate_limits_start_fresh` |

The Valkey drill runs Valkey without saving to disk, which is the worst case: everything it held is gone. The Compose stack saves to disk (`--appendonly yes`), so after a normal restart the counters and rate-limit state are still there.

## The slow tail under load

The load test sends 3,000 calls to the mock provider, 50 at a time. A load test of this shape has a p99 well above its p95. The cause, from reading the code and timing the first calls without the stack:

- The first wave of 50 concurrent calls pays one-time costs together: LiteLLM's first call (it loads modules and model data on first use), database connections beyond the pool of 10 plus 20 extra (they are opened for the wave and closed after), and the first run of the rate-limit script in Valkey.
- 50 slow calls out of 3,000 are 1.7 percent, which is exactly where the p99 sits.
- The gateway overhead benchmark does not show it because it warms up with 50 calls first.

The load test now runs one warm-up wave first (`BENCH_WARMUP`, default 50), prints its slowest call as "first wave (cold start)", and computes p50, p95 and p99 from the 3,000 calls after it. To confirm on a full install, run `make up`, then `cd backend && uv run python -m benchmarks.load_3000`.
