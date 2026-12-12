#!/usr/bin/python3

import os
import unittest
from unittest.mock import patch

from test.test_base import TestBase, MockOptions
import unattended_upgrade


class TestDryRun(TestBase):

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
        patcher = patch.dict(os.environ, {"PATH": os.path.join(
            self.rootdir, "usr", "bin") + ":" + os.environ["PATH"]})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.hooks_log = os.path.join(self.tempdir, "hooks.log")
        # main() reads the apt config of the rootdir
        with open(os.path.join(self.rootdir, "etc", "apt", "apt.conf"),
                  "w") as fp:
            fp.write("""
Unattended-Upgrade::Allowed-Origins {
    "Ubuntu:lucid-security";
};
Unattended-Upgrade::Skip-Updates-On-Metered-Connections "false";
DPkg::Pre-Invoke { "echo pre-invoke >> %(log)s"; };
DPkg::Pre-Install-Pkgs { "cat >/dev/null; echo pre-install-pkgs >> %(log)s"; };
DPkg::Post-Invoke { "echo post-invoke >> %(log)s"; };
""" % {"log": self.hooks_log})
        self.log = os.path.join(
            self.rootdir, "var", "log", "unattended-upgrades",
            "unattended-upgrades.log")

    def run_u_u(self, dry_run):
        options = MockOptions()
        options.dry_run = dry_run
        self.assertEqual(
            unattended_upgrade.main(options, rootdir=self.rootdir), 0)
        with open(self.log) as fp:
            self.assertIn("All upgrades installed", fp.read())
        if not os.path.exists(self.hooks_log):
            return []
        with open(self.hooks_log) as fp:
            return fp.read().split()

    def test_dpkg_hooks_run_for_real_upgrades(self):
        hooks = self.run_u_u(dry_run=False)
        for hook in ("pre-invoke", "pre-install-pkgs", "post-invoke"):
            self.assertIn(hook, hooks)

    def test_dry_run_skips_dpkg_hooks(self):
        # apt-listbugs in DPkg::Pre-Install-Pkgs looped forever on its
        # prompt, Debian #1089592
        self.assertEqual(self.run_u_u(dry_run=True), [])


if __name__ == "__main__":
    unittest.main()
