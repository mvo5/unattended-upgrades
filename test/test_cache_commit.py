#!/usr/bin/python3

import logging
import os
import unittest

from unittest.mock import Mock

import apt

from test.test_base import TestBase

import unattended_upgrade


# what apt.Cache.commit() raises when it fails, the lock one e.g. when
# "apt-get --download-only" is running
COMMIT_ERRORS = [
    apt.cache.LockFailedException("Failed to lock directory"),
    apt.cache.FetchFailedException("Failed to fetch"),
    apt.cache.FetchCancelledException("Fetch cancelled"),
    SystemError("installArchives() failed"),
]


class TestCacheCommit(TestBase):

    def setUp(self):
        TestBase.setUp(self)
        self.logfile_dpkg = os.path.join(self.tempdir, "dpkg.log")

    def test_errors_are_returned(self):
        for error in COMMIT_ERRORS:
            with self.subTest(error=error):
                cache = Mock()
                cache.commit.side_effect = error
                self.assertEqual(
                    unattended_upgrade.cache_commit(
                        cache, self.logfile_dpkg, False, Mock()),
                    (False, error))
                cache.clear.assert_called_once_with()


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    unittest.main()
