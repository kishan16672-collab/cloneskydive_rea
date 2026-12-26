import os
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from deskagent.config import load_config


CONFIG_YAML = """
provider: openai_compat
model: ${TEST_MODEL_NAME}
providers:
  openai_compat:
    base_url: https://example.com/v1
    api_key_env: TEST_DESKAGENT_KEY
capture:
  fps: 3.0
  scale: 0.4
safety:
  confirm_before_action: true
"""


class ConfigTests(unittest.TestCase):
    def test_env_expansion_and_selection(self) -> None:
        os.environ["TEST_MODEL_NAME"] = "vision-model-x"
        os.environ["TEST_DESKAGENT_KEY"] = "dummy-key"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text(CONFIG_YAML, encoding="utf-8")
            cfg = load_config(path, load_env=False)
        self.assertEqual(cfg.provider, "openai_compat")
        self.assertEqual(cfg.provider_config().model, "vision-model-x")
        self.assertEqual(cfg.api_key(), "dummy-key")
        self.assertEqual(cfg.capture.fps, 3.0)
        self.assertTrue(cfg.safety.confirm_before_action)

    def test_debug_write_requires_master_switch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("debug:\n  enabled: false\n  save_frames: true\n", encoding="utf-8")
            with self.assertRaises(ValidationError):
                load_config(path, load_env=False)


if __name__ == "__main__":
    unittest.main()
