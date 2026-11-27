"""Unit tests for the model registry and the CLI. They don't need the weights or a GPU.

    uv run python -m unittest discover -s tests -v
"""

import io
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from bina import cli, models


class RegistryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.reg = models.load()

    def test_has_fast_and_smart_profiles(self) -> None:
        self.assertIn("fast", self.reg.models)
        self.assertIn("smart", self.reg.models)

    def test_ports_are_unique(self) -> None:
        ports = [m.port for m in self.reg.models.values()]
        self.assertEqual(len(ports), len(set(ports)))

    def test_server_command_carries_profile_settings(self) -> None:
        m = self.reg.get("smart")
        cmd = self.reg.server_command("smart")
        self.assertEqual(cmd[cmd.index("--port") + 1], str(m.port))
        self.assertEqual(cmd[cmd.index("-c") + 1], str(m.ctx))
        self.assertEqual(cmd[cmd.index("--n-cpu-moe") + 1], str(m.n_cpu_moe))
        self.assertEqual(cmd[cmd.index("--host") + 1], "127.0.0.1")  # never listen on the network by default

    def test_unknown_profile_raises_a_catchable_error(self) -> None:
        with self.assertRaises(models.UnknownProfile):  # not SystemExit: the core server must survive it
            self.reg.get("no-such-model")

    def test_empty_ai_home_env_falls_back_to_config(self) -> None:
        with patch.dict(os.environ, {"BINA_AI_HOME": ""}):
            reg = models.load()
        self.assertTrue(str(reg.get("fast").path).startswith("D:"))

    def test_ai_home_can_be_overridden(self) -> None:
        with patch.dict(os.environ, {"BINA_AI_HOME": "X:/elsewhere"}):
            reg = models.load()
        self.assertTrue(str(reg.get("fast").path).startswith("X:"))
        self.assertTrue(str(reg.tool("llama-server")).startswith("X:"))


class CliTest(unittest.TestCase):
    def run_cli(self, *argv: str) -> str:
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli.main(list(argv))
        return buf.getvalue()

    def test_serve_dry_run_is_ours_and_extra_flags_pass_through(self) -> None:
        out = self.run_cli("serve", "fast", "--dry-run", "--", "-fa", "on")
        self.assertNotIn("--dry-run", out)
        self.assertNotIn(" -- ", out)
        self.assertTrue(out.strip().endswith("-fa on"))

    def test_unknown_profile_exits_cleanly_from_the_cli(self) -> None:
        with redirect_stdout(io.StringIO()), patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit):
                cli.main(["serve", "nope", "--dry-run"])

    def test_models_rejects_unknown_flags(self) -> None:
        with redirect_stdout(io.StringIO()), patch("sys.stderr", io.StringIO()):
            with self.assertRaises(SystemExit):
                cli.main(["models", "--bogus"])


if __name__ == "__main__":
    unittest.main()
