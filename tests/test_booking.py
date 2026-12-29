import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from booking import Conflict, book, cancel, free, schedule
from db import connect, initialize
from otsenka import scenarios, worker
from reports import reports


class GarageTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.db"
        self.db = connect(self.path)
        self.addCleanup(self.db.close)
        initialize(self.db)
        self.day = str(date.today() + timedelta(days=3))
        self.next_day = str(date.today() + timedelta(days=4))

    def reserve(self, time="10:00", service=1, post=1, client="Тест"):
        return book(self.db, post, service, self.day+"T"+time, client)

    def test_settings_on_another_connection(self):
        with closing(connect(self.path)) as other:
            self.assertEqual(other.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertGreater(other.execute("PRAGMA busy_timeout").fetchone()[0], 0)

    def test_schema_forbids_unsupported_pair(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
            self.db.execute("INSERT INTO bookings(post_id,service_id,start,end,client) "
                            "VALUES (3,1,'2030-01-01T10:00','2030-01-01T11:00','A')")

    def test_schema_requires_positive_interval(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "CHECK"):
            self.db.execute("INSERT INTO bookings(post_id,service_id,start,end,client) "
                            "VALUES (1,1,'2030-01-01T10:00','2030-01-01T10:00','A')")

    def test_broken_file(self):
        path = self.path.with_name("broken.db")
        path.write_text("сломанный файл", encoding="utf-8")
        with closing(connect(path)) as db, self.assertRaises(sqlite3.DatabaseError):
            initialize(db)

    def test_reopening_keeps_bookings(self):
        self.reserve()
        initialize(self.db, examples=True)
        self.assertEqual(len(schedule(self.db, self.day)), 1)

    def test_service_sets_end(self):
        self.assertEqual(self.reserve("10:17", 3)["end"], self.day+"T12:17")

    def test_all_kinds_of_overlap(self):
        self.reserve()
        for time, service in [("10:00", 1), ("09:59", 1), ("10:59", 1), ("10:15", 2), ("09:30", 3)]:
            with self.subTest(time=time), self.assertRaises(Conflict):
                self.reserve(time, service)

    def test_touch_both_ends(self):
        self.reserve()
        self.reserve("09:00")
        self.reserve("11:00")
        self.assertEqual(len(schedule(self.db, self.day)), 3)

    def test_separate_posts(self):
        self.reserve()
        self.reserve(post=2)
        self.assertEqual({r["post_id"] for r in schedule(self.db, self.day)}, {1, 2})

    def test_other_day_is_free(self):
        self.reserve()
        book(self.db, 1, 1, self.next_day+"T10:00", "А")
        self.assertEqual(len(schedule(self.db, self.next_day)), 1)

    def test_exact_working_limits(self):
        self.reserve("09:00")
        self.assertEqual(self.reserve("17:30", 2)["end"], self.day+"T18:00")

    def test_outside_hours(self):
        for time in ("08:59", "17:01", "18:00", "23:59"):
            with self.subTest(time=time), self.assertRaisesRegex(ValueError, "часы работы"):
                self.reserve(time)

    def test_past(self):
        with self.assertRaisesRegex(ValueError, "прошлое"):
            book(self.db, 1, 1, "2000-01-01T10:00", "А")

    def test_ambiguous_input(self):
        for time in ("10", "10:00:00", "10:00Z", "10:00+05:00", "25:60"):
            with self.subTest(time=time), self.assertRaises(ValueError):
                self.reserve(time)

    def test_bad_day(self):
        for day in ("", None, "2040-02-31", "20400101"):
            with self.subTest(day=day), self.assertRaises(ValueError):
                free(self.db, 1, day)

    def test_invalid_client(self):
        for name in ("", "  ", None, 0, "а"*81, "а\0б"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.reserve(client=name)

    def test_sql_injection_as_name(self):
        name = "О'Брайен'); DROP TABLE bookings; --"
        self.reserve(client=name)
        self.assertEqual(schedule(self.db, self.day)[0]["client"], name)

    def test_finished_visit_does_not_open_past_time(self):
        # Сейчас 15:00, утренняя запись уже прошла: окно начинается с 15:01, а не с 11:00.
        day = str(date.today()+timedelta(days=30))
        book(self.db, 3, 4, day+"T10:00", "Анна")
        with patch("booking.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime.fromisoformat(day+"T15:00")
            self.assertEqual(free(self.db, 4, day)[0]["start"], "15:01")

    def test_current_minute_is_allowed(self):
        # Окно предложило 15:01, клиент нажал кнопку в 15:01:30.
        day = str(date.today()+timedelta(days=30))
        with patch("booking.datetime", wraps=datetime) as clock:
            clock.now.return_value = datetime.fromisoformat(day+"T15:01:30")
            self.assertEqual(book(self.db, 1, 1, day+"T15:01", "Анна")["end"], day+"T16:01")

    def test_unknown_service(self):
        with self.assertRaises(LookupError):
            self.reserve(service=99)

    def test_unsupported_post(self):
        with self.assertRaisesRegex(ValueError, "не выполняет"):
            self.reserve(post=3)

    def test_empty_day_only_matching_posts(self):
        self.assertEqual(free(self.db, 4, self.day),
                         [dict(post_id=3, post="Пост 3", start="09:00", end="18:00")])

    def test_short_gaps_excluded(self):
        self.reserve()
        self.reserve("13:00")
        windows = free(self.db, 3, self.day)
        self.assertEqual([(w["start"], w["end"]) for w in windows],
                         [("11:00", "13:00"), ("14:00", "18:00")])

    def test_no_slots_in_past(self):
        self.assertEqual(free(self.db, 1, "2000-01-01"), [])

    def test_cancellation_preserves_history(self):
        key = self.reserve()["id"]
        cancel(self.db, key)
        self.assertEqual(schedule(self.db, self.day), [])
        self.assertEqual(self.db.execute("SELECT status FROM bookings").fetchone()[0], "cancelled")
        self.assertNotEqual(self.reserve()["id"], key)

    def test_rollback_after_failed_insert(self):
        self.db.execute("""CREATE TRIGGER fail AFTER INSERT ON bookings
                           BEGIN SELECT RAISE(FAIL, 'сбой'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "сбой"):
            self.reserve()
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(schedule(self.db, self.day), [])
        self.db.execute("DROP TRIGGER fail")
        self.reserve()

    def test_concurrent_partial_overlap(self):
        barrier = Barrier(2)
        with ThreadPoolExecutor(2) as pool:
            tasks = [pool.submit(worker, self.path, book, self.day+"T"+time, barrier)
                     for time in ("10:00", "10:59")]
            self.assertCountEqual([t.result() for t in tasks], [1, 0])
        self.assertEqual(len(schedule(self.db, self.day)), 1)

    def test_reference_cases(self):
        cases = list(scenarios())
        self.assertEqual(len(set(cases)), 72)
        for i, (hour, time, service, expected) in enumerate(cases):
            self.day = str(date.today() + timedelta(days=i+1))
            self.reserve(f"{hour}:00")
            with self.subTest(hour=hour, time=time, service=service):
                if expected:
                    self.reserve(time, service)
                else:
                    with self.assertRaises((ValueError, Conflict)):
                        self.reserve(time, service)


class ReportTests(unittest.TestCase):
    def setUp(self):
        db = connect(":memory:")
        self.addCleanup(db.close)
        initialize(db)
        day = date.today()+timedelta(days=1)
        start = str(day)+"T"
        book(db, 1, 1, start+"09:45", "А")
        book(db, 2, 1, start+"10:00", "А")
        book(db, 3, 4, start+"17:00", "Б")
        cancel(db, book(db, 1, 2, start+"12:00", "Б")["id"])
        until = str(day+timedelta(days=2))
        book(db, 1, 3, until+"T12:00", "Б")
        self.data = [[tuple(row) for row in rows] for _, rows in reports(db, str(day), until)]

    def test_load_includes_empty_days(self):
        self.assertEqual([r[2] for r in self.data[0]], [60, 60, 60, 0, 0, 0])

    def test_revenue(self):
        self.assertEqual(self.data[1], [("Замена масла", 2, 12000), ("Шиномонтаж", 1, 8000)])

    def test_hourly_split_and_ties(self):
        hours = {h: (minutes, rank) for h, minutes, rank in self.data[2]}
        self.assertEqual(hours[9], (345, 2))
        self.assertEqual(hours[10], (255, 4))
        self.assertEqual(hours[11], hours[12])
        self.assertEqual(hours[11], (360, 1))

    def test_repeat_clients(self):
        self.assertEqual(self.data[3], [("А", 2)])

    def test_no_visits(self):
        self.assertEqual(self.data[4], [("Диагностика",), ("Замена тормозов",)])

    def test_reversed_period(self):
        with self.assertRaises(ValueError):
            list(reports(None, "2030-02-01", "2030-01-01"))
