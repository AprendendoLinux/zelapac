"""Testes do módulo do YUM (EL7, edição legacy): python3 -m unittest discover -s tests/yum"""

import json
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from facade import Facade  # noqa: E402

am = Facade("zelapac_yum")

# Esquema do histórico do YUM 3.4.3 (yum/history.py), o mesmo do CentOS 7
SCHEMA = """
CREATE TABLE trans_beg (tid INTEGER PRIMARY KEY, timestamp INTEGER NOT NULL, rpmdb_version TEXT NOT NULL,
                        loginuid INTEGER);
CREATE TABLE trans_end (tid INTEGER PRIMARY KEY REFERENCES trans_beg, timestamp INTEGER NOT NULL,
                        rpmdb_version TEXT NOT NULL, return_code INTEGER NOT NULL);
CREATE TABLE trans_cmdline (tid INTEGER NOT NULL REFERENCES trans_beg, cmdline TEXT NOT NULL);
CREATE TABLE pkgtups (pkgtupid INTEGER PRIMARY KEY, name TEXT NOT NULL, arch TEXT NOT NULL, epoch TEXT NOT NULL,
                      version TEXT NOT NULL, release TEXT NOT NULL, checksum TEXT);
CREATE TABLE trans_data_pkgs (tid INTEGER NOT NULL REFERENCES trans_beg, pkgtupid INTEGER NOT NULL REFERENCES pkgtups,
                              done BOOL NOT NULL DEFAULT FALSE, state TEXT NOT NULL);
"""


def make_yum_history(path, transactions):
    """transactions: (tid, begin, end|None, cmdline|None, return_code, [(state, done, name, epoch, ver, rel)])"""
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    pkg = 0
    for tid, begin, end, cmdline, code, items in transactions:
        db.execute("INSERT INTO trans_beg VALUES (?, ?, 'v', 0)", (tid, begin))
        if end is not None:
            db.execute("INSERT INTO trans_end VALUES (?, ?, 'v', ?)", (tid, end, code))
        if cmdline is not None:
            db.execute("INSERT INTO trans_cmdline VALUES (?, ?)", (tid, cmdline))
        for state, done, name, epoch, version, release in items:
            pkg += 1
            db.execute("INSERT INTO pkgtups VALUES (?, ?, 'x86_64', ?, ?, ?, NULL)", (pkg, name, str(epoch), version, release))
            db.execute("INSERT INTO trans_data_pkgs VALUES (?, ?, ?, ?)", (tid, pkg, "TRUE" if done else "FALSE", state))
    db.commit()
    db.close()


class ReadYumHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def read(self, transactions, since=0, name="history-2026-01-01.sqlite"):
        make_yum_history(os.path.join(self.tmp.name, name), transactions)
        return am.read_yum_history(self.tmp.name, since)

    def test_update_pairs_new_and_old_versions(self):
        (entry,) = self.read([(1, 1000, 1010, "-y update pa pb", 0, [
            ("Update", True, "pa", 0, "2.0", "1.el7"), ("Updated", True, "pa", 0, "1.0", "1.el7"),
            ("Update", True, "pb", 1, "3.0", "2.el7"), ("Updated", True, "pb", 0, "2.9", "1.el7")])])
        self.assertEqual(entry.upgrades, [("pa", "1.0-1.el7", "2.0-1.el7", True),
                                          ("pb", "2.9-1.el7", "1:3.0-2.el7", True)])
        self.assertEqual((entry.start_ts, entry.end_ts, entry.commandline), (1000.0, 1010.0, "-y update pa pb"))
        self.assertFalse(entry.automatic)
        self.assertEqual(entry.error, "")

    def test_kernel_install_counts_but_plain_installs_and_dependencies_do_not(self):
        (entry,) = self.read([(1, 1000, 1010, "update", 0, [
            ("Install", True, "kernel", 0, "3.10.0", "1160.el7"), ("Dep-Install", True, "libfoo", 0, "1", "1"),
            ("True-Install", True, "htop", 0, "2.2", "1"), ("Install", True, "kernel-devel", 0, "3.10.0", "1160.el7")])])
        self.assertEqual(entry.upgrades, [("kernel", "-", "3.10.0-1160.el7", True)])

    def test_failed_transaction_and_unfinished_package(self):
        (entry,) = self.read([(1, 1000, 1010, "update -y", 1, [("Update", False, "pa", 0, "2", "1"),
                                                               ("Update", True, "pb", 0, "2", "1")])])
        self.assertEqual([u[3] for u in entry.upgrades], [False, True])
        self.assertIn("erro", entry.error)

    def test_yum_cron_and_packagekit_are_automatic(self):
        entries = self.read([(1, 1000, 1010, None, 0, [("Update", True, "pa", 0, "2", "1")]),
                             (2, 2000, 2010, "/usr/sbin/yum-cron /etc/yum/yum-cron.conf", 0,
                              [("Update", True, "pb", 0, "2", "1")]),
                             (3, 3000, 3010, "-y update", 0, [("Update", True, "pc", 0, "2", "1")])])
        self.assertEqual([e.automatic for e in entries], [True, True, False])

    def test_running_transaction_and_since_filter(self):
        entries = self.read([(1, 500, 510, "update", 0, [("Update", True, "velho", 0, "2", "1")]),
                             (2, 2000, None, "update", 0, [("Update", False, "pa", 0, "2", "1")])], since=1000)
        self.assertEqual([e.start_ts for e in entries], [2000.0])
        self.assertIsNone(entries[0].end_ts)
        self.assertEqual(entries[0].error, "")

    def test_reads_every_history_file(self):
        make_yum_history(os.path.join(self.tmp.name, "history-2025-01-01.sqlite"),
                         [(1, 1000, 1010, "update", 0, [("Update", True, "pa", 0, "2", "1")])])
        entries = self.read([(1, 5000, 5010, "update", 0, [("Update", True, "pb", 0, "2", "1")])],
                            name="history-2026-06-01.sqlite")
        self.assertEqual([e.upgrades[0][0] for e in entries], ["pa", "pb"])

    def test_no_history_dir_means_no_entries_and_foreign_db_raises(self):
        self.assertEqual(am.read_yum_history(os.path.join(self.tmp.name, "nada")), [])
        sqlite3.connect(os.path.join(self.tmp.name, "history-x.sqlite")).close()
        with self.assertRaises(sqlite3.Error):
            am.read_yum_history(self.tmp.name)

    def test_monitor_records_manual_runs_only(self):
        path = os.path.join(self.tmp.name, "history-2026-01-01.sqlite")
        make_yum_history(path, [(1, 1000, 1010, "-y update", 0, [("Update", True, "pa", 0, "2", "1"),
                                                                 ("Updated", True, "pa", 0, "1", "1")]),
                                (2, 1100, 1110, None, 0, [("Update", True, "auto", 0, "2", "1")])])
        db = am.HistoryDB(":memory:", since_ts=0)
        mon = am.Monitor(am.Config(), [], am.State(None), clock=lambda: 5000.0, persist=True, history=db,
                         history_dir=self.tmp.name)
        mon.process_runs()
        (run,) = db.unreported_runs()
        self.assertEqual([(p.name, p.ok) for p in run.packages], [("pa", True)])


class CollectorTests(unittest.TestCase):
    """O coletor roda com o Python 2 do sistema; aqui um script falso faz o papel dele."""

    def fake(self, body):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "python2")
        with open(path, "w") as handle:
            handle.write("#!/bin/sh\n" + body)
        os.chmod(path, 0o755)
        old = am.PYTHON2
        self.addCleanup(setattr, am._backend, "PYTHON2", old)
        am._backend.PYTHON2 = path

    def test_parses_marked_json_and_sorts_security_first(self):
        payload = {"updates": [{"name": "zz", "installed": "1-1", "candidate": "2-1", "security": False},
                               {"name": "openssl", "installed": "1-1", "candidate": "1-2", "security": True}],
                   "warning": None}
        self.fake("echo 'Loaded plugins: fastestmirror'\necho '%s%s'\n" % (am.COLLECT_MARKER, json.dumps(payload)))
        updates = am.collect_updates()
        self.assertEqual([(u.name, u.security) for u in updates], [("openssl", True), ("zz", False)])

    def test_failure_is_none_not_empty(self):
        self.fake("echo 'LockError: travado' >&2\nexit 2\n")
        with self.assertLogs(level="ERROR") as logs:
            self.assertIsNone(am.collect_updates())
        self.assertIn("travado", "\n".join(logs.output))

    def test_flags_are_passed(self):
        self.fake('echo "%s{\\"updates\\": [], \\"warning\\": \\"$*\\"}"\n' % am.COLLECT_MARKER)
        with self.assertLogs(level="WARNING") as logs:
            self.assertEqual(am.collect_updates(False, False, 60, False), [])
        self.assertIn("--no-refresh --strict-repos --no-plugins", "\n".join(logs.output))


class MiscTests(unittest.TestCase):
    def test_needs_restarting_el7_and_el8_formats(self):
        el7 = ("Core libraries or services have been updated:\n  kernel -> 3.10.0-1160.119.1.el7\n"
               "  openssl-libs -> 1:1.0.2k-26.el7_9\n\nReboot is required to ensure that your system benefits "
               "from these updates.\n\nMore information:\nhttps://access.redhat.com/solutions/27943\n")
        self.assertEqual(am.parse_needs_restarting(el7), ["kernel", "openssl-libs"])
        self.assertEqual(am.parse_needs_restarting("x:\n  * glibc\n  * kernel\n"), ["glibc", "kernel"])

    def test_kernel_names(self):
        for name in ("kernel", "kernel-uek", "kernel-rt", "kernel-debug"):
            self.assertTrue(am.is_kernel_package(name), name)
        for name in ("kernel-headers", "kernel-devel", "kernel-tools", "kernel-firmware"):
            self.assertFalse(am.is_kernel_package(name), name)

    def test_labels_and_command(self):
        self.assertEqual(am.LABEL, "YUM")
        self.assertEqual(am.UPGRADE_COMMAND, "sudo yum update")

    def test_collector_is_valid_python2_style_code(self):
        path = os.path.join(os.path.dirname(__file__), "..", "..", "src", "zelapac_yum_collect.py")
        with open(path, encoding="utf-8") as handle:
            source = handle.read()
        compile(source, path, "exec")
        self.assertNotIn("f\"", source)
        self.assertTrue(source.startswith("#!/usr/bin/python2"))


class YumRebootTests(unittest.TestCase):
    def setUp(self):
        del am._reboot_warned[:]
        self.addCleanup(am._reboot_warned.__delitem__, slice(None))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        old = os.environ["PATH"]
        os.environ["PATH"] = self.dir
        self.addCleanup(os.environ.__setitem__, "PATH", old)

    def script(self, body):
        path = os.path.join(self.dir, "needs-restarting")
        with open(path, "w") as handle:
            handle.write("#!/bin/sh\n" + body)
        os.chmod(path, 0o755)

    def test_reboot_needed(self):
        self.script('echo "Core libraries or services have been updated:"\necho "  kernel -> 3.10.0-1160.119.1.el7"\nexit 1\n')
        self.assertEqual(am.reboot_required(), (True, ["kernel"]))
        self.assertEqual(am._reboot_warned, [])

    def test_missing_command_is_logged_once(self):
        with self.assertLogs("zelapac", level="WARNING") as logs:
            self.assertEqual(am.reboot_required(), (False, []))
            am.reboot_required()
        self.assertEqual(len(logs.output), 1)
        self.assertIn("yum-utils", logs.output[0])

    def test_unknown_exit_status_is_logged(self):
        self.script("exit 3\n")
        with self.assertLogs("zelapac", level="WARNING") as logs:
            self.assertEqual(am.reboot_required(), (False, []))
        self.assertIn("código 3", logs.output[0])


if __name__ == "__main__":
    unittest.main()
