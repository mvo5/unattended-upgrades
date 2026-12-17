#!/usr/bin/env python3

import glob
from setuptools import setup
from DistUtilsExtra.command import (
    build_extra,
    build_i18n,
)

if __name__ == "__main__":
    setup(
        name='unattended-upgrades',
        version='0.1',
        python_requires='>=3.8',
        scripts=['unattended-upgrade'],
        packages=[],
        data_files=[
            ('../etc/logrotate.d/',
                ["data/logrotate.d/unattended-upgrades"]),
            ('../etc/update-motd.d/',
                ["data/92-unattended-upgrades"]),
            ('../usr/share/unattended-upgrades/',
                ["data/20auto-upgrades",
                 "data/20auto-upgrades-disabled",
                 "data/50unattended-upgrades",
                 "data/50unattended-upgrades.md5sum",
                 "unattended-upgrade-shutdown",
                 "data/update-motd-unattended-upgrades"]),
            ('../usr/share/dbus-1/interfaces',
                ["data/com.ubuntu.UnattendedUpgrade.Deferred.xml"]),
            ('../usr/share/dbus-1/system.d',
                ["data/com.ubuntu.UnattendedUpgrade.Deferred.conf"]),
            ('../usr/share/polkit-1/actions',
                ["data/com.ubuntu.UnattendedUpgrade.Deferred.policy"]),
            ('../usr/share/man/man8/',
                ["man/unattended-upgrade.8"]),
            ('../etc/pm/sleep.d/',
                ["pm/sleep.d/10_unattended-upgrades-hibernate"]),
            ('../etc/kernel/postinst.d/',
                glob.glob("kernel/postinst.d/*")),
            ('../usr/lib/systemd/system-sleep/',
                ["debian/systemd-sleep/unattended-upgrades"]),
            ('../usr/share/apport/package-hooks/',
                ["debian/source_unattended-upgrades.py"])
        ],
        cmdclass={"build": build_extra.build_extra,
                  "build_i18n": build_i18n.build_i18n},
        test_suite="test",
        py_modules=[],
    )
