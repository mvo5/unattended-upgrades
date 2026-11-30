#!/usr/bin/python3

import os
import unittest
from unittest.mock import patch

import apt
import apt_pkg

from test.test_base import TestBase
import unattended_upgrade


class TestCacheRootdir(TestBase):

    def setUp(self):
        TestBase.setUp(self)
        self.archives = os.path.join(self.tempdir, "archives")
        apt_pkg.config.set("Dir::Cache::archives", self.archives)

    def init_cache(self, rootdir):
        """ the arguments UnattendedUpgradesCache passes to apt.Cache """
        with patch.object(apt.Cache, "__init__") as init:
            unattended_upgrade.UnattendedUpgradesCache(rootdir=rootdir)
        return init.call_args

    def test_system_root_is_not_passed_to_apt_cache(self):
        # apt.Cache would read the apt config again and run every DPkg
        # hook twice, GH #316
        self.assertNotIn("rootdir", self.init_cache("/").kwargs)
        # what apt.Cache did for "/" and is still needed, GH #202
        self.assertTrue(os.path.isdir(os.path.join(self.archives, "partial")))

    def test_alternative_rootdir_is_passed_to_apt_cache(self):
        self.assertEqual(self.init_cache(self.tempdir).kwargs["rootdir"],
                         self.tempdir)


if __name__ == "__main__":
    unittest.main()
