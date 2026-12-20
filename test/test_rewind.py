#!/usr/bin/python3

import os
import unittest

import apt

from unittest.mock import patch

import unattended_upgrade
from test.test_base import TestBase, MockOptions


class TestRewindCache(TestBase):

    def setUp(self):
        TestBase.setUp(self)
        self.mock_allowed_origins("origin=Ubuntu,archive=lucid-security")
        rootdir = self.make_fake_aptroot(os.path.join(self.testdir, "root.rewind"))
        self.cache = unattended_upgrade.UnattendedUpgradesCache(rootdir=rootdir)

    def test_rewind_cache(self):
        """ Test that rewinding the cache works correctly, debian #743594 """
        options = MockOptions()
        options.try_run = True
        to_upgrade = unattended_upgrade.calculate_upgradable_pkgs(self.cache, options)
        self.assertEqual(to_upgrade, [self.cache[p] for p
                                      in ["test-package", "test2-package",
                                          "test3-package"]])
        unattended_upgrade.rewind_cache(self.cache, to_upgrade)
        self.assertEqual(self.cache['test-package'].candidate.version, "2.0")

    def test_calculate_upgradable_pkgs_stops_on_signal(self):
        """ a stop signal aborts the package check at the next save point """
        options = MockOptions()
        options.try_run = True
        self.addCleanup(
            setattr, unattended_upgrade, "SIGNAL_STOP_REQUEST", False)
        unattended_upgrade.SIGNAL_STOP_REQUEST = True
        to_upgrade = unattended_upgrade.calculate_upgradable_pkgs(
            self.cache, options)
        self.assertEqual(to_upgrade, [])

    def test_calculate_upgradable_pkgs_stops_on_signal_while_checking(self):
        """ a stop signal while a candidate is checked aborts the check """
        options = MockOptions()
        self.addCleanup(
            setattr, unattended_upgrade, "SIGNAL_STOP_REQUEST", False)
        orig_try_to_upgrade = unattended_upgrade.try_to_upgrade
        checked = []

        def try_to_upgrade(pkg, pkgs_to_upgrade, cache):
            checked.append(pkg.name)
            unattended_upgrade.SIGNAL_STOP_REQUEST = True
            orig_try_to_upgrade(pkg, pkgs_to_upgrade, cache)

        with patch.object(unattended_upgrade, "try_to_upgrade",
                          try_to_upgrade):
            to_upgrade = unattended_upgrade.calculate_upgradable_pkgs(
                self.cache, options)
        self.assertEqual(len(checked), 1)
        self.assertEqual(to_upgrade, [self.cache[checked[0]]])

    def test_rewind_cache_uses_fast_path(self):
        """ rewind uses the cheap mark_install path when it is sufficient """
        options = MockOptions()
        options.try_run = True
        to_upgrade = unattended_upgrade.calculate_upgradable_pkgs(
            self.cache, options)
        # spy on the expensive adjusted path to prove it is not used
        adjusted_calls = []
        orig_mark_install_adjusted = self.cache.mark_install_adjusted

        def spy(pkg, **kwargs):
            adjusted_calls.append(pkg.name)
            return orig_mark_install_adjusted(pkg, **kwargs)
        self.cache.mark_install_adjusted = spy

        unattended_upgrade.rewind_cache(self.cache, to_upgrade)

        self.assertEqual(adjusted_calls, [])
        self.assertEqual(self.cache['test-package'].candidate.version, "2.0")
        self.assertEqual(self.cache.broken_count, 0)
        for pkg in to_upgrade:
            self.assertTrue(pkg.marked_install or pkg.marked_upgrade)

    def test_is_in_allowed_origin_cached(self):
        """ the memoized origin check matches the uncached one and caches """
        pkg = self.cache["test-package"]
        ver = pkg.candidate
        expected = unattended_upgrade.is_in_allowed_origin(
            ver, self.cache.allowed_origins)
        self.assertEqual(self.cache.is_in_allowed_origin_cached(ver), expected)
        self.assertIn((ver.package.name, ver.version),
                      self.cache._in_allowed_origin_memo)
        # second call returns the same cached result
        self.assertEqual(self.cache.is_in_allowed_origin_cached(ver), expected)
        self.assertFalse(self.cache.is_in_allowed_origin_cached(None))

    def test_is_trusted_cached(self):
        """ the memoized trust check matches the uncached one and caches """
        ver = self.cache["test-package"].candidate
        expected = any(o.trusted for o in ver.origins)
        self.assertEqual(self.cache.is_trusted_cached(ver), expected)
        self.assertIn(ver._cand.id, self.cache._trusted_memo)
        self.assertEqual(self.cache.is_trusted_cached(ver), expected)
        # the ids can change when the cache is reopened
        self.cache.open()
        self.assertEqual(self.cache._trusted_memo, {})

    def test_get_changes(self):
        """ get_changes() returns what apt.Cache.get_changes() returns """
        self.assertEqual(self.cache.get_changes(), [])
        options = MockOptions()
        options.try_run = True
        to_upgrade = unattended_upgrade.calculate_upgradable_pkgs(
            self.cache, options)
        unattended_upgrade.rewind_cache(self.cache, to_upgrade)
        changes = self.cache.get_changes()
        self.assertEqual(changes, apt.Cache.get_changes(self.cache))
        for pkg in to_upgrade:
            self.assertIn(pkg, changes)
        # and again after reopening
        self.cache.open()
        self.assertEqual(self.cache.get_changes(), [])


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.DEBUG)
    unittest.main()
