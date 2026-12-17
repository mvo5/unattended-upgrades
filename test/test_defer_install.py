#!/usr/bin/python3

import hashlib
import importlib.machinery
import importlib.util
import itertools
import logging
import os
import shutil
import tempfile
import unittest
from threading import Event
from unittest.mock import MagicMock, patch

import apt

from test.test_base import TestBase, MockOptions
import unattended_upgrade

apt.apt_pkg.config.set("APT::Architecture", "amd64")

DEFERRED = "Defer-Install-To-Shutdown: yes"

FAKE_DPKG = r"""#!/usr/bin/python3
import os
import re
import sys

status = os.path.join(os.path.dirname(sys.argv[0]), "..", "..",
                      "var", "lib", "dpkg", "status")
if "--unpack" in sys.argv:
    with open(status) as fp:
        content = fp.read()
    for arg in sys.argv:
        m = re.match(r".*/([^/_]+)_([^/_]+)_all\.deb$", arg)
        if m and "Package: %s\n" % m.group(1) not in content:
            content += ("\nPackage: %s\nStatus: install ok installed\n"
                        "Architecture: all\nVersion: %s\n" % m.groups())
        elif m:
            content = re.sub(
                r"(Package: %s\n(?:[^\n]+\n)*?Version: )[^\n]+"
                % re.escape(m.group(1)), r"\g<1>" + m.group(2), content)
    with open(status, "w") as fp:
        fp.write(content)
"""


class TestDeferInstallToShutdown(TestBase):
    """Upgrades marked Defer-Install-To-Shutdown are kept back by the
       normal runs and installed by the run of unattended-upgrade-shutdown
    """

    def setUp(self):
        TestBase.setUp(self)
        self.rootdir = self.make_fake_aptroot(
            template=os.path.join(self.testdir, "root.unused-deps"),
            fake_pkgs=[
                ("test-package", "1.0",
                 {"Depends": ["test-package-dependency"]}),
                ("test-package-dependency", "1.0", {}),
                ("test-package-other", "1.0", {}),
            ]
        )
        # dpkg that only updates the version in the status file
        fake_dpkg = os.path.join(self.rootdir, "usr", "bin", "dpkg")
        with open(fake_dpkg, "w") as fp:
            fp.write(FAKE_DPKG)
        # fake on_ac_power
        os.environ["PATH"] = (os.path.join(self.rootdir, "usr", "bin") + ":"
                              + os.environ["PATH"])
        self.apt_conf = os.path.join(self.rootdir, "etc", "apt", "apt.conf")
        with open(self.apt_conf, "w") as fp:
            fp.write("""
Unattended-Upgrade::Allowed-Origins {
    "Ubuntu:lucid-security";
};
Unattended-Upgrade::Skip-Updates-On-Metered-Connections "false";
""")
        self.log = os.path.join(
            self.rootdir, "var", "log", "unattended-upgrades",
            "unattended-upgrades.log")
        os.makedirs(os.path.dirname(self.log), exist_ok=True)
        with open(self.log, "w"):
            pass
        self.marker = os.path.join(
            self.rootdir, unattended_upgrade.DEFERRED_MARKER_FILE)
        self.record = os.path.join(self.rootdir,
                                   unattended_upgrade.DEFERRED_RECORD_FILE)
        self.tried = os.path.join(self.rootdir,
                                  unattended_upgrade.DEFERRED_TRIED_FILE)
        flag = os.path.join(self.rootdir, "var", "run", "reboot-required")
        for name, path in (("REBOOT_REQUIRED_FILE", flag),
                           ("REBOOT_REQUIRED_PKGS_FILE", flag + ".pkgs")):
            patcher = patch.object(unattended_upgrade, name, path)
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("UNATTENDED_UPGRADES_FORCE_INSTALL_ON_SHUTDOWN",
                       None)
        self.addCleanup(os.environ.pop,
                        "UNATTENDED_UPGRADES_FORCE_INSTALL_ON_SHUTDOWN",
                        None)
        # the dependency can only be upgraded on shutdown, test-package
        # needs it and test-package-other is independent
        self.set_archive([
            ("test-package", "2.0", "Depends: test-package-dependency "
                                    "(= 2.0)"),
            ("test-package-dependency", "2.0", DEFERRED),
            ("test-package-other", "2.0", "")])

    def set_archive(self, pkgs):
        """Replace the lucid-security packages with pkgs, a list of
           (name, version, extra fields), their debs are already
           downloaded"""
        lists = os.path.join(self.rootdir, "var", "lib", "apt", "lists")
        archives = os.path.join(self.rootdir, "var", "cache", "apt",
                                "archives")
        deb = os.path.join(archives, "test-package_2.0_all.deb")
        with open(os.path.join(lists, "archive.ubuntu.com_ubuntu_dists_"
                               "lucid-security_main_binary-amd64_Packages"),
                  "w") as fp:
            for name, ver, fields in pkgs:
                debname = "%s_%s_all.deb" % (name, ver)
                fp.write("Package: %s\nArchitecture: all\nVersion: %s\n"
                         % (name, ver))
                if fields:
                    fp.write(fields + "\n")
                fp.write("Filename: %s\nSize: %s\nSHA256: %s\n\n" % (
                    debname, os.path.getsize(deb),
                    hashlib.sha256(open(deb, "rb").read()).hexdigest()))
                if not os.path.exists(os.path.join(archives, debname)):
                    shutil.copy(deb, os.path.join(archives, debname))
        cachedir = os.path.dirname(archives)
        for f in os.listdir(cachedir):
            if f.endswith(".bin"):
                os.unlink(os.path.join(cachedir, f))
        # nothing can be downloaded, only the debs above are available
        with open(self.apt_conf, "a") as fp:
            fp.write('Acquire::http::Proxy "http://127.0.0.1:9";\n'
                     'Acquire::Retries "0";\n')

    def run_uu(self, minimal_steps=True, **kwargs):
        options = MockOptions()
        options.minimal_upgrade_steps = minimal_steps
        for k, v in kwargs.items():
            setattr(options, k, v)
        self.ret = unattended_upgrade.main(options, rootdir=self.rootdir)
        with open(self.log) as fp:
            return fp.read()

    def assert_deferred(self, log, upgraded):
        self.assertIn(upgraded + ": test-package-other\n", log)
        self.assertIn("Package test-package-dependency is kept back to be "
                      "upgraded on the next shutdown.", log)
        self.assertIn("Package test-package is kept back because a related "
                      "package is kept back", log)
        self.assertTrue(os.path.exists(self.marker))
        self.assertEqual(self.ret, 0)

    def test_deferred_greedy(self):
        self.assert_deferred(self.run_uu(), "Packages that were upgraded")

    def test_deferred_not_greedy(self):
        self.assert_deferred(self.run_uu(minimal_steps=False),
                             "Packages that will be upgraded")

    def test_new_deferred_package(self):
        # test-package now needs a package that is not installed yet, e.g.
        # an NVIDIA series change
        self.set_archive([
            ("test-package", "2.0", "Depends: test-package-new (= 2.0)"),
            ("test-package-new", "2.0", DEFERRED),
            ("test-package-dependency", "2.0", ""),
            ("test-package-other", "2.0", "")])
        for minimal_steps in (True, False):
            with self.subTest(minimal_steps=minimal_steps):
                log = self.run_uu(minimal_steps=minimal_steps)
                self.assertNotIn("test-package-new_2.0", log)
                self.assertIn("Package test-package-new is kept back to be "
                              "installed on the next shutdown.", log)
                self.assertIn("Package test-package is kept back because a "
                              "related package is kept back", log)
                self.assertTrue(os.path.exists(self.marker))
                self.assertEqual(self.ret, 0)
        os.environ["UNATTENDED_UPGRADES_FORCE_INSTALL_ON_SHUTDOWN"] = "1"
        log = self.run_uu()
        self.assertIn("Packages that were upgraded: test-package\n", log)
        self.assertFalse(os.path.exists(self.marker))
        self.assertEqual(self.ret, 0)

    def test_marker_on_early_return(self):
        archives = os.path.join(self.rootdir, "var", "cache", "apt",
                                "archives")
        for case in ("installed", "new"):
            if case == "new":
                self.set_archive([
                    ("test-package", "2.0",
                     "Depends: test-package-new (= 2.0)"),
                    ("test-package-new", "2.0", DEFERRED),
                    ("test-package-dependency", "2.0", ""),
                    ("test-package-other", "2.0", "")])
            with self.subTest(case=case, early="fetch failed"):
                # the other upgrade can not be downloaded
                deb = os.path.join(archives, "test-package-other_2.0_all.deb")
                os.rename(deb, deb + ".moved")
                self.run_uu(minimal_steps=False)
                os.rename(deb + ".moved", deb)
                self.assertEqual(self.ret, 1)
                self.assertTrue(os.path.exists(self.marker))
                os.unlink(self.marker)
            # the greedy run stops before checking the step that needs a
            # new package, so it only knows the installed ones
            steps = (False, True) if case == "installed" else (False,)
            for minimal_steps in steps:
                with self.subTest(case=case, early="stop requested",
                                  minimal_steps=minimal_steps):
                    # e.g. on battery once the run has started
                    with patch.object(unattended_upgrade, "should_stop",
                                      side_effect=itertools.chain(
                                          [False], itertools.repeat(True))):
                        self.run_uu(minimal_steps=minimal_steps)
                    self.assertEqual(self.ret, 1)
                    self.assertTrue(os.path.exists(self.marker))
                    os.unlink(self.marker)

    def test_install_on_shutdown_unchanged(self):
        # with InstallOnShutdown every upgrade is installed on shutdown
        # already, the field changes nothing
        with open(self.apt_conf, "a") as fp:
            fp.write('Unattended-Upgrade::InstallOnShutdown "true";\n')
        self.addCleanup(apt.apt_pkg.config.clear,
                        "Unattended-Upgrade::InstallOnShutdown")
        with patch.object(unattended_upgrade.UnattendedUpgradesCache,
                          "find_deferred_versions") as scan:
            log = self.run_uu()
            self.assertIn("Configured to install on shutdown", log)
            self.assertFalse(os.path.exists(self.marker))
            os.environ["UNATTENDED_UPGRADES_FORCE_INSTALL_ON_SHUTDOWN"] = "1"
            log = self.run_uu()
        scan.assert_not_called()
        self.assertIn("Packages that were upgraded: test-package "
                      "test-package-dependency test-package-other\n", log)
        self.assertFalse(os.path.exists(self.marker))

    def test_installed_on_shutdown(self):
        os.environ["UNATTENDED_UPGRADES_FORCE_INSTALL_ON_SHUTDOWN"] = "1"
        log = self.run_uu()
        self.assertIn("Packages that were upgraded: test-package "
                      "test-package-dependency test-package-other\n", log)
        self.assertNotIn("kept back", log)
        self.assertFalse(os.path.exists(self.marker))
        self.assertEqual(self.ret, 0)

    def test_reboot_requested(self):
        for _i in range(2):
            self.run_uu()
            with open(unattended_upgrade.REBOOT_REQUIRED_PKGS_FILE) as fp:
                self.assertEqual(fp.read(), "test-package-dependency\n")
        with open(self.record) as fp:
            self.assertEqual(fp.read(), "test-package-dependency all 2.0\n")
        # the shutdown run installs them, the next run drops the record
        os.environ["UNATTENDED_UPGRADES_FORCE_INSTALL_ON_SHUTDOWN"] = "1"
        self.run_uu()
        del os.environ["UNATTENDED_UPGRADES_FORCE_INSTALL_ON_SHUTDOWN"]
        self.run_uu()
        self.assertFalse(os.path.exists(self.record))
        self.assertFalse(os.path.exists(self.tried))

    def test_reboot_requested_for_new_package(self):
        self.set_archive([
            ("test-package", "2.0", "Depends: test-package-new (= 2.0)"),
            ("test-package-new", "2.0", DEFERRED),
            ("test-package-dependency", "2.0", ""),
            ("test-package-other", "2.0", "")])
        self.run_uu()
        with open(unattended_upgrade.REBOOT_REQUIRED_PKGS_FILE) as fp:
            self.assertEqual(fp.read(), "test-package-new\n")
        with open(self.record) as fp:
            self.assertEqual(fp.read(), "test-package-new all 2.0\n")

    def test_one_automatic_reboot_per_deferred_version(self):
        with open(self.apt_conf, "a") as fp:
            fp.write('Unattended-Upgrade::Automatic-Reboot "true";\n')
        self.addCleanup(apt.apt_pkg.config.clear,
                        "Unattended-Upgrade::Automatic-Reboot")

        def reboot():
            # /run is cleared, unattended-upgrade-shutdown does not run
            for path in (self.marker, unattended_upgrade.REBOOT_REQUIRED_FILE,
                         unattended_upgrade.REBOOT_REQUIRED_PKGS_FILE):
                if os.path.exists(path):
                    os.unlink(path)

        check_output = unattended_upgrade.subprocess.check_output

        def fake_shutdown(cmd, *args, **kwargs):
            if cmd[0] == "/sbin/shutdown":
                return b""
            return check_output(cmd, *args, **kwargs)

        with patch.object(unattended_upgrade.subprocess, "check_output",
                          side_effect=fake_shutdown) as call:
            def reboots():
                return [c for c in call.call_args_list
                        if c.args[0][0] == "/sbin/shutdown"]

            for day in range(3):
                log = self.run_uu()
                self.assertEqual(len(reboots()), 1, day)
                reboot()
            self.assertIn("not rebooting because the shutdown did not "
                          "install the deferred upgrades", log)
            # a shutdown run that stops before opening the cache
            os.environ["UNATTENDED_UPGRADES_FORCE_INSTALL_ON_SHUTDOWN"] = "1"
            with patch.object(unattended_upgrade.apt_pkg, "pkgsystem_lock",
                              side_effect=SystemError):
                self.run_uu()
            self.assertEqual(self.ret, 1)
            del os.environ["UNATTENDED_UPGRADES_FORCE_INSTALL_ON_SHUTDOWN"]
            self.run_uu()
            self.assertEqual(len(reboots()), 1)
            # another reboot request that does not list its packages
            os.unlink(unattended_upgrade.REBOOT_REQUIRED_PKGS_FILE)
            self.run_uu()
            self.assertEqual(len(reboots()), 2)
            reboot()
            # a newer deferred version
            self.set_archive([
                ("test-package", "2.0", "Depends: test-package-dependency "
                                        "(>= 2.0)"),
                ("test-package-dependency", "3.0", DEFERRED),
                ("test-package-other", "2.0", "")])
            self.run_uu()
            self.assertEqual(len(reboots()), 3)

    def test_downloaded_by_download_only(self):
        log = self.run_uu(minimal_steps=False, download_only=True)
        self.assertIn("pkgs that look like they should be upgraded: "
                      "test-package\ntest-package-dependency\n"
                      "test-package-other\n", log)
        self.assertEqual(self.ret, 0)

    def test_dry_run_leaves_marker_alone(self):
        log = self.run_uu(dry_run=True)
        self.assertIn("Packages that were upgraded: test-package-other\n",
                      log)
        self.assertFalse(os.path.exists(self.marker))
        self.assertFalse(os.path.exists(os.path.join(
            self.rootdir, "var", "run", "reboot-required")))

    def test_marker_removed_without_deferred_upgrades(self):
        self.set_archive([
            ("test-package", "2.0", ""),
            ("test-package-dependency", "2.0", ""),
            ("test-package-other", "2.0", "")])
        os.makedirs(os.path.dirname(self.marker), exist_ok=True)
        with open(self.marker, "w"):
            pass
        log = self.run_uu()
        self.assertIn("Packages that were upgraded: test-package "
                      "test-package-dependency test-package-other\n", log)
        self.assertFalse(os.path.exists(self.marker))

    def test_field_value_not_yes(self):
        self.set_archive([
            ("test-package", "2.0", ""),
            ("test-package-dependency", "2.0",
             "Defer-Install-To-Shutdown: no"),
            ("test-package-other", "2.0", "")])
        log = self.run_uu()
        self.assertIn("Packages that were upgraded: test-package "
                      "test-package-dependency test-package-other\n", log)
        self.assertFalse(os.path.exists(self.marker))

    def test_held_package_is_not_pending(self):
        status = os.path.join(self.rootdir, "var", "lib", "dpkg", "status")
        with open(status) as fp:
            content = fp.read()
        content = content.replace(
            "Package: test-package-dependency\nStatus: install ok installed",
            "Package: test-package-dependency\nStatus: hold ok installed")
        with open(status, "w") as fp:
            fp.write(content)
        log = self.run_uu()
        self.assertIn("Package test-package-dependency is marked to be held "
                      "back.", log)
        self.assertFalse(os.path.exists(self.marker))

    def test_not_allowed_origin_is_not_pending(self):
        with open(self.apt_conf, "w") as fp:
            fp.write('Unattended-Upgrade::Allowed-Origins { '
                     '"Ubuntu:lucid-updates"; };\n'
                     'Unattended-Upgrade::Skip-Updates-On-Metered-Connections '
                     '"false";\n'
                     'Acquire::http::Proxy "http://127.0.0.1:9";\n')
        self.run_uu()
        self.assertFalse(os.path.exists(self.marker))


class TestShutdownHelper(unittest.TestCase):
    """unattended-upgrade-shutdown installs the pending deferred upgrades
       even when InstallOnShutdown is off
    """

    def setUp(self):
        # the handlers left by the main() of other tests log to removed dirs
        handlers = logging.root.handlers
        logging.root.handlers = []
        self.addCleanup(setattr, logging.root, "handlers", handlers)
        path = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "unattended-upgrade-shutdown")
        loader = importlib.machinery.SourceFileLoader("uu_shutdown", path)
        spec = importlib.util.spec_from_loader("uu_shutdown", loader)
        self.uus = importlib.util.module_from_spec(spec)
        loader.exec_module(self.uus)
        self.tempdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tempdir)
        self.marker = os.path.join(self.tempdir, "marker")
        patcher = patch.object(self.uus, "DEFERRED_MARKER_FILE",
                               self.marker)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.uus.apt_pkg.config.set(
            "Unattended-Upgrade::InstallOnShutdown", "false")
        self.addCleanup(self.uus.apt_pkg.config.clear,
                        "Unattended-Upgrade::InstallOnShutdown")

    def helper(self):
        helper = object.__new__(self.uus.UnattendedUpgradesShutdown)
        helper.options = MagicMock(stop_only=False)
        helper.apt_pkg_reinit_done = True
        helper.on_shutdown_mode = None
        helper.deferred_skipped = False
        helper.stop_signal_received = Event()
        return helper

    def shutdown_mode(self, helper=None):
        helper = helper or self.helper()
        with patch.object(self.uus.subprocess, "Popen") as popen, \
                patch.object(self.uus, "log_msg"), \
                patch.object(self.uus, "log_progress"):
            popen.return_value.poll.return_value = None
            helper.try_iter_on_shutdown()
        return helper.on_shutdown_mode, popen

    def test_no_marker(self):
        mode, popen = self.shutdown_mode()
        self.assertFalse(mode)
        popen.assert_not_called()

    def test_marker(self):
        with open(self.marker, "w"):
            pass
        mode, popen = self.shutdown_mode()
        self.assertTrue(mode)
        popen.assert_called_once()
        self.assertEqual(popen.call_args.kwargs["env"][
            "UNATTENDED_UPGRADES_FORCE_INSTALL_ON_SHUTDOWN"], "1")

    def control(self, authorized=True):
        """The D-Bus object of a helper, polkit answers authorized"""
        helper = self.helper()
        control = self.uus.DeferredControl(helper)
        control.bus = MagicMock()

        def check(*args, **kwargs):
            reply_handler, error_handler = args[6:8]
            if authorized is None:
                error_handler(Exception("polkit is not running"))
            else:
                reply_handler((authorized, False, {}))
        control.bus.call_async.side_effect = check
        return helper, control

    def call(self, control, method):
        """Call a method of control, returns its error or None"""
        reply, error = MagicMock(), MagicMock()
        getattr(control, method)(":1.42", reply, error)
        if error.called:
            reply.assert_not_called()
            return error.call_args.args[0]
        reply.assert_called_once_with()
        return None

    def test_skip_and_enable(self):
        with open(self.marker, "w"):
            pass
        helper, control = self.control()
        self.assertEqual(control.GetStatus(),
                         {"pending": True, "skipped": False})
        self.assertIsNone(self.call(control, "Skip"))
        self.assertEqual(control.GetStatus(),
                         {"pending": True, "skipped": True})
        action = control.bus.call_async.call_args.args[5][1]
        self.assertEqual(action, "com.ubuntu.UnattendedUpgrade.Deferred.Skip")
        self.assertIsNone(self.call(control, "Enable"))
        self.assertFalse(helper.deferred_skipped)
        self.assertEqual(control.bus.call_async.call_args.args[5][1],
                         "com.ubuntu.UnattendedUpgrade.Deferred.Enable")
        # skipped, the marker does not start the shutdown run
        self.call(control, "Skip")
        mode, popen = self.shutdown_mode(helper)
        self.assertFalse(mode)
        popen.assert_not_called()
        # and the shutdown has started
        self.assertIsInstance(self.call(control, "Enable"), self.uus.Failed)
        self.assertTrue(helper.deferred_skipped)

    def test_enabled_again(self):
        with open(self.marker, "w"):
            pass
        helper, control = self.control()
        self.call(control, "Skip")
        self.call(control, "Enable")
        mode, popen = self.shutdown_mode(helper)
        self.assertTrue(mode)
        popen.assert_called_once()

    def test_skip_without_pending_upgrades(self):
        helper, control = self.control()
        self.assertIsNone(self.call(control, "Skip"))
        self.assertIsNone(self.call(control, "Enable"))
        control.bus.call_async.assert_not_called()
        self.assertEqual(control.GetStatus(),
                         {"pending": False, "skipped": False})

    def test_skip_with_install_on_shutdown(self):
        with open(self.marker, "w"):
            pass
        self.uus.apt_pkg.config.set(
            "Unattended-Upgrade::InstallOnShutdown", "true")
        helper, control = self.control()
        self.call(control, "Skip")
        mode, popen = self.shutdown_mode(helper)
        self.assertTrue(mode)
        popen.assert_called_once()

    def test_skip_not_authorized(self):
        with open(self.marker, "w"):
            pass
        for authorized in (False, None):
            with self.subTest(authorized=authorized):
                helper, control = self.control(authorized)
                error = self.call(control, "Skip")
                self.assertIsInstance(error, self.uus.AccessDenied)
                self.assertFalse(helper.deferred_skipped)

    def test_skip_after_shutdown_started(self):
        with open(self.marker, "w"):
            pass
        helper, control = self.control()
        self.shutdown_mode(helper)
        self.assertIsInstance(self.call(control, "Skip"), self.uus.Failed)
        self.assertFalse(helper.deferred_skipped)
        control.bus.call_async.assert_not_called()

    def test_restore_marker_at_boot(self):
        status = os.path.join(self.tempdir, "status")
        with open(status, "w") as fp:
            fp.write("Package: foo\nStatus: install ok installed\n"
                     "Architecture: all\nVersion: 1.0\n")
        old_status = self.uus.apt_pkg.config.find("Dir::State::status")
        self.uus.apt_pkg.config.set("Dir::State::status", status)
        self.addCleanup(self.uus.apt_pkg.config.set, "Dir::State::status",
                        old_status)
        marker = os.path.join(self.tempdir,
                              self.uus.DEFERRED_MARKER_FILE.lstrip("/"))
        record = os.path.join(self.tempdir,
                              self.uus.DEFERRED_RECORD_FILE.lstrip("/"))
        os.makedirs(os.path.dirname(record))
        with open(record, "w") as fp:
            fp.write("foo all 2.0\n")
        self.assertTrue(self.uus.restore_deferred_marker(self.tempdir))
        self.assertTrue(os.path.exists(marker))
        # installed: the record is stale
        os.unlink(marker)
        with open(record, "w") as fp:
            fp.write("foo all 1.0\n")
        self.assertFalse(self.uus.restore_deferred_marker(self.tempdir))
        self.assertFalse(os.path.exists(marker))
        self.assertFalse(os.path.exists(record))


if __name__ == "__main__":
    unittest.main()
