"""Compare Bedrock control-plane metadata with this nonstreaming regional reference."""
import argparse
import json
from pathlib import Path
import subprocess
import re

from acceptance import SUPPORTED_MODEL_ID, strict_json

ROOT = Path(__file__).resolve().parent


def inspect(target, identifier, route, streaming, output, metadata):
    if (not isinstance(target, dict) or not isinstance(target.get("model_id"), str)
            or not isinstance(target.get("region"), str) or not re.fullmatch(r"[a-z0-9-]+", target["region"])):
        raise ValueError("Expected a region and a model ID in the configured target")
    if target["model_id"] != SUPPORTED_MODEL_ID:
        raise ValueError("The configured target must name the single supported model ID")
    if not isinstance(metadata, dict):
        raise ValueError("Expected a Bedrock metadata object")
    destination_arns = []
    reasons = []
    if route == "profile":
        if identifier not in (metadata.get("inferenceProfileId"), metadata.get("inferenceProfileArn")):
            raise ValueError("Metadata belongs to a different inference profile")
        profile_arn = metadata.get("inferenceProfileArn")
        parsed = re.fullmatch(r"arn:aws:bedrock:([a-z0-9-]+):[0-9]{12}:(?:application-)?inference-profile/([a-zA-Z0-9.:_-]+)",
                              profile_arn) if isinstance(profile_arn, str) else None
        if not parsed or parsed[1] != target["region"] or parsed[2] != metadata.get("inferenceProfileId"):
            raise ValueError("Profile ARN, ID and selected source region must agree")
        records = metadata.get("models")
        if not isinstance(records, list) or not records or any(
            not isinstance(row, dict) or not isinstance(row.get("modelArn"), str)
            or not re.fullmatch(r"arn:aws:bedrock:[a-z0-9-]*::foundation-model/[A-Za-z0-9.:-]+", row["modelArn"]) for row in records
        ):
            raise ValueError("Profile metadata must include the destination model ARNs")
        destination_arns = sorted({row["modelArn"] for row in records})
        reasons.append("The reference module only grants a single regional foundation-model ARN.")
        if metadata.get("status") != "ACTIVE":
            reasons.append("The supplied profile metadata does not report ACTIVE.")
    else:
        details = metadata.get("modelDetails")
        if not isinstance(details, dict) or details.get("modelId") != identifier:
            raise ValueError("Metadata belongs to a different foundation model")
        expected_arn = f"arn:aws:bedrock:{target['region']}::foundation-model/{identifier}"
        if details.get("modelArn") != expected_arn:
            raise ValueError("Foundation model ARN does not match the selected source region")
        for field in ("outputModalities", "inferenceTypesSupported"):
            if not isinstance(details.get(field), list) or not all(isinstance(x, str) for x in details[field]):
                raise ValueError(f"Missing or malformed {field}")
        if output not in details["outputModalities"]:
            reasons.append(f"The selected model does not list {output} output.")
        if "ON_DEMAND" not in details["inferenceTypesSupported"]:
            reasons.append("The supplied metadata does not list on-demand inference.")
        if identifier != target["model_id"]:
            reasons.append("The selected model differs from the configured regional target.")
        if streaming and details.get("responseStreamingSupported") is not True:
            reasons.append("The supplied metadata does not report streaming support.")
    if streaming:
        reasons.append("The reference grants InvokeModel only. Review streaming permissions on every applicable policy.")
    return {"interpretation": "configuration review" if reasons else "candidate for workload probe",
            "reasons": reasons, "destination_model_arns": destination_arns,
            "runtime_invocation_observed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--metadata", type=Path, help="JSON previously exported by the corresponding AWS metadata call")
    source.add_argument("--query-aws", action="store_true", help="Explicitly run a read-only AWS CLI metadata lookup")
    parser.add_argument("--target", type=Path, default=ROOT/"fixtures/target.json")
    parser.add_argument("--identifier", required=True)
    parser.add_argument("--route", choices=("direct", "profile"), required=True)
    parser.add_argument("--output-modality", choices=("TEXT", "EMBEDDING"), required=True)
    parser.add_argument("--streaming", action="store_true")
    args = parser.parse_args()
    try:
        target = strict_json(args.target.read_text())
        if args.query_aws:
            if args.route == "direct":
                operation, flag = "get-foundation-model", "--model-identifier"
            else:
                operation, flag = "get-inference-profile", "--inference-profile-identifier"
            result = subprocess.run(["aws","bedrock",operation,flag+"="+args.identifier,
                                     "--region",target["region"],"--output","json","--no-cli-pager"],
                                    capture_output=True, text=True, timeout=45, check=True)
            metadata = strict_json(result.stdout)
        else:
            metadata = strict_json(args.metadata.read_text())
        assessment = inspect(target, args.identifier, args.route, args.streaming, args.output_modality, metadata)
    except (TypeError, KeyError, OSError, ValueError, RecursionError, subprocess.SubprocessError) as error:
        parser.exit(2, f"Could not complete metadata review ({type(error).__name__}).\n")
    assessment["metadata_source"] = "AWS CLI lookup" if args.query_aws else "provided JSON"
    print(json.dumps(assessment, indent=2))
    return 0 if not assessment["reasons"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
