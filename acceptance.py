"""Assess normalized network, policy, DNS and signed-invocation observations."""
import argparse
from datetime import datetime, timedelta
from ipaddress import IPv4Address, IPv4Network, IPv6Address
import json
from pathlib import Path
from string import Template

ROOT = Path(__file__).resolve().parent
SOURCES = {
    "endpoint": "ec2-inventory", "firewall": "ec2-security-group-rules",
    "policies": "iam-and-ec2-policy-inventory", "dns": "workload-dns-observer",
    "invocation": "workload-signed-runtime-probe",
}
# The initial release supports exactly this identifier. terraform/variables.tf states the same literal.
# This narrows the supported contract; it is not a Bedrock model-ID validator and proves no availability.
SUPPORTED_MODEL_ID = "amazon.titan-embed-text-v2:0"
# Supported evidence boundary: RFC 1918 IPv4 only, decided by explicit network membership.
RFC1918 = tuple(IPv4Network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
# Documented evidence schema (fixtures/accepted.json). IAM policy documents and firewall rule entries are
# compared with the contract as whole values and are deliberately not listed here.
REPORT_FIELDS = {"format", "synthetic", "receipts"}
RECEIPT_FIELDS = {"id", "source", "observed_at", "data"}
INTERFACE_FIELDS = {"subnet_id", "az_id", "ipv4"}
DATA_FIELDS = {
    "endpoint": {"id", "vpc_id", "type", "state", "private_dns_enabled", "vpc_dns_support", "vpc_dns_hostnames",
                 "service_name", "security_groups", "interfaces"},
    "firewall": {"id", "vpc_id", "ingress", "egress"},
    "policies": {"role_arn", "endpoint_id", "role_policy", "endpoint_policy"},
    "dns": {"hostname", "answers", "workload_id", "probe_id"},
    "invocation": {"hostname", "peer_ipv4", "probe_id", "workload_id", "tls_verified", "region", "model_id",
                   "role_arn", "operation", "http_status", "aws_request_id"},
}


def instant(raw):
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    stamp = datetime.fromisoformat(raw)
    if stamp.utcoffset() is None:
        raise ValueError("Timestamp must have an offset")
    return stamp


def _unique(pairs):
    members = {}
    for key, value in pairs:
        if key in members:
            raise ValueError(f"Duplicate JSON object key {key[:60]!r}")
        members[key] = value
    return members


def _constant(token):
    raise ValueError(f"Non-standard JSON constant {token}")


def strict_json(text):
    """Decode JSON. Duplicate object keys at any depth, NaN/Infinity and nesting beyond the parser's depth are errors."""
    try:
        return json.loads(text, object_pairs_hook=_unique, parse_constant=_constant)
    except RecursionError:
        raise ValueError("JSON nesting is deeper than this parser supports") from None


def read(path):
    return strict_json(Path(path).read_text(encoding="utf-8"))


def policy(name, t):
    template = (ROOT / "terraform/policies" / (name + ".json.tftpl")).read_text(encoding="utf-8")
    model_arn = f"arn:aws:bedrock:{t['region']}::foundation-model/{t['model_id']}"
    rendered = Template(template).substitute(
        role_arn=t["workload_role_arn"], model_arn=model_arn,
        region=t["region"], endpoint_id=t["endpoint_id"],
    )
    return strict_json(rendered)


def normalize(doc):
    return {**doc, "Statement": sorted(doc["Statement"], key=lambda stmt: stmt["Sid"])}


def ipv4(value):
    """Parse one IPv4 address string. IPv6 and anything else cannot be evaluated by this checker."""
    if not isinstance(value, str):
        raise ValueError("An IPv4 address string is required")
    try:
        return IPv4Address(value)
    except ValueError:
        try:
            IPv6Address(value)
        except ValueError:
            pass
        else:
            raise ValueError("IPv6 evidence is outside the supported RFC 1918 IPv4 boundary") from None
        raise


def ips(values):
    if not isinstance(values, list) or not values or not all(isinstance(v, str) for v in values):
        raise ValueError("A nonempty IPv4 address list is required")
    return {str(ipv4(v)) for v in values}


def supported(values):
    """Explicit RFC 1918 membership. Other addresses cannot support a pass; that alone proves nothing else."""
    if not all(any(ipv4(v) in block for block in RFC1918) for v in values):
        raise ValueError("Address outside the supported RFC 1918 IPv4 boundary")
    return True


def members(values, established):
    """A well-formed IPv4 value outside the established set is a violation; unreadable values stay unknown."""
    if not isinstance(values, list) or not values:
        raise ValueError("A nonempty IPv4 address list is required")
    deferred = None
    for value in values:
        try:
            if str(ipv4(value)) not in established:
                return False
        except ValueError as error:
            deferred = deferred or error
    if deferred is not None:
        raise deferred
    return True


def settled(*conditions):
    """An established violation (False) outranks evidence that is missing or cannot be evaluated (raised)."""
    deferred = None
    for condition in conditions:
        try:
            if not condition():
                return False
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            deferred = deferred or error
    if deferred is not None:
        raise deferred
    return True


def endpoint(t, d):
    def enis():
        return d["interfaces"]

    def zones():
        return [x["az_id"] for x in enis()]

    def addresses():
        return [x["ipv4"] for x in enis()]

    return settled(
        lambda: d["id"] == t["endpoint_id"], lambda: d["vpc_id"] == t["vpc_id"],
        lambda: d["type"] == "Interface", lambda: d["state"] == "available",
        lambda: d["private_dns_enabled"] is True, lambda: d["vpc_dns_support"] is True,
        lambda: d["vpc_dns_hostnames"] is True,
        lambda: d["service_name"] == f"com.amazonaws.{t['region']}.bedrock-runtime",
        lambda: d["security_groups"] == [t["endpoint_sg"]],
        lambda: sorted(x["subnet_id"] for x in enis()) == sorted(t["expected_subnet_ids"]),
        lambda: len(enis()) >= 2 and len(set(zones())) == len(enis()),
        lambda: all(isinstance(z, str) and z for z in zones()),
        lambda: len(ips(addresses())) == len(enis()),
        lambda: supported(addresses()),
    )


def firewall(t, d):
    rule = {"protocol": "tcp", "from_port": 443, "to_port": 443, "source_group_id": t["source_sg"]}
    return settled(lambda: d["id"] == t["endpoint_sg"], lambda: d["vpc_id"] == t["vpc_id"],
                   lambda: d["ingress"] == [rule], lambda: d["egress"] == [])


def policies(t, d):
    return settled(lambda: d["role_arn"] == t["workload_role_arn"], lambda: d["endpoint_id"] == t["endpoint_id"],
                   lambda: normalize(d["role_policy"]) == normalize(policy("role", t)),
                   lambda: normalize(d["endpoint_policy"]) == normalize(policy("endpoint", t)))


def dns(t, d, network):
    return settled(
        lambda: d["hostname"] == f"bedrock-runtime.{t['region']}.amazonaws.com",
        lambda: members(d["answers"], ips([x["ipv4"] for x in network["interfaces"]])),
        lambda: supported(d["answers"]),
        lambda: d["workload_id"] == t["workload_id"],
    )


def invocation(t, d, lookup):
    return settled(
        lambda: d["hostname"] == lookup["hostname"],
        lambda: members([d["peer_ipv4"]], ips(lookup["answers"])),
        lambda: supported([d["peer_ipv4"]]),
        lambda: isinstance(lookup["probe_id"], str) and bool(lookup["probe_id"].strip()),
        lambda: d["probe_id"] == lookup["probe_id"], lambda: d["workload_id"] == t["workload_id"],
        lambda: d["tls_verified"] is True, lambda: d["region"] == t["region"], lambda: d["model_id"] == t["model_id"],
        lambda: d["role_arn"] == t["workload_role_arn"], lambda: d["operation"] == "InvokeModel",
        lambda: type(d["http_status"]) is int and d["http_status"] == 200,
        lambda: isinstance(d["aws_request_id"], str) and bool(d["aws_request_id"].strip()),
    )


def _defined(label, value, allowed):
    extra = sorted(repr(str(key)[:40]) for key in value if key not in allowed) if isinstance(value, dict) else []
    if extra:
        raise ValueError(f"Undefined field in {label}: {', '.join(extra[:3])}")


def validate(target, report):
    """Structurally invalid input is rejected before any check runs. It is never pass, fail or unknown."""
    if not isinstance(target, dict) or not isinstance(report, dict):
        raise ValueError("Target and report must each be a JSON object")
    if type(target.get("model_id")) is not str or target["model_id"] != SUPPORTED_MODEL_ID:
        raise ValueError(f"Target model_id must be exactly {SUPPORTED_MODEL_ID}")
    if type(report.get("format")) is not int or report["format"] != 1 or type(report.get("synthetic")) is not bool:
        raise ValueError("Report needs format=1 and an explicit synthetic flag")
    _defined("report", report, REPORT_FIELDS)
    receipts = report.get("receipts")
    _defined("receipts", receipts, DATA_FIELDS)
    for name, entry in receipts.items() if isinstance(receipts, dict) else ():
        _defined(f"{name} receipt", entry, RECEIPT_FIELDS)
        data = entry.get("data") if isinstance(entry, dict) else None
        _defined(f"{name} data", data, DATA_FIELDS[name])
        if not isinstance(data, dict):
            continue
        for eni in data.get("interfaces") if name == "endpoint" and isinstance(data.get("interfaces"), list) else ():
            _defined("endpoint interface", eni, INTERFACE_FIELDS)
        for direction in ("ingress", "egress") if name == "firewall" else ():
            for rule in data.get(direction) if isinstance(data.get(direction), list) else ():
                if isinstance(rule, dict) and any(k in rule and type(rule[k]) is not int for k in ("from_port", "to_port")):
                    raise ValueError(f"Firewall {direction} from_port and to_port must be integers")


def assess(target, report, as_of):
    """A known mismatch fails; unavailable, stale, unsupported or untrusted evidence is unknown."""
    stamp = instant(as_of)
    validate(target, report)
    checks = {}
    sightings = {}
    identifiers = set()
    rules = [(endpoint, ()), (firewall, ()), (policies, ()), (dns, ("endpoint",)), (invocation, ("dns",))]
    for rule, deps in rules:
        name = rule.__name__
        receipt_id = None
        try:
            entry = report["receipts"][name]
            receipt_id = entry["id"]
            if not isinstance(receipt_id, str) or not receipt_id.strip() or receipt_id in identifiers:
                raise ValueError("Missing or duplicate receipt ID")
            identifiers.add(receipt_id)
            if entry["source"] != SOURCES[name]:
                raise ValueError("Receipt source mismatch")
            observed = instant(entry["observed_at"])
            if not timedelta(0) <= stamp - observed <= timedelta(minutes=15):
                raise ValueError("Future-dated or older than the 15-minute evidence window")
            if any(checks[key]["status"] != "pass" for key in deps):
                raise ValueError("Prerequisite observation was not accepted")
            if name == "invocation" and not timedelta(0) <= observed - sightings["dns"] <= timedelta(minutes=1):
                raise ValueError("DNS and TLS observations did not share a one-minute window")
            sightings[name] = observed
            ok = rule(target, entry["data"], *(report["receipts"][key]["data"] for key in deps))
            status = "pass" if ok else "fail"
            reason = "Observed contract matched" if ok else "Observed configuration or path disagrees with target"
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            status = "unknown"
            reason = str(error) if isinstance(error, ValueError) else "Missing or malformed receipt"
        checks[name] = {"status": status, "receipt_id": receipt_id, "reason": reason}
    states = {v["status"] for v in checks.values()}
    overall = "pass"
    if "fail" in states:
        overall = "fail"
    elif "unknown" in states:
        overall = "unknown"
    synthetic = report["synthetic"]
    # Matching normalized values cannot authenticate a claim about an AWS workload.
    status = "unknown" if not synthetic and overall == "pass" else overall
    return {"status": status, "contract_status": overall, "synthetic": synthetic,
            "evidence_origin": "synthetic_fixture" if synthetic else "operator_supplied_unverified",
            "as_of": as_of, "checks": checks}


def main():
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--target", type=Path, default=ROOT / "fixtures/target.json")
    arg.add_argument("--report", type=Path, required=True)
    arg.add_argument("--as-of", required=True)
    args = arg.parse_args()
    try:
        result = assess(read(args.target), read(args.report), args.as_of)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as error:
        arg.exit(2, f"Invalid input: {error}\n")
    print(json.dumps(result, indent=2))
    return {"pass": 0, "fail": 1, "unknown": 2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
