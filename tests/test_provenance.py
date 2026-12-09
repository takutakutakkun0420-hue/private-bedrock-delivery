from copy import deepcopy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from acceptance import ROOT, assess, read

AS_OF = "2026-12-01T10:10:00Z"


class EvidenceOriginTests(unittest.TestCase):
    def setUp(self):
        self.report = read(ROOT / "fixtures/accepted.json")
        self.target = read(ROOT / "fixtures/target.json")

    def test_an_edited_request_id_cannot_prove_live_invocation(self):
        report = deepcopy(self.report)
        report["synthetic"] = False
        report["receipts"]["invocation"]["data"]["aws_request_id"] = "arbitrary-replacement"
        result = assess(self.target, report, AS_OF)
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["contract_status"], "pass")
        self.assertEqual(result["evidence_origin"], "operator_supplied_unverified")

    def test_a_known_failure_still_blocks_an_operator_bundle(self):
        self.report["synthetic"] = False
        self.report["receipts"]["dns"]["data"]["answers"] = ["10.48.99.99"]
        result = assess(self.target, self.report, AS_OF)
        self.assertEqual((result["status"], result["contract_status"]), ("fail", "fail"))

    def test_cli_returns_unknown_for_unverified_live_data(self):
        self.report["synthetic"] = False
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "asserted.json"
            path.write_text(json.dumps(self.report))
            run = subprocess.run([sys.executable, str(ROOT/"acceptance.py"), "--report", str(path), "--as-of", AS_OF],
                                 capture_output=True, text=True)
        self.assertEqual(run.returncode, 2)
        self.assertEqual(json.loads(run.stdout)["contract_status"], "pass")

    def test_synthetic_result_is_explicitly_marked(self):
        result = assess(self.target, self.report, AS_OF)
        self.assertEqual((result["status"], result["evidence_origin"]), ("pass", "synthetic_fixture"))
