"""Terraform checks that read files only. Standard library; nothing here runs Terraform.

  terraform_checks.py static <terraform dir>   inspect configuration and native test files
  terraform_checks.py results <test.jsonl>     check the output of `terraform test -json`

`static` is text inspection. It shows what the files say, not how Terraform evaluates them.
"""
import json
import re
import sys
from pathlib import Path

RESOURCES = [("aws_security_group", "endpoint"), ("aws_vpc_endpoint", "runtime"), ("aws_iam_role_policy", "invoke")]
RUNS = {
    "tests/boundaries.tftest.hcl": ["private_runtime_only", "reject_direct_model_wildcard", "reject_shared_az"],
    "tests/contract.tftest.hcl": [
        "exact_supported_model", "role_policy_boundary", "endpoint_network_boundary", "reject_empty_model",
        "reject_free_text_model", "reject_partial_wildcard", "reject_version_wildcard",
        "reject_foundation_model_arn", "reject_inference_profile_arn", "reject_geographic_profile",
        "reject_geographic_profile_of_supported_model", "reject_global_profile", "reject_other_model",
        "reject_single_subnet", "reject_other_partition", "reject_vpc_without_dns_hostnames",
        "reject_workload_group_in_other_vpc", "reject_subnet_in_other_vpc",
    ],
}
TOTAL = sum(len(names) for names in RUNS.values())
TERRAFORM_VERSION = "1.17.3"
problems = []


def check(condition, message):
    print(f"[{'OK' if condition else 'FAIL'}] {message}")
    if not condition:
        problems.append(message)


def static(root):
    config = sorted(p for p in root.rglob("*.tf") if ".terraform" not in p.parts)
    tests = sorted(root.rglob("*.tftest.hcl"))
    check([p.relative_to(root).as_posix() for p in config] == ["main.tf", "variables.tf"],
          "configuration files are main.tf and variables.tf")
    check(not list(root.rglob("*.tf.json")) and not list(root.rglob("*.tftest.json")) and not list(root.rglob("*_override.tf")),
          "no JSON-syntax or override configuration files")
    text = "\n".join(p.read_text(encoding="utf-8") for p in config)
    resources = re.findall(r'(?m)^\s*resource\s+"([^"]+)"\s+"([^"]+)"', text)
    check(resources == RESOURCES, f"exactly the three original managed resources: {resources}")
    check(not re.search(r'(?m)^\s*(backend\s+"|cloud\s*\{)', text), "no backend or cloud block")
    check(not re.search(r'(?m)^\s*(module\s+"|provisioner\s+"|data\s+"(external|terraform_remote_state)"|ephemeral\s+"|import\s*\{)', text),
          "no module, provisioner, external data source, remote state, ephemeral resource or import block")
    check(re.findall(r'(?m)^\s*source\s*=\s*"([^"]+)"', text) == ["hashicorp/aws"], "hashicorp/aws is the only required provider")
    check([p.relative_to(root).as_posix() for p in tests] == sorted(RUNS), f"native test files: {sorted(RUNS)}")
    found = 0
    for path in tests:
        rel = path.relative_to(root).as_posix()
        body = path.read_text(encoding="utf-8")
        head, *runs = re.split(r'(?m)^run "', body)
        names = [run.split('"', 1)[0] for run in runs]
        found += len(names)
        check(names == RUNS.get(rel), f"{rel}: {len(names)} run blocks with the expected names")
        check(len(re.findall(r'(?m)^mock_provider "aws" \{', head)) == 1 and "mock_provider" not in "".join(runs),
              f"{rel}: one file-level mock_provider \"aws\"")
        check(not re.search(r'(?m)^\s*provider\s+"', body) and not re.search(r'(?m)^\s*providers\s*=', body),
              f"{rel}: no real provider block and no providers mapping")
        check(all(len(re.findall(r"(?m)^\s*command\s*=\s*(\S+)", run)) == 1
                  and re.findall(r"(?m)^\s*command\s*=\s*(\S+)", run) == ["plan"] for run in runs),
              f"{rel}: every run has exactly one command, and it is plan")
        check(not re.search(r"command\s*=\s*apply", body) and not re.search(r'(?m)^\s*module\s*\{', body),
              f"{rel}: no apply command and no helper module")
    check(found == TOTAL, f"{found} native scenarios declared (expected {TOTAL})")


def results(path):
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            events.append(json.loads(line))
    versions = [e.get("terraform") for e in events if e.get("type") == "version"]
    check(versions == [TERRAFORM_VERSION], f"Terraform version reported by the run: {versions}")
    summaries = [e["test_summary"] for e in events if e.get("type") == "test_summary"]
    check(len(summaries) == 1, "exactly one test summary")
    summary = summaries[0] if summaries else {}
    print("summary:", json.dumps(summary, sort_keys=True))
    check(summary.get("status") == "pass", "summary status is pass")
    check(summary.get("passed") == TOTAL, f"{TOTAL} passed")
    for field in ("failed", "errored", "skipped"):
        check(summary.get(field) == 0, f"0 {field}")
    done = [e["test_run"] for e in events if e.get("type") == "test_run" and e["test_run"].get("progress") == "complete"]
    seen = {}
    for number, run in enumerate(done, 1):
        seen.setdefault(run.get("path"), []).append(run.get("run"))
        print(f"{number:2d}  {run.get('status'):8s} {run.get('path')}  {run.get('run')}")
    check(seen == RUNS, "the completed runs are exactly the expected named scenarios, in order")
    check(len(done) == TOTAL and all(run.get("status") == "pass" for run in done), f"all {TOTAL} completed runs have status pass")
    levels = sorted({e.get("@level") for e in events if e.get("@level") in ("error", "warn")})
    check(not levels, f"no error or warning events: {levels}")


if len(sys.argv) == 3 and sys.argv[1] == "static":
    static(Path(sys.argv[2]))
elif len(sys.argv) == 3 and sys.argv[1] == "results":
    results(Path(sys.argv[2]))
else:
    sys.exit(__doc__)
print("RESULT:", "OK" if not problems else f"{len(problems)} PROBLEM(S)")
sys.exit(1 if problems else 0)
