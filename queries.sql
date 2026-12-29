-- Какие посты загружены по дням и сколько минут занято, включая нулевые дни?
WITH RECURSIVE days(day) AS (
    SELECT :first UNION ALL SELECT date(day,'+1 day') FROM days WHERE date(day,'+1 day') < :until
)
SELECT day, p.name, COALESCE(SUM(unixepoch(b.end)-unixepoch(b.start)),0)/60 AS busy_minutes
FROM days CROSS JOIN posts p LEFT JOIN active b
    ON b.post_id=p.id AND b.start >= day AND b.start < date(day,'+1 day')
GROUP BY day, p.id ORDER BY day, p.id;

-- Сколько тенге принесут подтверждённые записи по каждой услуге по текущему прайсу?
SELECT s.name, COUNT(*) AS visits, SUM(s.price) AS revenue
FROM services s JOIN active b ON b.service_id=s.id
WHERE b.start >= :first AND b.start < :until
GROUP BY s.id ORDER BY revenue DESC, s.name;

-- В какие часы остаётся больше всего свободных минут по всем постам за период?
WITH RECURSIVE hours(h) AS (
    SELECT :opening UNION ALL SELECT h+1 FROM hours WHERE h+1 < :closing
), visits AS (
    -- Начало и конец визита в минутах от полуночи: из «...T10:30» получаем 630.
    SELECT substr(start,12,2)*60 + substr(start,15,2) AS a,
           substr(end,12,2)*60 + substr(end,15,2) AS z
    FROM active WHERE start >= :first AND start < :until
), busy AS (
    -- min и max с двумя значениями обрезают визит по границам часа.
    SELECT h, SUM(min(z, (h+1)*60) - max(a, h*60)) AS minutes
    FROM hours JOIN visits ON a < (h+1)*60 AND z > h*60 GROUP BY h
), totals AS (
    SELECT h, :days*60*(SELECT COUNT(*) FROM posts) - COALESCE(minutes, 0) AS free_minutes
    FROM hours LEFT JOIN busy USING (h)
)
SELECT h, free_minutes, DENSE_RANK() OVER (ORDER BY free_minutes DESC) AS place
FROM totals ORDER BY place, h;

-- Кто записался больше одного раза за период?
SELECT client, COUNT(*) AS visits FROM active WHERE start >= :first AND start < :until
GROUP BY client HAVING COUNT(*) > 1 ORDER BY visits DESC, client;

-- Какие услуги никто не выбрал за период?
SELECT s.name FROM services s LEFT JOIN active b
    ON s.id=b.service_id AND b.start >= :first AND b.start < :until
WHERE b.id IS NULL ORDER BY s.name;
