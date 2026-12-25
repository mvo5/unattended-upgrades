#!/usr/bin/python3

import os
import logging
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

    def write_files_list(self, name, paths):
        path = os.path.join(self.rootdir, "var/lib/dpkg/info", name + ".list")
        with open(path, "w") as fp:
            fp.write("".join(p + "\n" for p in paths))

    def remove_files_list(self, name):
        os.remove(os.path.join(
            self.rootdir, "var/lib/dpkg/info", name + ".list"))

    def restore_shipped_conffile(self):
        # /etc/configuration-file as recorded in the dpkg status
        self.write_root_file_from_deb(
            "/etc/configuration-file",
            os.path.join(self.packagedir, "conf-test-package_1.0.deb"),
            "etc/configuration-file")

    def test_prompt_for_unmodified_conffile_without_owner(self):
        # dpkg ignores the recorded md5 when no package owns the file and
        # asks as if the conffile was new (LP: #2068683)
        self.restore_shipped_conffile()
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")
        for paths in (["/.", "/etc", "/etc/configuration-file2"],
                      ["/.", "/etc", "/etc/configuration-file.d"],
                      []):
            with self.subTest(paths=paths):
                self.write_files_list("test-package", paths)
                self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                                "conffile prompt detection incorrect")
        self.remove_files_list("test-package")
        self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                        "conffile prompt detection incorrect")

    def test_prompt_for_modified_conffile_without_owner(self):
        # the package does not change the conffile, that is only enough to
        # avoid the prompt when dpkg uses the recorded md5
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.0.deb")
        self.remove_files_list("test-package")
        self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                        "conffile prompt detection incorrect")

    def test_no_prompt_without_owner_when_dpkg_does_not_ask(self):
        self.remove_files_list("test-package")
        # same content as in the deb
        self.restore_shipped_conffile()
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.0.deb")
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")
        # no file, it is installed like any new conffile
        os.remove(os.path.join(self.rootdir, "etc/configuration-file"))
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")

    def test_no_prompt_when_another_files_list_has_the_conffile(self):
        # "Multi-Arch: same" packages have the architecture in the name of
        # the list, and dpkg accepts any package as the owner
        self.restore_shipped_conffile()
        self.remove_files_list("test-package")
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        for name in ("test-package:amd64", "other-package"):
            with self.subTest(name=name):
                self.write_files_list(
                    name, ["/.", "/etc", "/etc/configuration-file"])
                self.assertFalse(
                    conffile_prompt(test_pkg, prefix=self.rootdir),
                    "conffile prompt detection incorrect")
                self.remove_files_list(name)

    def test_no_prompt_without_owner_for_symlink_or_directory(self):
        self.remove_files_list("test-package")
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.0.deb")
        path = os.path.join(self.rootdir, "etc/configuration-file")
        os.rename(path, path + ".real")
        os.symlink(path + ".real", path)
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")
        os.remove(path)
        os.mkdir(path)
        self.assertFalse(conffile_prompt(test_pkg, prefix=self.rootdir),
                         "conffile prompt detection incorrect")

    def fake_dpkg_force_help(self, enabled):
        with open(apt_pkg.config.find_file("Dir::Bin::Dpkg"), "w") as fp:
            fp.write("#!/bin/sh\necho 'dpkg forcing options:'\n"
                     "echo '  [!] confold  Always use the old config files'\n"
                     "echo\necho 'Currently enabled options:'\n"
                     "echo ' %s'\n" % enabled)

    def test_no_prompt_without_owner_when_dpkg_does_not_prompt(self):
        # e.g. force-confold in /etc/dpkg/dpkg.cfg.d
        self.restore_shipped_conffile()
        self.remove_files_list("test-package")
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        for enabled, prompt in (
                ("security-mac,downgrade", True),
                ("security-mac,confask", True),
                ("security-mac,confold", False),
                ("confnew,downgrade", False),
                ("confdef", False)):
            with self.subTest(enabled=enabled):
                self.fake_dpkg_force_help(enabled)
                self.assertEqual(
                    conffile_prompt(test_pkg, prefix=self.rootdir), prompt)

    def test_prompt_without_owner_when_dpkg_can_not_be_run(self):
        self.restore_shipped_conffile()
        self.remove_files_list("test-package")
        os.remove(apt_pkg.config.find_file("Dir::Bin::Dpkg"))
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        with self.assertLogs(level="WARNING"):
            self.assertTrue(conffile_prompt(test_pkg, prefix=self.rootdir),
                            "conffile prompt detection incorrect")

    def test_dpkg_is_only_asked_without_owner(self):
        test_pkg = os.path.join(self.packagedir, "conf-test-package_1.1.deb")
        with patch.object(unattended_upgrade, "dpkg_answers_conffile_prompts",
                          side_effect=AssertionError):
            conffile_prompt(test_pkg, prefix=self.rootdir)

    def test_files_lists_of_other_packages_are_only_read_if_needed(self):
        opened = []

        def fake_open(path, *args, **kwargs):
            opened.append(os.path.basename(path))
            return open(path, *args, **kwargs)

        with patch.object(unattended_upgrade, "open", fake_open, create=True):
            self.assertEqual(unattended_upgrade.files_without_owner(
                {"/etc/configuration-file"}, "test-package"), set())
        self.assertEqual(opened, ["test-package.list"])

    def test_files_list_with_non_utf8_names(self):
        with open(os.path.join(self.rootdir, "var/lib/dpkg/info",
                               "test-package.list"), "wb") as fp:
            fp.write(b"/usr/share/caf\xe9\n/etc/configuration-file\n")
        self.assertEqual(unattended_upgrade.files_without_owner(
            {"/etc/configuration-file"}, "test-package"), set())

    def test_xz_compression(self):
        test_pkg = os.path.join(self.packagedir, "conf-test-xz_1.0_all.deb")
        self.assertFalse(
            conffile_prompt(test_pkg, prefix=self.rootdir),
            "conffile prompt detection incorrect")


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
