from copy import deepcopy
import subprocess
import sys
import unittest

from acceptance import ROOT, assess, policy, read

AS_OF = "2026-12-01T10:10:00Z"


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.target = read(ROOT / "fixtures/target.json")
        self.report = read(ROOT / "fixtures/accepted.json")

    def review(self, report=None):
        return assess(self.target, self.report if report is None else report, AS_OF)

    def test_release_outcomes_and_cli_exit(self):
        for case, code in [("accepted", 0), ("wrong-route", 1), ("missing-probe", 2)]:
            with self.subTest(case=case):
                command = [
                    sys.executable, str(ROOT / "acceptance.py"), "--as-of", AS_OF,
                    "--report", str(ROOT / "fixtures" / (case + ".json")),
                ]
                self.assertEqual(subprocess.run(command, capture_output=True).returncode, code)
        self.assertTrue(all(result["status"] == "pass" for result in self.review()["checks"].values()))

    def test_unrelated_private_ip_fails(self):
        self.report["receipts"]["dns"]["data"]["answers"].append("10.48.99.12")
        result = self.review()
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["checks"]["invocation"]["status"], "unknown")

    def test_probe_claims_without_same_path_fail(self):
        mismatches = {
            "probe_id": "other", "peer_ipv4": "10.48.17.27", "tls_verified": False,
            "role_arn": "other", "model_id": "other", "aws_request_id": "", "http_status": 403,
        }
        for key, replacement in mismatches.items():
            with self.subTest(key=key):
                sample = deepcopy(self.report)
                sample["receipts"]["invocation"]["data"][key] = replacement
                self.assertEqual(self.review(sample)["status"], "fail")

    def test_stale_evidence_and_unverified_sources(self):
        ambiguous = [
            ("observed_at", "2026-12-01T09:54:59Z"),
            ("observed_at", "2026-12-01T10:10:01Z"),
            ("observed_at", "2026-12-01T10:04:13"),
            ("source", "operator-narrative"), ("id", "synthetic-dns-1"),
        ]
        for field, value in ambiguous:
            with self.subTest(field=field, value=value):
                sample = deepcopy(self.report)
                sample["receipts"]["invocation"][field] = value
                self.assertEqual(self.review(sample)["status"], "unknown")

    def test_mixed_time_windows(self):
        self.report["receipts"]["invocation"]["observed_at"] = "2026-12-01T10:07:00Z"
        self.assertEqual(self.review()["status"], "unknown")

    def test_additional_security_group_fails(self):
        self.report["receipts"]["endpoint"]["data"]["security_groups"].append("sg-other")
        self.assertEqual(self.review()["status"], "fail")

    def test_availability_zone_repeated(self):
        interfaces = self.report["receipts"]["endpoint"]["data"]["interfaces"]
        interfaces[1]["az_id"] = interfaces[0]["az_id"]
        self.assertEqual(self.review()["status"], "fail")

    def test_outbound_or_broad_ingress_fails(self):
        for field in ("ingress", "egress"):
            with self.subTest(field=field):
                sample = deepcopy(self.report)
                sample["receipts"]["firewall"]["data"][field].append({"cidr": "0.0.0.0/0"})
                self.assertEqual(self.review(sample)["status"], "fail")

    def test_semantically_reordered_role_statements(self):
        self.report["receipts"]["policies"]["data"]["role_policy"]["Statement"].reverse()
        self.assertEqual(self.review()["status"], "pass")

    def test_missing_negative_boundary_fails(self):
        self.report["receipts"]["policies"]["data"]["role_policy"]["Statement"].pop()
        self.assertEqual(self.review()["status"], "fail")

    def test_templates_preserve_explicit_model_and_principal(self):
        model = "arn:aws:bedrock:ap-northeast-1::foundation-model/amazon.titan-embed-text-v2:0"
        endpoint, = policy("endpoint", self.target)["Statement"]
        allow, deny = policy("role", self.target)["Statement"]
        self.assertEqual(endpoint["Principal"]["AWS"], self.target["workload_role_arn"])
        for statement in (endpoint, allow, deny):
            self.assertEqual(statement["Action"], "bedrock:InvokeModel")
            self.assertEqual(statement["Resource"], model)
        self.assertEqual(allow["Condition"]["StringEquals"], {
            "aws:SourceVpce": self.target["endpoint_id"], "aws:RequestedRegion": self.target["region"],
        })
        self.assertEqual(deny["Effect"], "Deny")
        self.assertEqual(deny["Condition"]["StringNotEquals"], {"aws:SourceVpce": self.target["endpoint_id"]})

    def test_malformed_and_duplicate_eni(self):
        for ipv4, status in [("impossible", "unknown"), ("10.48.11.18", "fail")]:
            with self.subTest(ipv4=ipv4):
                sample = deepcopy(self.report)
                sample["receipts"]["endpoint"]["data"]["interfaces"][1]["ipv4"] = ipv4
                self.assertEqual(self.review(sample)["status"], status)
