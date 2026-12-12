#!/usr/bin/python3

import importlib.machinery
import importlib.util
import logging
import os
import signal
import unittest
from unittest.mock import MagicMock, patch

import unattended_upgrade


class TestStopSignalLog(unittest.TestCase):
    """unattended-upgrade-shutdown sends SIGTERM again on every iteration
       until the run ends, only the first one is logged
    """

    def test_logged_once(self):
        self.addCleanup(
            setattr, unattended_upgrade, "SIGNAL_STOP_REQUEST", False)
        unattended_upgrade.SIGNAL_STOP_REQUEST = False
        with self.assertLogs(level=logging.WARNING) as logs:
            for i in range(3):
                unattended_upgrade.signal_handler(signal.SIGTERM, None)
        self.assertEqual(logs.output, [
            "WARNING:root:Signal %d received, will stop" % signal.SIGTERM])
        self.assertTrue(unattended_upgrade.SIGNAL_STOP_REQUEST)


class TestShutdownIterations(unittest.TestCase):
    """PrepareForShutdown() and the stop signal both start the iterations,
       the periodic timer must be added only once
    """

    def setUp(self):
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "unattended-upgrade-shutdown")
        loader = importlib.machinery.SourceFileLoader("uu_shutdown", path)
        spec = importlib.util.spec_from_loader("uu_shutdown", loader)
        self.uus = importlib.util.module_from_spec(spec)
        loader.exec_module(self.uus)

    def test_one_periodic_timer(self):
        helper = object.__new__(self.uus.UnattendedUpgradesShutdown)
        helper.iter_timer_set = False
        helper.wait_period = 3
        glib = MagicMock()
        with patch.object(self.uus, "GLib", glib, create=True):
            # PrepareForShutdown(), then SIGTERM and SIGHUP
            for i in range(3):
                helper.start_iterations()
        delays = [c.args[0] for c in glib.timeout_add.call_args_list]
        # one periodic timer, and an immediate iteration on every call
        self.assertEqual(delays.count(3000), 1)
        self.assertEqual(delays.count(0), 3)


if __name__ == "__main__":
    unittest.main()
