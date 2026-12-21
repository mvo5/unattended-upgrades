#!/usr/bin/python3
# -*- coding: utf-8 -*-
from email.parser import Parser
from io import StringIO
from unittest.mock import patch
import os
from textwrap import dedent
import unittest


import apt_pkg

import unattended_upgrade
from unattended_upgrade import (
    get_dpkg_log_content,
    LoggingDateTime,
    send_summary_mail,
    setup_apt_listchanges,
)
from test.test_base import TestBase, MockOptions


class ExtractDpkgLogTestCase(TestBase):

    def test_get_dpkg_log_content(self):
        logfile_dpkg = os.path.join(self.tempdir, "apt-term.log")
        # note that we intentionally not have a "Log ended:" here
        # because this may happen if something crashes power goes
        # down etc
        OLD_LOG = dedent("""\
            Log started: 2013-01-01  12:00:00
            old logfile text
        """)
        NEW_LOG = dedent("""\
            Log started: 2014-10-28  10:00:00
            random logfile_dpkg text
            Log ended: 2013-01-01  12:20:00

            Log started: 2014-10-28  12:21:00
            more random logfile_dpkg text
            Log ended: 2013-01-01  12:30:00
            """)
        with open(logfile_dpkg, "w") as fp:
            fp.write(OLD_LOG)
            fp.write("\n")
            fp.write(NEW_LOG)
        start_time = LoggingDateTime.from_string("2014-10-28  10:00:00")
        dpkg_log_content = get_dpkg_log_content(logfile_dpkg, start_time)
        self.assertEqual(dpkg_log_content, NEW_LOG)

    def test_get_dpkg_log_content_skips_progress(self):
        logfile_dpkg = os.path.join(self.tempdir, "apt-term.log")
        start_time = LoggingDateTime.from_string("2014-10-28  10:00:00")
        # dpkg translates the progress text, since dpkg 1.23 even in English
        for text in ("(Reading database ... ",
                     "(Reading database\u2026 ",
                     "(Lese Datenbank ... "):
            with self.subTest(text=text):
                # as apt writes it: each update starts with "\r"
                progress = "".join(
                    "\r%s%d%%" % (text, n) for n in range(0, 101, 5))
                with open(logfile_dpkg, "w", encoding="utf-8") as fp:
                    fp.write(
                        "Log started: 2014-10-28  10:00:00\n"
                        "Selecting previously unselected package foo.\n"
                        + text + progress + "\r" + text
                        + "42 files and directories currently installed.)\n"
                        "Preparing to unpack foo.deb ...\n"
                        "Log ended: 2014-10-28  10:01:00\n")
                with patch("gettext.dgettext", return_value=text):
                    dpkg_log_content = get_dpkg_log_content(
                        logfile_dpkg, start_time)
                self.assertEqual(dpkg_log_content, dedent("""\
                    Log started: 2014-10-28  10:00:00
                    Selecting previously unselected package foo.
                    Preparing to unpack foo.deb ...
                    Log ended: 2014-10-28  10:01:00
                    """))


# note this is not a unittest.TestCase as it needs to be parameterized
class CommonTestsForMailxAndSendmail(object):

    EXPECTED_MAIL_CONTENT_STRINGS = [
        "random logfile_dpkg text",
        "mem_log text",
    ]
    NOT_EXPECTED_MAIL_CONTENT_STRINGS = [
        "old logfile text",
    ]

    def common_setup(self):
        # monkey patch to make it testable
        unattended_upgrade.REBOOT_REQUIRED_FILE = os.path.join(
            self.tempdir, "reboot-required")
        unattended_upgrade.REBOOT_REQUIRED_PKGS_FILE = os.path.join(
            self.tempdir, "reboot-required.pkgs")
        unattended_upgrade.MAIL_BINARY = "./no-mailx-binary-here"
        unattended_upgrade.SENDMAIL_BINARY = "./no-sendmail-binary-here"
        # setup mail
        apt_pkg.config.set("Unattended-Upgrade::Mail", "root")
        apt_pkg.config.set("Unattended-Upgrade::MailReport", "on-change")
        apt_pkg.config.set("Unattended-Upgrade::LogDir", self.tempdir)

    def _return_mock_data(self, successful=True):
        """ return input tuple for send_summary_mail """
        pkgs = ["2vcard"]
        res = successful
        result_str = "Result String"
        pkgs_kept_back = unattended_upgrade.KeptPkgs(set)
        pkgs_kept_back["Debian wheezy-security"].add("linux-image")
        pkgs_removed = ["telnet"]
        pkgs_kept_installed = ["hello"]
        # include some unicode chars here for good measure
        mem_log = StringIO("""mem_log text üöä
Allowed origins are: ['o=Debian,n=wheezy', 'o=Debian,n=wheezy-updates',\
 'o=Debian,n=wheezy,l=Debian-Security', 'origin=Debian,archive=stable,label=\
Debian-Security']
""")
        dpkg_log_content = dedent("""\
        Log started: 2014-10-28  12:21:00
        random logfile_dpkg text
        Log ended: 2013-01-01  12:30:00
        """)
        return (pkgs, res, result_str, pkgs_kept_back, pkgs_removed,
                pkgs_kept_installed, mem_log, dpkg_log_content)

    def _verify_common_mail_content(self, mail_txt):
        for expected_string in self.EXPECTED_MAIL_CONTENT_STRINGS:
            self.assertTrue(expected_string in mail_txt)
        for not_expected_string in self.NOT_EXPECTED_MAIL_CONTENT_STRINGS:
            self.assertFalse(not_expected_string in mail_txt)
        self.assertEqual(mail_txt.count("Log started: "), 1)

    def test_summary_mail_reboot(self):
        with open(unattended_upgrade.REBOOT_REQUIRED_FILE, "w") as fp:
            fp.write("")
        send_summary_mail(*self._return_mock_data())
        # this is used for py2 compat for py3 only we can do
        # remove the "rb" and the subsequent '.decode("utf-8")'
        with open(os.path.join(self.tempdir, "mail.txt"), "rb") as fp:
            mail_txt = fp.read().decode("utf-8")
        self.assertTrue("[reboot required]" in mail_txt)
        self.assertIn(
            "Warning: A reboot is required to complete this upgrade, "
            "or a previous one.\n\n", mail_txt)
        self._verify_common_mail_content(mail_txt)
        self.assertTrue("Packages that were upgraded:\n 2vcard" in mail_txt)

    def test_summary_mail_reboot_packages(self):
        with open(unattended_upgrade.REBOOT_REQUIRED_FILE, "w") as fp:
            fp.write("")
        with open(unattended_upgrade.REBOOT_REQUIRED_PKGS_FILE, "w") as fp:
            fp.write("linux-image\n\n  linux-image  \n libc6\n")
        send_summary_mail(*self._return_mock_data())
        with open(os.path.join(self.tempdir, "mail.txt"), "rb") as fp:
            mail_txt = fp.read().decode("utf-8")
        self.assertIn(
            "Warning: A reboot is required to complete this upgrade, "
            "or a previous one.\n\n", mail_txt)
        self.assertIn(
            "The following packages require a reboot:\n"
            " linux-image libc6\n\n", mail_txt)
        self.assertEqual(mail_txt.count("linux-image"), 2)

    def test_summary_mail_reboot_plan(self):
        with open(unattended_upgrade.REBOOT_REQUIRED_FILE, "w") as fp:
            fp.write("")
        apt_pkg.config.set(
            "Unattended-Upgrade::Automatic-Reboot-Time", "02:00")
        self.addCleanup(apt_pkg.config.clear,
                        "Unattended-Upgrade::Automatic-Reboot-Time")
        for plan, line in [
                (None, None),
                ((True, set()), "Automatic reboot: scheduled for 02:00"),
                ((False, {"bob", "alice"}),
                 "Automatic reboot: skipped, logged in: alice, bob"),
                ((False, set()), "Automatic reboot: disabled")]:
            send_summary_mail(*self._return_mock_data(), "/", plan)
            with open(os.path.join(self.tempdir, "mail.txt"), "rb") as fp:
                mail_txt = fp.read().decode("utf-8")
            if line is None:
                self.assertNotIn("Automatic reboot:", mail_txt)
            else:
                self.assertIn(
                    "or a previous one.\n\n" + line + "\n\n", mail_txt)

    def _setup_reboot(self, mock_run, with_users):
        with open(unattended_upgrade.REBOOT_REQUIRED_FILE, "w") as fp:
            fp.write("")
        for key, value in [("Automatic-Reboot", "1"),
                           ("Automatic-Reboot-Time", "03:00"),
                           ("Automatic-Reboot-WithUsers", with_users)]:
            apt_pkg.config.set("Unattended-Upgrade::" + key, value)
            self.addCleanup(apt_pkg.config.clear,
                            "Unattended-Upgrade::" + key)
        mock_run.return_value = unattended_upgrade.UnattendedUpgradesResult(
            True, "All upgrades installed", ["2vcard"], update_stamp=True)
        kept = patch("unattended_upgrade.update_kept_pkgs_file")
        kept.start()
        self.addCleanup(kept.stop)

    def _main_with_reboot(self, mock_run, with_users):
        self._setup_reboot(mock_run, with_users)
        with patch("unattended_upgrade.write_stamp_file"):
            self.assertEqual(unattended_upgrade.main(MockOptions()), 0)
        with open(os.path.join(self.tempdir, "mail.txt"), "rb") as fp:
            return fp.read().decode("utf-8")

    @patch("unattended_upgrade.schedule_shutdown")
    @patch("unattended_upgrade.logged_in_users")
    @patch("unattended_upgrade.run")
    def test_main_mail_reboot_scheduled(self, mock_run, mock_users,
                                        mock_shutdown):
        mail_txt = self._main_with_reboot(mock_run, "1")
        self.assertIn("Automatic reboot: scheduled for 03:00", mail_txt)
        mock_shutdown.assert_called_once_with()
        mock_users.assert_not_called()

    @patch("unattended_upgrade.schedule_shutdown")
    @patch("unattended_upgrade.logged_in_users",
           return_value=({"user"}, set()))
    @patch("unattended_upgrade.run")
    def test_main_mail_reboot_skipped(self, mock_run, mock_users,
                                      mock_shutdown):
        mail_txt = self._main_with_reboot(mock_run, "0")
        self.assertIn("Automatic reboot: skipped, logged in: user", mail_txt)
        mock_shutdown.assert_not_called()
        # the mail and the reboot step use the same check
        mock_users.assert_called_once_with()

    @patch("unattended_upgrade.send_summary_mail")
    @patch("unattended_upgrade.schedule_shutdown")
    @patch("unattended_upgrade.logged_in_users",
           side_effect=UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad"))
    @patch("unattended_upgrade.run")
    def test_main_mail_reboot_users_error(self, mock_run, mock_users,
                                          mock_shutdown, mock_mail):
        """ a failing users check fails after the summary mail, as before """
        self._setup_reboot(mock_run, "0")
        with patch("unattended_upgrade.write_stamp_file") as mock_stamp:
            with self.assertRaises(UnicodeDecodeError):
                unattended_upgrade.main(MockOptions())
        mock_stamp.assert_called_once_with()
        self.assertEqual(mock_users.call_count, 2)
        mock_shutdown.assert_not_called()
        summary, error = mock_mail.call_args_list
        self.assertEqual(summary.args[2], "All upgrades installed")
        self.assertIsNone(summary.args[9])
        self.assertEqual(error.args[2], "An error occurred")

    def test_summary_mail_no_reboot(self):
        send_summary_mail(*self._return_mock_data())
        with open(os.path.join(self.tempdir, "mail.txt"), "rb") as fp:
            mail_txt = fp.read().decode("utf-8")
        self.assertFalse("[reboot required]" in mail_txt)
        self._verify_common_mail_content(mail_txt)
        self.assertTrue("Packages that were upgraded:\n 2vcard" in mail_txt)

    def test_summary_mail_only_on_error(self):
        # default is to always send mail, ensure this is correct
        # for both success and failure
        apt_pkg.config.set("Unattended-Upgrade::MailReport", "on-change")
        send_summary_mail(*self._return_mock_data(successful=True))
        with open(os.path.join(self.tempdir, "mail.txt"), "rb") as fp:
            self._verify_common_mail_content(fp.read().decode("utf-8"))
        os.remove(os.path.join(self.tempdir, "mail.txt"))
        # now with a simulated failure
        send_summary_mail(*self._return_mock_data(successful=False))
        with open(os.path.join(self.tempdir, "mail.txt"), "rb") as fp:
            self._verify_common_mail_content(fp.read().decode("utf-8"))
        os.remove(os.path.join(self.tempdir, "mail.txt"))
        # now test with "only-on-error"
        apt_pkg.config.set("Unattended-Upgrade::MailReport", "only-on-error")
        send_summary_mail(*self._return_mock_data(successful=True))
        self.assertFalse(
            os.path.exists(os.path.join(self.tempdir, "mail.txt")))
        send_summary_mail(*self._return_mock_data(successful=False))
        with open(os.path.join(self.tempdir, "mail.txt"), "rb") as fp:
            mail_txt = fp.read().decode("utf-8")
        self._verify_common_mail_content(mail_txt)
        self.assertTrue("Unattended upgrade result: Result String" in mail_txt)
        self.assertTrue(
            os.path.exists(os.path.join(self.tempdir, "mail.txt")))
        self.assertTrue(
            "Packages that attempted to upgrade:\n 2vcard" in mail_txt)

    def test_summary_mail_blacklisted(self):
        # Test that blacklisted packages are mentioned in the mail message.
        send_summary_mail(*self._return_mock_data())
        self.assertTrue(
            os.path.exists(os.path.join(self.tempdir, "mail.txt")))
        with open(os.path.join(self.tempdir, "mail.txt"), "rb") as fp:
            mail_txt = fp.read().decode("utf-8")
        self.assertTrue("[package on hold]" in mail_txt)
        self._verify_common_mail_content(mail_txt)
        self.assertTrue(
            "Packages with upgradable origin but kept back:\n"
            " Debian wheezy-security:\n  linux-image"
            in mail_txt)

    def test_summary_mail_blacklisted_only(self):
        # Test that when only blacklisted packages are available, they
        # are still mentioned in the mail message.
        pkgs, res, result_str, pkgs_kept_back, pkgs_removed, \
            pkgs_kept_installed, mem_log, logf_dpkg = self._return_mock_data(
                successful=True)
        pkgs = []
        send_summary_mail(pkgs, res, result_str, pkgs_kept_back, pkgs_removed,
                          pkgs_kept_installed, mem_log, logf_dpkg)
        self.assertTrue(
            os.path.exists(os.path.join(self.tempdir, "mail.txt")))
        with open(os.path.join(self.tempdir, "mail.txt"), "rb") as fp:
            mail_txt = fp.read().decode("utf-8")
        self.assertTrue("[package on hold]" in mail_txt)
        self._verify_common_mail_content(mail_txt)
        self.assertTrue(
            "Packages with upgradable origin but kept back:\n"
            " Debian wheezy-security:\n  linux-image"
            in mail_txt)
        self.assertFalse(
            "Packages that attempted to upgrade:\n 2vcard" in mail_txt)

    def test_apt_listchanges(self):
        # test with sendmail available
        unattended_upgrade.SENDMAIL_BINARY = "/bin/true"
        setup_apt_listchanges("./data/listchanges.conf.mail")
        self.assertEqual(os.environ["APT_LISTCHANGES_FRONTEND"], "mail")
        # test without sendmail
        unattended_upgrade.SENDMAIL_BINARY = "/bin/not-here-xxxxxxxxx"
        setup_apt_listchanges("./data/listchanges.conf.pager")
        self.assertEqual(os.environ["APT_LISTCHANGES_FRONTEND"], "none")

    def test_summary_mail_from_address(self):
        apt_pkg.config.set("Unattended-Upgrade::Sender", "rootolv")
        self.addCleanup(apt_pkg.config.set, "Unattended-Upgrade::Sender", "")
        send_summary_mail(*self._return_mock_data())
        with open(os.path.join(self.tempdir, "mail.txt"), "rb") as fp:
            mail_txt = fp.read().decode("utf-8")
        self.assertTrue(
            "From: rootolv" in mail_txt, "missing From: in %s" % mail_txt)

    def test_summary_mail_mailer_exits_early(self):
        # the mailer fails without reading the mail, which is bigger than
        # the pipe buffer
        for name in ("MAIL_BINARY", "SENDMAIL_BINARY"):
            if os.path.exists(getattr(unattended_upgrade, name)):
                patcher = patch.object(unattended_upgrade, name, "/bin/false")
                patcher.start()
                self.addCleanup(patcher.stop)
        (pkgs, res, result_str, pkgs_kept_back, pkgs_removed,
         pkgs_kept_installed, mem_log, _) = self._return_mock_data()
        with self.assertLogs(level="DEBUG") as logs:
            send_summary_mail(pkgs, res, result_str, pkgs_kept_back,
                              pkgs_removed, pkgs_kept_installed, mem_log,
                              "dpkg log line\n" * 100000)
        self.assertIn("DEBUG:root:mail returned: 1", logs.output)

    @patch("unattended_upgrade.run")
    def test_exception(self, mock_run):
        exception_string = "Test exception for email"
        mock_run.side_effect = Exception(exception_string)
        # run it
        options = MockOptions()
        exception_raised = False
        try:
            unattended_upgrade.main(options)
        except Exception as e:
            self.assertEqual(str(e), exception_string)
            exception_raised = True
        self.assertTrue(exception_raised)
        with open(os.path.join(self.tempdir, "mail.txt"), "rb") as fp:
            mail_txt = fp.read().decode("utf-8")
        self.assertTrue(exception_string in mail_txt)


class MailxTestCase(CommonTestsForMailxAndSendmail, TestBase):

    def setUp(self):
        TestBase.setUp(self)
        self.common_setup()
        unattended_upgrade.MAIL_BINARY = make_mock_mailx(self.tempdir)

    def _verify_common_mail_content(self, mail_txt):
        CommonTestsForMailxAndSendmail._verify_common_mail_content(
            self, mail_txt)
        # setting this header with mailx is not possible so ensure
        # we don't accidentally try
        self.assertFalse('text/plain; charset="utf-8"' in mail_txt)


def make_mock_sendmail(tmpdir):
    p = os.path.join(tmpdir, "mock-sendmail")
    with open(p, "w") as fp:
        fp.write("""#!/bin/sh
cat - -- > %s/mail.txt
    """ % tmpdir)
    os.chmod(p, 0o755)
    return p


def make_mock_mailx(tmpdir):
    p = os.path.join(tmpdir, "mock-mail")
    with open(p, "w") as fp:
        fp.write("""#!/bin/sh

echo "From: $2" > %(tmp)s/mail.txt
echo "Subject: $4" >> %(tmp)s/mail.txt
cat - -- >> %(tmp)s/mail.txt
        """ % {'tmp': tmpdir})
    os.chmod(p, 0o755)
    return p


class SendmailTestCase(CommonTestsForMailxAndSendmail, TestBase):

    def setUp(self):
        TestBase.setUp(self)
        self.common_setup()
        unattended_upgrade.SENDMAIL_BINARY = make_mock_sendmail(self.tempdir)

    def _verify_common_mail_content(self, mail_txt):
        CommonTestsForMailxAndSendmail._verify_common_mail_content(
            self, mail_txt)

        msg = Parser().parsestr(mail_txt)
        content_type = msg["Content-Type"]
        self.assertEqual(content_type, 'text/plain; charset="utf-8"')

    def test_mail_quoted_printable(self):
        """Regression test for debian bug #700178"""
        send_summary_mail(*self._return_mock_data())
        with open(os.path.join(self.tempdir, "mail.txt"), "rb") as fp:
            log_data = fp.read().decode("utf-8")
        needle = "Allowed origins are: ['o=3DDebian,n=3Dwheezy', "\
            "'o=3DDebian,n=3Dwheezy-updat=\n"\
            "es', 'o=3DDebian,n=3Dwheezy,l=3DDebian-Security', "\
            "'origin=3DDebian,archive=\n"\
            "=3Dstable,label=3DDebian-Security']"
        self.assertTrue(needle in log_data)


class KeptBackMailTestCase(TestBase):
    """ Unattended-Upgrade::MailReport and kept back packages, with run()
        mocked """

    def setUp(self):
        TestBase.setUp(self)
        self.rootdir = self.make_fake_aptroot(
            template=os.path.join(self.testdir, "root.untrusted"))
        self.mail_txt = os.path.join(self.tempdir, "mail.txt")
        self.mailed_file = os.path.join(
            self.rootdir, unattended_upgrade.KEPT_PACKAGES_MAILED_FILE)
        for name, value in (
                ("MAIL_BINARY", "./no-mailx-binary-here"),
                ("SENDMAIL_BINARY", make_mock_sendmail(self.tempdir))):
            patcher = patch.object(unattended_upgrade, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        # main() reads the configuration from the fake root
        self.addCleanup(apt_pkg.config.clear, "Unattended-Upgrade")

    def configure(self, mail_report="on-change"):
        with open(os.path.join(self.rootdir, "etc/apt/apt.conf"), "a") as fp:
            fp.write('Unattended-Upgrade::Mail "root";\n')
            fp.write('Unattended-Upgrade::MailReport "%s";\n' % mail_report)

    def run_with_result(self, res):
        """ run main() with the given result, return True if a mail was sent
        """
        if os.path.exists(self.mail_txt):
            os.remove(self.mail_txt)
        with patch("unattended_upgrade.run", return_value=res):
            unattended_upgrade.main(MockOptions(), rootdir=self.rootdir)
        return os.path.exists(self.mail_txt)

    def run_with_kept_pkgs(self, kept):
        """ run main() with nothing to upgrade and kept back the packages
            in the given name: version dict, return True if a mail was sent
        """
        kept_pkgs = unattended_upgrade.KeptPkgs(set)
        for pkg, version in kept.items():
            kept_pkgs["Debian trixie-security"].add(pkg)
            kept_pkgs.versions[pkg] = version
        res = unattended_upgrade.UnattendedUpgradesResult(
            True, "No packages found that can be upgraded unattended",
            pkgs=[], pkgs_kept_back=kept_pkgs)
        return self.run_with_result(res)

    def test_kept_pkgs_versions(self):
        self.mock_allowed_origins("origin=Ubuntu,archive=lucid-security")
        cache = unattended_upgrade.UnattendedUpgradesCache(
            rootdir=self.make_fake_aptroot(
                template=os.path.join(self.testdir, "root.rewind")))
        # nothing was upgraded, so every upgradable package is kept back
        kept_pkgs = cache.find_kept_packages(dry_run=False)
        self.assertEqual(
            kept_pkgs.versions_set(),
            {"test-package=2.0", "test2-package=2.0", "test3-package=2.0"})

    def test_kept_back_mail_on_change(self):
        self.configure("on-change")
        self.assertTrue(self.run_with_kept_pkgs({"linux-image-amd64": "1"}))
        self.assertTrue(self.run_with_kept_pkgs({"linux-image-amd64": "1"}))
        self.assertFalse(os.path.exists(self.mailed_file))

    def test_kept_back_mail_on_new_change(self):
        self.configure("on-new-change")
        self.assertTrue(self.run_with_kept_pkgs({"linux-image-amd64": "1"}))
        with open(self.mailed_file) as fp:
            self.assertEqual(fp.read(), "linux-image-amd64=1\n")
        # nothing new
        self.assertFalse(self.run_with_kept_pkgs({"linux-image-amd64": "1"}))
        # a new version of a package that is still kept back
        self.assertTrue(self.run_with_kept_pkgs({"linux-image-amd64": "2"}))
        # a new package
        self.assertTrue(self.run_with_kept_pkgs(
            {"linux-image-amd64": "2", "linux-headers-amd64": "2"}))
        # packages that are no longer kept back are forgotten
        self.assertFalse(self.run_with_kept_pkgs(
            {"linux-headers-amd64": "2"}))
        self.assertTrue(self.run_with_kept_pkgs({"linux-image-amd64": "2"}))
        self.assertFalse(self.run_with_kept_pkgs({}))
        self.assertFalse(os.path.exists(self.mailed_file))

    def test_kept_back_mail_on_new_change_after_failed_mail(self):
        self.configure("on-new-change")
        with patch.object(unattended_upgrade, "SENDMAIL_BINARY", "/bin/false"):
            self.run_with_kept_pkgs({"linux-image-amd64": "1"})
        self.assertFalse(os.path.exists(self.mailed_file))
        self.assertTrue(self.run_with_kept_pkgs({"linux-image-amd64": "1"}))

    def test_kept_back_mail_on_new_change_after_failed_run(self):
        self.configure("on-new-change")
        self.assertTrue(self.run_with_kept_pkgs({"linux-image-amd64": "1"}))
        # a failed run mails its error without the kept back packages
        self.assertTrue(self.run_with_result(
            unattended_upgrade.UnattendedUpgradesResult(
                False, "Lock could not be acquired")))
        with open(self.mailed_file) as fp:
            self.assertEqual(fp.read(), "linux-image-amd64=1\n")
        self.assertFalse(self.run_with_kept_pkgs({"linux-image-amd64": "1"}))

    def test_kept_back_mail_on_new_change_unusable_state_file(self):
        self.configure("on-new-change")
        # neither readable nor writable, even as root
        os.makedirs(self.mailed_file)
        self.assertTrue(self.run_with_kept_pkgs({"linux-image-amd64": "1"}))
        self.assertTrue(self.run_with_kept_pkgs({"linux-image-amd64": "1"}))

    def test_kept_back_mail_on_upgrade(self):
        self.configure("on-upgrade")
        self.assertFalse(self.run_with_kept_pkgs({"linux-image-amd64": "1"}))
        self.assertFalse(os.path.exists(self.mailed_file))


class SendmailAndMailxTestCase(SendmailTestCase):

    def setUp(self):
        SendmailTestCase.setUp(self)
        self.common_setup()
        unattended_upgrade.MAIL_BINARY = make_mock_mailx(self.tempdir)
        unattended_upgrade.SENDMAIL_BINARY = make_mock_sendmail(self.tempdir)


if __name__ == "__main__":
    # logging.basicConfig(level=logging.DEBUG)
    unittest.main()
