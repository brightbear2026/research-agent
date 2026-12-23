from __future__ import annotations

import unittest
from unittest.mock import Mock, call

from tools.browser_runtime import ChromiumLaunchError, launch_chromium


class LaunchTests(unittest.TestCase):
    def test_uses_headless_shell_when_available(self):
        playwright = Mock()
        launch = playwright.chromium.launch
        self.assertIs(launch_chromium(playwright), launch.return_value)
        launch.assert_called_once_with(headless=True)

    def test_falls_back_to_real_full_browser(self):
        playwright = Mock()
        browser = object()
        playwright.chromium.launch.side_effect = [RuntimeError("Executable doesn't exist"), browser]
        self.assertIs(launch_chromium(playwright), browser)
        self.assertEqual(playwright.chromium.launch.call_args_list, [
            call(headless=True), call(headless=True, channel="chromium"),
        ])

    def error(self, first, second):
        playwright = Mock()
        playwright.chromium.launch.side_effect = [RuntimeError(first), RuntimeError(second)]
        with self.assertRaises(ChromiumLaunchError) as caught:
            launch_chromium(playwright)
        return str(caught.exception)

    def test_mac_denial_survives_long_arguments_and_fallback_crash(self):
        message = self.error(
            "TargetClosedError\n<launching> " + "args " * 1000 +
            "\n[pid=12][err] FATAL: bootstrap_check_in org.chromium.Chromium."
            "MachPortRendezvousServer.12: Permission denied (1100)\n",
            "TargetClosedError\n[pid=13] <process did exit: exitCode=null, signal=SIGABRT>",
        )
        for key in ("bootstrap_check_in", "1100", "SIGABRT", "tests browser"):
            self.assertIn(key, message)
        self.assertNotIn("playwright install", message)
        self.assertNotIn("<launching>", message)

    def test_missing_binaries_are_installation_errors(self):
        message = self.error("Executable doesn't exist at /shell", "Executable doesn't exist at /chrome")
        self.assertIn("playwright install chromium", message)
        self.assertNotIn("MachPort", message)

    def test_other_crashes_do_not_trigger_install_or_mac_advice(self):
        message = self.error("Executable doesn't exist", "launch crashed\n[err] Permission denied (other)")
        self.assertNotIn("playwright install", message)
        self.assertNotIn("MachPort", message)
        self.assertIn("Permission denied (other)", message)
