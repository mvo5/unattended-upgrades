#!/usr/bin/python3

import os
import unittest
from unittest.mock import patch

import apt_pkg

from test.test_base import TestBase, MockOptions
import unattended_upgrade


class TestPostRunBase(TestBase):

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
        self.addCleanup(
            setattr, unattended_upgrade, "SIGNAL_STOP_REQUEST", False)
        self.hook_log = os.path.join(self.tempdir, "hook.log")

    def write_apt_conf(self, extra):
        # main() reads the apt config of the rootdir
        with open(os.path.join(self.rootdir, "etc", "apt", "apt.conf"),
                  "w") as fp:
            fp.write("""
Unattended-Upgrade::Allowed-Origins {
    "Ubuntu:lucid-security";
};
Unattended-Upgrade::Skip-Updates-On-Metered-Connections "false";
Unattended-Upgrade::Remove-Unused-Dependencies "true";
""" + extra)

    def run_u_u(self, expected=0, **kwargs):
        options = MockOptions()
        for name, value in kwargs.items():
            setattr(options, name, value)
        self.assertEqual(
            unattended_upgrade.main(options, rootdir=self.rootdir), expected)
        return self.hook_calls()

    def hook_calls(self):
        if not os.path.exists(self.hook_log):
            return []
        with open(self.hook_log) as fp:
            return fp.read().splitlines()

    def fake_run(self, during=lambda: None, dpkg_ran=True):
        """ replace run() with one that only calls during() """
        def run(options, rootdir, mem_log, logfile_dpkg, install_start_time):
            during()
            return unattended_upgrade.UnattendedUpgradesResult(
                True, dpkg_ran=dpkg_ran)
        return patch("unattended_upgrade.run", side_effect=run)


class TestPostRun(TestPostRunBase):

    def setUp(self):
        super().setUp()
        self.write_apt_conf("""
Unattended-Upgrade::Run-Environment { "UU_TEST_VAR=some=value"; "bogus"; };
Unattended-Upgrade::Post-Run {
    "echo first $UU_TEST_VAR >> %(log)s";
    "exit 3";
    "echo last $(pwd) >> %(log)s";
};
""" % {"log": self.hook_log})

    def test_environment_is_set_for_the_run_only(self):
        seen = []
        with self.fake_run(
                during=lambda: seen.append(os.environ.get("UU_TEST_VAR"))):
            with self.assertLogs(level="WARNING") as logs:
                self.run_u_u()
        self.assertEqual(seen, ["some=value"])
        self.assertNotIn("UU_TEST_VAR", os.environ)
        self.assertIn("bogus", "\n".join(logs.output))

    def test_environment_does_not_override(self):
        seen = []
        with patch.dict(os.environ, {"UU_TEST_VAR": "from-the-admin"}):
            with self.fake_run(
                    during=lambda: seen.append(os.environ["UU_TEST_VAR"])):
                self.run_u_u()
            self.assertEqual(os.environ["UU_TEST_VAR"], "from-the-admin")
        self.assertEqual(seen, ["from-the-admin"])

    def test_commands_run_in_order_after_the_run(self):
        # the variables are gone when the commands run, and a failing
        # command does not stop the next one
        with self.fake_run():
            with self.assertLogs(level="WARNING") as logs:
                calls = self.run_u_u()
        self.assertEqual(calls, ["first", "last /tmp"])
        self.assertIn('"exit 3" failed with exit status 3',
                      "\n".join(logs.output))

    def test_commands_not_run_after_an_error(self):
        def fail():
            raise RuntimeError()
        with self.fake_run(during=fail):
            with self.assertRaises(RuntimeError):
                self.run_u_u()
        self.assertEqual(self.hook_calls(), [])
        self.assertNotIn("UU_TEST_VAR", os.environ)

    def test_commands_run_when_stopping(self):
        # like apt runs its hooks after the dpkg run it got stopped in
        def stop():
            unattended_upgrade.SIGNAL_STOP_REQUEST = True
        with self.fake_run(during=stop):
            with self.assertLogs(level="WARNING"):
                self.assertEqual(self.run_u_u(), ["first", "last /tmp"])

    def test_commands_not_run_without_a_dpkg_run(self):
        # e.g. another package manager holds the apt lock
        with self.fake_run(dpkg_ran=False):
            self.assertEqual(self.run_u_u(), [])

    def test_failing_to_run_the_commands_is_only_logged(self):
        with self.fake_run(), patch(
                "unattended_upgrade.subprocess.call",
                side_effect=OSError("no /tmp")):
            with self.assertLogs(level="ERROR") as logs:
                self.assertEqual(self.run_u_u(), [])
        self.assertIn("Post-Run commands failed", "\n".join(logs.output))

    def test_nothing_happens_in_dry_run_and_download_only(self):
        for mode in ("dry_run", "download_only"):
            seen = []
            with self.fake_run(
                    during=lambda: seen.append("UU_TEST_VAR" in os.environ)):
                self.assertEqual(self.run_u_u(**{mode: True}), [], mode)
            self.assertEqual(seen, [False], mode)


class TestPostRunNeedrestart(TestPostRunBase):
    """ needrestart with a fake apt hook and the options of
        data/51unattended-upgrades-needrestart.in
    """

    def setUp(self):
        super().setUp()
        # a fake apt-pinvoke that logs if needrestart would run, like the
        # real one it only acts when packages were installed
        unpacked = os.path.join(self.tempdir, "unpacked")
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
""" % {"log": self.hook_log, "unpacked": unpacked})
        os.chmod(hook, 0o755)
        self.write_apt_conf("""
// stands in for the dpkg status logger of needrestart
DPkg::Pre-Invoke { "touch %(unpacked)s"; };
DPkg::Post-Invoke { "test -x %(hook)s && %(hook)s -m u || true"; };
Unattended-Upgrade::Run-Environment { "NEEDRESTART_SUSPEND=1"; };
Unattended-Upgrade::Post-Run { "test -x %(hook)s && %(hook)s -m u || true"; };
""" % {"hook": hook, "unpacked": unpacked})

    def test_needrestart_runs_once_at_the_end(self):
        calls = self.run_u_u()
        self.assertNotIn("NEEDRESTART_SUSPEND", os.environ)
        # the upgrade and the auto-removal are two separate dpkg runs
        self.assertGreaterEqual(calls.count("suspended"), 2)
        self.assertEqual(calls[-1], "run -m u")
        self.assertEqual(calls.count("run -m u"), 1)

    def test_needrestart_not_run_when_nothing_was_installed(self):
        with self.fake_run(dpkg_ran=False):
            self.assertEqual(self.run_u_u(), [])

    def test_needrestart_runs_after_a_dpkg_error(self):
        # like the apt hook does, it is up to needrestart to skip its run
        commit = unattended_upgrade.apt.Cache.commit

        def failing_commit(cache, *args, **kwargs):
            commit(cache, *args, **kwargs)
            raise SystemError("installArchives() failed")
        with patch("apt.Cache.commit", failing_commit):
            with self.assertLogs(level="WARNING"):
                calls = self.run_u_u(expected=1)
        self.assertEqual(calls[-1], "run -m u")
        self.assertEqual(calls.count("run -m u"), 1)

    def test_needrestart_suspended_by_the_user(self):
        with patch.dict(os.environ, {"NEEDRESTART_SUSPEND": "yes"}):
            calls = self.run_u_u()
            self.assertEqual(os.environ["NEEDRESTART_SUSPEND"], "yes")
        self.assertTrue(calls)
        self.assertEqual(set(calls), {"suspended"})

    def test_needrestart_not_run_in_dry_run(self):
        self.assertEqual(self.run_u_u(dry_run=True), [])


class TestNeedrestartConfig(unittest.TestCase):

    def test_shipped_config(self):
        # debian/rules fills in the arguments of the distribution
        path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "data", "51unattended-upgrades-needrestart.in")
        config = apt_pkg.Configuration()
        apt_pkg.read_config_file(config, path)
        self.assertEqual(
            config.value_list("Unattended-Upgrade::Run-Environment"),
            ["NEEDRESTART_SUSPEND=1"])
        self.assertEqual(
            config.value_list("Unattended-Upgrade::Post-Run"),
            ["test -x /usr/lib/needrestart/apt-pinvoke && "
             "/usr/lib/needrestart/apt-pinvoke@NEEDRESTART_ARGS@ || true"])


if __name__ == "__main__":
    unittest.main()
