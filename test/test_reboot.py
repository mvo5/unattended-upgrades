#!/usr/bin/python3

import datetime
import logging
import os
import unittest
import subprocess
from unittest.mock import patch

import apt_pkg

import unattended_upgrade
from test.test_base import TestBase


class RebootTestCase(TestBase):

    def setUp(self):
        TestBase.setUp(self)
        # create reboot required file
        REBOOT_REQUIRED_FILE = os.path.join(self.tempdir, "reboot-required")
        with open(REBOOT_REQUIRED_FILE, "w"):
            pass
        self.reboot_required_file = unattended_upgrade.REBOOT_REQUIRED_FILE
        unattended_upgrade.REBOOT_REQUIRED_FILE = REBOOT_REQUIRED_FILE
        # enable automatic-reboot
        apt_pkg.config.set("Unattended-Upgrade::Automatic-Reboot", "1")
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-WithUsers", "1")

    def tearDown(self):
        unattended_upgrade.REBOOT_REQUIRED_FILE = self.reboot_required_file

    @patch("subprocess.check_output")
    def test_no_reboot_done_because_no_stamp(self, mock_call):
        unattended_upgrade.REBOOT_REQUIRED_FILE = "/no/such/file/or/directory"
        unattended_upgrade.reboot_if_requested_and_needed()
        self.assertEqual(mock_call.called, False)

    @patch("subprocess.check_output", return_value="")
    @patch("unattended_upgrade.logged_in_users", return_value=(set(), set()))
    def test_no_reboot_for_tried_deferred_upgrades(self, mock_users,
                                                   mock_call):
        def write(path, content):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fp:
                fp.write(content)
        record = os.path.join(self.tempdir,
                              unattended_upgrade.DEFERRED_RECORD_FILE)
        tried = os.path.join(self.tempdir,
                             unattended_upgrade.DEFERRED_TRIED_FILE)
        pkgs = os.path.join(self.tempdir, "reboot-required.pkgs")
        patcher = patch.object(unattended_upgrade,
                               "REBOOT_REQUIRED_PKGS_FILE", pkgs)
        patcher.start()
        self.addCleanup(patcher.stop)
        write(record, "foo amd64 2.0\n")
        write(tried, "foo amd64 2.0\n")
        write(pkgs, "foo\n")
        unattended_upgrade.reboot_if_requested_and_needed(self.tempdir)
        self.assertFalse(mock_call.called)
        # another package needs the reboot
        write(pkgs, "foo\nlinux-image-6.0.0-1-generic\n")
        unattended_upgrade.reboot_if_requested_and_needed(self.tempdir)
        self.assertTrue(mock_call.called)
        # a newer deferred version was not tried yet
        mock_call.reset_mock()
        write(pkgs, "foo\n")
        write(record, "foo amd64 3.0\n")
        unattended_upgrade.reboot_if_requested_and_needed(self.tempdir)
        self.assertTrue(mock_call.called)

    @patch("subprocess.check_output")
    def test_no_reboot_while_shutting_down(self, mock_call):
        with patch.dict(os.environ,
                        {"UNATTENDED_UPGRADES_FORCE_INSTALL_ON_SHUTDOWN": "1"}):
            unattended_upgrade.reboot_if_requested_and_needed()
            self.assertFalse(mock_call.called)
            # unchanged with InstallOnShutdown
            apt_pkg.config.set("Unattended-Upgrade::InstallOnShutdown", "1")
            self.addCleanup(apt_pkg.config.clear,
                            "Unattended-Upgrade::InstallOnShutdown")
            unattended_upgrade.reboot_if_requested_and_needed()
            self.assertTrue(mock_call.called)

    @patch("subprocess.check_output")
    def test_no_reboot_done_because_no_option(self, mock_call):
        apt_pkg.config.set("Unattended-Upgrade::Automatic-Reboot", "0")
        unattended_upgrade.reboot_if_requested_and_needed()
        self.assertEqual(mock_call.called, False)

    @patch("subprocess.check_output", return_value="some shutdown msg")
    @patch("unattended_upgrade.logged_in_users", return_value=(set(), set()))
    def test_reboot_now(self, mock_user, mock_call):
        apt_pkg.config.set("Unattended-Upgrade::Automatic-Reboot-Time", "now")
        unattended_upgrade.reboot_if_requested_and_needed()
        mock_call.assert_called_with(["/sbin/shutdown", "-r", "now"],
                                     stderr=subprocess.STDOUT)

    @patch("subprocess.check_output", return_value="some shutdown msg")
    @patch("unattended_upgrade.logged_in_users", return_value=(set(), set()))
    def test_reboot_time(self, mock_users, mock_call):
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-Time", "03:00")
        unattended_upgrade.reboot_if_requested_and_needed()
        mock_call.assert_called_with(["/sbin/shutdown", "-r", "03:00"],
                                     stderr=subprocess.STDOUT)

    @patch("subprocess.check_output", return_value="some shutdown msg")
    @patch("unattended_upgrade.logged_in_users", return_value=(set(), set()))
    def test_reboot_withoutusers(self, mock_users, mock_call):
        """Ensure that a reboot happens when no users are logged in"""
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-WithUsers", "0")
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-Time", "04:00")
        # some pgm that allways output nothing
        unattended_upgrade.reboot_if_requested_and_needed()
        mock_call.assert_called_with(["/sbin/shutdown", "-r", "04:00"],
                                     stderr=subprocess.STDOUT)

    @patch("subprocess.check_output")
    @patch("unattended_upgrade.logged_in_users", return_value=({'user'}, set()))
    def test_reboot_withusers(self, mock_users, mock_call):
        """Ensure that a reboot does not happen if a user is logged in"""
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-WithUsers", "0")
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-WithSystemUsers", "1")
        # some pgm that allways output a word
        unattended_upgrade.reboot_if_requested_and_needed()
        self.assertEqual(
            mock_call.called, False,
            "Called '%s' when nothing should have "
            "happen" % mock_call.call_args_list)

    @patch("subprocess.check_output")
    @patch("unattended_upgrade.logged_in_users",
           return_value=({'sysuser'}, {'sysuser'}))
    def test_reboot_withsysusers(self, mock_users, mock_call):
        """Ensure that a reboot does not happen if a system user is logged in"""
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-WithUsers", "0")
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-WithSystemUsers", "0")
        # some pgm that allways output a word
        unattended_upgrade.reboot_if_requested_and_needed()
        self.assertEqual(
            mock_call.called, False,
            "Called '%s' when nothing should have "
            "happen" % mock_call.call_args_list)

    @patch("subprocess.check_output", return_value="some shutdown msg")
    @patch("unattended_upgrade.logged_in_users",
           return_value=({'sysuser'}, {'sysuser'}))
    def test_reboot_withonlysysusers(self, mock_users, mock_call):
        """Ensure that a reboot happens when only system users are logged in"""
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-WithUsers", "0")
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-WithSystemUsers", "1")
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-Time", "05:00")
        # some pgm that allways output nothing
        unattended_upgrade.reboot_if_requested_and_needed()
        mock_call.assert_called_with(["/sbin/shutdown", "-r", "05:00"],
                                     stderr=subprocess.STDOUT)

    @patch("subprocess.check_output")
    @patch("unattended_upgrade.logged_in_users",
           return_value=({'sysuser', 'user'}, {'sysuser'}))
    def test_reboot_withallusers(self, mock_users, mock_call):
        """Ensure that a reboot does not happen if a user is logged in"""
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-WithUsers", "0")
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-WithSystemUsers", "1")
        # some pgm that allways output a word
        unattended_upgrade.reboot_if_requested_and_needed()
        self.assertEqual(
            mock_call.called, False,
            "Called '%s' when nothing should have "
            "happen" % mock_call.call_args_list)

    @patch("subprocess.check_output")
    @patch("unattended_upgrade.logged_in_users",
           return_value=({'greeter', 'user'}, {'greeter'}))
    def test_reboot_greeter(self, mock_users, mock_call):
        """Ensure that a reboot does not happen if a user is logged in"""
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-WithUsers", "0")
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-WithSystemUsers", "0")
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-IgnoredUsers",
            "greeter,greeter2")
        # some pgm that allways output a word
        unattended_upgrade.reboot_if_requested_and_needed()
        self.assertEqual(
            mock_call.called, False,
            "Called '%s' when nothing should have "
            "happen" % mock_call.call_args_list)

    @patch("subprocess.check_output", return_value="some shutdown msg")
    @patch("unattended_upgrade.logged_in_users",
           return_value=({'greeter'}, {'greeter'}))
    def test_reboot_withonlysysusers_noblock(self, mock_users, mock_call):
        """Ensure that a reboot happens when only system users are logged in"""
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-WithUsers", "0")
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-WithSystemUsers", "0")
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-IgnoredUsers",
            "greeter,greeter2")
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-Time", "06:00")
        # some pgm that allways output nothing
        unattended_upgrade.reboot_if_requested_and_needed()
        mock_call.assert_called_with(["/sbin/shutdown", "-r", "06:00"],
                                     stderr=subprocess.STDOUT)

    @patch("subprocess.call")
    def test_logged_in_users(self, mock_call):
        # some pgm that allways output a word
        unattended_upgrade.USERS = ["/bin/date", "+%Y %Y %Y"]
        allusers, sysusers = unattended_upgrade.logged_in_users()
        today = datetime.date.today()
        self.assertEqual(allusers, set([today.strftime("%Y")]))


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    unittest.main()
