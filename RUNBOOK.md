# Deliver one private regional Bedrock Runtime path

> This runbook belongs to an independent, AI-assisted portfolio sample that uses synthetic data. It describes how an operator would carry out such a delivery. It has not been exercised against a real AWS account, and it records no customer deployment. See the [README](README.md) for what was and was not verified.

## Roles and prerequisites

| Owner | Inputs and decision |
| --- | --- |
| Account/network owner | Select a commercial AWS Region, VPC, existing workload and at least two subnets, one per supported Availability Zone, with free ENI addresses. Check VPC DNS support and DNS hostnames, resolver forwarding, routing, NACLs, existing endpoints/private zones and each existing consumer of the default runtime hostname. Select an isolated customer environment when other consumers have different access requirements. |
| Application/IAM owner | Identify the security group actually attached to the source ENI (for Kubernetes this depends on the CNI and pod networking), its outbound TCP 443 access to the endpoint, and a dedicated role actually used by the workload. Review role trust, all existing permissions, permission boundaries, SCPs, model access and direct invocation in the selected Region. Arrange private access for any identity, image-pull or telemetry services the workload itself needs. |
| Delivery engineer | Review the versioned policy diff and plan with the owners. Record acceptance inputs, network baseline, evidence source records, per-zone endpoint cost, invocation costs, change window, abort criteria and last known configuration. Protect state and allow state locking using the customer's backend. |
| Release owner | Accept rollout and rollback risk, including the impact of private DNS and the role's explicit deny. Own the go/hold decision and retention of evidence. |

## Validate, stage and release

1. Review the Terraform root and both JSON policy templates. Check the deployment identity has the scoped permissions for the three managed resources and read access for the data sources. The runtime role and deployment identity serve separate purposes. The endpoint policy restricts this endpoint; review other roles and routes independently.
2. Use a Terraform CLI in the declared version range. The example uses variable files with fake IDs. Initialize in a clean checkout with access to the provider registry or your approved mirror. Keep and review the generated provider lock file in the customer's release repository.

   ```sh
   terraform -chdir=terraform init -backend=false
   terraform -chdir=terraform validate
   terraform -chdir=terraform test
   ```

   The two native test files hold mocked plan cases only: the original three (a normal plan, a wildcard model and two subnets in one zone) and eighteen added for the single supported model ID, the policy and security-group boundaries and the remaining preconditions. The provider plugin is still required. These commands are validation steps for the operator. For this sample they were run locally with Terraform CLI 1.17.3 and `hashicorp/aws` provider 6.75.0 on macOS arm64, with no credentials and no AWS access: the format check and `validate` succeeded and `test` reported 21 passed, 0 failed, 0 errored, 0 skipped. The included `terraform/.terraform.lock.hcl` pins provider 6.75.0 with checksums for `darwin_arm64` and `linux_amd64`; `terraform init -lockfile=readonly` reuses it without changing it. The same checks also passed in one GitHub-hosted Ubuntu 24.04 x86_64 run of `.github/workflows/ci.yml` (run `48322819715`, 2026-12-09, `linux_amd64`), after GnuPG 2.4.4 verified HashiCorp's signed checksum lists. The workflow adds `-no-color` to these commands so that its exact-match checks read plain text. See the README for what that run does and does not show. A different CLI version, provider version or platform is unverified until an operator runs these commands there. A mocked plan does not show IAM enforcement, connectivity, model availability or a successful apply. The checker's target is trusted input apart from `model_id`: `region`, `workload_role_arn` and `endpoint_id` are not validated and are substituted into the expected policies. This limitation is tracked under the review label NF-01 and is documented, not fixed: confirm every target field against the approved plan.
3. Configure the organization's real state backend and credentials separately in the deployment checkout. Replace the example inputs with approved values. Plan in the isolated environment and review the resulting changes, endpoint policy, model ARN and role effect. Check the regional PrivateLink service, supported zones and direct model availability before release. This portfolio does not provide live account evidence.
4. The operator can apply the approved plan in their change window. Wait for an available endpoint, DNS convergence, effective IAM configuration and workload credentials. Request a small, benign invocation with a model-specific request body from the exact workload network and identity. Collect independent evidence before any wider traffic is introduced.
5. Start in a dedicated VPC or delegate a separate change design when a shared hostname would redirect existing consumers. Approve expansion only after the contract checks pass **and** the release owner corroborates the original source records. Record the change ID, commit, release owner, coverage and rollback decision. A canary with one connection does not demonstrate per-AZ connectivity or steady-state performance; repeat from each advertised failure domain if the service objective requires it.

## Assemble real evidence

Start with the customer's agreed target. After provisioning use `terraform -chdir=terraform output -json review_target` to resolve generated IDs, verify them against the approved plan/account, and add `workload_id` identifying the exact pod, task or other caller. The target contains intent. Observe the deployed state separately. Use [the synthetic accepted bundle](fixtures/accepted.json) as the field-level schema. Normalize all observations into that schema with `format: 1` and `synthetic: false` only for real, retained evidence. The collection and normalization step is operator-provided. Use exactly the fields of that bundle. A duplicate key, an undefined field, a non-integer `format` or port, or a target whose `model_id` is not `amazon.titan-embed-text-v2:0` is rejected as invalid input (exit 2, no result document). Firewall rules and policy documents are the exception: record every rule and full statements, and any that do not match the contract produce fail.

| Receipt | Where to obtain it |
| --- | --- |
| endpoint | EC2 DescribeVpcEndpoints, DescribeNetworkInterfaces, DescribeSubnets (map availability zone IDs), and DescribeVpcAttribute for both DNS flags. Reconcile every ENI against this endpoint and subnet. |
| firewall | EC2 DescribeSecurityGroups or DescribeSecurityGroupRules. Normalize every rule and its source/destination rather than dropping unmatched rules. Include all groups attached to the endpoint under the endpoint receipt. |
| policies | EC2 endpoint policy document and IAM GetRolePolicy for the dedicated inline policy. Normalize IAM documents and retain full statements. Verify separately that the application has assumed the dedicated identity. |
| dns | Resolve the exact regional runtime hostname from the selected workload. Record every IPv4 answer, UTC time, workload and a unique run ID. Retain the raw DNS observation and account for normal DNS TTL/rotation. |
| invocation | From the same workload and probe, issue a signed, harmless InvokeModel request with verified TLS and the default regional hostname. Record peer IP of the actual HTTPS connection, TLS hostname verification, role/session issuer, model, operation, Region, UTC time, service request ID and HTTP status. If STS returns an assumed-role ARN, resolve its issuer to the canonical IAM role ARN before normalizing. Do not infer actual peer IP from the earlier lookup. |

Each source label and receipt ID references operator evidence. Keep sensitive bodies, credentials and unredacted raw artifacts out of the public repository. Compare invocation identity/session and request ID to account-side records where available. When a proxy, IP family, inference profile or instrumentation prevents observing this contract, classify the path as unknown and agree on an appropriately scoped extension before release. The report format has no proxy or interception field, so do not add one and do not submit such a path as a matching bundle: the checker rejects undefined fields, and it cannot detect a proxy that the bundle leaves out. The checker evaluates RFC 1918 IPv4 addresses only. Endpoint addresses outside `10.0.0.0/8`, `172.16.0.0/12` and `192.168.0.0/16`, and any IPv6 address, give unknown for the affected check. The checker does not authenticate operator-supplied evidence of any kind, so an unauthenticated hand-edited receipt is insufficient for live sign-off.

Run the checker using UTC review time, the real target and freshly collected receipts. For an operator-supplied bundle with matching values, the output is `contract_status=pass`, `status=unknown`, exit 2. Independently review the attributable original records and record the release decision outside this checker. A mismatch still returns fail. `python3` stands for the interpreter you select; the recorded results used CPython 3.12.12 locally and CPython 3.12.16 in the hosted run, and no system-wide Python change is needed:

```sh
python3 acceptance.py --target /path/to/release-target.json --report /path/to/observation.json --as-of "$(date -u +%FT%TZ)"
```

## Hold, troubleshoot and roll back

| Observation | Immediate operator action |
| --- | --- |
| Endpoint or DNS mismatch | Hold traffic. Check the VPC's selected endpoint, its network interfaces, registered private DNS name and workload resolver. Check other hostname consumers. Flush or wait for the expected DNS cache TTL before repeating. |
| Network timeout | Correlate source ENI membership, effective workload egress, endpoint ingress, network ACLs, routes and flow observations where enabled. Repeat the same workload probe. |
| HTTP error from the real endpoint | Inspect service error and AWS request ID. Review selected model ID and Region, model-specific availability, caller identity, role and endpoint permissions, organizational policies and propagation time. |
| Evidence unavailable or stale | Record unknown, keep the current release decision on hold, and reacquire the affected observation with IDs/timestamps. |
| Unexpected impact on existing traffic | Stop expanding. The account owner coordinates restoration of the previously reviewed DNS, endpoint and workload configuration using their prior version and state. Review the role's explicit deny and service-name resolution together so the application is never cut over to an unauthorized route. Validate the restored service using its own previous acceptance contract. |

Record affected clients, timestamps, observed request IDs, decision owner and restoration evidence. A shared endpoint, role or DNS dependency needs owner review before changing or deleting it. The customer may continue to incur endpoint hourly/data and model invocation charges until the deployment is retired through their normal change process.

## Vendor references

- [Amazon Bedrock — interface endpoints and endpoint policies](https://docs.aws.amazon.com/bedrock/latest/userguide/vpc-interface-endpoints.html)
- [AWS PrivateLink — subnets, security groups and private DNS](https://docs.aws.amazon.com/vpc/latest/privatelink/interface-endpoints.html)
- [Amazon VPC — security groups and stateful responses](https://docs.aws.amazon.com/vpc/latest/userguide/vpc-security-groups.html)
- [IAM — global condition context keys, including aws:SourceVpce](https://docs.aws.amazon.com/IAM/latest/UserGuide/reference_policies_condition-keys.html)
- [Amazon Bedrock — Titan Text Embeddings model IDs and invocation parameters](https://docs.aws.amazon.com/bedrock/latest/userguide/titan-embedding-models.html)
- [Amazon Bedrock — regional availability for Titan Text Embeddings V2](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-titan-text-embeddings-v2.html)
- [Terraform — mocking providers in native tests](https://developer.hashicorp.com/terraform/language/tests/mocking)
- [HashiCorp AWS provider — security-group rule and default egress behavior](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/security_group)
- [AWS PrivateLink pricing](https://aws.amazon.com/privatelink/pricing/)
