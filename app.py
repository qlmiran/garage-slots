import json
import re
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

import booking
from db import DB, ROOT, connect, initialize


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, data):
        html = isinstance(data, str)
        body = data if html else json.dumps(data, ensure_ascii=True)
        raw = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def fields(self, path):
        size = self.headers.get("Content-Length", "0")
        if self.headers.get("Transfer-Encoding") or not re.fullmatch("[0-9]{1,5}", size) or int(size) > 4096:
            raise ValueError("Укажите длину тела до 4096 байт")
        if path != "/bookings":
            return None
        try:
            data = json.loads(self.rfile.read(int(size)).decode("utf-8"))
        except (ValueError, RecursionError):
            raise ValueError("Нужен корректный JSON в UTF-8") from None
        if not isinstance(data, dict) or set(data) != {"service_id", "post_id", "start", "client"}:
            raise ValueError("Нужны поля service_id, post_id, start и client")
        return data

    def route(self, db, path, query, demo):
        fields = self.fields(path) if self.command == "POST" else None
        if self.command == "GET":
            if path == "/":
                return 200, (ROOT / "static/index.html").read_text(encoding="utf-8")
            if path == "/services":
                return 200, [dict(r) for r in db.execute("SELECT * FROM services ORDER BY id")]
            if path == "/posts":
                return 200, dict(posts=[dict(r) for r in db.execute("SELECT * FROM posts ORDER BY id")],
                                 opening=booking.OPEN, closing=booking.CLOSE)
            if path == "/bookings":
                return 200, [dict(r) for r in booking.schedule(db, query.get("date"))]
            if path == "/free":
                service = query.get("service", "")
                if not re.fullmatch("[0-9]{1,19}", service):
                    raise ValueError("Укажите номер услуги")
                return 200, booking.free(db, int(service), query.get("date"))
        elif path == "/bookings":
            if demo:  # пауза между проверкой и вставкой, чтобы гонка была видна каждый раз
                return 201, booking.book_naive(db, **fields, pause=0.2)
            return 201, booking.book(db, **fields)
        elif match := re.fullmatch(r"/bookings/([1-9][0-9]{0,17})/cancel", path):
            return 200, booking.cancel(db, int(match[1]))
        raise LookupError("Адрес не найден")

    def do_GET(self):
        try:
            url = urlsplit(self.path)
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            demo = query.get("demo") == "1"
            with closing(connect(self.server.demo if demo else self.server.main)) as db:
                code, data = self.route(db, url.path, query, demo)
            self.reply(code, data)
        except (ValueError, LookupError, booking.Conflict) as exc:
            code = 409 if isinstance(exc, booking.Conflict) else 404 if isinstance(exc, LookupError) else 400
            self.reply(code, {"error": str(exc)})
        except (sqlite3.Error, OSError) as exc:
            self.log_error("%s", exc)
            self.reply(500, {"error": "Не удалось прочитать файл или выполнить запрос к базе"})

    do_POST = do_GET


def make_server(main, demo, port=8000):
    if Path(main).resolve() == Path(demo).resolve():
        raise ValueError("Для показа нужна отдельная база")
    for path in (main, demo):
        with closing(connect(path)) as db:
            initialize(db, examples=path == main)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.main, server.demo = main, demo
    return server


if __name__ == "__main__":
    with TemporaryDirectory() as folder, make_server(DB, Path(folder) / "demo.db") as server:
        print("Откройте http://127.0.0.1:8000")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("Сервер остановлен")
