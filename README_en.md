# garage-slots

A small garage can see free time on each lift, book a car and cancel a visit. When two requests overlap on one lift, only one can succeed.

For example, `GET /free?service=4&date=2027-01-05` returned this window on an empty day.

```json
[{"post_id":3,"post":"Пост 3","start":"09:00","end":"18:00"}]
```

Pick a future date. The service must finish by the end of the window.

## Run

Use Python 3.11 with SQLite supporting STRICT and unixepoch. No external packages are needed.

```powershell
python app.py
```

Open http://127.0.0.1:8000. The first run creates `garage.db` with sample visits for tomorrow. Pick a free time and press the two-request button. One visit stays in the main database. Click a visit to cancel it.

## How it works

1. The page loads services, lifts and the daily schedule.
2. Python finds gaps long enough for the service.
3. Each request opens a separate SQLite connection. Local ISO times sort in chronological order.
4. The first writer runs `BEGIN IMMEDIATE`, checks for overlap, inserts and commits. The second writer sees the booking and returns 409. Adjacent visits are allowed.
5. Cancellation changes the status and frees the time.

The “без защиты” switch selects a separate temporary database and the naive method: check first, insert later. A 0.2 second pause between the two steps makes the race visible every time, so both requests return 201.

## Checks and reports

```powershell
python -m unittest
python otsenka.py
python reports.py
```

45 tests pass. The naive method only compares start times, so a visit starting at 10:15 can slip into a 10:00–11:00 booking. It allowed 35 double bookings in 72 single attempts and 46 in 50 simultaneous pairs. The protected method allowed none. Neither had false refusals or lock errors. The benchmark adds no pauses, and the number of races changes from run to run (I have seen 42 to 48).

The reports cover load, expected revenue, free hours, repeat names and unused services. The optional end date is exclusive. Names can coincide and listed prices may differ from payments. There is no staff login, reminder system or multi-server support.

All data is fictional. MIT license, see [LICENSE](LICENSE).

Made with the help of AI assistants.
