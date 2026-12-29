import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from http.client import HTTPConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Thread
from unittest.mock import patch

from app import Handler, make_server


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        root = Path(directory.name)
        server = make_server(root/"main.db", root/"demo.db", 0)
        cls.address = server.server_address
        cls.addClassCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.shutdown)
        quiet = patch.object(Handler, "log_request")
        quiet.start()
        cls.addClassCleanup(quiet.stop)

    def setUp(self):
        self.day = str(date.today()+timedelta(days=7))
        self.body = dict(post_id=1, service_id=1, client="Клиент", start=self.day+"T10:00")

    def request(self, url, body=None):
        conn = HTTPConnection(*self.address, timeout=6)
        try:
            if isinstance(body, dict):
                body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            conn.request("GET" if body is None else "POST", url, body)
            response = conn.getresponse()
            raw = response.read().decode("utf-8")
            return response.status, raw if url == "/" else json.loads(raw)
        finally:
            conn.close()

    def test_home(self):
        self.assertEqual(self.address[0], "127.0.0.1")
        code, page = self.request("/")
        self.assertEqual(code, 200)
        self.assertIn("Отправить два запроса сразу", page)

    def test_catalog(self):
        code, rows = self.request("/services")
        self.assertEqual(code, 200)
        self.assertEqual(rows[0]["duration"], 60)

    def test_free(self):
        code, rows = self.request("/free?service=4&date="+self.day)
        self.assertEqual(code, 200)
        self.assertEqual(rows[0]["post_id"], 3)

    def test_create_conflict_cancel(self):
        code, data = self.request("/bookings", self.body)
        self.assertEqual(code, 201)
        self.assertEqual(self.request("/bookings", dict(self.body, start=self.day+"T10:20"))[0], 409)
        url = f"/bookings/{data['id']}/cancel"
        self.assertEqual(self.request(url, b"")[0], 200)
        self.assertEqual(self.request(url, b"")[0], 404)
        self.assertNotIn(data["id"], [r["id"] for r in self.request("/bookings?date="+self.day)[1]])

    def test_missing(self):
        self.assertEqual(self.request("/absent")[0], 404)
        self.assertEqual(self.request("/bookings/0/cancel", b"")[0], 404)
        self.assertEqual(self.request("/bookings/9999999999999999999/cancel", b"")[0], 404)
        self.assertEqual(self.request("/bookings", dict(self.body, service_id=50))[0], 404)
        self.assertEqual(self.request("/bookings", dict(self.body, post_id=50))[0], 404)

    def test_bad_json(self):
        for body in (b"", b"{", b"[]", b"\xff", b"["*1500+b"]"*1500, {}, dict(self.body, naive=True)):
            with self.subTest(body=body):
                code, data = self.request("/bookings", body)
                self.assertEqual(code, 400)
                self.assertTrue(data["error"])

    def test_invalid_fields(self):
        for change in (dict(post_id=True), dict(client=" "), dict(service_id=1.2), dict(start=None)):
            with self.subTest(change=change):
                self.assertEqual(self.request("/bookings", dict(self.body, **change))[0], 400)

    def test_bad_query(self):
        for url in ("/bookings", "/free?service=a", "/free?service=1&date=bad"):
            with self.subTest(url=url):
                self.assertEqual(self.request(url)[0], 400)

    def test_body_limit(self):
        code, data = self.request("/bookings", b" "*4097)
        self.assertEqual(code, 400)
        self.assertIn("4096", data["error"])

    def test_cancel_body_limit(self):
        code, data = self.request("/bookings/10/cancel", b" "*4097)
        self.assertEqual(code, 400)
        self.assertIn("4096", data["error"])

    def pair(self, url):
        barrier = Barrier(2)

        def send():
            barrier.wait(timeout=5)
            return self.request(url, dict(self.body, start=self.day+"T14:00"))[0]

        with ThreadPoolExecutor(2) as pool:
            tasks = [pool.submit(send) for _ in range(2)]
            return [t.result() for t in tasks]

    def test_race_and_demo_isolation(self):
        url = "/bookings?date="+self.day
        self.assertEqual(self.pair("/bookings?demo=1"), [201, 201])
        self.assertEqual(len(self.request(url+"&demo=1")[1]), 2)
        self.assertEqual(self.request(url)[1], [])
        self.assertCountEqual(self.pair("/bookings"), [201, 409])
        self.assertEqual(len(self.request(url)[1]), 1)
