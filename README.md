# Private Bedrock delivery

> **Independent portfolio project.** This repository is an independent, AI-assisted engineering portfolio sample by Takuma Ishii, released under the [MIT License](LICENSE). Every customer, account, inventory record and probe receipt in it is synthetic. It is not a customer delivery. It has not been deployed to production, and no live AWS connectivity has been verified.

**The scenario: a release decision for an AI workload in a customer's AWS account.** A fictional customer already runs a workload in a VPC. They want that workload to invoke one approved regional foundation model over a private network path. Both the network operator and the application owner need evidence before exposing production traffic to the change.

This sample includes a Terraform root module, its two IAM policy templates, an offline release checker and three inspectable evidence bundles. Its customer, inventory and probe receipts are fictional. The Python tests execute locally. An AWS account, a deployed model integration, cloud cost and a measured production SLA are outside the recorded results.

## Reproduce the release review

The recorded local results were produced with CPython 3.12.12 and the standard library only. The hosted CI run described below used CPython 3.12.16. No other Python version was tested. Run from this directory. In the commands below `python3` stands for whichever interpreter you select; nothing here needs a change to a system-wide Python.

```sh
python3 -B -m unittest discover -s tests -v
python3 -B acceptance.py --report fixtures/accepted.json --as-of 2026-12-01T10:10:00Z
```

To use a specific interpreter, write its path in place of `python3`, or pass it to the Makefile for one invocation:

```sh
make test PYTHON=/path/to/python3.12
make demo PYTHON=/path/to/python3.12
```

Change the report argument to replay the other outcomes. The timestamp is fixed at the synthetic review time. Each response contains the individual status, receipt identifier and reason for five checks.

| Input | Exit | Decision and operator interpretation |
| --- | --- | --- |
| `fixtures/accepted.json` | 0 | Pass. The five synthetic receipts satisfy the configured contract. |
| `fixtures/wrong-route.json` | 1 | Fail. DNS includes an address outside the endpoint interface inventory, even though it is a private IP. Hold the rollout and compare resolver and interface records. |
| `fixtures/missing-probe.json` | 2 | Unknown. Inventory is available, but the reviewer needs a fresh signed-invocation observation from the workload. |

Exit 2 has two forms. An **unknown** decision prints the result document. **Invalid input** prints one `Invalid input: …` line on standard error and no result document; it is never pass, fail or unknown.

## Architecture and delivery boundary

```mermaid
flowchart TD
    W["Existing workload and dedicated IAM role"] --> D["Customer VPC resolver"]
    D --> E["Bedrock Runtime endpoint interfaces"]
    W -->|Verified TLS on port 443| E
    E -->|Endpoint policy| B["One regional foundation model"]
    E -. Network inventory .-> R["Release reviewer"]
    W -. DNS and signed call observation .-> R
```

Terraform creates an endpoint security group, a private-DNS IPv4 interface endpoint in at least two availability zones, and an inline policy on a customer-supplied role. Private DNS affects users of the regional service name in the VPC. The endpoint security group permits inbound TCP 443 from the selected workload security group and has no outbound rules. Security groups are stateful for return traffic. The endpoint policy allows the dedicated role to call `bedrock:InvokeModel` on one model. The role policy grants that call via this endpoint in the configured Region and explicitly denies it on that model outside this endpoint.

The customer owns the VPC, subnet capacity, workload security group and egress, role trust, private credential dependencies and deployment approvals. Model choice matters. This release supports exactly one model identifier, `amazon.titan-embed-text-v2:0`. The Terraform variable validation, the checker and the preflight each compare the configured identifier with that string exactly. An empty value, free text, a wildcard or partial wildcard, an ARN, an inference-profile identifier and every other model ID are rejected. This is a deliberate narrowing of the sample's contract. It is not a general Bedrock model-ID validator, and an accepted identifier does not show that the model is available or enabled in any account or Region. Other models, inference profiles, cross-Region inference, model-specific prerequisites, and other inference APIs need their own delivery contract. The included policies alone do not describe every permission of an existing principal.

## What the checker establishes

| Check | Observation compared with the independently agreed target |
| --- | --- |
| Endpoint | Available Bedrock Runtime interface in the expected VPC, subnets and distinct zones, correct DNS settings, one approved security group and distinct interface IPv4 addresses. |
| Firewall | The one permitted source group and TLS port match. The endpoint group has no outbound rules. |
| Policies | Observed endpoint and inline role policy documents match the templates, including model, role, Region and endpoint as applicable. This is a check against the agreed policy representation, without general IAM implication analysis. |
| DNS | The regional hostname resolves from the intended workload. Every reported IPv4 address matches an observed endpoint interface. |
| Invocation | A signed request from that workload used the expected principal, Region and model, verified TLS, connected to an address in the DNS observation and received a service request ID and HTTP 200. The two observations share a probe identifier and are at most one minute apart. |

Each receipt needs a recognized source, a distinct reference ID and an observation time within 15 minutes of review. Known violations produce **fail**. Missing or stale evidence produces **unknown**. A known violation takes precedence. Source labels identify the expected collection process. Their authenticity, the observation method and source artifacts are the reviewer's responsibility. The included checker consumes normalized observations and makes no cloud calls. A passing fixture demonstrates contract behavior on that sample. For operator-supplied data, matching fields yield `contract_status=pass` and `status=unknown` (exit 2) pending independent source review. A nonempty request ID identifies a claimed observation; the checker has no way to authenticate it.

### Input rules

- **Strict JSON.** A duplicate object key at any depth, `NaN`, `Infinity` or `-Infinity`, and nesting deeper than the parser supports are invalid input in the report, the target, preflight metadata and AWS CLI output read by the preflight. The interpreter's recursion limit is left unchanged. This is not a defence against resource exhaustion or arbitrarily large input.
- **Strict types.** `format` must be the integer `1` and `synthetic` must be a boolean. `from_port` and `to_port` in firewall rules must be integers. Booleans, floats and strings are not accepted in their place.
- **Defined fields only.** The report, each receipt envelope, each receipt's `data` and each endpoint interface may carry only the fields used in `fixtures/accepted.json`. Any other field is invalid input. The schema has no proxy or TLS-interception field, so a bundle that carries one is rejected. IAM policy documents and firewall rule entries are compared with the contract as whole values instead; an unexpected member there is a contract failure.
- **One model.** A target whose `model_id` is not exactly the supported identifier is invalid input. Other target fields are trusted and are not validated; see the limits below.
- **RFC 1918 IPv4 evidence only.** Endpoint interface addresses, DNS answers and the TLS peer support a pass only inside `10.0.0.0/8`, `172.16.0.0/12` or `192.168.0.0/16`, tested by explicit network membership. Endpoint inventory with a well-formed IPv4 address outside those ranges is unknown. IPv6 and unreadable addresses are unknown for the affected check. A well-formed IPv4 DNS answer or TLS peer that is not in the accepted inventory or DNS observation is a failure. An address outside RFC 1918 is unsupported evidence here. That alone does not show internet routing or an invalid VPC.
- **Precedence.** Within a receipt, an established violation produces fail even when another field is missing or unsupported. Across checks, fail outranks unknown. A check whose prerequisite was not accepted stays unknown and its data is not evaluated.

## Engineering decisions an interviewer can inspect

- **Use an endpoint interface address as the comparison point.** An RFC1918 address can also belong to a proxy, an unrelated service or another VPC endpoint. The negative fixture preserves private-looking addresses while changing their actual membership.
- **Require both inventory and a workload observation.** A deployment plan can describe a correct endpoint while an application still uses a different resolver, proxy or credential identity. The check ties a DNS answer to the observed verified TLS connection and service response.
- **Keep an explicit unknown state.** A missing probe should lead to a repeatable observation task. It must never produce a green release decision.
- **Expose the private-DNS cutover.** Reusing the default Bedrock Runtime hostname minimizes application changes. Existing clients in a shared VPC can be affected because the new endpoint has a restricted principal. Inventory them before approving this design.

See [the operator runbook](RUNBOOK.md) for service ownership, implementation, evidence collection, rollback, and vendor references. [Terraform inputs](terraform/example.tfvars), [three original native mocked plan cases](terraform/tests/boundaries.tftest.hcl) and [eighteen added ones](terraform/tests/contract.tftest.hcl) accompany the implementation. The native Terraform cases require a compatible CLI and initialized AWS provider. They were executed with Terraform CLI 1.17.3 and `hashicorp/aws` provider 6.75.0 on two platforms: locally on macOS arm64 (`darwin_arm64`) and in one GitHub-hosted Ubuntu 24.04 x86_64 run (`linux_amd64`, described in the CI section below). On each, `terraform fmt -check -recursive` and `terraform validate` succeeded, and `terraform test` reported 21 passed, 0 failed, 0 errored, 0 skipped. Every case is a plan against a mocked AWS provider. No credentials were present and no AWS request was made. [The provider lock file](terraform/.terraform.lock.hcl) records provider 6.75.0 with checksums for `darwin_arm64` and `linux_amd64`. No other Terraform version, provider version or platform was run.

## Before choosing another model, including a Claude model

**No Claude model is supported, deployed or invoked in this edition.** The only identifier that the Terraform validation, the checker and the preflight accept is `amazon.titan-embed-text-v2:0`. Claude-style identifiers appear in the tests only as illustrative inputs that must be rejected. This section is guidance for a reader who would extend the sample to another model under a separate delivery contract. It describes no implemented or tested Claude behavior.

The included target uses Titan Text Embeddings V2, a regional direct call. The account, source Region, model output modality, transport and inference mode are separate decisions. Use the AWS model detail page for the exact version. If the intended Claude model requires an inference profile, the current foundation-model policy does not cover that resource. A private interface endpoint in one VPC also does not establish where AWS performs inference.

`model_preflight.py` compares an exact identifier and exported AWS model/profile metadata with the supplied target. For an authorized control-plane lookup, supply `--query-aws` in place of the file. It makes one metadata call via a configured AWS CLI; the program never invokes a model. The target must name the supported identifier, and target, metadata and CLI output are decoded with the strict JSON rules above. A matching direct configuration is a candidate for a workload probe; metadata alone never shows that an invocation was accepted. Streaming needs a distinct permission. For profiles the output lists destination model ARNs for review of IAM and residency constraints.

```sh
python3 model_preflight.py --target fixtures/target.json --route direct --identifier amazon.titan-embed-text-v2:0 --output-modality EMBEDDING --metadata /path/to/get-foundation-model.json
```

This edition tested the comparison locally against synthetic metadata. The `--query-aws` path was exercised only with a mocked subprocess; no AWS CLI lookup was made. The release owner must verify current model access, each destination, policies, and a request from the intended workload before claiming a successful delivery of any model. No Claude delivery, deployment or invocation is recorded or claimed here.

## What was and was not verified

| Kind of evidence | Status in this edition |
| --- | --- |
| 1. Synthetic evidence acceptance | Executed. 73 Python test methods pass on CPython 3.12.12 locally and on CPython 3.12.16 in the hosted run (row 9), and the three fixtures return exit 0, 1 and 2 with the same output hashes on both. A pass is a statement about fictional receipts. |
| 2. Static configuration inspection | Executed as Python text checks: the Terraform model validation is an exact match on the supported identifier, the native test files use the same identifier matrix, and every native run is declared as a mocked plan. This reads the files; it does not show how Terraform evaluates them. |
| 3. Executed native mock tests | Executed with Terraform CLI 1.17.3 and `hashicorp/aws` 6.75.0 (locked for `darwin_arm64` and `linux_amd64`) on `darwin_arm64` locally and on `linux_amd64` in the hosted run (row 9). On both, format check and validation succeeded and all 21 native cases passed: 3 original and 18 added, each a plan against a mocked provider. The hosted run's machine-readable output showed 21 passed, 0 failed, 0 errored and 0 skipped, with the expected case names in order. This shows that the module parses, validates and meets the stated conditions in a mocked plan. It does not show IAM enforcement, connectivity, model availability, a successful apply or production readiness. |
| 4. Operator-supplied evidence | Not authenticated, and unverified by design. Matching values end at `contract_status=pass`, `status=unknown`, exit 2. The checker cannot authenticate a receipt and cannot detect anything an operator leaves out, including a proxy. |
| 5. Real AWS behavior | Untested. No plan, apply, IAM evaluation, connectivity check, model invocation or metadata lookup was run against AWS. |
| 6. Independent re-execution | Partly completed. A separate AI-assisted review session re-ran the Python suite on CPython 3.12.12: 73 test methods passed, and the three fixtures returned exit 0, 1 and 2 with unchanged output. It did not run Terraform. Its `codesign` check of the retained macOS Terraform executable reported an invalid signature, the cause was not established, and the review closed as incomplete with no confirmed defect. That verdict stands. |
| 7. Owner macOS signature check | Owner-supplied. On 2026-12-09 the owner ran strict `codesign` verification of the same Terraform 1.17.3 executable (SHA-256 `a437845d98726def00fbd437c074ff367f8ca53b7cc62c55dca9282e162a729e`), alone and with an explicit Apple Developer ID requirement. Both exited 0, with the chain `Developer ID Application: Hashicorp, Inc. (D38WU7D763)`, Developer ID Certification Authority, Apple Root CA. This is the owner's own terminal result. The independent review did not reproduce it, and it does not explain the earlier discrepancy. |
| 8. Standard OpenPGP verification | Executed in the hosted run (row 9). No GnuPG was installed where the toolchain was first acquired, so HashiCorp's signed checksum lists were first checked with a purpose-written verifier and cross-checked with `openssl`. In the hosted run, GnuPG 2.4.4 in an isolated keyring verified the detached signatures of both checksum lists (Terraform 1.17.3 and `hashicorp/aws` 6.75.0): one valid signature each, made by signing subkey `374EC75B485913604A831CC7C820C6D5CD27AB87` of primary key `C874011F0AB405110D02105534365D9472D7468F`, decided from GnuPG's machine-readable status lines. An altered copy of a list was rejected. This authenticates the checksum lists against that key. It does not show that the upstream software is free of defects, and it says nothing about the macOS code signature in rows 6 and 7. |
| 9. Hosted Ubuntu CI | Executed; one run is recorded here. Workflow run `48322819715`, attempt 1, started by manual dispatch on 2026-12-09 for commit `30ed18539352ebe8669216e4e5b5fcdaeeb402b9`: GitHub-hosted `ubuntu-24.04` runner (Ubuntu 24.04.5 LTS, image version 20261129.29.1, x86_64), CPython 3.12.16, GnuPG 2.4.4, Terraform 1.17.3 on `linux_amd64` and `hashicorp/aws` 6.75.0. Every step passed: the 73 Python test methods and three fixtures, the toolchain verification, the 21 mocked plan cases inside a network namespace, and a check that the working tree was unchanged. That commit immediately precedes the documentation update that added this row, and the update changed only `README.md` and `RUNBOOK.md`. The repository was private at the time of the run, so the run page may not be visible to a reader. Mocked plans only: nothing here reports an AWS result. |

Further limits. The module depends on a VPC, subnets, security group and role supplied by the caller, so this is not a complete isolated-VPC deployment. The role policy denies one action on one model away from one endpoint; other permissions of the same principal are outside it. The checker treats the target as trusted input: apart from `model_id`, its fields are not validated, and they are substituted as text into the policy templates that define the expected policies. A reviewer must confirm the target against the approved plan before relying on a result. This trusted-target-input limitation carries the label NF-01, a non-blocking finding from this project's own pre-release review: the checker validates only `model_id` in the target, while `region`, `workload_role_arn` and `endpoint_id` are trusted and substituted into the expected policies, so a crafted target together with a self-consistent report can pass. It is a known, documented limit of this edition: it is not fixed, and it remains open for independent release review. The mocked Terraform plans use fixed override values in place of AWS data, so they say nothing about a real account, and the Terraform variables other than `model_id` and the subnet count are not validated. Nothing here establishes production readiness, a customer deployment or legal clearance. Independent authorship and the right to license this material are the owner's declarations; nothing in this repository verifies them.

[AWS model and region support](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-support.html) · [GetFoundationModel](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_GetFoundationModel.html) · [GetInferenceProfile](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_GetInferenceProfile.html) · [Streaming permissions](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_InvokeModelWithResponseStream.html)

## Continuous integration: one hosted run recorded

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) defines one job on a GitHub-hosted `ubuntu-24.04` runner. It starts by manual dispatch only and has no push, pull-request or schedule trigger. It uses no cloud credentials, no repository secrets and no AWS access, and its two actions are pinned to full commit SHAs. In the recorded run (row 9 above) the job:

1. Ran the 73 Python test methods and the three fixtures on CPython 3.12.16, the 3.12 release the runner resolved. This is a different patch release from the local 3.12.12. All 73 methods passed with no failure, error or skip, and the fixtures returned exit 0, 1 and 2 with the expected output hashes.
2. Downloaded Terraform 1.17.3 and `hashicorp/aws` 6.75.0 for `linux_amd64` from `releases.hashicorp.com`, and verified both detached checksum-list signatures with GnuPG 2.4.4 in an isolated keyring against the HashiCorp primary-key fingerprint `C874011F0AB405110D02105534365D9472D7468F`. The decision reads GnuPG's machine-readable status lines. An altered copy of a checksum list was rejected as a negative control.
3. Reconciled the authenticated lists with the SHA-256 values recorded at the first acquisition and with the committed lock file (all 16 `zh:` hashes), verified both Linux archives against the authenticated lists before unpacking, and placed the provider archive in a local filesystem mirror. There is no registry fallback. Terraform labels a provider installed from such a mirror "unauthenticated" because it makes no signature check of its own there; the archive hash had already been checked as described, and `init` ran with the lock file read-only.
4. Ran `terraform version`, `init -backend=false -input=false -lockfile=readonly -no-color`, `fmt -check -recursive -no-color`, `validate -no-color`, `test -no-color` and `test -json` inside a new network namespace as the unprivileged runner user, with an empty environment and empty AWS configuration files. The only interface visible inside the namespace was loopback, and an HTTPS request that succeeded outside the namespace failed inside it. The job required and observed 21 passed, 0 failed, 0 errored, 0 skipped, with the expected case names in order, and the lock file was unchanged afterwards. `-no-color` keeps Terraform's color codes out of the output that the exact-match checks read.

The scripts are in [`ci/`](ci/). The hosted run adds Linux evidence for mocked plans only. It shows nothing about AWS, and a Linux result says nothing about the macOS code signature. The network namespace is a containment measure for this job. It is not a general sandbox for untrusted code, and a request blocked inside it is not evidence of an AWS PrivateLink path.

## License and authorship

Copyright (c) 2026 Takuma Ishii. Released under the [MIT License](LICENSE).

This is an independent portfolio project built with AI coding assistance under the author's direction and review. It is not affiliated with or endorsed by Amazon Web Services, HashiCorp or Anthropic; product names are used only to describe what the sample models. Terraform and the AWS provider are not included in this repository and are distributed by HashiCorp under their own licenses.
