#!/usr/bin/python3
# -*- coding: utf-8 -*-

import unittest
from unittest.mock import Mock

import apt_pkg

from unattended_upgrade import (
    NEVER_PIN,
    UnattendedUpgradesCache,
    calculate_upgradable_pkgs,
)
from test.test_base import TestBase


class ComparableVersion:
    def __init__(self, version, policy_priority, origins):
        self.version = version
        self.policy_priority = policy_priority
        self.origins = origins

    def __gt__(self, other):
        return apt_pkg.version_compare(self.version, other.version) > 0

    def __lt__(self, other):
        return apt_pkg.version_compare(self.version, other.version) < 0


class TestUnavailableCandidate(TestBase):

    def test_if_pkg_candidate_is_unavailable_then_pkg_is_not_considered(self):
        origin = Mock()
        origin.origin = 'allowed-origin'

        pkg = Mock()
        pkg.name = 'findutils'
        pkg.is_upgradable = False
        pkg.is_installed = True
        pkg.installed = Mock()
        pkg.installed.policy_priority = -1
        pkg.installed.origins = [origin]
        pkg.installed.version = '1:0.1'
        pkg.candidate = None
        pkg.versions = [pkg.installed]

        cache = Mock()
        cache.__iter__ = Mock(return_value=iter([pkg]))
        cache.allowed_origins = ["o=allowed-origin"]
        cache.blacklist = ['findutils']
        cache.whitelist = []
        options = Mock()

        pkgs_to_upgrade = \
            calculate_upgradable_pkgs(cache, options)

        self.assertListEqual([], pkgs_to_upgrade)

    def test_blacklist_pin_does_not_hide_real_priority(self):
        origin = Mock()
        origin.origin = "allowed-origin"

        installed = ComparableVersion("1.0", 1001, [origin])
        candidate = ComparableVersion("2.0", NEVER_PIN, [origin])
        pkg = Mock()
        pkg.name = "findutils"
        pkg.installed = installed
        pkg.versions = [candidate]

        cache = Mock()
        cache.allowed_origins = ["o=allowed-origin"]
        cache._original_policy_priorities = {
            "findutils": (1001, {"2.0": -1}),
        }

        self.assertIsNone(
            UnattendedUpgradesCache.find_better_version(cache, pkg))


if __name__ == "__main__":
    import logging
    logging.basicConfig(level=logging.DEBUG)
    unittest.main()
