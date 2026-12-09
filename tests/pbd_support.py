"""Shared helpers for the PBD-01..PBD-05 regression tests. Synthetic input only; nothing here reaches AWS."""
import contextlib
from copy import deepcopy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import mock

import acceptance
import model_preflight

ROOT = acceptance.ROOT
AS_OF = "2026-12-01T10:10:00Z"
MARK = "@@DUPLICATE@@"
MATRIX = json.loads((Path(__file__).resolve().parent / "model_id_matrix.json").read_text(encoding="utf-8"))
MODEL = MATRIX["accepted"][0]
REJECTED = [row["id"] for row in MATRIX["rejected"]]


def fixture_text(name):
    return (ROOT / "fixtures" / name).read_text(encoding="utf-8")


def fixture(name):
    return json.loads(fixture_text(name))


def duplicate(doc, path, first, last):
    """Serialize doc with the member at path written twice in one object: first, then last."""
    doc = deepcopy(doc)
    node = doc
    for step in path[:-1]:
        node = node[step]
    node[path[-1]] = MARK
    key = json.dumps(path[-1])
    text = json.dumps(doc, indent=1)
    needle = f'{key}: "{MARK}"'
    if text.count(needle) != 1:
        raise AssertionError("duplicate() needs exactly one marker")
    return text.replace(needle, f"{key}: {json.dumps(first)},\n{key}: {json.dumps(last)}")


def retarget(model_id):
    """A target and a synthetic report that agree with each other on an arbitrary model_id value."""
    target = dict(fixture("target.json"), model_id=model_id)
    report = fixture("accepted.json")
    arn = f"arn:aws:bedrock:{target['region']}::foundation-model/{model_id}"
    report["receipts"]["invocation"]["data"]["model_id"] = model_id
    documents = report["receipts"]["policies"]["data"]
    for statement in documents["role_policy"]["Statement"] + documents["endpoint_policy"]["Statement"]:
        statement["Resource"] = arn
    return target, report


def readdress(first, second):
    """accepted.json with both endpoint addresses replaced everywhere (inventory, DNS answers, TLS peer)."""
    text = fixture_text("accepted.json").replace("10.48.11.18", first).replace("10.48.12.18", second)
    return json.loads(text)


def metadata(model_id, region="ap-northeast-1"):
    return {"modelDetails": {"modelArn": f"arn:aws:bedrock:{region}::foundation-model/{model_id}", "modelId": model_id,
                             "outputModalities": ["EMBEDDING"], "inferenceTypesSupported": ["ON_DEMAND"],
                             "responseStreamingSupported": False}}


def as_text(value):
    return value if isinstance(value, str) else json.dumps(value)


def cli(tool, *args):
    command = [sys.executable, "-B", str(ROOT / tool), *map(str, args)]
    return subprocess.run(command, capture_output=True, text=True, timeout=120)


def accept_cli(report, target=None):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "report.json"
        path.write_text(as_text(report), encoding="utf-8")
        args = ["--report", path, "--as-of", AS_OF]
        if target is not None:
            chosen = Path(tmp) / "target.json"
            chosen.write_text(as_text(target), encoding="utf-8")
            args += ["--target", chosen]
        return cli("acceptance.py", *args)


def preflight_args(identifier=MODEL, route="direct"):
    return ["--identifier", identifier, "--route", route, "--output-modality", "EMBEDDING"]


def preflight_cli(document, target=None, identifier=MODEL):
    """Offline command-line run with --metadata. The AWS CLI path is not used."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "metadata.json"
        path.write_text(as_text(document), encoding="utf-8")
        args = preflight_args(identifier) + ["--metadata", path]
        if target is not None:
            chosen = Path(tmp) / "target.json"
            chosen.write_text(as_text(target), encoding="utf-8")
            args += ["--target", chosen]
        return cli("model_preflight.py", *args)


def preflight_query(aws_stdout, identifier=MODEL):
    """Run model_preflight.main() in process with --query-aws and a mocked subprocess.run.

    Returns (exit code, stdout, stderr, mock). No AWS CLI is started: the mock replaces the only call site.
    """
    out, err = io.StringIO(), io.StringIO()
    finished = subprocess.CompletedProcess(args=["mocked"], returncode=0, stdout=aws_stdout, stderr="")
    fake = mock.Mock(return_value=finished)
    argv = ["model_preflight.py", *preflight_args(identifier), "--query-aws"]
    with mock.patch.object(sys, "argv", argv), mock.patch.object(model_preflight.subprocess, "run", fake), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = model_preflight.main()
        except SystemExit as stop:
            code = stop.code
        except RecursionError:
            code = "uncaught RecursionError"
    return code, out.getvalue(), err.getvalue(), fake


class InvalidInput:
    """Mixin: exit 2 with one controlled diagnostic line, no result document and no traceback."""

    def assertInvalid(self, run, prefix="Invalid input:"):
        tail = run.stderr.strip().splitlines()[-1:] or [""]
        self.assertEqual(run.returncode, 2, f"exit {run.returncode}; stdout starts {run.stdout[:60]!r}; stderr ends {tail[0][:160]!r}")
        self.assertEqual(run.stdout, "", "invalid input must not print a result document")
        self.assertNotIn("Traceback", run.stderr)
        self.assertNotIn("RecursionError", run.stderr)
        lines = run.stderr.strip().splitlines()
        self.assertEqual(len(lines), 1, f"expected one diagnostic line, got {len(lines)}")
        self.assertTrue(lines[0].startswith(prefix), lines[0][:160])
