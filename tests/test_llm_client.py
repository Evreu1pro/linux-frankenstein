"""Offline tests for the Nebius Token Factory LLM client (stdlib only).

No network, no real key: live paths are exercised with a mocked urlopen,
and the real live check is skipped by design (see LiveNotConfigured).
Run:  python3 -m unittest discover -s tests -v
"""

import io
import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from frankenstein.llm_client import (  # noqa: E402
    LLMClient,
    LiveNotConfigured,
    LiveRequestError,
    SpecParseError,
    validate_spec,
)

FAKE_KEY = "test-key-not-a-real-secret-0123456789"


def schema_required_fields():
    schema = json.loads((ROOT / "schema" / "spec.schema.json").read_text())
    return schema


class MockModeTest(unittest.TestCase):
    def test_mock_returns_valid_deterministic_spec(self):
        client = LLMClient()  # mock is the default
        spec1 = client.plan_spec("old mini PC, 2 GB RAM", "home server")
        spec2 = client.plan_spec("old mini PC, 2 GB RAM", "home server")
        self.assertEqual(spec1, spec2)  # deterministic
        self.assertEqual(validate_spec(spec1), spec1)
        # Cross-check top-level shape against the JSON Schema file.
        schema = schema_required_fields()
        self.assertEqual(set(spec1), set(schema["required"]))
        self.assertEqual(spec1["schema_version"], 1)
        self.assertEqual(spec1["goal"]["summary"], "home server")
        self.assertEqual(spec1["risk"]["write_target"], "none")

    def test_example_spec_is_valid(self):
        example = json.loads(
            (ROOT / "examples" / "spec.example.json").read_text())
        self.assertEqual(validate_spec(example), example)

    def test_invalid_spec_rejected(self):
        spec = LLMClient().plan_spec("dev", "goal")
        spec["device"]["arch"] = "sparc"
        with self.assertRaises(SpecParseError):
            validate_spec(spec)
        spec = LLMClient().plan_spec("dev", "goal")
        del spec["risk"]
        with self.assertRaises(SpecParseError):
            validate_spec(spec)
        spec = LLMClient().plan_spec("dev", "goal")
        spec["device"]["ram_mb"] = True  # bool is not an int here
        with self.assertRaises(SpecParseError):
            validate_spec(spec)


class ReplayModeTest(unittest.TestCase):
    def test_replay_parses_fixture_like_live(self):
        spec = LLMClient(mode="replay").plan_spec("anything", "anything")
        example = json.loads(
            (ROOT / "examples" / "spec.example.json").read_text())
        self.assertEqual(spec, example)
        fixture = json.loads(
            (ROOT / "fixtures" / "replay_plan.json").read_text())
        content = fixture["choices"][0]["message"]["content"]
        self.assertEqual(json.loads(content), spec)


class LiveGuardTest(unittest.TestCase):
    def test_live_without_key_raises_live_not_configured(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            client = LLMClient(mode="live", live=True)
            with mock.patch("urllib.request.urlopen") as urlopen:
                with self.assertRaises(LiveNotConfigured):
                    client.plan_spec("dev", "goal")
                urlopen.assert_not_called()

    def test_live_mode_without_flag_never_calls_network(self):
        with mock.patch.dict(os.environ, {"NEBIUS_API_KEY": FAKE_KEY}):
            client = LLMClient(mode="live")  # live=True flag missing
            with mock.patch("urllib.request.urlopen") as urlopen:
                with self.assertRaises(LiveNotConfigured):
                    client.plan_spec("dev", "goal")
                urlopen.assert_not_called()

    def test_key_present_but_default_mode_stays_mock_offline(self):
        with mock.patch.dict(os.environ, {"NEBIUS_API_KEY": FAKE_KEY}):
            client = LLMClient()  # default mock even with a key set
            with mock.patch("urllib.request.urlopen") as urlopen:
                spec = client.plan_spec("dev", "goal")
                urlopen.assert_not_called()
            self.assertEqual(spec["schema_version"], 1)

    def test_key_never_in_repr_or_errors(self):
        with mock.patch.dict(os.environ, {"NEBIUS_API_KEY": FAKE_KEY}):
            client = LLMClient(mode="live", live=True)
            self.assertNotIn(FAKE_KEY, repr(client))
            self.assertIn("api_key_set=True", repr(client))
            http_error = urllib.error.HTTPError(
                url=client.base_url, code=401, msg="unauthorized",
                hdrs=None, fp=io.BytesIO(b"body-must-not-leak"))
            with mock.patch("urllib.request.urlopen",
                            side_effect=http_error):
                with self.assertRaises(LiveRequestError) as ctx:
                    client.plan_spec("dev", "goal")
            self.assertNotIn(FAKE_KEY, str(ctx.exception))
            self.assertNotIn("body-must-not-leak", str(ctx.exception))
            self.assertIn("401", str(ctx.exception))

    def test_live_success_path_with_mocked_transport(self):
        # Transport is mocked: proves request shape/parsing offline only.
        # The real provider check stays a manual live test with a real key.
        fixture = (ROOT / "fixtures" / "replay_plan.json").read_bytes()

        class FakeResponse(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.close()

        with mock.patch.dict(os.environ, {"NEBIUS_API_KEY": FAKE_KEY}):
            client = LLMClient(mode="live", live=True)
            with mock.patch("urllib.request.urlopen",
                            return_value=FakeResponse(fixture)) as urlopen:
                spec = client.plan_spec("mini PC", "home server")
            request = urlopen.call_args.args[0]
            self.assertTrue(request.full_url.endswith("/chat/completions"))
            self.assertIn("tokenfactory.nebius.com", request.full_url)
            self.assertEqual(request.get_header("Authorization"),
                             f"Bearer {FAKE_KEY}")
            self.assertNotIn(FAKE_KEY, json.dumps(spec))
        self.assertEqual(spec["schema_version"], 1)


if __name__ == "__main__":
    unittest.main()
