# Threat model

Verano holds your provider keys, your prompts, your test cases and the answers models gave to them. This page says what that is worth to an attacker, who might go after it, and where the lines are between the parts of the system that trust each other and the parts that do not. It is a description of what the code does today, not a guarantee. If you find a problem, report it as described in the repository's [SECURITY.md](https://github.com/Adityagnss/verano/blob/main/SECURITY.md).

## What is worth protecting

| Asset                                    | How it is protected                                                                                                                                                                                                       |
| ---------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Provider API keys                        | Encrypted with Fernet. The master keys come from `VERANO_MASTER_KEYS` or from the file named by `VERANO_MASTER_KEYS_FILE`. After a key is saved, only its last four characters are ever returned.                          |
| Passwords and sessions                   | Passwords are hashed with Argon2id. The access token is short-lived and the web app keeps it in memory. The refresh token is stored only as a SHA-256 digest, and the browser holds it in an HttpOnly cookie.             |
| API tokens                               | Stored as digests. A token has a read or write scope, can be limited to one project, can expire, and can be revoked. A wrong, expired or revoked token all get the same answer.                                           |
| Prompts, test cases, answers and traces  | They can hold personal data. They are only readable by members of the workspace. Live traffic is scrubbed before it is stored (see Personal data below).                                                                  |
| Live-traffic ingest tokens               | Stored as digests. Each token belongs to one project and can be revoked.                                                                                                                                                  |
| The audit log                            | Records who changed what, in the same transaction as the change. Details that look like secrets are replaced before they are stored. Owners and admins can read and export it.                                            |
| Spend                                    | A budget cap on each experiment, with money held before a call is sent, and a monthly spending limit for each workspace.                                                                                                  |
| The server itself                        | Custom Python checks run in a sandbox that reaches nothing. Calls to addresses that users type in go through one guarded client.                                                                                          |

## Who might attack

- Someone on the internet with no account.
- A signed-in user of another workspace.
- A member of your workspace with a low role.
- A leaked API token or CI secret.
- Text inside test cases, documents or traces that was written to steer a model (prompt injection).
- A target address that points at internal services.
- A compromised dependency or base image.

Out of scope, as in SECURITY.md: someone who already controls the server, its database or an owner's password.

## Trust boundaries

### Browser and API

- Caddy is the only entry point. The backend and the web app publish no ports of their own.
- In production mode (`VERANO_ENVIRONMENT=production`) the server refuses to start with development-only settings: a refresh cookie that is not marked Secure, or the mock provider turned on.
- Sign-up, sign-in and refresh are rate limited per address. Sign-up and sign-in are also limited per email.
- The refresh cookie is HttpOnly and SameSite=Strict, and only sent to the refresh route.
- Cross-origin calls from a browser are allowed only for the origins you list in the CORS setting.

### API and worker

- Jobs travel through Valkey. It is on the private Docker network, and the default setup publishes it only on the host's own loopback address, never on a public one.
- The worker runs the same code as the API with the same secrets, so it is as trusted as the API.
- Jobs carry ids and small options, not provider keys. The worker reads the rows it needs from Postgres.

### Worker and sandbox

- Custom Python checks run in a separate container with a read-only disk, no extra capabilities, and limits on time, memory, processes and output size.
- The sandbox reaches nothing: no internet, no database and no backend.
- Its only network is shared with a small gate. The gate passes check requests from the backend and the worker in, and drops anything the sandbox sends.
- `make ci-isolation` proves this on every change.

### Server and model providers

- A provider key is decrypted only when a call is made, and every call goes through the one gateway.
- A running instance calls only the providers whose keys you add.
- Prices come from the list bundled with the installed LiteLLM, so a cost estimate needs no network.
- LiteLLM's own telemetry and DeepEval's telemetry are switched off.
- Logs mask key-like strings, as a second line of defence behind the rule that keys are never logged.

### Server and app targets

This is the "Test your own app" feature. Every address a user types goes through one guarded client.

- Only http and https are allowed, and a username or password inside the address is refused.
- The host is resolved once, and every address it resolves to must be public, unless the owner allow-listed the host with `VERANO_APP_ALLOWED_HOSTS`.
- The call connects to that exact address, so a second lookup cannot swap in a private one.
- Redirects are followed by hand, and each hop is checked again with the same rules.
- Replies are cut at a size cap, and the whole call has a time limit.

### Server and live-traffic senders

- Each project's ingest token names the project. Spans from an app are stored in that project only.
- Requests and spans are size-capped, and spans are rate limited. Spans over a limit are dropped and counted, not stored.
- Personal data is scrubbed by default (`VERANO_TRAFFIC_SCRUB_PII`).
- Traffic is kept for a set number of days, then removed.

## Inside the API

- One permission table decides every route. A route that nobody mapped is refused.
- A workspace or project you are not a member of answers 404, never 403, so ids can't be probed.
- Read-only API tokens can't change anything.
- In CI, every route is called as a member of another workspace and must answer 404. The test fails when a new route has no case. It lives in `backend/tests/integration/tenancy`.

## Personal data

- Live traffic is scrubbed by default: email addresses, phone numbers and card-like numbers, plus your own regular expressions.
- Imported test cases are scrubbed when `VERANO_DATASET_IMPORT_SCRUB_PII=true`, or when the upload or import asks for it (`scrub_pii`).
- This covers the stored test cases. It does not cover the uploaded original file or its preview rows. Deleting the file removes them.
- Logs mask key-like strings.
- The runtime screen for prompt injection and personal data catches obvious cases only. It is not a security boundary.

## Secrets

- Master keys come from the environment (`VERANO_MASTER_KEYS`) or from a mounted file (`VERANO_MASTER_KEYS_FILE`). Use one of the two: the server refuses to start with both.
- To rotate them, follow [Rotate the master key](/self-hosting/#rotate-the-master-key).
- `VERANO_JWT_SECRET` signs browser sessions only. API tokens do not depend on it.

## Supply chain

- Pull requests are scanned for known-vulnerable Python and npm dependencies, vulnerable packages in the built images, and committed secrets.
- Releases are built and published only from CI with trusted publishing, after a person approves the release environment; no publishing token lives on a laptop. Nothing has been published yet.

## Not covered yet

- Postgres row-level security is designed and its cost measured, but it is not built. Isolation between workspaces relies on the application's checks and on the cross-tenant test above.
- No outside review of the security pack and the sandbox has been done yet. Findings will be published when it is.
