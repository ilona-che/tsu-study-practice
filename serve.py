# -*- coding: utf-8 -*-
"""Учебный стенд к теме «Запросы к сети и парсинг».

Маленький новостной сайт, который работает без интернета. Написан только на стандартной
библиотеке Python, ставить ничего не нужно.

Ведёт себя как настоящие сайты:
  * отвечает 403, если программа не представилась (User-Agent по умолчанию у requests);
  * отвечает 429, если запросы идут чаще 3 в секунду;
  * на материал №13 отвечает 500 через раз (проверка повторных попыток);
  * страница /archive отдаётся в кодировке cp1251 без charset в заголовке;
  * /api/slow?seconds=5 отвечает с задержкой (опыты с timeout).

Запуск, вариант А (каждый у себя, в тетради Jupyter, файл serve.py лежит рядом с тетрадью):

    import serve
    serve.start()                  # стенд работает в фоне: http://localhost:8000

Запуск, вариант Б (стенд на компьютере преподавателя, студенты подключаются по сети):

    python serve.py --host 0.0.0.0 --port 8000

Скрипт напечатает адрес вида http://192.168.1.25:8000, его студенты пишут в BASE.
"""
import argparse
import json
import random
import socket
import threading
import time
from collections import deque
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PER_PAGE = 10            # материалов на одной странице
RATE_LIMIT = 3           # не больше 3 запросов...
RATE_WINDOW = 1.0        # ...за 1 секунду с одного адреса
FLAKY_ID = 13            # материал, который отвечает 500 через раз

# ------------------------------------------------------------------ данные
HEADLINES = {
    "Наука": [
        "Учёные ТГУ получили грант на изучение сибирских болот",
        "Астрономы зафиксировали вспышку на Солнце",
        "Биологи нашли в Томской области редкий вид орхидеи",
        "Физики собрали установку для проверки лазерных зеркал",
        "Студенты-химики победили на всероссийской олимпиаде",
        "Геологи уточнили карту подземных вод региона",
        "В университете открыли лабораторию машинного перевода",
        "Палеонтологи показали кости мамонта из Кузбасса",
        "Метеорологи объяснили тёплый октябрь",
        "Лингвисты собрали корпус сибирских говоров",
        "Математики из Томска решили задачу о раскраске графов",
        "Ботанический сад пересчитал свою коллекцию кактусов",
    ],
    "Город": [
        "На проспекте Ленина заменят трамвайные пути",
        "В Томске открылся новый пешеходный мост",
        "Мэрия объявила сроки отключения горячей воды",
        "Городские автобусы перейдут на безналичную оплату",
        "В Лагерном саду высадили сто молодых кедров",
        "На улице Нахимова появится велодорожка",
        "Жители выбрали проект нового сквера",
        "Первый снег парализовал движение на два часа",
        "В городе стало больше зарядок для электромобилей",
        "Школы переходят на первую смену",
        "Набережную Томи закроют на ремонт до весны",
    ],
    "Спорт": [
        "«Томь» сыграла вничью с лидером",
        "Лыжники открыли сезон на стадионе «Кедр»",
        "Студенческая сборная выиграла турнир по волейболу",
        "Марафон собрал три тысячи участников",
        "Пловцы установили рекорд области",
        "Хоккейный клуб подписал нового вратаря",
        "В Академгородке прошли соревнования по ориентированию",
        "Шахматист из Томска стал гроссмейстером",
        "Баскетболистки вышли в финал кубка",
        "Велогонку перенесли из-за дождя",
    ],
    "Культура": [
        "Драмтеатр показал премьеру по Чехову",
        "В музее открылась выставка деревянного зодчества",
        "Филармония объявила сезон органной музыки",
        "Научная библиотека оцифровала редкие рукописи",
        "Фестиваль уличного кино пройдёт в эти выходные",
        "Писатели Сибири собрались на книжную ярмарку",
        "Хор университета выступит в Новосибирске",
        "Кукольный театр отметил юбилей",
        "В Томске сняли сцену для нового сериала",
    ],
    "Технологии": [
        "Стартап из Томска выпустил приложение для изучения языков",
        "Нейросеть научили распознавать сибирские диалекты",
        "В городе запустили сеть пятого поколения в тестовом режиме",
        "Студенты собрали спутник размером с коробку для обуви",
        "Беспилотный автобус проехал первый маршрут",
        "Местная компания открыла школу программистов",
        "Университет перевёл расписание в чат-бота",
        "Разработчики показали голосового помощника на русском",
    ],
}

DETAILS = {
    "Наука": ["Результаты опубликуют в научном журнале до конца года.",
              "Работа длилась три года, в ней участвовали студенты магистратуры.",
              "Данные исследования будут открыты для других учёных."],
    "Город": ["Работы начнутся на следующей неделе.",
              "Подробности есть на сайте городской администрации.",
              "Жители смогут оставить свои замечания до конца месяца."],
    "Спорт": ["Следующая игра пройдёт в субботу.",
              "Тренер доволен результатом и готовит команду к новому сезону.",
              "Зрители смогут посмотреть трансляцию онлайн."],
    "Культура": ["Билеты уже в продаже.",
                 "Вход для студентов свободный.",
                 "Программа рассчитана на всю осень."],
    "Технологии": ["Пока проект работает в тестовом режиме.",
                   "Код проекта выложен в открытый доступ.",
                   "Разработчики ищут добровольцев для проверки."],
}

ARCHIVE = ["Стенд запущен в тестовом режиме", "Добавлена рубрика «Технологии»",
           "Исправлена ошибка в нумерации страниц", "Архив переведён в старую кодировку"]

MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]


def make_news(seed=2026):
    rnd = random.Random(seed)
    pairs = [(rubric, title) for rubric, titles in HEADLINES.items() for title in titles]
    rnd.shuffle(pairs)
    news = []
    for i, (rubric, title) in enumerate(pairs, start=1):
        day = date(2026, 9, 1) + timedelta(days=i - 1)
        news.append({
            "id": i,
            "title": title,
            "rubric": rubric,
            "date": day.isoformat(),
            "views": rnd.randint(120, 5000),
            "text": f"{title}. {rnd.choice(DETAILS[rubric])} {rnd.choice(DETAILS[rubric])}",
        })
    return news


NEWS = make_news()
PAGES = (len(NEWS) + PER_PAGE - 1) // PER_PAGE

# ------------------------------------------------------------------ страницы
STYLE = """<style>body{font-family:system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;line-height:1.5}
.meta{color:#666;font-size:.9rem}.pager a{margin-right:1rem}article{margin-bottom:1rem}</style>"""


def page(title, body, charset="utf-8", style=True):
    return (f'<!DOCTYPE html>\n<html lang="ru">\n<head>\n<meta charset="{charset}">\n'
            f'<title>{title}</title>\n{STYLE if style else ""}\n</head>\n<body>\n{body}\n</body>\n</html>\n')


def human_date(iso):
    d = date.fromisoformat(iso)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def html_index():
    return page("Учебный стенд", """<h1>Учебный стенд</h1>
<p>Новостной сайт для занятий по Python. Здесь можно спокойно тренироваться: стенд работает
без интернета, и за частые запросы вас никто не забанит.</p>
<ul>
<li><a href="/news">Новости</a> (HTML-страницы, по 10 материалов)</li>
<li><a href="/api/news">/api/news</a> - те же новости в JSON, параметр <code>page</code></li>
<li><a href="/api/news.csv">/api/news.csv</a> - все новости одной таблицей CSV</li>
<li><a href="/archive">Архив</a></li>
<li><a href="/robots.txt">robots.txt</a> - правила для программ</li>
<li><a href="/api/slow?seconds=5">/api/slow?seconds=5</a> - ответ, который приходит через 5 секунд</li>
</ul>""")


def html_list(n):
    items = NEWS[(n - 1) * PER_PAGE: n * PER_PAGE]
    rows = []
    for x in items:
        rows.append(f'<article class="news" data-id="{x["id"]}">\n'
                    f'  <h2><a href="/news/{x["id"]}">{x["title"]}</a></h2>\n'
                    f'  <p class="meta"><span class="rubric">{x["rubric"]}</span> · '
                    f'<time datetime="{x["date"]}">{human_date(x["date"])}</time></p>\n'
                    f'</article>')
    nav = []
    if n > 1:
        nav.append(f'<a class="prev" href="/news?page={n - 1}">← Предыдущая</a>')
    if n < PAGES:
        nav.append(f'<a class="next" href="/news?page={n + 1}">Следующая →</a>')
    body = (f"<h1>Новости</h1>\n<p class=\"meta\">Страница {n} из {PAGES}</p>\n"
            + "\n".join(rows) + f'\n<nav class="pager">{" ".join(nav)}</nav>')
    return page(f"Новости, страница {n}", body)


def html_article(x):
    return page(x["title"], f"""<p><a href="/news">← Все новости</a></p>
<h1>{x["title"]}</h1>
<p class="meta"><span class="rubric">{x["rubric"]}</span> · <time datetime="{x["date"]}">{human_date(x["date"])}</time> ·
<span class="views">{x["views"]}</span> просмотров</p>
<div class="text"><p>{x["text"]}</p></div>""")


def html_archive():
    rows = "\n".join(f"<li>{t}</li>" for t in ARCHIVE)
    return page("Архив стенда", f"<h1>Архив стенда</h1>\n<ul class=\"archive\">\n{rows}\n</ul>",
                charset="windows-1251", style=False)


ROBOTS = """# Правила для программ, которые обходят сайт
User-agent: *
Disallow: /admin/
Crawl-delay: 1
"""

# ------------------------------------------------------------------ сервер
_lock = threading.Lock()
_hits = {}        # адрес клиента -> время последних запросов
_flaky = {}       # адрес клиента -> сколько раз запрашивал материал №13


def _too_often(client):
    now = time.monotonic()
    with _lock:
        q = _hits.setdefault(client, deque())
        while q and now - q[0] > RATE_WINDOW:
            q.popleft()
        if len(q) >= RATE_LIMIT:
            return True
        q.append(now)
        return False


def _flaky_fails(client):
    with _lock:
        _flaky[client] = _flaky.get(client, 0) + 1
        return _flaky[client] % 2 == 1      # 1-й, 3-й, 5-й... запрос падает


class Handler(BaseHTTPRequestHandler):
    server_version = "UchebnyStend/1.0"
    quiet = False

    # --- ответы
    def send(self, code, body, ctype="text/html; charset=utf-8", extra=None, encoding="utf-8"):
        data = body.encode(encoding)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass        # клиент не дождался ответа (например, сработал timeout) - это нормально

    def send_json(self, code, obj, extra=None):
        self.send(code, json.dumps(obj, ensure_ascii=False, indent=2),
                  "application/json; charset=utf-8", extra)

    def error(self, code, title, detail, api):
        if api:
            self.send_json(code, {"error": title, "detail": detail},
                           {"Retry-After": "1"} if code == 429 else None)
        else:
            self.send(code, page(title, f"<h1>{title}</h1>\n<p>{detail}</p>"),
                      extra={"Retry-After": "1"} if code == 429 else None)

    def log_message(self, fmt, *args):
        if not self.quiet:
            ua = self.headers.get("User-Agent", "-")
            print(f"{self.client_address[0]:>15}  {args[1] if len(args) > 1 else ''}  "
                  f"{self.path}  [{ua[:40]}]", flush=True)

    # --- маршруты
    def do_GET(self):
        url = urlparse(self.path)
        path = url.path.rstrip("/") or "/"
        query = parse_qs(url.query)
        api = path.startswith("/api/")
        client = self.client_address[0]
        ua = self.headers.get("User-Agent", "")

        if path == "/robots.txt":
            return self.send(200, ROBOTS, "text/plain; charset=utf-8")

        if ua == "" or ua.lower().startswith(("python-requests", "python-urllib")):
            return self.error(403, "403 Forbidden",
                              "Представьтесь: укажите в заголовке User-Agent название программы "
                              "и контакт, например 'my-course-bot/1.0 (student@example.com)'.", api)

        if _too_often(client):
            return self.error(429, "429 Too Many Requests",
                              "Слишком часто. Можно не больше 3 запросов в секунду, "
                              "подождите столько секунд, сколько указано в Retry-After.", api)

        if path.startswith("/admin"):
            return self.error(403, "403 Forbidden", "Этот раздел закрыт для программ (см. robots.txt).", api)

        try:
            n = int(query.get("page", ["1"])[0])
        except ValueError:
            return self.error(400, "400 Bad Request", "Параметр page должен быть числом.", api)

        if path == "/":
            return self.send(200, html_index())
        if path == "/api/slow":                       # медленный ответ для опытов с timeout
            seconds = min(float(query.get("seconds", ["5"])[0]), 30)
            time.sleep(seconds)
            return self.send_json(200, {"slept": seconds})
        if path == "/news":
            if not 1 <= n <= PAGES:
                return self.error(404, "404 Not Found", f"Страницы {n} нет, всего страниц {PAGES}.", False)
            return self.send(200, html_list(n))
        if path == "/api/news":
            if not 1 <= n <= PAGES:
                return self.send_json(404, {"error": "404 Not Found", "page": n, "pages": PAGES, "items": []})
            items = [{k: v for k, v in x.items() if k != "text"}
                     for x in NEWS[(n - 1) * PER_PAGE: n * PER_PAGE]]
            return self.send_json(200, {"page": n, "pages": PAGES, "total": len(NEWS), "items": items})
        if path == "/api/news.csv":
            lines = ["id,title,rubric,date,views"]
            lines += [f'{x["id"]},"{x["title"]}",{x["rubric"]},{x["date"]},{x["views"]}' for x in NEWS]
            return self.send(200, "\n".join(lines) + "\n", "text/csv; charset=utf-8")
        if path == "/archive":
            return self.send(200, html_archive(), "text/html", encoding="cp1251")   # charset не указан!

        for prefix in ("/api/news/", "/news/"):
            if path.startswith(prefix):
                tail = path[len(prefix):]
                x = NEWS[int(tail) - 1] if tail.isdigit() and 1 <= int(tail) <= len(NEWS) else None
                if x is None:
                    return self.error(404, "404 Not Found", f"Материала {tail} нет.", api)
                if x["id"] == FLAKY_ID and _flaky_fails(client):
                    return self.error(500, "500 Internal Server Error",
                                      "Сервер споткнулся. Попробуйте ещё раз.", api)
                return self.send_json(200, x) if api else self.send(200, html_article(x))

        return self.error(404, "404 Not Found", f"Адреса {url.path} на стенде нет.", api)


# ------------------------------------------------------------------ запуск
_server = None


def start(port=8000, host="127.0.0.1", quiet=True):
    """Запустить стенд в фоне (для Jupyter). Повторный вызов ничего не ломает."""
    global _server
    base = f"http://localhost:{port}"
    if _server is not None:
        print("Стенд уже работает:", base)
        return base
    Handler.quiet = quiet
    try:
        _server = ThreadingHTTPServer((host, port), Handler)
    except OSError:
        print(f"Порт {port} занят. Скорее всего, стенд уже запущен в другой тетради "
              f"или в терминале: откройте {base} в браузере и проверьте.")
        return base
    _server.daemon_threads = True
    threading.Thread(target=_server.serve_forever, daemon=True).start()
    print("Стенд запущен:", base)
    return base


def stop():
    """Остановить стенд, запущенный через start()."""
    global _server
    if _server is not None:
        _server.shutdown()
        _server.server_close()
        _server = None
        print("Стенд остановлен")


def lan_addresses():
    """Адреса этого компьютера в локальной сети (их называют студентам)."""
    found = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))      # пакет не отправляется, так ОС выбирает сетевую карту
            found.add(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    return sorted(a for a in found if not a.startswith("127."))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Учебный стенд: новостной сайт для занятий по requests и BeautifulSoup")
    ap.add_argument("--host", default="127.0.0.1",
                    help="127.0.0.1 - только этот компьютер; 0.0.0.0 - доступен всем в локальной сети")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--quiet", action="store_true", help="не печатать каждый запрос")
    args = ap.parse_args()
    Handler.quiet = args.quiet
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    srv.daemon_threads = True
    print(f"Стенд работает: http://localhost:{args.port}")
    if args.host == "0.0.0.0":
        for a in lan_addresses():
            print(f"Адрес для студентов: http://{a}:{args.port}")
        print("Если студенты не могут подключиться, разрешите Python в брандмауэре Windows.")
    print("Остановить: Ctrl+C\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nСтенд остановлен")
