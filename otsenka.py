import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from booking import Conflict, book, book_naive
from db import connect, initialize


# Начало и конец рабочего дня: минута от полуночи и номер услуги.
LIMITS = [(539, 2), (540, 2), (960, 3), (961, 3), (1050, 2), (1051, 2), (1080, 1)]


def scenarios():
    # Эталон занимает отдельные минуты. Длительности заданы независимо от каталога SQL.
    work = set(range(9*60, 18*60))
    for hour in range(10, 15):
        a = hour*60
        taken = set(range(a, a+60))
        for start, service in [
            (a, 1), (a, 2), (a, 3), (a-60, 1), (a+60, 1), (a-30, 1), (a+30, 1),
            (a+10, 2), (a-30, 3), (a-59, 1), (a+59, 2), (a+30, 2), (a-30, 2)
        ] + (LIMITS if hour == 10 else []):
            requested = set(range(start, start+{1: 60, 2: 30, 3: 120}[service]))
            yield hour, f"{start//60:02}:{start%60:02}", service, requested <= work and taken.isdisjoint(requested)


def attempt(db, method, start, service=1):
    try:
        method(db, 1, service, start, "Клиент")
        return 1
    except (Conflict, ValueError):
        return 0
    except sqlite3.OperationalError as exc:
        if exc.sqlite_errorcode not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise
        return -1


def worker(path, method, start, barrier):
    with closing(connect(path)) as db:
        barrier.wait(timeout=5)
        return attempt(db, method, start)


def evaluate(path, method, today):
    doubles = refusals = locks = 0
    with closing(connect(path)) as db:
        initialize(db)
        for i, (hour, time, service, expected) in enumerate(scenarios(), 1):
            day = str(today + timedelta(days=i)) + "T"
            book(db, 1, 1, day+f"{hour}:00", "Первая запись")
            result = attempt(db, method, day+time, service)
            doubles += result == 1 and not expected
            refusals += result == 0 and expected
            locks += result == -1
    yield f"{i} по одному", doubles, refusals, locks
    doubles = refusals = locks = 0
    with ThreadPoolExecutor(2) as pool:
        for i in range(101, 151):
            start = str(today + timedelta(days=i)) + "T10:00"
            barrier = Barrier(2)
            pair = [pool.submit(worker, path, method, start, barrier) for _ in range(2)]
            results = [task.result() for task in pair]
            doubles += results == [1, 1]
            refusals += results == [0, 0]
            locks += results.count(-1)
    yield "50 пар сразу", doubles, refusals, locks


if __name__ == "__main__":
    print(f"{'Способ':15} {'Сценарий':15} {'Двойные':>8} {'Ложные отказы':>15} {'Ошибки блокировки':>19}")
    today = date.today()
    with TemporaryDirectory() as folder:
        for method, name in [(book_naive, "Без защиты"), (book, "С защитой")]:
            for group, doubles, refusals, locks in evaluate(Path(folder)/f"{name}.db", method, today):
                print(f"{name:15} {group:15} {doubles:8} {refusals:15} {locks:19}")
