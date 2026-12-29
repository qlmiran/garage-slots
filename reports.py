import sys
from contextlib import closing
from datetime import date, timedelta

from booking import CLOSE, OPEN, check_date
from db import DB, ROOT, connect


def reports(db, first, until):
    if check_date(first) >= check_date(until):
        raise ValueError("Конец периода должен быть позже начала")
    days = (date.fromisoformat(until) - date.fromisoformat(first)).days
    params = dict(first=first, until=until, days=days, opening=OPEN, closing=CLOSE)
    sql = (ROOT / "queries.sql").read_text(encoding="utf-8")
    for query in sql.strip().removesuffix(";").split(";"):
        title = query.strip().splitlines()[0].removeprefix("-- ")
        yield title, db.execute(query, params).fetchall()


if __name__ == "__main__":
    period = sys.argv[1:] or [str(date.today()), str(date.today() + timedelta(days=7))]
    if len(period) != 2:
        sys.exit("Укажите начало и конец периода в формате ГГГГ-ММ-ДД")
    if not DB.exists():
        sys.exit("Базы пока нет. Сначала запустите python app.py")
    try:
        with closing(connect()) as db:
            for question, rows in reports(db, *period):
                print("\n" + question)
                for row in rows:
                    print(dict(row))
    except ValueError as error:
        sys.exit(str(error))
