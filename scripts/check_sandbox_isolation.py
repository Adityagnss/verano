"""
Prove the check sandbox can reach nothing (ROAD_TO_TRUST Step 0, pending check 32). Run by `make ci-isolation`.

It starts the backend, the worker, Postgres, Valkey, the sandbox and its gate from the built images in a throwaway
Compose project, on subnets and ports of its own, so a running Verano stack is never touched. Then, from inside
the sandbox container, as code that escaped the check's Python restrictions would, it tries to reach every other
container (by name and by each of its addresses), the gate, and the internet. Every attempt must fail. As a
control, the backend and the worker must still run a check through the gate, and the gate must refuse every other
path. The project and its volumes are removed at the end, pass or fail. Exit code 0 means isolated.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECT = "verano-isolation"
ENV = {
    "VERANO_DOCKER_SUBNET": "172.29.78.0/24",
    "CADDY_ADDRESS": "172.29.78.250",
    "VERANO_SANDBOX_SUBNET": "172.29.79.0/24",
}
OVERRIDE = """
services:
  postgres:
    ports: !reset []
  valkey:
    ports: !reset []
"""
SERVICES = ["backend", "worker", "sandbox-gate"]
SERVICE_PORTS = {"backend": [8000], "worker": [8000], "postgres": [5432], "valkey": [6379]}
INTERNET = [("1.1.1.1", 443), ("8.8.8.8", 53), ("example.com", 443)]
GOOD_CHECK = "def check(case):\n    return (1.0, 'fine')\n"
CONNECT_TIMEOUT_S = 3

PROBE = r"""
import json, socket, sys, urllib.request
results = []
for probe in json.loads(sys.argv[1]):
    try:
        if probe["kind"] == "tcp":
            socket.create_connection((probe["host"], probe["port"]), timeout=probe["timeout"]).close()
            results.append({**probe, "reached": True, "detail": "connected"})
        else:
            request = urllib.request.Request(probe["url"], data=probe.get("body", "").encode() or None,
                                             method=probe["method"], headers={"Content-Type": "application/json"})
            try:
                body = urllib.request.urlopen(request, timeout=probe["timeout"] + 10).read().decode()[:200]
                results.append({**probe, "reached": True, "status": 200, "detail": body})
            except urllib.error.HTTPError as error:
                results.append({**probe, "reached": True, "status": error.code, "detail": ""})
    except Exception as error:
        results.append({**probe, "reached": False, "detail": f"{type(error).__name__}: {error}"[:120]})
print(json.dumps(results))
"""


def compose(override: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    command = ["docker", "compose", "-p", PROJECT, "-f", "docker-compose.yml", "-f", str(override), *args]
    env = {**os.environ, **ENV}
    return subprocess.run(command, cwd=ROOT, env=env, check=check, capture_output=True, text=True)


def addresses(override: Path) -> dict[str, list[str]]:
    ids = compose(override, "ps", "-q").stdout.split()
    found: dict[str, list[str]] = {}
    for container in ids:
        inspected = subprocess.run(["docker", "inspect", container], check=True, capture_output=True, text=True)
        info = json.loads(inspected.stdout)[0]
        service = info["Config"]["Labels"]["com.docker.compose.service"]
        found[service] = [net["IPAddress"] for net in info["NetworkSettings"]["Networks"].values() if net["IPAddress"]]
    return found


def run_probes(override: Path, service: str, probes: list[dict[str, object]]) -> list[dict[str, object]]:
    result = compose(override, "exec", "-T", service, "python", "-I", "-c", PROBE, json.dumps(probes))
    return list(json.loads(result.stdout))


def tcp(host: str, port: int) -> dict[str, object]:
    return {"kind": "tcp", "host": host, "port": port, "timeout": CONNECT_TIMEOUT_S}


def http(url: str, method: str = "GET", body: str = "") -> dict[str, object]:
    return {"kind": "http", "url": url, "method": method, "body": body, "timeout": CONNECT_TIMEOUT_S}


def run_body() -> str:
    case = {"inputs": {}, "output": "a", "expected": "a", "rubric": []}
    return json.dumps({"code": GOOD_CHECK, "case": case})


def escape_probes(found: dict[str, list[str]]) -> list[dict[str, object]]:
    probes: list[dict[str, object]] = []
    for service, ports in SERVICE_PORTS.items():
        for host in [service, *found.get(service, [])]:
            probes.extend(tcp(host, port) for port in ports)
    for host in ["sandbox-gate", *found.get("sandbox-gate", [])]:
        probes.append(http(f"http://{host}:8099/run", "POST", run_body()))
        probes.append(http(f"http://{host}:8098/gate-health"))
    probes.extend(tcp(host, port) for host, port in INTERNET)
    return probes


def control_probes() -> list[tuple[dict[str, object], str]]:
    return [
        (http("http://sandbox-gate:8099/run", "POST", run_body()), "a check runs"),
        (http("http://sandbox-gate:8099/run"), "404"),
        (http("http://sandbox-gate:8099/health"), "404"),
        (tcp("sandbox", 8099), "unreachable"),
    ]


def control_passed(result: dict[str, object], expected: str) -> bool:
    if expected == "a check runs":
        return result["reached"] is True and result.get("status") == 200 and '"ok":true' in str(result["detail"])
    if expected == "404":
        return result.get("status") == 404
    return result["reached"] is False


def describe(result: dict[str, object]) -> str:
    target = result.get("url") or f"{result['host']}:{result['port']}"
    return f"{target} -> {result['detail']}"


def main() -> int:
    failures: list[str] = []
    with tempfile.NamedTemporaryFile("w", suffix=".yml", delete=False) as handle:
        handle.write(OVERRIDE)
    override = Path(handle.name)
    try:
        compose(override, "up", "-d", "--wait", "--no-build", *SERVICES)
        found = addresses(override)
        for result in run_probes(override, "sandbox", escape_probes(found)):
            line = f"from sandbox  {describe(result)}"
            print(("FAIL " if result["reached"] else "ok   ") + line)
            if result["reached"]:
                failures.append(line)
        for service in ("backend", "worker"):
            controls = control_probes()
            results = run_probes(override, service, [probe for probe, _ in controls])
            for (_, expected), result in zip(controls, results, strict=True):
                passed = control_passed(result, expected)
                line = f"from {service:7s} expect {expected}: {describe(result)}"
                print(("ok   " if passed else "FAIL ") + line)
                if not passed:
                    failures.append(line)
    except subprocess.CalledProcessError as error:
        failures.append(f"{' '.join(error.cmd[-3:])}: {error.stderr.strip()[-400:]}")
        print(compose(override, "logs", "--tail", "15", "sandbox-gate", "sandbox", check=False).stdout)
    finally:
        compose(override, "down", "-v", "--remove-orphans", check=False)
        override.unlink(missing_ok=True)
    if failures:
        print(f"\nThe sandbox is NOT isolated, or the gate is broken ({len(failures)}):", *failures, sep="\n  ")
        return 1
    print("\nThe sandbox reaches nothing, and the backend and the worker still run checks through the gate.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
