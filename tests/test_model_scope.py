"""PBD-02 / PBD-05: the initial release supports exactly one model identifier, in Python and in Terraform.

One matrix (tests/model_id_matrix.json) drives every check. The Terraform checks in this file are static
text inspection: they show what the configuration says, not that Terraform evaluates it. Acceptance of an
identifier says nothing about its availability in any account or Region.
"""
import json
import re
import unittest

import acceptance
import model_preflight
from acceptance import ROOT, assess
from model_preflight import inspect
from pbd_support import AS_OF, MATRIX, MODEL, REJECTED, InvalidInput, accept_cli, fixture, metadata, retarget

CANDIDATE = "candidate for workload probe"
TF_TESTS = sorted((ROOT / "terraform" / "tests").glob("*.tftest.hcl"))
MODEL_LITERAL = re.compile(r'\bmodel_id\s*=\s*"([^"\\]*)"')


def variable_block(name):
    source = (ROOT / "terraform" / "variables.tf").read_text(encoding="utf-8")
    return re.search(r'variable "%s" \{\n(.*?)\n\}' % name, source, re.S)[1]


class ModelScope(InvalidInput, unittest.TestCase):
    def test_matrix_has_one_accepted_identifier_and_no_overlap(self):
        self.assertEqual(MATRIX["accepted"], ["amazon.titan-embed-text-v2:0"])
        self.assertEqual(len(REJECTED), len(set(REJECTED)))
        self.assertNotIn(MODEL, REJECTED)
        for kind in ("empty", "arbitrary text", "wildcard", "partial wildcard", "foundation-model ARN",
                     "inference-profile ARN", "geographic profile identifier", "global profile identifier", "other model ID"):
            self.assertTrue(any(row["kind"] == kind for row in MATRIX["rejected"]), kind)

    def test_python_constant_is_the_accepted_identifier(self):
        self.assertEqual(getattr(acceptance, "SUPPORTED_MODEL_ID", None), MODEL)
        self.assertEqual(getattr(model_preflight, "SUPPORTED_MODEL_ID", None), MODEL)

    def test_checker_accepts_the_supported_target(self):
        target, report = retarget(MODEL)
        self.assertEqual(assess(target, report, AS_OF)["status"], "pass")
        self.assertEqual(accept_cli(report, target).returncode, 0)

    def test_checker_rejects_every_other_target_identifier(self):
        for model_id in REJECTED:
            target, report = retarget(model_id)
            with self.subTest(model_id=model_id, layer="assess"), self.assertRaises(ValueError):
                assess(target, report, AS_OF)
            with self.subTest(model_id=model_id, layer="command line"):
                self.assertInvalid(accept_cli(report, target))

    def test_checker_rejects_a_missing_or_non_string_target_identifier(self):
        report = fixture("accepted.json")
        for value in (None, 1, True, ["amazon.titan-embed-text-v2:0"], {"id": MODEL}):
            with self.subTest(model_id=value), self.assertRaises(ValueError):
                assess(dict(fixture("target.json"), model_id=value), report, AS_OF)
        missing = fixture("target.json")
        del missing["model_id"]
        with self.assertRaises(ValueError):
            assess(missing, report, AS_OF)
        self.assertInvalid(accept_cli(report, missing))

    def test_a_report_claiming_another_model_remains_a_contract_failure(self):
        for model_id in ("*", "us.anthropic.claude-example-v1:0"):
            with self.subTest(model_id=model_id):
                result = assess(fixture("target.json"), retarget(model_id)[1], AS_OF)
                self.assertEqual(result["status"], "fail")
                self.assertEqual({k: v["status"] for k, v in result["checks"].items() if v["status"] != "pass"},
                                 {"policies": "fail", "invocation": "fail"})

    def test_preflight_rejects_every_other_target_identifier(self):
        for model_id in REJECTED:
            target = {"region": "ap-northeast-1", "model_id": model_id}
            with self.subTest(model_id=model_id), self.assertRaises(ValueError):
                inspect(target, model_id, "direct", False, "EMBEDDING", metadata(model_id))

    def test_preflight_never_reports_a_candidate_for_another_identifier(self):
        target = {"region": "ap-northeast-1", "model_id": MODEL}
        for model_id in REJECTED:
            with self.subTest(model_id=model_id):
                try:
                    outcome = inspect(target, model_id, "direct", False, "EMBEDDING", metadata(model_id))["interpretation"]
                except ValueError:
                    outcome = "rejected"
                self.assertNotEqual(outcome, CANDIDATE)

    def test_preflight_keeps_its_metadata_only_meaning(self):
        target = {"region": "ap-northeast-1", "model_id": MODEL}
        result = inspect(target, MODEL, "direct", False, "EMBEDDING", metadata(MODEL))
        self.assertEqual(result["interpretation"], CANDIDATE)
        self.assertIs(result["runtime_invocation_observed"], False)


class TerraformText(unittest.TestCase):
    """Static reading of the Terraform files. Not Terraform evidence."""

    def test_variable_validation_is_an_exact_match_on_the_accepted_identifier(self):
        block = variable_block("model_id")
        conditions = re.findall(r"^\s*condition\s*=\s*(.+?)\s*$", block, re.M)
        self.assertEqual(conditions, ['var.model_id == "%s"' % MODEL])
        self.assertNotIn("regex", block)
        literal = re.fullmatch(r'var\.model_id == "([^"\\]*)"', conditions[0])[1]
        for model_id in MATRIX["accepted"] + REJECTED:
            with self.subTest(model_id=model_id):
                self.assertEqual(model_id == literal, model_id in MATRIX["accepted"])

    def test_example_inputs_use_the_accepted_identifier(self):
        text = (ROOT / "terraform" / "example.tfvars").read_text(encoding="utf-8")
        self.assertEqual(MODEL_LITERAL.findall(text), [MODEL])

    def test_native_rejection_cases_come_from_the_matrix(self):
        kinds = {row["id"]: row["kind"] for row in MATRIX["rejected"]}
        covered = set()
        for path in TF_TESTS:
            head, *runs = re.split(r'(?m)^run "', path.read_text(encoding="utf-8"))
            with self.subTest(file=path.name, part="file-level variables"):
                self.assertEqual(MODEL_LITERAL.findall(head), [MODEL])
            for run in runs:
                name = run.split('"', 1)[0]
                for model_id in MODEL_LITERAL.findall(run):
                    with self.subTest(file=path.name, run=name):
                        self.assertIn(model_id, kinds)
                        self.assertIn("expect_failures = [var.model_id]", run)
                        covered.add(kinds[model_id])
        required = {"empty", "arbitrary text", "wildcard", "partial wildcard", "foundation-model ARN",
                    "inference-profile ARN", "geographic profile identifier", "global profile identifier", "other model ID"}
        self.assertEqual(required - covered, set())

    def test_every_native_run_is_a_mocked_plan(self):
        self.assertTrue(TF_TESTS)
        for path in TF_TESTS:
            text = path.read_text(encoding="utf-8")
            head, *runs = re.split(r'(?m)^run "', text)
            with self.subTest(file=path.name):
                self.assertRegex(head, r'(?m)^mock_provider "aws" \{')
                self.assertNotRegex(text, r'(?m)^\s*provider "aws"')
                self.assertNotRegex(text, r"command\s*=\s*apply")
                self.assertTrue(runs)
                for run in runs:
                    self.assertEqual(len(re.findall(r"(?m)^  command = plan$", run)), 1, run.split('"', 1)[0])


if __name__ == "__main__":
    unittest.main()
