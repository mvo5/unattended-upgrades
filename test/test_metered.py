#!/usr/bin/python3

import logging
import sys
import types
import unittest

from unittest.mock import patch

from test.test_base import TestBase

import unattended_upgrade


class DBusException(Exception):

    def __init__(self, name):
        super().__init__(name + ": test error")
        self._name = name

    def get_dbus_name(self):
        return self._name


def make_fake_dbus(metered=None, error=None, calls=None):
    """ a dbus module that answers the Get of the NetworkManager "Metered"
        property with metered, or raises a DBusException named error
    """
    calls = [] if calls is None else calls

    class MethodCallMessage:
        def __init__(self, destination, path, interface, method):
            calls.append(("message", destination, path, interface, method))

        def append(self, *args, signature=None):
            calls.append(("append", args, signature))

        def set_auto_start(self, value):
            calls.append(("auto_start", value))

    class Bus:
        def send_message_with_reply_and_block(self, msg, timeout):
            calls.append(("timeout", timeout))
            if error:
                raise DBusException(error)
            return types.SimpleNamespace(get_args_list=lambda: [metered])

        def close(self):
            calls.append(("close",))

    def SystemBus(private=False):
        calls.append(("private", private))
        if error == "org.freedesktop.DBus.Error.FileNotFound":
            raise DBusException(error)
        return Bus()

    fake = types.ModuleType("dbus")
    fake.SystemBus = SystemBus
    fake.exceptions = types.SimpleNamespace(DBusException=DBusException)
    fake.lowlevel = types.ModuleType("dbus.lowlevel")
    fake.lowlevel.MethodCallMessage = MethodCallMessage
    return {"dbus": fake, "dbus.lowlevel": fake.lowlevel}


class TestMetered(TestBase):

    def setUp(self):
        TestBase.setUp(self)
        logged_msgs = patch.object(unattended_upgrade, "logged_msgs", set())
        logged_msgs.start()
        self.addCleanup(logged_msgs.stop)

    def test_metered_values(self):
        # NMMetered: 0 unknown, 1 yes, 2 no, 3 guess yes, 4 guess no
        for value, expected in [(0, False), (1, True), (2, False),
                                (3, True), (4, False)]:
            calls = []
            with patch.dict(sys.modules, make_fake_dbus(value, calls=calls)):
                self.assertEqual(
                    unattended_upgrade.is_metered_connection(), expected)
            self.assertIn(
                ("message", "org.freedesktop.NetworkManager",
                 "/org/freedesktop/NetworkManager",
                 "org.freedesktop.DBus.Properties", "Get"), calls)
            self.assertIn(
                ("append", ("org.freedesktop.NetworkManager", "Metered"),
                 "ss"), calls)
            # NetworkManager is not started if it is not running
            self.assertIn(("auto_start", False), calls)
            self.assertIn(("timeout", 2), calls)
            # the connection is not shared and does not stay open
            self.assertIn(("private", True), calls)
            self.assertEqual(calls[-1], ("close",))

    def test_metered_not_available(self):
        for error in ["org.freedesktop.DBus.Error.FileNotFound",
                      "org.freedesktop.DBus.Error.NameHasNoOwner",
                      "org.freedesktop.DBus.Error.ServiceUnknown"]:
            with patch.dict(sys.modules, make_fake_dbus(error=error)):
                with self.assertLogs(level=logging.DEBUG) as logs:
                    self.assertIsNone(
                        unattended_upgrade.is_metered_connection())
            self.assertTrue(logs.output[0].startswith("DEBUG:"), logs.output)
            self.assertIn(error, logs.output[0])

    def test_metered_error(self):
        error = "org.freedesktop.DBus.Error.AccessDenied"
        calls = []
        with patch.dict(sys.modules, make_fake_dbus(error=error, calls=calls)):
            with self.assertLogs(level=logging.INFO) as logs:
                self.assertIsNone(unattended_upgrade.is_metered_connection())
        self.assertTrue(logs.output[0].startswith("INFO:"), logs.output)
        self.assertEqual(calls[-1], ("close",))

    def test_metered_no_python3_dbus(self):
        with patch.dict(sys.modules, {"dbus": None}):
            self.assertIsNone(unattended_upgrade.is_metered_connection())


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    unittest.main()
