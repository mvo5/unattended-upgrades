#!/usr/bin/python3

import os
import logging
import subprocess
import unittest
from unittest.mock import patch

import apt_inst
import apt_pkg

import unattended_upgrade
from unattended_upgrade import (
    conffile_prompt,
    dpkg_conffile_prompt,
)
from test.test_base import TestBase, MockOptions
from test.test_mail import make_mock_sendmail


class TestConffilePrompt(TestBase):

    def setUp(self):
        TestBase.setUp(self)
        self.rootdir = self.make_fake_aptroot(
            template=os.path.join(self.testdir, "root.conffile"))
        self.packagedir = os.path.join(self.testdir, "packages")
        with open(os.path.join(
                self.rootdir, "etc/configuration-file"), "w") as fp:
            fp.write("""This is a configuration file,
dfasddfasdff
No really.
""")

    def test_will_prompt(self):
        # conf-test 0.9 is installed, 1.1 gets installed
        # they both have different config files
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                        "conffile prompt detection incorrect")

    def write_root_file_from_deb(self, path, deb, member):
        content = apt_inst.DebFile(deb).data.extractdata(member)
        with open(self.rootdir + path, "wb") as fp:
            fp.write(content)

    def test_no_prompt_when_conffile_is_already_the_new_one(self):
        # the local file was changed to the content of the new version,
        # dpkg keeps it without a prompt
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        self.write_root_file_from_deb(
            "/etc/configuration-file", test_pkg, "etc/configuration-file")
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")

    def test_prompt_for_empty_conffile_and_unreadable_deb(self):
        # get_md5sum_for_file_in_deb() hashes empty content when it cannot
        # read the deb, that must still count as a prompt
        with open(os.path.join(self.rootdir, "etc/configuration-file"),
                  "wb"):
            pass
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        with patch.object(unattended_upgrade, "get_md5sum_for_file_in_deb",
                          return_value=unattended_upgrade.md5sum(b"")):
            self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                            "conffile prompt detection incorrect")

    def test_prompt_on_moves_when_old_file_is_the_new_content(self):
        # /etc/configuration-file becomes /etc/configuration-file/
        # configuration-file, dpkg checks the new path, not the old file
        test_pkg = os.path.join(self.packagedir, "test-package_1.2_all.deb")
        self.write_root_file_from_deb(
            "/etc/configuration-file", test_pkg,
            "etc/configuration-file/configuration-file")
        self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                        "conffile prompt detection incorrect")

    def test_will_prompt_on_moves(self):
        # changed /etc/foo becomes different /etc/foo/foo
        test_pkg = os.path.join(self.packagedir, "test-package_1.2_all.deb")
        self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                        "conffile prompt detection incorrect")
        # changed /etc/foo/foo becomes different /etc/foo
        test_pkg = os.path.join(self.packagedir, "test-package-2_1.2_all.deb")
        self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                        "conffile prompt detection incorrect")

    def test_prompt_on_deleted_modified_conffile(self):
        # conf-test 0.9 is installed, 1.1 gets installed
        # they both have different config files, this triggers a prompt
        os.remove(os.path.join(self.rootdir, "etc/configuration-file"))
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                        "conffile prompt detection incorrect")

    def test_will_not_prompt(self):
        # conf-test 0.9 is installed, 1.0 gets installed
        # they both have the same config files
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.0.deb")
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")

    def test_will_not_prompt_without_dot_prefix(self):
        # same as test_will_not_prompt, but the deb's data.tar stores
        # "etc/configuration-file" rather than "./etc/configuration-file"
        # (GH: #426)
        test_pkg = os.path.join(
            self.packagedir, "conf-test-package-no-dot-prefix_1.0.deb")
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")

    def test_md5sum_for_missing_file_in_deb_warns(self):
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.0.deb")
        with self.assertLogs(level="WARNING") as logs:
            md5 = unattended_upgrade.get_md5sum_for_file_in_deb(
                test_pkg, "/etc/not-in-package")
        self.assertEqual(md5, unattended_upgrade.md5sum(b""))
        self.assertTrue(any("/etc/not-in-package not found" in line
                            for line in logs.output), logs.output)

    def test_md5sum_for_file_in_unreadable_deb_warns(self):
        with self.assertLogs(level="WARNING") as logs:
            md5 = unattended_upgrade.get_md5sum_for_file_in_deb(
                os.path.join(self.packagedir, "no-such-package.deb"),
                "/etc/configuration-file")
        self.assertEqual(md5, unattended_upgrade.md5sum(b""))
        self.assertTrue(any("cannot read /etc/configuration-file" in line
                            for line in logs.output), logs.output)

    def test_will_not_prompt_on_moves(self):
        # changed /etc/foo becomes /etc/foo/foo, same as shipped before
        test_pkg = os.path.join(self.packagedir, "test-package_1.3_all.deb")
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")
        # changed /etc/foo/foo becomes /etc/foo, same as shipped before
        test_pkg = os.path.join(
            self.packagedir, "test-package-2_1.3_all.deb")
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")

    def test_with_many_entries(self):
        # ensure we don't crash when encountering a conffile with overly
        # many entries
        test_pkg = os.path.join(
            self.packagedir, "conf-test-package-257-conffiles_1.deb")
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")

    def test_will_not_prompt_because_of_conffile_removal(self):
        # no conffiles anymore in the pkg
        test_pkg = os.path.join(
            self.packagedir, "conf-test-package-no-conffiles-anymore_2.deb")
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")

    def test_will_prompt_multiple(self):
        # multiple conffiles
        test_pkg = os.path.join(
            self.packagedir, "multiple-conffiles_2_all.deb")
        self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                        "conffile prompt detection incorrect")

    def test_will_prompt_for_new_conffile(self):
        # debian bug #673237, a package that was not a conffile now
        # becomes a conffile
        test_pkg = os.path.join(
            self.packagedir, "conf-test-package-new-conffile_1.deb")
        self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                        "conffile prompt detection incorrect")

    def test_xz_compression(self):
        test_pkg = os.path.join(self.packagedir, "conf-test-xz_1.0_all.deb")
        self.assertFalse(
            conffile_prompt(test_pkg, prefix=self.rootdir),
            "conffile prompt detection incorrect")

    def divert(self, path, package=None):
        divert_to = path + (".orig" if package else ".distrib")
        owner = ["--package", package] if package else ["--local"]
        subprocess.check_call(
            ["dpkg-divert",
             "--admindir", os.path.join(self.rootdir, "var/lib/dpkg"),
             "--no-rename", "--divert", divert_to] + owner + ["--add", path],
            stdout=subprocess.DEVNULL)
        return divert_to

    def write_root_file(self, path, content):
        with open(self.rootdir + path, "wb") as fp:
            fp.write(content)

    def shipped_conffile(self):
        # /etc/configuration-file as recorded in the dpkg status
        deb = apt_inst.DebFile(
            os.path.join(self.packagedir, "conf-test-package_1.0.deb"))
        return deb.data.extractdata("etc/configuration-file")

    def test_no_prompt_for_unmodified_locally_diverted_conffile(self):
        # debian bug #902119, dpkg checks the diverted file, which is
        # unmodified, the admin's own file is in the original place
        diverted = self.divert("/etc/configuration-file")
        self.write_root_file(diverted, self.shipped_conffile())
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")

    def test_no_prompt_for_conffile_diverted_by_other_package(self):
        diverted = self.divert("/etc/configuration-file", "other-package")
        self.write_root_file(diverted, self.shipped_conffile())
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")

    def test_prompt_for_conffile_diverted_by_same_package(self):
        # dpkg ignores the diversions of the package itself
        diverted = self.divert("/etc/configuration-file", "test-package")
        self.write_root_file(diverted, self.shipped_conffile())
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                        "conffile prompt detection incorrect")

    def test_prompt_for_missing_diverted_conffile(self):
        # the diversion was added without --rename, the unmodified file
        # is still in the original place and dpkg reports the diverted
        # one as deleted
        self.divert("/etc/configuration-file")
        self.write_root_file(
            "/etc/configuration-file", self.shipped_conffile())
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                        "conffile prompt detection incorrect")

    def test_no_prompt_for_new_diverted_conffile(self):
        # like test_will_prompt_for_new_conffile, but nothing is in the
        # place of the diverted file
        self.divert("/etc/configuration-file5")
        test_pkg = os.path.join(
            self.packagedir, "conf-test-package-new-conffile_1.deb")
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")

    def test_prompt_when_only_a_similar_path_is_diverted(self):
        diverted = self.divert("/etc/configuration-file.d")
        self.write_root_file(diverted, self.shipped_conffile())
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                        "conffile prompt detection incorrect")

    def fake_dpkg_divert(self, stdout, stderr, status):
        bindir = os.path.join(self.rootdir, "fakebin")
        os.makedirs(bindir)
        script = os.path.join(bindir, "dpkg-divert")
        with open(script, "w") as fp:
            fp.write("#!/bin/sh\necho '%s'\necho '%s' >&2\nexit %d\n"
                     % (stdout, stderr, status))
        os.chmod(script, 0o755)
        return patch.dict(
            os.environ, {"PATH": bindir + os.pathsep + os.environ["PATH"]})

    def test_dpkg_divert_stderr_goes_to_the_log(self):
        with self.fake_dpkg_divert("diversion list", "parse warning", 0), \
                self.assertLogs(level="DEBUG") as logs:
            self.assertEqual(unattended_upgrade.get_dpkg_diversions(),
                             "diversion list\n")
        self.assertIn("DEBUG:root:dpkg-divert: parse warning", logs.output)

    def test_dpkg_divert_fails(self):
        diverted = self.divert("/etc/configuration-file")
        self.write_root_file(diverted, self.shipped_conffile())
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        with self.fake_dpkg_divert("", "parse error", 2), \
                self.assertLogs(level="WARNING") as logs:
            self.assertEqual(unattended_upgrade.get_dpkg_diversions(), "")
            self.assertEqual(
                unattended_upgrade.dpkg_conffile_path(
                    "/etc/configuration-file", "test-package",
                    "local diversion of /etc/configuration-file"),
                "/etc/configuration-file")
            # without diversions the original file is checked, as before
            self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                            "conffile prompt detection incorrect")
        self.assertTrue(any("cannot list the dpkg diversions: parse error"
                            in line for line in logs.output), logs.output)
        self.assertTrue(any("cannot check the diversion of "
                            "/etc/configuration-file: parse error"
                            in line for line in logs.output), logs.output)

    def test_dpkg_divert_missing(self):
        diverted = self.divert("/etc/configuration-file")
        self.write_root_file(diverted, self.shipped_conffile())
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        with patch.object(unattended_upgrade.subprocess, "run",
                          side_effect=FileNotFoundError("no dpkg-divert")), \
                self.assertLogs(level="WARNING") as logs:
            self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                            "conffile prompt detection incorrect")
        self.assertTrue(any("cannot list the dpkg diversions" in line
                            for line in logs.output), logs.output)


class DpkgConffileTestCase(TestBase):
    """
    This tests that the detection if dpkg will prompt at all works,
    i.e. if the user has decided to use a --force-conf{old,new} option
    """

    def setUp(self):
        TestBase.setUp(self)
        apt_pkg.config.clear("DPkg::Options")

    def test_no_dpkg_prompt_option(self):
        self.assertTrue(dpkg_conffile_prompt())

    def test_regression_lp1061498(self):
        apt_pkg.config.set("DPkg::Options::", "muup")
        self.assertTrue(dpkg_conffile_prompt())

    def test_dpkg_will_never_prompt(self):
        apt_pkg.config.set("DPkg::Options::", "--force-confold")
        self.assertFalse(dpkg_conffile_prompt())


class TestConffilePromptRun(TestBase):
    """ A package held back because of a conffile prompt is an error even
        when nothing else is pending (GH: #336) """

    def setUp(self):
        TestBase.setUp(self)
        self.rootdir = self.make_fake_aptroot(
            template=os.path.join(self.testdir, "root.unused-deps"),
            fake_pkgs=[
                ("test-package", "1.0",
                 {"Depends": ["test-package-dependency"]}),
                ("test-package-dependency", "1.0", {}),
            ])
        # fake on_ac_power
        os.environ["PATH"] = (os.path.join(self.rootdir, "usr", "bin") + ":"
                              + os.environ["PATH"])
        self.mail_txt = os.path.join(self.tempdir, "mail.txt")
        with open(os.path.join(self.rootdir, "etc/apt/apt.conf"), "a") as fp:
            fp.write('Unattended-Upgrade::Mail "root";\n')
            fp.write('Unattended-Upgrade::MailReport "only-on-error";\n')
        self.addCleanup(apt_pkg.config.clear, "Unattended-Upgrade")
        for name, value in (
                ("MAIL_BINARY", "./no-mailx-binary-here"),
                ("SENDMAIL_BINARY", make_mock_sendmail(self.tempdir))):
            patcher = patch.object(unattended_upgrade, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_conffile_prompt_only(self):
        # the host apt config may disable conffile prompts via
        # DPkg::Options (e.g. --force-confold on the CI runners)
        with patch.object(unattended_upgrade, "dpkg_conffile_prompt",
                          return_value=True), \
                patch.object(unattended_upgrade, "conffile_prompt",
                             return_value=True):
            ret = unattended_upgrade.main(MockOptions(), rootdir=self.rootdir)
        self.assertEqual(ret, 1)
        # the package is still reported as kept back (used by the motd)
        with open(os.path.join(
                self.rootdir, unattended_upgrade.KEPT_PACKAGES_FILE)) as fp:
            self.assertEqual(fp.read().split(), ["test-package"])
        # and the admin is told about it with "only-on-error"
        with open(self.mail_txt) as fp:
            self.assertIn("test-package", fp.read())


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    unittest.main()
