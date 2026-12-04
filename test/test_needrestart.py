#!/usr/bin/python3

import os
import unittest
from unittest.mock import patch

from test.test_base import TestBase, MockOptions
import unattended_upgrade


class TestNeedrestart(TestBase):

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
        # a fake apt-pinvoke that logs if needrestart would run, like the
        # real one it only acts when packages were installed
        self.hook_log = os.path.join(self.tempdir, "needrestart.log")
        self.unpacked = os.path.join(self.tempdir, "unpacked")
        hook = os.path.join(self.tempdir, "needrestart", "apt-pinvoke")
        os.makedirs(os.path.dirname(hook))
        with open(hook, "w") as fp:
            fp.write("""#!/bin/sh
[ -e %(unpacked)s ] || exit 0
if [ -n "$NEEDRESTART_SUSPEND" ]; then
    echo suspended >> %(log)s
else
    rm -f %(unpacked)s
    echo "run $*" >> %(log)s
fi
""" % {"log": self.hook_log, "unpacked": self.unpacked})
        os.chmod(hook, 0o755)
        # main() reads the apt config of the rootdir
        with open(os.path.join(self.rootdir, "etc", "apt", "apt.conf"),
                  "w") as fp:
            fp.write("""
Unattended-Upgrade::Allowed-Origins {
    "Ubuntu:lucid-security";
};
Unattended-Upgrade::Skip-Updates-On-Metered-Connections "false";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
// stands in for the dpkg status logger of needrestart
DPkg::Pre-Invoke { "touch %(unpacked)s"; };
DPkg::Post-Invoke { "test -x %(hook)s && %(hook)s -m u || true"; };
""" % {"hook": hook, "unpacked": self.unpacked})

    def run_u_u(self, dry_run=False):
        options = MockOptions()
        options.dry_run = dry_run
        self.assertEqual(
            unattended_upgrade.main(options, rootdir=self.rootdir), 0)
        if not os.path.exists(self.hook_log):
            return []
        with open(self.hook_log) as fp:
            return fp.read().splitlines()

    def test_needrestart_runs_once_at_the_end(self):
        calls = self.run_u_u()
        self.assertNotIn("NEEDRESTART_SUSPEND", os.environ)
        # the upgrade and the auto-removal are two separate dpkg runs
        self.assertGreaterEqual(calls.count("suspended"), 2)
        self.assertEqual(calls[-1], "run -m u")
        self.assertEqual(calls.count("run -m u"), 1)

    def fake_run(self, dpkg_runs=True, stop=False, error=False):
        def run(options, rootdir, mem_log, logfile_dpkg, install_start_time):
            if dpkg_runs:
                with open(self.unpacked, "w"):
                    pass
            if stop:
                unattended_upgrade.SIGNAL_STOP_REQUEST = True
            if error:
                raise RuntimeError()
            return unattended_upgrade.UnattendedUpgradesResult(True)
        self.addCleanup(
            setattr, unattended_upgrade, "SIGNAL_STOP_REQUEST", False)
        return patch("unattended_upgrade.run", side_effect=run)

    def hook_calls(self):
        self.assertNotIn("NEEDRESTART_SUSPEND", os.environ)
        if not os.path.exists(self.hook_log):
            return []
        with open(self.hook_log) as fp:
            return fp.read().splitlines()

    def test_needrestart_runs_after_an_error(self):
        with self.fake_run(error=True):
            with self.assertRaises(RuntimeError):
                unattended_upgrade.main(MockOptions(), rootdir=self.rootdir)
        self.assertEqual(self.hook_calls(), ["run -m u"])

    def test_needrestart_not_run_without_dpkg_runs(self):
        with self.fake_run(dpkg_runs=False):
            unattended_upgrade.main(MockOptions(), rootdir=self.rootdir)
        self.assertEqual(self.hook_calls(), [])

    def test_needrestart_not_run_when_stopping(self):
        # needrestart could wait for the stop job of apt-daily-upgrade
        with self.fake_run(stop=True):
            unattended_upgrade.main(MockOptions(), rootdir=self.rootdir)
        self.assertEqual(self.hook_calls(), [])

    def test_needrestart_suspended_by_the_user(self):
        with patch.dict(os.environ, {"NEEDRESTART_SUSPEND": "1"}):
            calls = self.run_u_u()
            self.assertEqual(os.environ["NEEDRESTART_SUSPEND"], "1")
        self.assertTrue(calls)
        self.assertEqual(set(calls), {"suspended"})

    def test_needrestart_not_run_in_dry_run(self):
        self.assertEqual(self.run_u_u(dry_run=True), [])


if __name__ == "__main__":
    unittest.main()
