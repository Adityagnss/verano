# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security problem.

Report it privately with GitHub: open the repository's **Security** tab and choose **Report a vulnerability**.
Include what you found, the steps to reproduce it, and the version or commit you tested. We will confirm we
received it, tell you what we plan to do, and credit you when it is fixed if you want that.

## What is in scope

- The Verano backend, web app, command-line tool and SDKs in this repository.
- The default Docker Compose setup.

Examples: a way to read another organization's data, to run code outside the sandbox, to reach internal
addresses through "Test your own app", or to read a stored provider key.

## What is not in scope

- Problems that need an attacker who already controls the server or has an owner's password.
- Findings about a third-party provider's API.
- Running Verano with the development settings on the open internet. Production mode (`VERANO_ENVIRONMENT=production`)
  refuses the unsafe ones; see the [self-hosting guide](website/content/self-hosting.md).

## Threat model

What Verano protects, from whom, and where the trust boundaries are is written down in [the threat model](website/guides/threat-model.md).

## Good to know

- Provider keys are stored encrypted and are never shown again after they are saved.
- Master keys can be read from a file (`VERANO_MASTER_KEYS_FILE`) so a secret store can mount them. How to rotate them
  is in the [self-hosting guide](website/content/self-hosting.md#rotate-the-master-key).
- Custom checks written in Python run in a separate container with a read-only disk and limits. It can reach
  nothing: no internet, no database, no backend. Its only network is shared with a small gate that passes the
  backend's and the worker's check requests in and drops anything the sandbox sends. `make ci-isolation` proves
  this on every change.
- The runtime screen for prompt injection and personal data catches obvious cases only. It is not a security boundary.
- Personal data is removed from live traffic by default, and from imported test cases when
  `VERANO_DATASET_IMPORT_SCRUB_PII=true` or the import asks for it.
- In CI every route of the API is called as a member of another workspace and must answer 404.
- Pull requests are scanned for known-vulnerable dependencies (Python and npm lockfiles), vulnerable packages in the built images, and committed secrets (`.github/workflows/security.yml`).

## Not done yet

An outside review of the security pack and the sandbox has not been done yet. When it is, its findings will be
published here.
