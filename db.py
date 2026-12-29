import sqlite3
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / "garage.db"


def connect(path=DB):
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA busy_timeout = 5000")
    return db


def initialize(db, examples=False):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='bookings'").fetchone():
        return
    # Весь каталог и записи вымышлены. Заполняем только новую базу.
    db.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
    with db:
        db.executemany("INSERT INTO services VALUES (?,?,?,?)", [
            (1, "Замена масла", 60, 6000), (2, "Диагностика", 30, 4000),
            (3, "Замена тормозов", 120, 15000), (4, "Шиномонтаж", 60, 8000)])
        db.executemany("INSERT INTO posts VALUES (?,?)", [
            (1, "Пост 1"), (2, "Пост 2"), (3, "Пост 3")])
        db.executemany("INSERT INTO post_services VALUES (?,?)",
                       [(1, 1), (1, 2), (1, 3), (2, 1), (2, 2), (3, 2), (3, 4)])
        if examples:
            day = (date.today() + timedelta(days=1)).isoformat() + "T"
            db.executemany("INSERT INTO bookings(post_id,service_id,start,end,client) VALUES (?,?,?,?,?)", [
                (1, 3, day+"10:00", day+"12:00", "Анна"), (2, 1, day+"13:00", day+"14:00", "Илья"),
                (3, 4, day+"15:00", day+"16:00", "Анна")])
