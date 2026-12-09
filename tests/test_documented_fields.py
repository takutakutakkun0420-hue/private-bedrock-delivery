"""Coverage for documented behaviour that had no test: each compared field, envelope rules per receipt,
and the shape of the one AWS CLI metadata call (mocked; no AWS CLI is started)."""
import contextlib
from copy import deepcopy
import io
import json
import subprocess
import sys
import unittest
from unittest import mock

import model_preflight
from acceptance import assess
from pbd_support import AS_OF, MODEL, fixture, metadata

ARN = f"arn:aws:bedrock:ap-northeast-1::foundation-model/{MODEL}"
PROFILE = {"inferenceProfileId": "sample", "status": "ACTIVE", "models": [{"modelArn": ARN}],
           "inferenceProfileArn": "arn:aws:bedrock:ap-northeast-1:123456789012:inference-profile/sample"}


def first_statement(data, document):
    return data[document]["Statement"][0]


MISMATCHES = [
    ("endpoint", "id", lambda d: d.update(id="vpce-other")),
    ("endpoint", "vpc_id", lambda d: d.update(vpc_id="vpc-other")),
    ("endpoint", "type", lambda d: d.update(type="Gateway")),
    ("endpoint", "state", lambda d: d.update(state="pending")),
    ("endpoint", "service_name", lambda d: d.update(service_name="com.amazonaws.ap-northeast-1.bedrock")),
    ("endpoint", "private_dns_enabled", lambda d: d.update(private_dns_enabled=False)),
    ("endpoint", "vpc_dns_support", lambda d: d.update(vpc_dns_support=False)),
    ("endpoint", "vpc_dns_hostnames", lambda d: d.update(vpc_dns_hostnames=False)),
    ("endpoint", "security_groups", lambda d: d.update(security_groups=[])),
    ("endpoint", "subnet_id", lambda d: d["interfaces"][0].update(subnet_id="subnet-other")),
    ("endpoint", "single interface", lambda d: d["interfaces"].pop()),
    ("firewall", "id", lambda d: d.update(id="sg-other")),
    ("firewall", "vpc_id", lambda d: d.update(vpc_id="vpc-other")),
    ("firewall", "protocol", lambda d: d["ingress"][0].update(protocol="udp")),
    ("firewall", "source_group_id", lambda d: d["ingress"][0].update(source_group_id="sg-other")),
    ("firewall", "no ingress", lambda d: d.update(ingress=[])),
    ("policies", "role_arn", lambda d: d.update(role_arn="arn:aws:iam::123456789012:role/other")),
    ("policies", "endpoint_id", lambda d: d.update(endpoint_id="vpce-other")),
    ("policies", "role action", lambda d: first_statement(d, "role_policy").update(Action="bedrock:*")),
    ("policies", "role region", lambda d: first_statement(d, "role_policy")["Condition"]["StringEquals"].update(
        {"aws:RequestedRegion": "us-east-1"})),
    ("policies", "endpoint principal", lambda d: first_statement(d, "endpoint_policy").update(Principal={"AWS": "*"})),
    ("policies", "endpoint resource", lambda d: first_statement(d, "endpoint_policy").update(Resource="*")),
    ("dns", "hostname", lambda d: d.update(hostname="bedrock-runtime.us-east-1.amazonaws.com")),
    ("dns", "workload_id", lambda d: d.update(workload_id="other")),
    ("invocation", "hostname", lambda d: d.update(hostname="bedrock-runtime.us-east-1.amazonaws.com")),
    ("invocation", "region", lambda d: d.update(region="us-east-1")),
    ("invocation", "operation", lambda d: d.update(operation="InvokeModelWithResponseStream")),
    ("invocation", "workload_id", lambda d: d.update(workload_id="other")),
]


def query(route, identifier, aws_stdout):
    out = io.StringIO()
    fake = mock.Mock(return_value=subprocess.CompletedProcess(args=["mocked"], returncode=0, stdout=aws_stdout, stderr=""))
    argv = ["model_preflight.py", "--query-aws", "--route", route, "--identifier", identifier, "--output-modality", "EMBEDDING"]
    with mock.patch.object(sys, "argv", argv), mock.patch.object(model_preflight.subprocess, "run", fake), \
            contextlib.redirect_stdout(out):
        code = model_preflight.main()
    return code, json.loads(out.getvalue()), fake


class DocumentedFields(unittest.TestCase):
    def setUp(self):
        self.target = fixture("target.json")
        self.report = fixture("accepted.json")

    def test_a_single_field_mismatch_fails_its_check(self):
        for receipt, label, mutate in MISMATCHES:
            with self.subTest(receipt=receipt, field=label):
                sample = deepcopy(self.report)
                mutate(sample["receipts"][receipt]["data"])
                result = assess(self.target, sample, AS_OF)
                self.assertEqual((result["status"], result["checks"][receipt]["status"]), ("fail", "fail"))

    def test_envelope_rules_apply_to_every_receipt(self):
        changes = {"observed_at": "2026-12-01T09:54:59Z", "source": "operator-narrative", "id": " "}
        for receipt in ("endpoint", "firewall", "policies", "dns", "invocation"):
            for field, value in changes.items():
                with self.subTest(receipt=receipt, field=field):
                    sample = deepcopy(self.report)
                    sample["receipts"][receipt][field] = value
                    result = assess(self.target, sample, AS_OF)
                    self.assertEqual((result["status"], result["checks"][receipt]["status"]), ("unknown", "unknown"))

    def test_lookup_is_one_control_plane_metadata_call(self):
        tail = ["--region", "ap-northeast-1", "--output", "json", "--no-cli-pager"]
        code, result, fake = query("direct", MODEL, json.dumps(metadata(MODEL)))
        self.assertEqual((code, result["interpretation"]), (0, "candidate for workload probe"))
        fake.assert_called_once()
        self.assertEqual(fake.call_args.args[0], ["aws", "bedrock", "get-foundation-model", "--model-identifier=" + MODEL] + tail)
        code, result, fake = query("profile", "sample", json.dumps(PROFILE))
        self.assertEqual((code, result["interpretation"], result["destination_model_arns"]), (1, "configuration review", [ARN]))
        self.assertIs(result["runtime_invocation_observed"], False)
        fake.assert_called_once()
        self.assertEqual(fake.call_args.args[0],
                         ["aws", "bedrock", "get-inference-profile", "--inference-profile-identifier=sample"] + tail)


if __name__ == "__main__":
    unittest.main()
