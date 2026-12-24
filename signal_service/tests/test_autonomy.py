"""Копии базы, сигналы администратору, присмотр и автозапуск."""
import json
import os
import plistlib
import sqlite3
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from unittest import mock

import httpx

from signal_service import alert, autostart, backup, config, crm, db, llm, run, worker
from signal_service.tests.test_service import Base


def spoil(path: Path) -> None:
    """Портит середину файла: заголовок цел, данные нет."""
    with sqlite3.connect(path) as c:
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    c.close()
    b = bytearray(path.read_bytes())
    b[4096:] = os.urandom(len(b) - 4096)
    path.write_bytes(b)


class Alone(Base):
    def setUp(self):
        super().setUp()
        env = {"ACADEMY_DB": self.tmp.name + "/training.sqlite3", "SIGNAL_BACKUP_DIR": "", "SIGNAL_BACKUP_DAYS": "7", "SIGNAL_ALERT_URL": "https://chat.test/hook/СЕКРЕТ",
               "SIGNAL_ALERT_CHAT": ""}
        self.sent, self.online = [], True
        for p in (mock.patch.dict(os.environ, env), mock.patch.object(alert.httpx, "post", self.post)):
            p.start()
            self.addCleanup(p.stop)
        with sqlite3.connect(env["ACADEMY_DB"]) as c:
            c.execute("CREATE TABLE attempts(id)")
            c.execute("INSERT INTO attempts VALUES('a1')")
        c.close()
        self.db = config.STATE / "signal.sqlite3"

    def post(self, url, json, timeout):
        if not self.online:
            raise httpx.ConnectError("нет связи")
        self.sent.append(json)
        return httpx.Response(200, request=httpx.Request("POST", url))

    def copy(self, name: str, calls: int = 1) -> Path:
        p = backup.save()
        p = p.rename(p.with_name(name))
        (p / "info.json").write_text(json.dumps({"calls": calls}))
        return p


class BackupTest(Alone):
    def test_damaged_base_comes_back(self):
        cid = self.done()
        copy = backup.save()
        self.assertEqual((copy.stat().st_mode & 0o77, sorted(p.name for p in copy.iterdir())), (0, ["info.json", "signal.sqlite3.gz", "training.sqlite3.gz"]))
        self.assertEqual(backup.damaged(), [])
        spoil(self.db)
        self.assertEqual(backup.damaged(), ["signal.sqlite3"])
        with self.assertLogs("signal", "WARNING"):
            run.guard()
        self.assertEqual(db.call_row(cid)["status"], "done")
        self.assertTrue(db.latest_evaluation(cid)["score"])
        self.assertTrue(list(config.STATE.glob("replaced-*/signal.sqlite3")))
        alert.check()
        self.assertIn("вернул копию", self.sent[0]["text"])

    def test_bad_copy_is_skipped(self):
        cid = self.done()
        self.copy("2026-01-01_030000")
        last = self.copy("2026-01-02_030000")
        (last / "signal.sqlite3.gz").write_bytes(b"\x1f\x8b" + os.urandom(500))
        self.assertEqual(backup.restore()[0].name, "2026-01-01_030000")
        self.assertIsNotNone(db.call_row(cid))
        self.assertFalse(list(config.STATE.glob("*.restore")))
        with self.assertRaises(backup.Damaged):
            backup.restore("2026-01-02_030000")

    def test_nothing_to_restore_stops_and_tells_once(self):
        spoil(self.db)
        for _ in range(3):
            with self.assertRaises(SystemExit):
                run.guard()
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(self.db.exists())

    def test_keeps_seven_days_unless_base_shrinks(self):
        for d in range(1, 9):
            self.copy(f"2026-01-0{d}_030000")
        (backup.folder() / "чужая папка").mkdir()
        backup.prune()
        self.assertEqual([p.name[:10] for p in backup.copies()], [f"2026-01-0{d}" for d in range(2, 9)])
        self.assertTrue((backup.folder() / "чужая папка").exists())
        self.copy("2026-01-02_030000".replace("02_", "09_"), calls=0)
        backup.prune()
        self.assertEqual(len(backup.copies()), 8)

    def test_two_copies_at_once(self):
        with ThreadPoolExecutor(3) as pool:
            names = {p.name for p in pool.map(lambda _: backup.save(), range(3))}
        self.assertEqual(sorted(names), [p.name for p in backup.copies()])
        self.assertEqual(len(names), 3)

    def test_once_a_night(self):
        at = lambda *a: datetime(*a).timestamp()
        self.assertTrue(backup.due())
        self.copy("2026-01-05_030010")
        self.assertFalse(backup.due(at(2026, 1, 5, 23)))
        self.assertFalse(backup.due(at(2026, 1, 6, 2, 59)))
        self.assertTrue(backup.due(at(2026, 1, 6, 3, 1)))

    def test_running_service_is_not_replaced(self):
        backup.save()
        busy = db.hold()
        with self.assertRaises(SystemExit) as e:
            backup.main(["restore"])
        self.assertIn("Сервис работает", str(e.exception))
        busy.close()
        backup.main(["restore"])
        restoring = db.hold(alone=True)
        self.addCleanup(restoring.close)
        with mock.patch.object(worker.sys, "argv", ["worker"]), self.assertRaises(SystemExit):
            worker.main()


class AlertTest(Alone):
    def check(self, *problems, now=0.0):
        with mock.patch.object(alert, "problems", lambda: {c: (c, w) for c, w in problems}), mock.patch.object(alert.time, "time", lambda: 1e9 + now):
            alert.check()

    def texts(self):
        return [m["text"].split("\n")[1:] for m in self.sent]

    def test_once_then_fixed(self):
        with self.assertLogs("signal", "WARNING"):
            self.check(("диск", 0), ("модель", 1800))
            self.check(("диск", 0), ("модель", 1800), now=60)
            self.assertEqual(self.texts(), [["Проблема: диск"]])
            self.check(("диск", 0), ("модель", 1800), now=1801)
            self.check(("диск", 0), now=1900)
            self.assertEqual(self.texts()[1:], [["Проблема: модель"]])  # мигнуло — ещё не починилось
            self.check(("диск", 0), now=2200)
            self.assertEqual(self.texts()[2:], [["Исправилось: модель"]])
            self.check(("диск", 0), now=90000)
            self.assertEqual(self.texts()[3:], [["Всё ещё: диск"]])

    def test_no_connection_keeps_the_message(self):
        self.online = False
        with self.assertLogs("signal", "WARNING") as logs:
            alert.tell("база восстановлена")
            self.check(("диск", 0))
            self.online = True
            self.check(("диск", 0), now=60)
            self.check(("диск", 0), now=120)
        self.assertEqual(self.texts(), [["база восстановлена", "Проблема: диск"]])
        self.assertNotIn("СЕКРЕТ", "".join(logs.output))

    def test_what_is_noticed(self):
        self.assertEqual(set(alert.problems()) - {"disk базы", "disk копий"}, set())
        for i in "ab":
            self.upload(i)
        old = time.time() - 3 * 3600
        with db.tx() as c:
            c.execute("UPDATE calls SET updated=? WHERE external_id='a'", (old,))
            c.execute("UPDATE calls SET status='processing', stage='speech', updated=?, lease_until=? WHERE external_id='b'", (old, time.time() + 60))
            c.execute("INSERT INTO outbox(event,payload,error,created) VALUES('call.completed','{}','crm: ConnectError',?)", (old,))
        db.save_settings({"provider": "local"})
        db.put("crm_last", {"at": "…", "error": "HTTPStatusError 401"})
        self.copy("2026-01-05_030000")
        with mock.patch.object(crm, "load", lambda: {"name": "crm"}), mock.patch.object(llm, "alive", lambda _: False), \
                mock.patch.object(alert.shutil, "disk_usage", lambda _: mock.Mock(free=5e9, total=1e11)):
            got = alert.problems()
        self.assertEqual(set(got), {"queue", "stuck", "outbox", "llm local", "crm", "backup", "disk базы", "disk копий"})
        self.assertIn("401", got["crm"][0])
        self.assertEqual((got["crm"][1], got["llm local"][1]), (3600, 1800))
        self.assertNotIn("Марина", str(got))

    def test_status_shows_problems_and_copy(self):
        name = backup.save().name
        with self.assertLogs("signal", "WARNING"):
            self.check(("диск", 0), ("модель", 1e12))
        s = self.http.get("/v1/admin/status", headers=self.h["admin"]).json()
        self.assertEqual(([p["code"] for p in s["problems"]], s["last_backup"]), (["диск"], name))


class WatchTest(Alone):
    def test_copy_failure_and_falls_are_told(self):
        w = run.Watch({"обработчик": (3, time.time())})
        with mock.patch.object(alert, "problems", dict), mock.patch.object(backup, "save", side_effect=OSError("для копии базы не хватает места на диске")), \
                self.assertLogs("signal", "WARNING"):
            w.once()
        self.assertIn("падений подряд 3", self.sent[0]["text"])
        self.assertIn("не хватает места", self.sent[0]["text"])
        self.assertFalse(w.damaged.is_set())

    def test_damage_is_noticed_while_working(self):
        w = run.Watch({})
        w.once()
        self.assertEqual(len(backup.copies()), 1)
        self.assertFalse(w.damaged.is_set())
        spoil(self.db)
        w.once()
        self.assertTrue(w.damaged.is_set())

    def test_frozen_worker(self):
        w, beat = run.Watch({}), config.STATE / "worker.beat"
        beat.touch()
        self.assertFalse(w.frozen())
        os.utime(beat, (1, 1))
        self.assertEqual([w.frozen(), w.frozen()], [False, True])


class AutostartTest(unittest.TestCase):
    def test_files_survive_any_path(self):
        with mock.patch.object(config, "REPO", Path("/srv/мой 100% $проект")), mock.patch.object(autostart.sys, "executable", "/srv/мой 100% $проект/.venv/bin/python"):
            u, p = autostart.systemd("signal"), plistlib.loads(autostart.launchd())
        self.assertIn("WorkingDirectory=/srv/мой 100%% $проект\n", u)
        self.assertIn('ExecStart="/srv/мой 100%% $$проект/.venv/bin/python" -u -m signal_service.run\n', u)
        self.assertIn("Restart=always", u)
        self.assertEqual((p["ProgramArguments"][0], p["RunAtLoad"], p["KeepAlive"]), ("/srv/мой 100% $проект/.venv/bin/python", True, True))


if __name__ == "__main__":
    unittest.main()
