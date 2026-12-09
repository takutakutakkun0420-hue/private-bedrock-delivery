"""PBD-01 (duplicate keys, non-standard constants) and PBD-04 (parser depth) for both command-line tools."""
import json
import unittest

import acceptance
import model_preflight
from pbd_support import (MODEL, InvalidInput, accept_cli, duplicate, fixture, fixture_text, metadata,
                         preflight_cli, preflight_query)

REVIEW = "Could not complete metadata review"
GOOD_PROBE = fixture("accepted.json")["receipts"]["invocation"]["data"]
BAD_PROBE = dict(GOOD_PROBE, http_status=403, tls_verified=False, peer_ipv4="10.48.17.27", aws_request_id="")
GOOD_DNS = fixture("accepted.json")["receipts"]["dns"]
ARN = "arn:aws:bedrock:ap-northeast-1::foundation-model/amazon.titan-embed-text-v2:0"
# (path of the duplicated member, contradicting value, value the fixture carries)
REPORT_DUPLICATES = [
    (("synthetic",), False, True),
    (("format",), 2, 1),
    (("receipts", "dns"), {**GOOD_DNS, "data": {**GOOD_DNS["data"], "answers": ["10.48.99.12"]}}, GOOD_DNS),
    (("receipts", "invocation", "id"), "synthetic-dns-1", "synthetic-invocation-1"),
    (("receipts", "invocation", "observed_at"), "2026-12-01T09:00:00Z", "2026-12-01T10:04:13Z"),
    (("receipts", "invocation", "data"), BAD_PROBE, GOOD_PROBE),
    (("receipts", "invocation", "data", "tls_verified"), False, True),
    (("receipts", "dns", "data", "answers"), ["10.48.99.12", "10.48.11.18"], ["10.48.11.18", "10.48.12.18"]),
    (("receipts", "endpoint", "data", "interfaces", 1, "ipv4"), "10.48.11.18", "10.48.12.18"),
    (("receipts", "firewall", "data", "ingress", 0, "source_group_id"), "sg-other", "sg-0123456789abcdef1"),
    (("receipts", "policies", "data", "role_policy", "Statement", 0, "Resource"), "*", ARN),
    (("receipts", "policies", "data", "role_policy", "Statement", 0, "Condition", "StringEquals", "aws:SourceVpce"),
     "vpce-other", "vpce-0123456789abcdef4"),
]
TARGET_DUPLICATES = [
    (("model_id",), "some.other-model-v9:0", MODEL),
    (("region",), "us-east-1", "ap-northeast-1"),
    (("workload_role_arn",), "arn:aws:iam::123456789012:role/other", "arn:aws:iam::123456789012:role/portfolio-demo-workload"),
    (("expected_subnet_ids",), ["subnet-other"], ["subnet-0123456789abcde10", "subnet-0123456789abcde20"]),
]


def orders(wrong, right):
    return [("contradiction first", wrong, right), ("contradiction last", right, wrong), ("identical twice", right, right)]


class DuplicateKeys(InvalidInput, unittest.TestCase):
    def test_report_duplicates_are_invalid_at_every_depth_in_both_orders(self):
        report = fixture("accepted.json")
        for path, wrong, right in REPORT_DUPLICATES:
            for order, first, last in orders(wrong, right):
                with self.subTest(path="/".join(map(str, path)), order=order):
                    self.assertInvalid(accept_cli(duplicate(report, path, first, last)))

    def test_target_duplicates_are_invalid_in_both_orders(self):
        target = fixture("target.json")
        for path, wrong, right in TARGET_DUPLICATES:
            for order, first, last in orders(wrong, right):
                with self.subTest(path=path[0], order=order):
                    self.assertInvalid(accept_cli(fixture_text("accepted.json"), duplicate(target, path, first, last)))

    def test_origin_flag_cannot_be_overridden_by_a_second_key(self):
        live = dict(fixture("accepted.json"), synthetic=False)
        control = accept_cli(live)
        self.assertEqual(control.returncode, 2)
        self.assertEqual(json.loads(control.stdout)["evidence_origin"], "operator_supplied_unverified")
        run = accept_cli(duplicate(live, ("synthetic",), False, True))
        self.assertInvalid(run)
        self.assertNotIn("synthetic_fixture", run.stdout)

    def test_read_helper_refuses_duplicates_and_keeps_shipped_fixtures(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "doc.json"
            path.write_text('{"a": {"b": 1, "b": 2}}', encoding="utf-8")
            with self.assertRaises(ValueError):
                acceptance.read(path)
        for name in ("target.json", "accepted.json", "wrong-route.json", "missing-probe.json"):
            with self.subTest(fixture=name):
                self.assertEqual(acceptance.read(acceptance.ROOT / "fixtures" / name), fixture(name))

    def test_non_standard_numeric_constants_are_invalid(self):
        report = fixture_text("accepted.json")
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(document="report http_status", token=token):
                self.assertInvalid(accept_cli(report.replace('"http_status": 200', f'"http_status": {token}')))
            with self.subTest(document="report format", token=token):
                self.assertInvalid(accept_cli(report.replace('"format": 1', f'"format": {token}')))
            with self.subTest(document="target", token=token):
                target = fixture_text("target.json").replace('"workload_id": "synthetic-embedding-canary"', f'"workload_id": {token}')
                self.assertInvalid(accept_cli(report, target))


class PreflightDecoding(InvalidInput, unittest.TestCase):
    def test_metadata_file_duplicates_are_invalid_in_both_orders(self):
        good = metadata(MODEL)
        cases = [(("modelDetails",), {**good["modelDetails"], "inferenceTypesSupported": ["PROVISIONED"]}, good["modelDetails"]),
                 (("modelDetails", "outputModalities"), ["TEXT"], ["EMBEDDING"]),
                 (("modelDetails", "inferenceTypesSupported"), ["PROVISIONED"], ["ON_DEMAND"])]
        for path, wrong, right in cases:
            for order, first, last in orders(wrong, right):
                with self.subTest(path="/".join(path), order=order):
                    self.assertInvalid(preflight_cli(duplicate(good, path, first, last)), REVIEW)

    def test_target_duplicates_are_invalid_for_the_preflight(self):
        target = fixture("target.json")
        for path, wrong, right in TARGET_DUPLICATES[:2]:
            for order, first, last in orders(wrong, right):
                with self.subTest(path=path[0], order=order):
                    self.assertInvalid(preflight_cli(metadata(MODEL), duplicate(target, path, first, last)), REVIEW)

    def test_metadata_file_constants_are_invalid(self):
        text = json.dumps(metadata(MODEL))
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(token=token):
                self.assertInvalid(preflight_cli(text.replace('"responseStreamingSupported": false',
                                                              f'"responseStreamingSupported": {token}')), REVIEW)

    def test_offline_control_is_a_candidate_without_runtime_evidence(self):
        run = preflight_cli(metadata(MODEL))
        self.assertEqual(run.returncode, 0, run.stderr[-200:])
        result = json.loads(run.stdout)
        self.assertEqual(result["interpretation"], "candidate for workload probe")
        self.assertFalse(result["runtime_invocation_observed"])
        self.assertEqual(result["metadata_source"], "provided JSON")

    def test_mocked_aws_output_control(self):
        code, out, err, fake = preflight_query(json.dumps(metadata(MODEL)))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["metadata_source"], "AWS CLI lookup")
        self.assertFalse(json.loads(out)["runtime_invocation_observed"])
        fake.assert_called_once()
        self.assertEqual(fake.call_args.args[0][:3], ["aws", "bedrock", "get-foundation-model"])

    def test_mocked_aws_output_is_decoded_strictly(self):
        good = metadata(MODEL)
        wrong = {**good["modelDetails"], "inferenceTypesSupported": ["PROVISIONED"]}
        bad = {
            "duplicate, contradiction first": duplicate(good, ("modelDetails",), wrong, good["modelDetails"]),
            "duplicate, contradiction last": duplicate(good, ("modelDetails",), good["modelDetails"], wrong),
            "nested duplicate": duplicate(good, ("modelDetails", "outputModalities"), ["TEXT"], ["EMBEDDING"]),
            "NaN": json.dumps(good).replace("false", "NaN"),
            "-Infinity": json.dumps(good).replace("false", "-Infinity"),
            "array nested 100000 deep": "[" * 100000 + "]" * 100000,
            "object nested 100000 deep": '{"a":' * 100000 + "1" + "}" * 100000,
            "not JSON": "<html>",
            "empty": "",
        }
        for label, stdout in bad.items():
            with self.subTest(case=label):
                code, out, err, fake = preflight_query(stdout)
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertEqual(len(err.strip().splitlines()), 1)
                self.assertTrue(err.startswith(REVIEW), err[:120])
                fake.assert_called_once()


class ParserDepth(InvalidInput, unittest.TestCase):
    def test_deeply_nested_report_or_target_is_invalid_input(self):
        accepted = fixture_text("accepted.json")
        padded = accepted.rstrip()[:-1] + ', "padding": ' + "[" * 100000 + "]" * 100000 + "}"
        reports = {
            "array 10000": "[" * 10000 + "]" * 10000, "array 100000": "[" * 100000 + "]" * 100000,
            "object 100000": '{"a":' * 100000 + "1" + "}" * 100000,
            "accepted.json plus a 100000-deep member": padded,
            "unterminated 100000": "[" * 100000,
        }
        for label, text in reports.items():
            with self.subTest(report=label):
                self.assertInvalid(accept_cli(text))
        for label in ("array 100000", "object 100000"):
            with self.subTest(target=label):
                self.assertInvalid(accept_cli(accepted, reports[label]))

    def test_moderate_nesting_stays_a_plain_invalid_input(self):
        for depth in (100, 1000):
            with self.subTest(depth=depth):
                self.assertInvalid(accept_cli("[" * depth + "]" * depth))

    def test_deeply_nested_metadata_or_target_is_invalid_for_the_preflight(self):
        deep = {"array 100000": "[" * 100000 + "]" * 100000, "object 100000": '{"a":' * 100000 + "1" + "}" * 100000}
        for label, text in deep.items():
            with self.subTest(metadata=label):
                self.assertInvalid(preflight_cli(text), REVIEW)
            with self.subTest(target=label):
                self.assertInvalid(preflight_cli(metadata(MODEL), text), REVIEW)

    def test_recursion_limit_is_not_raised(self):
        for module in (acceptance, model_preflight):
            with self.subTest(module=module.__name__):
                with open(module.__file__, encoding="utf-8") as source:
                    self.assertNotIn("setrecursionlimit", source.read())


if __name__ == "__main__":
    unittest.main()
