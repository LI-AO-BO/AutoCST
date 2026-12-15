"""Controller profiles are isolated from the host and work without a private-byte counter."""
import json
import os
import subprocess
import unittest
from unittest.mock import patch

from integration import controller_memory as controller


class ControllerMemoryTests(unittest.TestCase):
    def compare(self, amounts):
        def response(cmd, **kwargs):
            value = next(amounts)
            self.assertEqual(cmd[-1], "--probe")
            self.assertTrue(kwargs["check"])
            self.assertNotIn("shell", kwargs)
            payload = {"after": {"private_bytes": value}}
            return subprocess.CompletedProcess(cmd, 0, json.dumps(payload).encode())
        with patch.dict(os.environ, {controller.KEY: "7"}):
            with patch.object(controller.subprocess, "run", side_effect=response) as run:
                result = controller.compare()
                self.assertEqual(os.environ[controller.KEY], "7")
                self.assertEqual([r.kwargs["env"][controller.KEY] for r in run.call_args_list], ["7", "1"])
        self.assertTrue(result["inherited_hint_present"])
        return result["private_delta_mib"]

    def test_difference_keeps_sign(self):
        self.assertEqual(self.compare(iter([2**21, 2**20])), 1.)
        self.assertEqual(self.compare(iter([2**20, 2**21])), -1.)

    def test_unavailable_value(self):
        self.assertIsNone(self.compare(iter([None, 2**21])))
