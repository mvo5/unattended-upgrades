#!/usr/bin/python3

import importlib.machinery
import importlib.util
import logging
import os
import signal
import time
import unittest
from threading import Event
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


class TestShutdownResult(unittest.TestCase):
    """the final message says if unattended-upgrades was stopped, the exit
       status stays 0
    """

    def setUp(self):
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "unattended-upgrade-shutdown")
        loader = importlib.machinery.SourceFileLoader("uu_shutdown", path)
        spec = importlib.util.spec_from_loader("uu_shutdown", loader)
        self.uus = importlib.util.module_from_spec(spec)
        loader.exec_module(self.uus)
        self.helper = object.__new__(self.uus.UnattendedUpgradesShutdown)
        self.messages = []
        patcher = patch.object(
            self.uus, "log_msg",
            side_effect=lambda msg, *args: self.messages.append(msg))
        patcher.start()
        self.addCleanup(patcher.stop)

    def assert_exit(self, func, stopped):
        with self.assertRaises(SystemExit) as cm:
            func()
        self.assertEqual(cm.exception.code, 0)
        self.assertEqual(self.messages, [
            "Unattended-upgrades stopped. There may be upgrades left to be "
            "installed in the next run." if stopped
            else "All upgrades installed"])

    def test_stopped_by_the_signal(self):
        # the stop signal was sent to unattended-upgrades, which then
        # released the lock
        self.helper.start_time = time.time()
        self.helper.max_delay = 60
        self.helper.stop_signal_received = Event()
        self.helper.stop_signal_received.set()
        self.helper.options = MagicMock(lock_file="/nonexistent")
        self.helper.lock_was_taken = True
        self.helper.signal_sent = True
        with patch.object(self.uus.apt_pkg, "get_lock", return_value=5):
            self.assert_exit(self.helper.iter, stopped=True)

    def run_on_shutdown(self, returncode):
        self.helper.apt_pkg_reinit_done = True
        self.helper.on_shutdown_mode = True
        self.helper.on_shutdown_mode_uu_proc = MagicMock(
            returncode=returncode, **{"poll.return_value": returncode})
        with patch.object(self.uus, "log_progress"):
            self.assert_exit(self.helper.try_iter_on_shutdown,
                             stopped=returncode != 0)

    def test_on_shutdown_success(self):
        self.run_on_shutdown(0)

    def test_on_shutdown_failure(self):
        self.run_on_shutdown(1)


if __name__ == "__main__":
    unittest.main()
