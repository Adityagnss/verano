"""
The list of every (method, path) the API serves, and what the cross-tenant test does with it.

The keys are exactly what `route_operations(app)` returns, joined with a space: the method in capitals, then the
path template with the `/api/v1` prefix. `test_every_route_has_a_tenancy_case` fails when a route has no row here
and when a row names a route that is gone, so a new route cannot ship without someone deciding its kind. Rows follow
the order of the routers, module by module.

To add a row, copy the line of a similar route and pick a kind:
- PROJECT: the path has `{project_id}`. The test calls it with the id of a project it does not belong to.
- ORGANIZATION: the path has `{organization_id}`. The test calls it with the id of a workspace it is not in.
- NOT_TENANT_SCOPED: the path names no workspace. It must carry one of the reason constants below.

A GET or DELETE row whose other path parameters are ids of workspace data also gets `child`, which maps each
parameter to the kind of id the test takes from the other workspace (`experiment`, `dataset_version`,
`evaluator_set_version`, `prompt`, `prompt_version`, `input_file`, `credential`, `item`). The test then calls the
route through its own project with those ids. A name that is not in the path is sent as a query
parameter (`against` on the compare routes, with `unknown`: an id that belongs to nobody, so the route cannot stop
early on two equal ids). The parameter name `version_id` means a different thing in
different paths, so every row says which. Streams (paths ending in `/events`) never get a child: a stream that
leaked would never end. `body` replaces the empty JSON body that POST, PUT and PATCH rows are sent with.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

PUBLIC = "public: sign-in, sign-up and invite links need no account"
OWN_ACCOUNT = "acts on the caller's own account only"
CATALOGUE = "a global list with no workspace data"
INGEST_TOKEN = "the ingest token names the project, not the path"


class Kind(StrEnum):
    PROJECT = "project"
    ORGANIZATION = "organization"
    NOT_TENANT_SCOPED = "not_tenant_scoped"


@dataclass(frozen=True)
class Case:
    kind: Kind
    reason: str = ""
    child: Mapping[str, str] | None = None
    body: Mapping[str, Any] | None = None


CASES: dict[str, Case] = {
    "GET /api/v1/auth/config": Case(Kind.NOT_TENANT_SCOPED, PUBLIC),
    "POST /api/v1/auth/signup": Case(Kind.NOT_TENANT_SCOPED, PUBLIC),
    "POST /api/v1/auth/login": Case(Kind.NOT_TENANT_SCOPED, PUBLIC),
    "POST /api/v1/auth/refresh": Case(Kind.NOT_TENANT_SCOPED, PUBLIC),
    "DELETE /api/v1/auth/refresh": Case(Kind.NOT_TENANT_SCOPED, PUBLIC),
    "GET /api/v1/auth/oidc/{provider}/start": Case(Kind.NOT_TENANT_SCOPED, PUBLIC),
    "POST /api/v1/auth/verify-email": Case(Kind.NOT_TENANT_SCOPED, PUBLIC),
    "POST /api/v1/auth/cli-requests": Case(Kind.NOT_TENANT_SCOPED, PUBLIC),
    "POST /api/v1/auth/cli-requests/token": Case(Kind.NOT_TENANT_SCOPED, PUBLIC),
    "POST /api/v1/auth/cli-requests/{user_code}/approve": Case(Kind.NOT_TENANT_SCOPED, OWN_ACCOUNT),
    "POST /api/v1/auth/resend-verification": Case(Kind.NOT_TENANT_SCOPED, OWN_ACCOUNT),
    "GET /api/v1/auth/invites/{token}": Case(Kind.NOT_TENANT_SCOPED, PUBLIC),
    "POST /api/v1/auth/invites/{token}/accept": Case(Kind.NOT_TENANT_SCOPED, OWN_ACCOUNT),
    "GET /api/v1/auth/me": Case(Kind.NOT_TENANT_SCOPED, OWN_ACCOUNT),
    "GET /api/v1/auth/tokens": Case(Kind.NOT_TENANT_SCOPED, OWN_ACCOUNT),
    "POST /api/v1/auth/tokens": Case(Kind.NOT_TENANT_SCOPED, OWN_ACCOUNT),
    "DELETE /api/v1/auth/tokens/{token_id}": Case(Kind.NOT_TENANT_SCOPED, OWN_ACCOUNT),
    "GET /api/v1/organizations/{organization_id}/members": Case(Kind.ORGANIZATION),
    "PATCH /api/v1/organizations/{organization_id}/members/{user_id}": Case(Kind.ORGANIZATION),
    "DELETE /api/v1/organizations/{organization_id}/members/{user_id}": Case(Kind.ORGANIZATION),
    "GET /api/v1/organizations/{organization_id}/invites": Case(Kind.ORGANIZATION),
    "POST /api/v1/organizations/{organization_id}/invites": Case(Kind.ORGANIZATION),
    "POST /api/v1/organizations/{organization_id}/invites/{invite_id}/reissue": Case(Kind.ORGANIZATION),
    "DELETE /api/v1/organizations/{organization_id}/invites/{invite_id}": Case(Kind.ORGANIZATION),
    "GET /api/v1/organizations/{organization_id}/keys": Case(Kind.ORGANIZATION),
    "POST /api/v1/organizations/{organization_id}/keys": Case(Kind.ORGANIZATION),
    "POST /api/v1/organizations/{organization_id}/keys/from-credential": Case(Kind.ORGANIZATION),
    "PATCH /api/v1/organizations/{organization_id}/keys/{key_id}": Case(Kind.ORGANIZATION),
    "DELETE /api/v1/organizations/{organization_id}/keys/{key_id}": Case(Kind.ORGANIZATION),
    "POST /api/v1/organizations/{organization_id}/keys/{key_id}/rotate": Case(Kind.ORGANIZATION),
    "POST /api/v1/organizations/{organization_id}/keys/{key_id}/projects": Case(Kind.ORGANIZATION),
    "DELETE /api/v1/organizations/{organization_id}/keys/{key_id}/projects/{project_id}": Case(Kind.ORGANIZATION),
    "GET /api/v1/organizations/{organization_id}/guardrails": Case(Kind.ORGANIZATION),
    "PUT /api/v1/organizations/{organization_id}/guardrails": Case(Kind.ORGANIZATION),
    "GET /api/v1/organizations/{organization_id}/audit-log": Case(Kind.ORGANIZATION),
    "GET /api/v1/organizations/{organization_id}/audit-log/actions": Case(Kind.ORGANIZATION),
    "GET /api/v1/organizations/{organization_id}/audit-log/export": Case(Kind.ORGANIZATION),
    "POST /api/v1/projects": Case(Kind.NOT_TENANT_SCOPED, OWN_ACCOUNT),
    "GET /api/v1/projects": Case(Kind.NOT_TENANT_SCOPED, OWN_ACCOUNT),
    "GET /api/v1/projects/{project_id}": Case(Kind.PROJECT),
    "PATCH /api/v1/projects/{project_id}": Case(Kind.PROJECT),
    "DELETE /api/v1/projects/{project_id}": Case(Kind.PROJECT),
    "GET /api/v1/providers": Case(Kind.NOT_TENANT_SCOPED, CATALOGUE),
    "POST /api/v1/projects/{project_id}/credentials": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/credentials": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/credentials/in-other-projects": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/credentials/copy": Case(Kind.PROJECT),
    "PATCH /api/v1/projects/{project_id}/credentials/{credential_id}": Case(Kind.PROJECT),
    "DELETE /api/v1/projects/{project_id}/credentials/{credential_id}": Case(
        Kind.PROJECT, child={"credential_id": "credential"}
    ),
    "POST /api/v1/projects/{project_id}/credentials/{credential_id}/validate": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/credentials/{credential_id}/discover": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/models": Case(Kind.PROJECT),
    "PUT /api/v1/projects/{project_id}/models/selection": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/apps": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/apps": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/apps/calls/{experiment_id}/{run_id}": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/apps/{app_id}": Case(Kind.PROJECT),
    "PATCH /api/v1/projects/{project_id}/apps/{app_id}": Case(Kind.PROJECT),
    "DELETE /api/v1/projects/{project_id}/apps/{app_id}": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/apps/{app_id}/conversation-cases": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/apps/{app_id}/test": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/llm-calls": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/llm-calls": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/llm-calls/summary": Case(Kind.PROJECT),
    "GET /api/v1/provider-health": Case(Kind.NOT_TENANT_SCOPED, CATALOGUE),
    "GET /api/v1/activity": Case(Kind.NOT_TENANT_SCOPED, OWN_ACCOUNT),
    "POST /api/v1/projects/{project_id}/prompts": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/prompts": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/prompts/inspect": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/prompts/{prompt_id}": Case(Kind.PROJECT, child={"prompt_id": "prompt"}),
    "DELETE /api/v1/projects/{project_id}/prompts/{prompt_id}": Case(Kind.PROJECT, child={"prompt_id": "prompt"}),
    "POST /api/v1/projects/{project_id}/prompts/{prompt_id}/versions": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/prompts/{prompt_id}/versions": Case(Kind.PROJECT, child={"prompt_id": "prompt"}),
    "GET /api/v1/projects/{project_id}/prompt-versions/{version_id}": Case(
        Kind.PROJECT, child={"version_id": "prompt_version"}
    ),
    "POST /api/v1/projects/{project_id}/prompt-versions/{version_id}/render": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/prompt-versions/{version_id}/check": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/prompts/{prompt_id}/labels": Case(Kind.PROJECT, child={"prompt_id": "prompt"}),
    "PUT /api/v1/projects/{project_id}/prompts/{prompt_id}/labels/{name}": Case(Kind.PROJECT),
    "DELETE /api/v1/projects/{project_id}/prompts/{prompt_id}/labels/{name}": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/prompts/{prompt_id}/labels/{name}/rollback": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/prompts/{prompt_id}/label-history": Case(
        Kind.PROJECT, child={"prompt_id": "prompt"}
    ),
    "PUT /api/v1/projects/{project_id}/prompts/{prompt_id}/label-settings": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/prompt-by-name/{name}": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/external-results": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/external-results": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/external-results/{result_id}": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/input-files": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/input-files": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/input-files/{file_id}": Case(Kind.PROJECT, child={"file_id": "input_file"}),
    "DELETE /api/v1/projects/{project_id}/input-files/{file_id}": Case(Kind.PROJECT, child={"file_id": "input_file"}),
    "GET /api/v1/projects/{project_id}/input-files/{file_id}/events": Case(Kind.PROJECT),
    "PUT /api/v1/projects/{project_id}/input-files/{file_id}/sheet": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/input-files/{file_id}/mapping-suggestion": Case(
        Kind.PROJECT, child={"file_id": "input_file"}
    ),
    "PUT /api/v1/projects/{project_id}/input-files/{file_id}/mapping": Case(Kind.PROJECT),
    "PUT /api/v1/projects/{project_id}/input-files/{file_id}/variables": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/input-files/{file_id}/import": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/input-files/{file_id}/sections": Case(
        Kind.PROJECT, child={"file_id": "input_file"}
    ),
    "GET /api/v1/projects/{project_id}/evaluator-set-versions/{version_id}/default-update": Case(
        Kind.PROJECT, child={"version_id": "evaluator_set_version"}
    ),
    "POST /api/v1/projects/{project_id}/evaluator-set-versions/{version_id}/default-update": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/generator/suggestion": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/generator/prompt-draft": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/task-specs": Case(Kind.PROJECT),
    "PUT /api/v1/projects/{project_id}/prompt-versions/{version_id}/task-spec": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/task-specs/{spec_id}": Case(Kind.PROJECT),
    "PUT /api/v1/projects/{project_id}/task-specs/{spec_id}": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/generations/estimate": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/generations": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/dataset-versions/{version_id}/regenerate": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/dataset-versions/{version_id}/generation/cancel": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/dataset-versions/{version_id}/generation/events": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/dataset-versions/{version_id}/evaluators": Case(
        Kind.PROJECT, child={"version_id": "dataset_version"}
    ),
    "PUT /api/v1/projects/{project_id}/dataset-versions/{version_id}/evaluators": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/dataset-versions/current": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/dataset-versions/{version_id}": Case(
        Kind.PROJECT, child={"version_id": "dataset_version"}
    ),
    "GET /api/v1/projects/{project_id}/dataset-versions/{version_id}/items": Case(
        Kind.PROJECT, child={"version_id": "dataset_version"}
    ),
    "POST /api/v1/projects/{project_id}/dataset-versions/{version_id}/items": Case(Kind.PROJECT),
    "PATCH /api/v1/projects/{project_id}/dataset-versions/{version_id}/items/{item_id}": Case(Kind.PROJECT),
    "DELETE /api/v1/projects/{project_id}/dataset-versions/{version_id}/items/{item_id}": Case(
        Kind.PROJECT, child={"version_id": "dataset_version", "item_id": "item"}
    ),
    "POST /api/v1/projects/{project_id}/dataset-versions/{version_id}/approve-drafts": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/dataset-versions/{version_id}/approve": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/experiments/run-options": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/experiments/estimate": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/experiments": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/experiments": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}": Case(
        Kind.PROJECT, child={"experiment_id": "experiment"}
    ),
    "POST /api/v1/projects/{project_id}/experiments/{experiment_id}/cancel": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/experiments/{experiment_id}/rerun": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}/runs/{run_id}": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/experiments/{experiment_id}/pause": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/experiments/{experiment_id}/resume": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/experiments/{experiment_id}/retry-failed": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}/events": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}/savings": Case(
        Kind.PROJECT, child={"experiment_id": "experiment"}
    ),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}/shadow-decisions": Case(
        Kind.PROJECT, child={"experiment_id": "experiment"}
    ),
    "POST /api/v1/projects/{project_id}/planner/preview": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}/results": Case(
        Kind.PROJECT, child={"experiment_id": "experiment"}
    ),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}/cases": Case(
        Kind.PROJECT, child={"experiment_id": "experiment"}
    ),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}/compare": Case(
        Kind.PROJECT, child={"experiment_id": "experiment", "against": "unknown"}
    ),
    "PUT /api/v1/projects/{project_id}/experiments/{experiment_id}/answers/{test_case_run_id}/label": Case(
        Kind.PROJECT
    ),
    "DELETE /api/v1/projects/{project_id}/experiments/{experiment_id}/answers/{test_case_run_id}/label": Case(
        Kind.PROJECT
    ),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}/answers/{test_case_run_id}/evidence": Case(
        Kind.PROJECT
    ),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}/labels": Case(
        Kind.PROJECT, child={"experiment_id": "experiment"}
    ),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}/agreement": Case(
        Kind.PROJECT, child={"experiment_id": "experiment"}
    ),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}/replication": Case(
        Kind.PROJECT, child={"experiment_id": "experiment", "against": "unknown"}
    ),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}/export.csv": Case(
        Kind.PROJECT, child={"experiment_id": "experiment"}
    ),
    "POST /api/v1/projects/{project_id}/experiments/{experiment_id}/rescore": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/experiments/{experiment_id}/rescore/estimate": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}/answers/{test_case_run_id}/judge-calls": Case(
        Kind.PROJECT
    ),
    "POST /api/v1/projects/{project_id}/experiments/{experiment_id}/judge/try/estimate": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/experiments/{experiment_id}/judge/try": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/experiments/{experiment_id}/bundle": Case(
        Kind.PROJECT, child={"experiment_id": "experiment", "against": "unknown"}
    ),
    "POST /api/v1/projects/{project_id}/bundles": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/evaluator-set-versions/{version_id}": Case(
        Kind.PROJECT, child={"version_id": "evaluator_set_version"}
    ),
    "GET /api/v1/projects/{project_id}/judge/suggestion": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/judge-gallery": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/evidence-thresholds": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/rule-checks": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/code-checks/contract": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/code-checks/try": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/judge/criteria": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/judge/rubric-check": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/review-queue/members": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/review-queue/assignments": Case(Kind.PROJECT),
    "DELETE /api/v1/projects/{project_id}/review-queue/assignments/{assignment_id}": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/review-queue/mine": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/review-queue/progress": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/review-queue/disputes": Case(Kind.PROJECT),
    "PUT /api/v1/projects/{project_id}/review-queue/disputes/{experiment_id}/{test_case_run_id}/resolution": Case(
        Kind.PROJECT
    ),
    "DELETE /api/v1/projects/{project_id}/review-queue/disputes/{experiment_id}/{test_case_run_id}/resolution": Case(
        Kind.PROJECT
    ),
    "POST /api/v1/projects/{project_id}/improvements": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/improvements": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/improvements/readiness": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/improvements/candidate-for/{experiment_id}": Case(
        Kind.PROJECT, child={"experiment_id": "experiment"}
    ),
    "GET /api/v1/projects/{project_id}/improvements/latest": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/improvements/{session_id}": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/improvements/{session_id}/stop": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/improvements/{session_id}/continue": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/improvements/{session_id}/candidates/{candidate_id}/accept": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/improvements/{session_id}/candidates/{candidate_id}/save": Case(Kind.PROJECT),
    "GET /api/v1/prompt-notes": Case(Kind.NOT_TENANT_SCOPED, OWN_ACCOUNT),
    "GET /api/v1/projects/{project_id}/logbook/options": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/logbook/answers": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/logbook/answers.csv": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/logbook/answers/{experiment_id}/{run_id}": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/logbook/analysis": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/logbook/calls": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/logbook/calls/{call_id}": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/traffic/formats": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/traffic/import": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/traffic": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/traffic/cases": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/traffic/stats": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/traffic/daily": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/traffic/config": Case(Kind.PROJECT),
    "PUT /api/v1/projects/{project_id}/traffic/config": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/traffic/purge": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/traffic/scoring/run": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/traffic/tokens": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/traffic/tokens": Case(Kind.PROJECT),
    "DELETE /api/v1/projects/{project_id}/traffic/tokens/{token_id}": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/traffic/alerts/channels": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/traffic/alerts/channels": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/traffic/alerts/channels/{channel_id}/test": Case(Kind.PROJECT),
    "DELETE /api/v1/projects/{project_id}/traffic/alerts/channels/{channel_id}": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/traffic/alerts/rules": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/traffic/alerts/rules": Case(Kind.PROJECT),
    "PUT /api/v1/projects/{project_id}/traffic/alerts/rules/{rule_id}": Case(Kind.PROJECT),
    "DELETE /api/v1/projects/{project_id}/traffic/alerts/rules/{rule_id}": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/traffic/alerts/evaluate": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/traffic/alerts": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/traffic/alerts/{alert_id}/resolve": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/traffic/{trace_id}": Case(Kind.PROJECT),
    "DELETE /api/v1/projects/{project_id}/traffic/{trace_id}": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/security/families": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/security/packs": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/security/packs": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/security/packs/{pack_id}": Case(Kind.PROJECT),
    "DELETE /api/v1/projects/{project_id}/security/packs/{pack_id}": Case(Kind.PROJECT),
    "PATCH /api/v1/projects/{project_id}/security/packs/{pack_id}/cases/{case_id}": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/security/packs/{pack_id}/review": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/security/packs/{pack_id}/approve": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/security/packs/{pack_id}/runs": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/security/packs/{pack_id}/report": Case(Kind.PROJECT),
    "GET /api/v1/projects/{project_id}/security/packs/{pack_id}/gate": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/security/packs/{pack_id}/harden": Case(Kind.PROJECT),
    "POST /api/v1/projects/{project_id}/security/guard": Case(Kind.PROJECT),
    "POST /api/v1/otlp/v1/traces": Case(Kind.NOT_TENANT_SCOPED, INGEST_TOKEN),
    "POST /v1/traces": Case(Kind.NOT_TENANT_SCOPED, INGEST_TOKEN),
}
