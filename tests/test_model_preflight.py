import unittest
from model_preflight import inspect

REGION = "ap-northeast-1"
MODEL = "amazon.titan-embed-text-v2:0"
TARGET = {"region": REGION, "model_id": MODEL}
ARN = f"arn:aws:bedrock:{REGION}::foundation-model/{MODEL}"
DIRECT = {"modelDetails": {"modelArn": ARN, "modelId": MODEL, "outputModalities":["EMBEDDING"],
                           "inferenceTypesSupported":["ON_DEMAND"],"responseStreamingSupported":False}}


class ModelContract(unittest.TestCase):
    def test_metadata_cannot_accept_runtime(self):
        out = inspect(TARGET, MODEL, "direct", False, "EMBEDDING", DIRECT)
        self.assertEqual(out["interpretation"], "candidate for workload probe")
        self.assertFalse(out["runtime_invocation_observed"])

    def test_text_or_streaming_requires_review(self):
        self.assertTrue(inspect(TARGET, MODEL, "direct", False, "TEXT", DIRECT)["reasons"])
        result = inspect(TARGET, MODEL, "direct", True, "EMBEDDING", DIRECT)
        self.assertTrue(any("permissions" in x for x in result["reasons"]))

    def test_profile_needs_a_separate_contract(self):
        profile = f"arn:aws:bedrock:{REGION}:123456789012:inference-profile/sample"
        data = {"inferenceProfileId":"sample", "inferenceProfileArn":profile,
                "models":[{"modelArn":ARN}], "status":"ACTIVE"}
        result = inspect(TARGET, "sample", "profile", False, "TEXT", data)
        self.assertEqual(result["destination_model_arns"], [ARN])
        self.assertTrue(result["reasons"])
        with self.assertRaises(ValueError):
            inspect(TARGET, "sample", "profile", False, "TEXT",
                    {**data, "inferenceProfileArn": profile.replace(REGION, "us-east-1")})
        with self.assertRaises(ValueError):
            inspect(TARGET, "sample", "profile", False, "TEXT", {**data, "models": [{"modelArn":"bad:foundation-model/test"}]})
        with self.assertRaises(ValueError):
            inspect(TARGET, "other", "profile", False, "TEXT", data)

    def test_incomplete_or_mismatched_metadata(self):
        for change in ({"modelArn": "wrong"}, {"outputModalities": "TEXT"}, {"modelId": "other"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                inspect(TARGET, MODEL, "direct", False, "TEXT", {"modelDetails": {**DIRECT["modelDetails"], **change}})
