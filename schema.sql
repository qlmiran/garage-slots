-- В SQLite внешние ключи включаются отдельно для каждого соединения.
PRAGMA foreign_keys = ON;

-- Все таблицы создаём одной транзакцией: либо база готова целиком, либо её нет.
BEGIN;

-- Длительность в минутах, цена в целых тенге, дробей и ошибок округления нет.
CREATE TABLE services (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    duration INTEGER NOT NULL CHECK (duration > 0),
    price INTEGER NOT NULL CHECK (price >= 0)
) STRICT;

-- У поста есть постоянный номер и понятное мастеру название.
CREATE TABLE posts (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
) STRICT;

-- Составной ключ запрещает повтор пары и позволяет сослаться на неё из записи.
CREATE TABLE post_services (
    post_id INTEGER REFERENCES posts(id),
    service_id INTEGER REFERENCES services(id),
    PRIMARY KEY (post_id, service_id)
) STRICT;

-- Местное время YYYY-MM-DDTHH:MM сортируется как текст в календарном порядке.
CREATE TABLE bookings (
    id INTEGER PRIMARY KEY,
    post_id INTEGER NOT NULL,
    service_id INTEGER NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL CHECK (end > start),
    -- Отмена сохраняет историю и освобождает интервал.
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'cancelled')),
    client TEXT NOT NULL CHECK (length(trim(client)) BETWEEN 1 AND 80),
    -- Даже при прямой вставке пост должен поддерживать услугу.
    FOREIGN KEY (post_id, service_id) REFERENCES post_services(post_id, service_id)
) STRICT;

-- Расписание и отчёты исключают отменённые записи одинаково.
CREATE VIEW active AS SELECT * FROM bookings WHERE status = 'active';
-- При поиске пересечений сначала ограничиваем пост и начало.
CREATE INDEX post_time ON bookings(post_id, start, end) WHERE status = 'active';
-- Общий календарь и отчёты выбирают диапазон дат по всем постам.
CREATE INDEX calendar ON bookings(start) WHERE status = 'active';
-- Ускоряет проверку ссылок на пару при изменении списка услуг поста.
CREATE INDEX capabilities ON bookings(post_id, service_id);

COMMIT;
