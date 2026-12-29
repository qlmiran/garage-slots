from datetime import date, datetime, timedelta
from time import sleep

OPEN, CLOSE = 9, 18


class Conflict(Exception):
    """Интервал занят."""


def check_date(day):
    try:
        if date.fromisoformat(day).isoformat() == day:
            return day
    except (TypeError, ValueError):
        pass
    raise ValueError("Укажите дату в формате ГГГГ-ММ-ДД")


def identifier(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("Номер должен быть целым положительным числом")
    return value


def duration(db, service):
    row = db.execute("SELECT duration FROM services WHERE id=?", (identifier(service),)).fetchone()
    if not row:
        raise LookupError("Услуга не найдена")
    return timedelta(minutes=row[0])


def schedule(db, day):
    return db.execute("""
        SELECT b.id, post_id, start, end, client, s.name AS service FROM active b
        JOIN services s ON s.id=b.service_id WHERE start BETWEEN ? AND ? ORDER BY start
    """, (check_date(day), day+"T23:59")).fetchall()


def free(db, service, day):
    length = duration(db, service)
    rows = schedule(db, day)
    posts = db.execute("SELECT p.* FROM posts p JOIN post_services ps ON p.id=ps.post_id "
                       "WHERE service_id=? ORDER BY p.id", (service,))
    now = datetime.now().replace(second=0, microsecond=0) + timedelta(minutes=1)
    opening = datetime.fromisoformat(day).replace(hour=OPEN)
    closing = opening.replace(hour=CLOSE)
    windows = []
    for post in posts:
        cursor = max(opening, now)
        busy = [(datetime.fromisoformat(r["start"]), datetime.fromisoformat(r["end"]))
                for r in rows if r["post_id"] == post["id"]]
        for start, end in busy + [(closing, closing)]:
            if cursor + length <= start:
                windows.append(dict(post_id=post["id"], post=post["name"],
                                    start=cursor.strftime("%H:%M"), end=start.strftime("%H:%M")))
            cursor = max(cursor, end)
    return windows


def interval(db, service, start):
    try:
        moment = datetime.fromisoformat(start)
        if moment.tzinfo or moment.isoformat(timespec="minutes") != start:
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("Начало должно быть в формате ГГГГ-ММ-ДДTЧЧ:ММ") from None
    if moment < datetime.now().replace(second=0, microsecond=0):  # текущая минута ещё годится
        raise ValueError("Нельзя записаться в прошлое")
    length = duration(db, service)
    if moment.hour < OPEN or length > moment.replace(hour=CLOSE, minute=0) - moment:
        raise ValueError(f"Услуга должна целиком попасть в часы работы {OPEN}:00–{CLOSE}:00")
    return (moment + length).isoformat(timespec="minutes")


def check_request(db, post_id, service_id, start, client):
    """Проверяет поля заявки и возвращает время окончания."""
    if not isinstance(client, str) or not 1 <= len(client.strip()) <= 80 or "\0" in client:
        raise ValueError("Укажите имя клиента от 1 до 80 символов")
    identifier(post_id)
    end = interval(db, service_id, start)
    if not db.execute("SELECT 1 FROM posts WHERE id=?", (post_id,)).fetchone():
        raise LookupError("Пост не найден")
    if not db.execute("SELECT 1 FROM post_services WHERE post_id=? AND service_id=?",
                      (post_id, service_id)).fetchone():
        raise ValueError("Этот пост не выполняет услугу")
    return end


def add(db, post_id, service_id, start, end, client):
    result = db.execute("INSERT INTO bookings(post_id, service_id, start, end, client) "
                        "VALUES (?,?,?,?,?)", (post_id, service_id, start, end, client.strip()))
    return {"id": result.lastrowid, "end": end}


def book(db, post_id, service_id, start, client):
    """Проверка и вставка идут одной транзакцией: второй запрос ждёт, пока закончит первый."""
    db.execute("BEGIN IMMEDIATE")
    try:
        end = check_request(db, post_id, service_id, start, client)
        busy = db.execute("SELECT 1 FROM active WHERE post_id=? AND ? < end AND ? > start LIMIT 1",
                          (post_id, start, end))
        if busy.fetchone():
            raise Conflict("Пост уже занят в это время")
        result = add(db, post_id, service_id, start, end, client)
        db.execute("COMMIT")
        return result
    except BaseException:
        db.execute("ROLLBACK")
        raise


def book_naive(db, post_id, service_id, start, client, pause=0):
    """Так делать нельзя. Нужна только для сравнения: нет транзакции, сверяется лишь начало."""
    end = check_request(db, post_id, service_id, start, client)
    busy = db.execute("SELECT 1 FROM active WHERE post_id=? AND start=?", (post_id, start))
    if busy.fetchone():
        raise Conflict("Пост уже занят в это время")
    sleep(pause)
    return add(db, post_id, service_id, start, end, client)


def cancel(db, booking_id):
    result = db.execute("UPDATE bookings SET status='cancelled' WHERE id=? AND status='active'",
                        (identifier(booking_id),))
    if not result.rowcount:
        raise LookupError("Активная запись не найдена")
    return {"status": "cancelled"}
