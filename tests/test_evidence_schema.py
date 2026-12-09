"""PBD-03: strict types, the RFC 1918 IPv4 evidence boundary, undefined fields and decision precedence.

Every input is synthetic. A pass below is a statement about the fixture contract, not about an AWS account.
"""
from copy import deepcopy
import json
import unittest

import acceptance
from acceptance import assess
from pbd_support import AS_OF, InvalidInput, accept_cli, fixture, readdress

IN_SCOPE = [("10.0.0.1", "10.255.255.254"), ("172.16.0.1", "172.31.255.254"), ("192.168.0.1", "192.168.255.254"),
            ("10.48.11.18", "192.168.12.18")]
OUT_OF_SCOPE = [
    ("8.8.8.8", "1.1.1.1"), ("203.0.113.10", "198.51.100.10"), ("127.0.0.1", "169.254.169.254"),
    ("0.0.0.0", "255.255.255.255"), ("9.255.255.255", "11.0.0.0"), ("172.15.255.255", "172.32.0.0"),
    ("192.167.255.255", "192.169.0.0"), ("100.64.0.1", "100.127.255.254"), ("198.18.0.1", "192.0.0.1"),
    ("192.0.2.1", "224.0.0.1"), ("240.0.0.1", "169.254.1.1"),
    ("10.48.11.18", "8.8.8.8"), ("100.64.0.1", "10.48.12.18"),
]
IPV6 = ["fd00::12", "::1", "2001:db8::12", "::ffff:10.48.12.18", "fe80::1"]


def statuses(result):
    return {name: check["status"] for name, check in result["checks"].items()}


class Base(InvalidInput, unittest.TestCase):
    def setUp(self):
        self.target = fixture("target.json")
        self.report = fixture("accepted.json")

    def review(self, report=None):
        return assess(self.target, self.report if report is None else report, AS_OF)

    def data(self, receipt, report=None):
        return (self.report if report is None else report)["receipts"][receipt]["data"]

    def assertRejected(self, report, command_line=False):
        with self.assertRaises(ValueError):
            self.review(report)
        if command_line:
            self.assertInvalid(accept_cli(report))


class StrictTypes(Base):
    def test_format_must_be_the_integer_one(self):
        for value in (True, False, 1.0, 1.5, "1", 2, 0, -1, None, [1], {"v": 1}):
            with self.subTest(format=value):
                self.assertRejected(dict(self.report, format=value), command_line=True)
        missing = dict(self.report)
        del missing["format"]
        self.assertRejected(missing, command_line=True)
        self.assertEqual(self.review(dict(self.report, format=1))["status"], "pass")

    def test_provenance_flag_must_be_a_boolean(self):
        for value in (1, 0, "true", "false", None, [], 1.0):
            with self.subTest(synthetic=value):
                self.assertRejected(dict(self.report, synthetic=value), command_line=True)
        missing = dict(self.report)
        del missing["synthetic"]
        self.assertRejected(missing, command_line=True)

    def test_port_fields_must_be_integers(self):
        for direction in ("ingress", "egress"):
            for field in ("from_port", "to_port"):
                for value in (443.0, True, "443", None, [443]):
                    with self.subTest(direction=direction, field=field, value=value):
                        sample = deepcopy(self.report)
                        rules = self.data("firewall", sample)[direction]
                        if direction == "egress":
                            rules.append({"protocol": "tcp", "from_port": 443, "to_port": 443, "cidr": "10.0.0.0/8"})
                        rules[0][field] = value
                        self.assertRejected(sample, command_line=(value == 443.0))

    def test_integer_ports_keep_their_documented_comparison(self):
        for field, value in (("from_port", 8443), ("to_port", 444), ("from_port", 0)):
            with self.subTest(field=field, value=value):
                sample = deepcopy(self.report)
                self.data("firewall", sample)["ingress"][0][field] = value
                self.assertEqual(statuses(self.review(sample))["firewall"], "fail")

    def test_truthy_substitutes_for_evidence_booleans_and_status_never_pass(self):
        changes = [("endpoint", "private_dns_enabled", 1), ("endpoint", "vpc_dns_support", "true"),
                   ("endpoint", "vpc_dns_hostnames", 1.0), ("invocation", "tls_verified", 1),
                   ("invocation", "tls_verified", "true"), ("invocation", "http_status", 200.0),
                   ("invocation", "http_status", True), ("invocation", "http_status", "200")]
        for receipt, field, value in changes:
            with self.subTest(receipt=receipt, field=field, value=value):
                sample = deepcopy(self.report)
                self.data(receipt, sample)[field] = value
                result = self.review(sample)
                self.assertEqual(statuses(result)[receipt], "fail")
                self.assertEqual(result["status"], "fail")


class NetworkBoundary(Base):
    def test_rfc1918_addresses_are_inside_the_boundary(self):
        for first, second in IN_SCOPE:
            with self.subTest(addresses=(first, second)):
                self.assertEqual(self.review(readdress(first, second))["status"], "pass")

    def test_consistent_addresses_outside_rfc1918_cannot_pass(self):
        for first, second in OUT_OF_SCOPE:
            with self.subTest(addresses=(first, second)):
                report = readdress(first, second)
                result = self.review(report)
                self.assertEqual(result["status"], "unknown")
                self.assertEqual(statuses(result), {"endpoint": "unknown", "firewall": "pass", "policies": "pass",
                                                    "dns": "unknown", "invocation": "unknown"})
                self.assertIn("RFC 1918", result["checks"]["endpoint"]["reason"])
        run = accept_cli(readdress("8.8.8.8", "1.1.1.1"))
        self.assertEqual(run.returncode, 2)
        self.assertEqual(json.loads(run.stdout)["status"], "unknown")

    def test_boundary_uses_explicit_networks(self):
        with open(acceptance.__file__, encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("is_private", source)
        self.assertNotIn("is_global", source)
        for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"):
            self.assertIn(block, source)

    def test_ipv6_is_unknown_for_the_affected_check(self):
        for address in IPV6:
            with self.subTest(where="endpoint interface", address=address):
                sample = deepcopy(self.report)
                self.data("endpoint", sample)["interfaces"][1]["ipv4"] = address
                result = self.review(sample)
                self.assertEqual((result["status"], statuses(result)["endpoint"]), ("unknown", "unknown"))
            with self.subTest(where="dns answer", address=address):
                sample = deepcopy(self.report)
                self.data("dns", sample)["answers"].append(address)
                result = self.review(sample)
                self.assertEqual((result["status"], statuses(result)["dns"]), ("unknown", "unknown"))
                self.assertEqual(statuses(result)["endpoint"], "pass")
            with self.subTest(where="tls peer", address=address):
                sample = deepcopy(self.report)
                self.data("invocation", sample)["peer_ipv4"] = address
                result = self.review(sample)
                self.assertEqual((result["status"], statuses(result)["invocation"]), ("unknown", "unknown"))
                self.assertEqual(statuses(result)["dns"], "pass")

    def test_non_string_addresses_are_not_evaluated(self):
        packed = int.from_bytes(bytes([10, 48, 12, 18]), "big")
        for receipt, mutate in (("invocation", lambda d: d.update(peer_ipv4=packed)),
                                ("dns", lambda d: d.update(answers=[packed])),
                                ("endpoint", lambda d: d["interfaces"][1].update(ipv4=packed))):
            with self.subTest(receipt=receipt):
                sample = deepcopy(self.report)
                mutate(self.data(receipt, sample))
                result = self.review(sample)
                self.assertEqual((result["status"], statuses(result)[receipt]), ("unknown", "unknown"))

    def test_observations_contradicting_the_inventory_fail(self):
        for address in ("10.48.99.12", "192.168.1.1", "8.8.8.8", "100.64.0.1"):
            with self.subTest(where="dns answer", address=address):
                sample = deepcopy(self.report)
                self.data("dns", sample)["answers"].append(address)
                result = self.review(sample)
                self.assertEqual((result["status"], statuses(result)["dns"]), ("fail", "fail"))
        for address in ("10.48.17.27", "172.16.5.5", "203.0.113.50"):
            with self.subTest(where="tls peer", address=address):
                sample = deepcopy(self.report)
                self.data("invocation", sample)["peer_ipv4"] = address
                result = self.review(sample)
                self.assertEqual((result["status"], statuses(result)["invocation"]), ("fail", "fail"))

    def test_original_malformed_and_duplicate_interface_outcomes_are_kept(self):
        for address, status in (("impossible", "unknown"), ("10.48.12", "unknown"), ("10.48.12.018", "unknown"),
                                ("10.48.11.18", "fail")):
            with self.subTest(address=address):
                sample = deepcopy(self.report)
                self.data("endpoint", sample)["interfaces"][1]["ipv4"] = address
                result = self.review(sample)
                self.assertEqual((result["status"], statuses(result)["endpoint"]), (status, status))


class UndefinedFields(Base):
    def test_shipped_fixtures_define_the_schema(self):
        for name, status in (("accepted.json", "pass"), ("wrong-route.json", "fail"), ("missing-probe.json", "unknown")):
            with self.subTest(fixture=name):
                self.assertEqual(self.review(fixture(name))["status"], status)

    def test_undefined_report_and_envelope_fields_are_invalid(self):
        self.assertRejected(dict(self.report, comment="reviewed"), command_line=True)
        sample = deepcopy(self.report)
        sample["receipts"]["proxy"] = deepcopy(sample["receipts"]["dns"])
        self.assertRejected(sample, command_line=True)
        for receipt in ("endpoint", "firewall", "policies", "dns", "invocation"):
            with self.subTest(envelope=receipt):
                sample = deepcopy(self.report)
                sample["receipts"][receipt]["via_proxy"] = True
                self.assertRejected(sample, command_line=True)

    def test_undefined_receipt_data_fields_are_invalid(self):
        extras = {"via_proxy": True, "proxy_url": "http://egress-proxy.example.internal:3128", "connect_tunnel": True,
                  "tls_intercepted": True, "note": "peer is proxy-reported", "resolver": "proxy-side resolution",
                  "resolved_by": "egress-proxy.example.internal", "tls_verified_by": "operator", "ipv6": "fd00::1"}
        for receipt in ("endpoint", "firewall", "policies", "dns", "invocation"):
            for field, value in extras.items():
                with self.subTest(receipt=receipt, field=field):
                    sample = deepcopy(self.report)
                    self.data(receipt, sample)[field] = value
                    self.assertRejected(sample, command_line=(field in ("via_proxy", "tls_intercepted")))
        sample = deepcopy(self.report)
        self.data("endpoint", sample)["interfaces"][0]["ipv6"] = "fd00::1"
        self.assertRejected(sample, command_line=True)

    def test_inventory_reproduction_shape_with_proxy_fields_is_invalid(self):
        sample = deepcopy(self.report)
        self.data("invocation", sample).update(via_proxy=True, proxy_url="http://egress-proxy.example.internal:3128",
                                               connect_tunnel=True, tls_intercepted=True, note="proxy-reported upstream")
        self.data("dns", sample).update(resolver="proxy-side resolution", resolved_by="egress-proxy.example.internal")
        self.assertRejected(sample, command_line=True)

    def test_policy_documents_are_compared_not_schema_checked(self):
        sample = deepcopy(self.report)
        self.data("policies", sample)["role_policy"]["Statement"][0]["NotPrincipal"] = {"AWS": "*"}
        result = self.review(sample)
        self.assertEqual((result["status"], statuses(result)["policies"]), ("fail", "fail"))
        sample = deepcopy(self.report)
        self.data("policies", sample)["endpoint_policy"]["Id"] = "extra"
        self.assertEqual(statuses(self.review(sample))["policies"], "fail")

    def test_unmatched_firewall_rules_stay_a_contract_failure(self):
        sample = deepcopy(self.report)
        self.data("firewall", sample)["ingress"][0]["description"] = "extra attribute on the matching rule"
        self.assertEqual(statuses(self.review(sample))["firewall"], "fail")
        sample = deepcopy(self.report)
        self.data("firewall", sample)["egress"].append({"protocol": "-1", "cidr": "0.0.0.0/0"})
        self.assertEqual(statuses(self.review(sample))["firewall"], "fail")


class DecisionPrecedence(Base):
    def test_established_violation_outranks_unsupported_or_missing_evidence_in_one_receipt(self):
        def endpoint_public_wrong_vpc(report):
            self.data("endpoint", report)["vpc_id"] = "vpc-other"

        def endpoint_public_duplicate(report):
            eni = self.data("endpoint", report)["interfaces"]
            eni[1]["ipv4"] = eni[0]["ipv4"]

        def endpoint_missing_flag_wrong_state(report):
            del self.data("endpoint", report)["vpc_dns_support"]
            self.data("endpoint", report)["state"] = "pending"

        cases = [("endpoint", readdress("8.8.8.8", "1.1.1.1"), endpoint_public_wrong_vpc),
                 ("endpoint", readdress("8.8.8.8", "1.1.1.1"), endpoint_public_duplicate),
                 ("endpoint", self.report, endpoint_missing_flag_wrong_state),
                 ("dns", self.report, lambda r: self.data("dns", r).update(answers=["fd00::12", "10.48.99.12"])),
                 ("dns", self.report, lambda r: self.data("dns", r).update(answers=["10.48.99.12", "fd00::12"])),
                 ("dns", self.report, lambda r: self.data("dns", r).update(answers=["impossible"], workload_id="other")),
                 ("invocation", self.report, lambda r: self.data("invocation", r).update(peer_ipv4="fd00::12", http_status=403)),
                 ("invocation", self.report, lambda r: self.data("invocation", r).update(peer_ipv4="impossible", tls_verified=False)),
                 ("invocation", self.report, lambda r: (self.data("invocation", r).pop("aws_request_id"),
                                                        self.data("invocation", r).update(http_status=403))),
                 ("invocation", self.report, lambda r: (self.data("invocation", r).pop("hostname"),
                                                        self.data("invocation", r).update(model_id="other")))]
        for index, (receipt, base, mutate) in enumerate(cases):
            with self.subTest(case=index, receipt=receipt):
                sample = deepcopy(base)
                mutate(sample)
                result = self.review(sample)
                self.assertEqual((result["status"], statuses(result)[receipt]), ("fail", "fail"))

    def test_missing_evidence_without_a_violation_stays_unknown(self):
        for receipt, field in (("endpoint", "state"), ("firewall", "egress"), ("policies", "role_policy"),
                               ("dns", "answers"), ("invocation", "aws_request_id"), ("invocation", "peer_ipv4")):
            with self.subTest(receipt=receipt, field=field):
                sample = deepcopy(self.report)
                del self.data(receipt, sample)[field]
                result = self.review(sample)
                self.assertEqual((result["status"], statuses(result)[receipt]), ("unknown", "unknown"))

    def test_violation_in_one_check_outranks_unsupported_evidence_in_another(self):
        sample = readdress("8.8.8.8", "1.1.1.1")
        self.data("firewall", sample)["egress"].append({"cidr": "0.0.0.0/0"})
        result = self.review(sample)
        self.assertEqual((result["status"], statuses(result)["firewall"], statuses(result)["endpoint"]),
                         ("fail", "fail", "unknown"))

    def test_operator_supplied_evidence_never_passes(self):
        variants = {"matching": self.report, "matching, other RFC 1918 addresses": readdress("172.16.0.1", "192.168.0.1"),
                    "public addresses": readdress("8.8.8.8", "1.1.1.1")}
        expected = {"matching": ("unknown", "pass"), "matching, other RFC 1918 addresses": ("unknown", "pass"),
                    "public addresses": ("unknown", "unknown")}
        for label, report in variants.items():
            with self.subTest(variant=label):
                result = self.review(dict(deepcopy(report), synthetic=False))
                self.assertEqual((result["status"], result["contract_status"]), expected[label])
                self.assertEqual(result["evidence_origin"], "operator_supplied_unverified")
        run = accept_cli(dict(self.report, synthetic=False))
        self.assertEqual(run.returncode, 2)
        failing = dict(deepcopy(self.report), synthetic=False)
        self.data("invocation", failing)["http_status"] = 403
        self.assertEqual(self.review(failing)["status"], "fail")


if __name__ == "__main__":
    unittest.main()
