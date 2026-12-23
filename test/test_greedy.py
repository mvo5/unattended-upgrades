#!/usr/bin/python3

import hashlib
import itertools
import os
import shutil
import unittest
from unittest.mock import patch

import apt

from test.test_base import TestBase, MockOptions
import unattended_upgrade

apt.apt_pkg.config.set("APT::Architecture", "amd64")


class TestGreedyMinimalSteps(TestBase):
    """The greedy minimal steps mode checks the upgrade candidates step
       by step in do_install() instead of up front, it must still report
       the ones that can not be upgraded like the non-greedy mode
    """

    def setUp(self):
        TestBase.setUp(self)
        self.rootdir = self.make_fake_aptroot(
            template=os.path.join(self.testdir, "root.unused-deps"),
            fake_pkgs=[
                ("test-package", "1.0",
                 {"Depends": ["test-package-dependency"]}),
                ("test-package-dependency", "1.0", {}),
            ]
        )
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
        self.kept_back = os.path.join(
            self.rootdir, unattended_upgrade.KEPT_PACKAGES_FILE)
        os.makedirs(os.path.dirname(self.kept_back), exist_ok=True)
        with open(self.kept_back, "w"):
            pass

    def hold_test_package(self):
        status = os.path.join(self.rootdir, "var", "lib", "dpkg", "status")
        with open(status) as fp:
            content = fp.read()
        content = content.replace(
            "Package: test-package\nStatus: install ok installed",
            "Package: test-package\nStatus: hold ok installed")
        with open(status, "w") as fp:
            fp.write(content)

    def edit_status(self, old, new):
        status = os.path.join(self.rootdir, "var", "lib", "dpkg", "status")
        with open(status) as fp:
            content = fp.read()
        self.assertIn(old, content)
        with open(status, "w") as fp:
            fp.write(content.replace(old, new))

    def install_on_shutdown(self):
        # main() resets the Unattended-Upgrade config tree from the rootdir
        with open(self.apt_conf, "a") as fp:
            fp.write('Unattended-Upgrade::InstallOnShutdown "true";\n')

    def set_archive(self, pkgs, suite="lucid-security"):
        """Replace the packages of suite with pkgs, a list of
           (name, version, depends), their debs are already downloaded"""
        lists = os.path.join(self.rootdir, "var", "lib", "apt", "lists")
        archives = os.path.join(self.rootdir, "var", "cache", "apt",
                                "archives")
        deb = os.path.join(archives, "test-package_2.0_all.deb")
        with open(os.path.join(lists, "archive.ubuntu.com_ubuntu_dists_"
                               "%s_main_binary-amd64_Packages" % suite),
                  "w") as fp:
            for name, ver, depends in pkgs:
                debname = "%s_%s_all.deb" % (name, ver)
                fp.write("Package: %s\nArchitecture: all\nVersion: %s\n"
                         % (name, ver))
                if depends:
                    fp.write("Depends: %s\n" % depends)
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
        return archives

    def run_greedy(self):
        options = MockOptions()
        options.minimal_upgrade_steps = True
        self.ret = unattended_upgrade.main(options, rootdir=self.rootdir)
        with open(self.log) as fp:
            return fp.read()

    def read_kept_back(self):
        with open(self.kept_back) as fp:
            return fp.read()

    def test_greedy_upgrade(self):
        log = self.run_greedy()
        self.assertIn("Packages that may be upgraded: test-package", log)
        self.assertIn("Packages that were upgraded: test-package", log)
        self.assertIn("All upgrades installed", log)

    def test_greedy_nothing_upgradable(self):
        # a candidate that turns out to be kept back must not be reported
        # as upgraded, the result is the same as in the non-greedy mode
        self.hold_test_package()
        log = self.run_greedy()
        self.assertNotIn("Packages that will be upgraded: test-package", log)
        self.assertNotIn("All upgrades installed", log)
        self.assertIn("No packages found that can be upgraded unattended "
                      "and no pending auto-removals", log)
        self.assertIn("Package test-package is marked to be held back.", log)
        self.assertIn("test-package", self.read_kept_back())

    def test_greedy_held_and_kept_back_candidates(self):
        # test-package is held and test-package-dependency can not be
        # upgraded without it: the held package is not a candidate, the
        # dependency is only found out in do_install()
        self.edit_status(
            "Package: test-package\nStatus: install ok installed\n"
            "Architecture: all\nVersion: 1.0\n"
            "Depends: test-package-dependency\n",
            "Package: test-package\nStatus: hold ok installed\n"
            "Architecture: all\nVersion: 1.0\n"
            "Depends: test-package-dependency (= 1.0)\n"
            "\nPackage: test-package-other\nStatus: install ok installed\n"
            "Architecture: all\nVersion: 1.0\n")
        self.set_archive([
            ("test-package", "2.0", "test-package-dependency (= 2.0)"),
            ("test-package-dependency", "2.0", ""),
            ("test-package-other", "2.0", "")])
        log = self.run_greedy()
        self.assertIn("Packages that may be upgraded: "
                      "test-package-dependency test-package-other\n", log)
        self.assertIn("Packages that were upgraded: test-package-other\n",
                      log)
        self.assertIn("INFO All upgrades installed\n", log)
        self.assertIn("Package test-package is marked to be held back.", log)
        self.assertIn("Package test-package-dependency is kept back", log)
        self.assertEqual(self.ret, 0)

    def test_greedy_blacklisted_candidate(self):
        with open(self.apt_conf, "a") as fp:
            fp.write('Unattended-Upgrade::Package-Blacklist '
                     '{ "test-package$"; };\n')
        self.set_archive([
            ("test-package", "2.0", ""),
            ("test-package-dependency", "2.0", "")])
        log = self.run_greedy()
        self.assertIn("Packages that may be upgraded: "
                      "test-package-dependency\n", log)
        self.assertIn("Packages that were upgraded: test-package-dependency\n",
                      log)
        self.assertIn("INFO All upgrades installed\n", log)
        self.assertIn("Package test-package is blacklisted.", log)
        self.assertEqual(self.ret, 0)

    def test_greedy_not_allowed_origin(self):
        # test-package only has an upgrade in lucid-updates, which is not
        # an allowed origin
        self.set_archive([("test-package-dependency", "2.0", "")])
        self.set_archive([("test-package", "2.0", "")], "lucid-updates")
        log = self.run_greedy()
        self.assertIn("Packages that may be upgraded: "
                      "test-package-dependency\n", log)
        self.assertIn("Packages that were upgraded: test-package-dependency\n",
                      log)
        self.assertNotIn("test-package", self.read_kept_back().split())
        self.assertEqual(self.ret, 0)

    def test_greedy_only_not_allowed_origin(self):
        self.set_archive([])
        self.set_archive([("test-package", "2.0", "")], "lucid-updates")
        log = self.run_greedy()
        self.assertNotIn("Packages that may be upgraded", log)
        self.assertIn("No packages found that can be upgraded unattended "
                      "and no pending auto-removals", log)
        self.assertFalse(os.path.exists(self.kept_back))
        self.assertEqual(self.ret, 0)

    def test_greedy_newer_version_in_not_allowed_origin(self):
        # the lower version of the allowed origin is still installed
        self.set_archive([("test-package", "1.5", "")])
        self.set_archive([("test-package", "2.0", "")], "lucid-updates")
        log = self.run_greedy()
        self.assertIn("Packages that may be upgraded: test-package\n", log)
        self.assertIn("Packages that were upgraded: test-package\n", log)
        self.assertEqual(self.ret, 0)

    def test_greedy_rebuild_with_the_installed_version(self):
        # apt upgrades to a rebuild that kept the version, so the version
        # string alone does not tell if there is an upgrade
        self.set_archive([("test-package", "1.0", "")])
        self.set_archive([("test-package", "2.0", "")], "lucid-updates")
        log = self.run_greedy()
        self.assertIn("Packages that may be upgraded: test-package\n", log)
        self.assertEqual(self.ret, 0)

    def test_greedy_allow_downgrade(self):
        self.edit_status("Package: test-package\nStatus: install ok installed"
                         "\nArchitecture: all\nVersion: 1.0\n",
                         "Package: test-package\nStatus: install ok installed"
                         "\nArchitecture: all\nVersion: 3.0\n")
        self.set_archive([("test-package", "2.0", "")])
        self.set_archive([], "lucid-updates")
        with open(self.apt_conf, "a") as fp:
            fp.write('Unattended-Upgrade::Allow-downgrade "true";\n')
        with open(os.path.join(self.rootdir, "etc", "apt", "preferences"),
                  "w") as fp:
            fp.write("Package: *\nPin: release a=lucid-security\n"
                     "Pin-Priority: 1001\n")
        log = self.run_greedy()
        self.assertIn("Packages that may be upgraded: test-package\n", log)
        self.assertIn("Packages that were upgraded: test-package\n", log)
        self.assertEqual(self.ret, 0)

    def test_greedy_interrupted(self):
        # a run that is stopped (signal, battery, metered connection) before
        # all the steps are done must not report the packages not reached
        # yet as kept back: the kept-back list and the stamp are left alone
        stamp = os.path.join(self.rootdir, "var", "lib", "apt", "periodic",
                             "unattended-upgrades-stamp")
        stamp_mtime = os.path.getmtime(stamp)
        stop = itertools.chain([False], itertools.repeat(True))
        with patch.object(unattended_upgrade, "should_stop",
                          side_effect=lambda: next(stop)):
            log = self.run_greedy()
        self.assertIn("Packages that may be upgraded: test-package", log)
        self.assertNotIn("Packages that were upgraded", log)
        self.assertIn("Upgrade was interrupted", log)
        self.assertNotIn("Package test-package is kept back", log)
        self.assertEqual(self.read_kept_back(), "")
        self.assertEqual(os.path.getmtime(stamp), stamp_mtime)

    def test_greedy_conffile_prompt_only(self):
        # the only candidate is held back by a conffile prompt, the result
        # is the same as in the non-greedy mode (see test_conffile.py)
        with patch.object(unattended_upgrade, "dpkg_conffile_prompt",
                          return_value=True), \
                patch.object(unattended_upgrade, "conffile_prompt",
                             return_value=True):
            log = self.run_greedy()
        self.assertEqual(self.ret, 1)
        self.assertIn("Package test-package has conffile prompt and needs "
                      "to be upgraded manually", log)
        self.assertNotIn("All upgrades installed", log)
        self.assertIn("No packages found that can be upgraded unattended "
                      "and no pending auto-removals", log)
        self.assertIn("test-package", self.read_kept_back())

    def test_greedy_install_on_shutdown(self):
        # the archives are downloaded now and installed on shutdown, there
        # is nothing to be greedy about
        self.install_on_shutdown()
        # the host apt config may disable conffile prompts via
        # DPkg::Options (e.g. --force-confold on the CI runners)
        with patch.object(unattended_upgrade, "dpkg_conffile_prompt",
                          return_value=True):
            log = self.run_greedy()
        self.assertNotIn("Packages that were upgraded", log)
        self.assertNotIn("All upgrades installed", log)
        self.assertIn("Configured to install on shutdown, so exiting now", log)
        # the archives were downloaded and checked before exiting
        self.assertIn("check_conffile_prompt(", log)
        self.assertIn("test-package_2.0_all.deb", log)

    def test_greedy_install_on_shutdown_nothing_upgradable(self):
        self.install_on_shutdown()
        self.hold_test_package()
        log = self.run_greedy()
        self.assertIn("No packages found that can be upgraded unattended "
                      "and no pending auto-removals", log)
        self.assertIn("test-package", self.read_kept_back())

    def test_greedy_conffile_prompt_keeps_shared_debs(self):
        # test-package has a conffile prompt and shares a new dependency
        # with test-package-dependency: the retried step must not remove
        # the deb that the later step still needs
        archives = self.set_archive([
            ("test-package", "2.0", "test-package-newdep"),
            ("test-package-dependency", "2.0", "test-package-newdep"),
            ("test-package-newdep", "1.0", "")])
        with patch.object(unattended_upgrade, "dpkg_conffile_prompt",
                          return_value=True), \
                patch.object(unattended_upgrade, "conffile_prompt",
                             side_effect=lambda deb: os.path.basename(
                                 deb).startswith("test-package_")), \
                patch.object(unattended_upgrade, "pkgname_from_deb",
                             side_effect=lambda deb: os.path.basename(
                                 deb).split("_")[0]):
            log = self.run_greedy()
        self.assertIn("Package test-package has conffile prompt", log)
        self.assertNotIn("Fetching the archives failed", log)
        self.assertIn("Packages that were upgraded: test-package-dependency",
                      log)
        # the debs of the retried step are removed at the end
        self.assertNotIn("test-package_2.0_all.deb", os.listdir(archives))
        self.assertNotIn("test-package-newdep_1.0_all.deb",
                         os.listdir(archives))


if __name__ == "__main__":
    # do not setup logging in here or the test will break
    unittest.main()
