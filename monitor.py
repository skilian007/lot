#!/usr/bin/env python3
"""Sprawdza ceny lotów bezpośrednich/czarterów i wysyła powiadomienia przez ntfy."""
import datetime as dt
import email.utils
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

MONTHS = {m: i + 1 for i, m in enumerate("sty lut mar kwi maj cze lip sie wrz paź lis gru".split())}
ALLOWED_HOSTS = {"r.pl", "www.itaka.pl", "itaka.pl", "www.tui.pl",
                 "www.fly4free.pl", "mlecznepodroze.pl", "www.wakacyjnipiraci.pl", "www.pepper.pl", "www.lastminuter.pl"}
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Safari/605.1.15"


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.parts.append(data.strip())


def to_text(html):
    p = _Text()
    p.feed(html)
    return re.sub(r"\s+", " ", " ".join(p.parts))


def num(s):
    return int(re.sub(r"\D", "", s))


PRICE = r"(\d{1,3}(?:\s?\d{3})*)\s*zł"


def rainbow_cheapest(html):
    """Wybrana na stronie (domyślnie najtańsza) para lotów: daty, miasto i cena za osobę.
    Dane siedzą w JSON-ie __NUXT_DATA__, gdzie liczby wskazują na inne pozycje listy."""
    script = re.search(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not script:
        return None
    try:
        raw = json.loads(script[1])

        def get_(i):
            v = raw[i]
            while isinstance(v, list) and v and v[0] in ("Reactive", "ShallowReactive", "Ref", "ShallowRef"):
                v = raw[v[1]]
            return v

        def field(obj, name):
            return get_(obj[name])

        data = field(get_(raw[0][1]), "data")
        legs = []
        for kind in ("wyloty", "przyloty"):
            day = next(d for d in map(get_, field(data, kind)) if field(d, "Wybrana"))
            tickets = [get_(i) for i in field(day, "Bilety")]
            ticket = next((t for t in tickets if "Wybrany" in t and field(t, "Wybrany")), tickets[0])
            legs.append((dt.date.fromisoformat(field(day, "Data")[:10]), field(day, "Cena"), ticket))
        (out, price_out, _), (back, price_back, ret) = legs
        city = field(field(ret, "Przylot"), "Przystanek")
        return {"out": out, "back": back, "price": int(price_out + price_back), "city": city}
    except (ValueError, KeyError, IndexError, TypeError, StopIteration):
        return None


def parse_rainbow(text, html=""):
    """Ceny w obie strony: najtańsza w każdym miesiącu + najtańsza oferta z datami."""
    offers = []
    for price, mon, year in re.findall(PRICE + r"\s+(sty|lut|mar|kwi|maj|cze|lip|sie|wrz|paź|lis|gru)\s+(20\d\d)", text):
        offers.append({"key": f"{year}-{MONTHS[mon]:02d}", "price": num(price),
                       "when": f"najtaniej w: {mon} {year}"})
    best = rainbow_cheapest(html)
    if best:
        when = f"{best['out']:%d.%m.%Y} – {best['back']:%d.%m.%Y}, {best['city']}"
        month = f"{best['out']:%Y-%m}"
        for o in offers:
            if o["key"] == month and o["price"] == best["price"]:
                o["when"] = when
                return offers
        offers.append({"key": f"{best['out']}-{best['back']}", "price": best["price"], "when": when})
        return offers
    m = re.search(r"Wylot (\d\d\.\d\d\.20\d\d):\s*" + PRICE + r"/os\.\s*Powrót (\d\d\.\d\d\.20\d\d):\s*" + PRICE, text)
    if m:
        offers.append({"key": f"{m[1]}-{m[3]}", "price": num(m[2]) + num(m[4]), "when": f"{m[1]} – {m[3]}"})
    return offers


def guess_date(day, mon, today):
    d = dt.date(today.year, MONTHS[mon], int(day))
    return d if d >= today else d.replace(year=today.year + 1)


def parse_itaka(text, today=None, targets=()):
    """Lista ofert w obie strony z datami. targets: kody lotnisk / nazwy celu."""
    today = today or dt.date.today()
    mon = r"(sty|lut|mar|kwi|maj|cze|lip|sie|wrz|paź|lis|gru)"
    found = {}
    for block in re.split(r"Wylot\s*:", text)[1:]:
        dates = re.match(r"\s*\w+\s*,\s*(\d{1,2})\s*" + mon + r".*?Powrót\s*:\s*\w+\s*,\s*(\d{1,2})\s*" + mon, block)
        price = re.search(PRICE + r"\s*/\s*os", block)
        if not dates or not price:
            continue
        # Zły adres w Itace pokazuje inne kierunki, więc oferta musi wymieniać cel.
        if targets and not any(re.search(rf"\b{re.escape(t)}\b", block[:price.end()]) for t in targets):
            continue
        out = guess_date(dates[1], dates[2], today)
        back = guess_date(dates[3], dates[4], today)
        origin = re.search(r"((?:Warszawa|Katowice|Poznań|Gdańsk|Wrocław|Kraków|Łódź|Rzeszów|Szczecin|Bydgoszcz|Lublin)[\w-]*)\s+\d\d:\d\d", block)
        origin = origin[1] if origin else "Polska"
        key = f"{origin}-{out}-{back}"
        offer = {"key": key, "price": num(price[1]),
                 "when": f"{out:%d.%m.%Y} – {back:%d.%m.%Y}, {origin}"}
        if key not in found or offer["price"] < found[key]["price"]:
            found[key] = offer
    return list(found.values())


POLISH = r"(Warszawa[\w-]*|Katowice|Poznań|Gdańsk|Wrocław|Kraków|Łódź|Rzeszów|Szczecin|Bydgoszcz|Lublin|Olsztyn[\w-]*|Zielona Góra|Radom)"


def parse_packages(text, targets=()):
    """Wycieczki (lot + hotel) z Itaki. Zwraca (oferty z polskich lotnisk, liczba wszystkich na stronie)."""
    pattern = (r"(\d{1,2})\.(\d\d)\s*-\s*(\d{1,2})\.(\d\d)\.(20\d\d)\s*\(\s*(\d+)\s*dni\s*\)"
               r"(.{0,160}?)(?<![\d:.])" + PRICE + r"\s*/\s*os")
    found, end, seen_any = {}, 0, 0
    for m in re.finditer(pattern, text):
        seen_any += 1
        before, end = text[max(end, m.start() - 250):m.start()], m.end()
        airport = re.search(POLISH, m[7])
        if not airport or (targets and not any(t in before for t in targets)):
            continue
        head = re.split(r"\d\.\d\s*/\s*6", before)[0]
        name = re.split(r"zł(?:\s*/\s*os\.?)?", head)[-1]
        # Utnij etykiety sprzed nazwy kraju, żeby ta sama oferta nie pojawiała się dwa razy.
        cut = max([name.rfind(t) for t in targets if len(t) > 3] or [-1])
        name = name[max(cut, 0):].strip(" .")[-70:]
        year = int(m[5]) - (int(m[2]) > int(m[4]))
        key = f"{name}-{year}-{m[2]}-{m[1]}-{airport[1]}"
        offer = {"key": key, "price": num(m[8]),
                 "when": f"{int(m[1]):02d}.{m[2]} – {int(m[3]):02d}.{m[4]}.{m[5]} ({m[6]} dni), {airport[1]} · {name}"}
        if key not in found or offer["price"] < found[key]["price"]:
            found[key] = offer
    return list(found.values()), seen_any


def parse_tui(text):
    """Wycieczki TUI. Zwraca (oferty z polskich lotnisk, liczba wszystkich na stronie)."""
    pattern = (r"(\d\d)\.(\d\d)\.(20\d\d)\s*-\s*(\d\d)\.(\d\d)\.(20\d\d)\s*\(\s*(\d+)\s*(?:noclegów|noclegi|nocleg|nocy|noce|noc)\s*\)"
               r"(.{0,200}?)(?<![\d:.,])" + PRICE + r"\s*/?\s*os")
    found, end, seen_any = {}, 0, 0
    for m in re.finditer(pattern, text):
        seen_any += 1
        before, end = text[max(end, m.start() - 160):m.start()], m.end()
        airport = re.search(POLISH, m[8])
        if not airport:
            continue
        name = re.split(r"zł(?:\s*/?\s*os(?:oba|\.)?)?|\d[.,]\d\s*/\s*\d+(?:\s*opini\w*)?", before)[-1].strip(" .•-")[-60:]
        key = f"{m[3]}-{m[2]}-{m[1]}-{airport[1]}-{name}"
        offer = {"key": key, "price": num(m[9]),
                 "when": f"{m[1]}.{m[2]} – {m[4]}.{m[5]}.{m[6]} ({m[7]} nocy), {airport[1]} · {name}"}
        if key not in found or offer["price"] < found[key]["price"]:
            found[key] = offer
    return list(found.values()), seen_any


# Dalekie kierunki szukane w tytułach wpisów.
FAR = re.compile(r"Tajland|Bangkok|Phuket|Krabi|Meksyk|Cancun|Dominikan|Punta Cana|\bKub(a|y|ę|ie)\b|Keni[aięą]|Mombas|Zanzibar|"
                 r"Malediw|Mauritius|Seszel|Sri Lan|Cejlon|Wietnam|Phu Quoc|\bBali\b|Indonez|Japoni|Tokio|Filipin|Brazyli|"
                 r"Argentyn|Kolumbi|\bPeru\b|Kostaryk|\bUSA\b|Stan\w* Zjednoczon|Now\w+ Jork|Miami|Chicago|Los Angeles|Floryd|Hawaj|"
                 r"\bChin(y|ach|ami|om)?\b|chińsk|Pekin|Szanghaj|Hainan|Hajnan|Hongkong|Hong Kong|Makau|"
                 r"\bKore(a|i|ę|ą)\b|Seul|\bRPA\b|Kapsztad|Południow\w+ Afry|\bIndi(e|i|ach|om)\b|Delhi|Mumbaj|\bGoa\b|"
                 r"Kanad|Toronto|Vancouver|Australi|Sydney|Now\w+ Zeland", re.I)
FOREIGN = re.compile(r"\bz (Berlina|Pragi|Wiednia|Wilna|Budapesztu|Londynu|Frankfurtu|Mediolanu|Rzymu|Paryża|Sztokholmu|Kopenhagi|Bratysławy)\b")


def parse_feed(xml, limit, now=None):
    """Wpisy z kanału RSS/Atom o dalekich kierunkach. Zwraca (oferty, liczba wszystkich wpisów)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    offers, total = [], 0
    for item in ET.fromstring(xml.lstrip()).iter():
        if item.tag.split("}")[-1] not in ("item", "entry"):
            continue
        total += 1
        f = {}
        for c in item:
            tag = c.tag.split("}")[-1]
            if tag == "link" and c.get("href") and c.get("rel", "alternate") == "alternate":
                f["link"] = c.get("href")
            elif c.text and c.text.strip():
                f.setdefault(tag, c.text.strip())
        title, link, when = f.get("title", ""), f.get("link", ""), f.get("published") or f.get("pubDate") or f.get("updated")
        if not link.startswith("https://") or not FAR.search(title) or (FOREIGN.search(title) and not re.search(POLISH, title)):
            continue
        try:
            date = (dt.datetime.fromisoformat(when.replace("Z", "+00:00")) if when[:4].isdigit()
                    else email.utils.parsedate_to_datetime(when))
            if now - date > dt.timedelta(days=3):
                continue
        except (TypeError, ValueError, AttributeError):
            date = now
        prices = [num(p) for p in re.findall(PRICE.replace("zł", "(?:zł|PLN)"), title)]
        price = min(prices) if prices else 0
        if price > limit:
            continue
        hint = 0
        if not price:
            # Cena z treści to tylko podpowiedź (może być dopłatą lub innym terminem) – nie filtruje ofert.
            body = re.sub(r"<[^>]+>|&nbsp;", " ", " ".join(f.get(k, "") for k in ("encoded", "content", "description", "summary")))
            found = [num(p) for p in re.findall(r"(?<![\d.,])" + PRICE.replace("zł", "(?:zł|PLN)"), body)]
            hint = next((p for p in found if p >= 500), 0)
        offers.append({"key": link, "price": price, "hint": hint, "url": link, "when": title[:200],
                       "date": date.astimezone(dt.timezone.utc).isoformat(timespec="minutes")})
    return offers, total


def parse_rainbow_packages(text, targets=()):
    """Wycieczki Rainbow. Zwraca (oferty z polskich lotnisk, liczba wszystkich na stronie)."""
    pattern = (r"(\d\d)\.(\d\d)\.(20\d\d)\s*\(\s*(\d+)\s*dni\s*/\s*\d+\s*nocleg\w*\s*\)"
               r"(.{0,200}?)(?<![\d:.,])" + PRICE + r"\s*/\s*os")
    found, end, seen_any = {}, 0, 0
    for m in re.finditer(pattern, text):
        seen_any += 1
        before, end = text[max(end, m.start() - 160):m.start()], m.end()
        airport = re.search(POLISH, m[5])
        # Strona bez ofert z danego kraju podsuwa inne (np. Turcję), więc oferta musi wymieniać cel.
        if not airport or (targets and not any(t in before for t in targets)):
            continue
        name = re.split(r"zł(?:\s*/\s*os\.?)?|opini\w*\s*\)", before)[-1].strip(" .•-")[-70:]
        key = f"{m[3]}-{m[2]}-{m[1]}-{airport[1]}-{name}"
        offer = {"key": key, "price": num(m[6]),
                 "when": f"{m[1]}.{m[2]}.{m[3]} ({m[4]} dni), {airport[1]} · {name}"}
        if key not in found or offer["price"] < found[key]["price"]:
            found[key] = offer
    return list(found.values()), seen_any


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pl-PL,pl"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def diagnose(label, html):
    """Wypisuje do logu fragment strony, żeby dało się poprawić odczyt."""
    text = to_text(html)
    i = max(text.find("Wylot"), 0)
    print(f"DIAGNOZA {label}: html={len(html)} tekst={len(text)} "
          f"wylot={text.count('Wylot')} zl={text.count('zł')} zl_w_html={html.count('zł')}")
    print("FRAGMENT:", text[i:i + 500])


# (dni do wylotu, długość pobytu). Różne dni tygodnia, a daty przesuwają się co dzień.
GOOGLE_DATES = [(14, 14), (29, 10), (44, 14), (59, 7), (74, 14), (96, 10), (118, 14)]


def google_flights(dest, key, today, count=len(GOOGLE_DATES), start=0):
    """Rejsowe loty bez przesiadek (np. LOT WAW-BKK) przez SerpApi."""
    offers, errors = [], []
    for days, stay in [GOOGLE_DATES[(start + i) % len(GOOGLE_DATES)] for i in range(count)]:
        out = today + dt.timedelta(days=days)
        back = out + dt.timedelta(days=stay)
        q = {"engine": "google_flights", "departure_id": "WAW", "arrival_id": dest["iata"],
             "outbound_date": out.isoformat(), "return_date": back.isoformat(),
             "stops": "1", "currency": "PLN", "hl": "pl", "api_key": key}
        try:
            data = json.loads(get("https://serpapi.com/search.json?" + urllib.parse.urlencode(q)))
        except Exception as e:
            errors.append(e)
            continue
        prices = [f["price"] for k in ("best_flights", "other_flights") for f in data.get(k, []) if "price" in f]
        if prices:
            link = data.get("search_metadata", {}).get("google_flights_url", "https://www.google.com/travel/flights")
            offers.append({"key": f"{out}-{back}", "price": min(prices), "url": link,
                           "when": f"{out:%d.%m.%Y} – {back:%d.%m.%Y}, Warszawa"})
            typical = (data.get("price_insights") or {}).get("typical_price_range")
            if isinstance(typical, list) and len(typical) == 2:
                offers[-1]["typical"] = typical
    if errors and len(errors) == count:
        raise errors[0]
    return offers


def price_note(o):
    """Porównanie z typowym przedziałem cen Google dla tej trasy i terminu (jeśli go podał)."""
    if not o.get("typical"):
        return ""
    low, high = o["typical"]
    label = ("🔥 dużo poniżej typowej" if o["price"] <= 0.75 * low else
             "👍 poniżej typowej" if o["price"] < low else
             "typowa cena" if o["price"] <= high else "drożej niż zwykle")
    return f"{label} (zwykle {low}–{high} zł)"


def push(title, message, url=None):
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        print("BRAK NTFY_TOPIC – nie wysłano:", title)
        return False
    body = {"topic": topic, "title": title, "message": message, "priority": 5, "tags": ["airplane"]}
    if url:
        body["click"] = url
    req = urllib.request.Request("https://ntfy.sh", json.dumps(body).encode(), {"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=30).read()
    return True


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def mark_seen_at(offers, state, now):
    """Dopisuje ofertom „seen_at”: kiedy monitor pierwszy raz zobaczył je w tej cenie."""
    start = "first" not in state  # przy pierwszym uruchomieniu nie wiemy, od kiedy wiszą
    old = state.get("first", {})
    # Krótka przerwa (np. strona nie odpowiedziała) nie zeruje czasu; po 30 minutach zapominamy.
    limit = (now - dt.timedelta(minutes=30)).isoformat(timespec="minutes")
    stamp = now.isoformat(timespec="minutes")
    first = {k: v for k, v in old.items() if v[1] >= limit}
    for o in offers:
        k = f"{o['id']}|{o['price']}"
        since = first[k][0] if k in first else "" if start else stamp
        first[k] = [since, stamp]
        if since:
            o["seen_at"] = since
    state["first"] = first


def is_thai_flight(o):
    return o["dest"].startswith("Tajlandia")


def send_reminders(offers, state, now):
    """Drugi, jednorazowy alert o locie do Tajlandii, ok. 5 minut po pierwszym."""
    pending = state.setdefault("remind", {})
    current = {o["id"]: o for o in offers}
    # 4 minuty, bo sprawdzenia nie startują co do sekundy.
    due = [k for k, v in pending.items() if v[1] <= (now - dt.timedelta(minutes=4)).isoformat(timespec="seconds")]
    by_dest = {}
    for k in due:
        o = current.get(k)
        if o and o["price"] == pending[k][0] and o["price"] <= o["limit"]:
            by_dest.setdefault(o["dest"], []).append(o)
        elif pending[k][1] < (now - dt.timedelta(minutes=30)).isoformat(timespec="seconds"):
            del pending[k]
    for dest, items in by_dest.items():
        items.sort(key=lambda o: o["price"])
        lines = [f"{o['price']} zł/os. {o['when']} ({o['source']})" + (f" – {price_note(o)}" if o.get("typical") else "")
                 for o in items[:5]]
        if push(f"Przypomnienie: {dest} od {items[0]['price']} zł", "\n".join(lines), items[0]["url"]):
            for o in items:
                del pending[o["id"]]


def select_new(offers, seen):
    """Oferty w progu, których jeszcze nie zgłoszono albo których cena się zmieniła (od najtańszej)."""
    hits = [o for o in offers if o["price"] <= o["limit"] and o["price"] != seen.get(o["id"])]
    return sorted(hits, key=lambda o: o["price"])


def main():
    if os.environ.get("TEST_PUSH") == "true":
        push("Test powiadomień", "Działa. Tak będą przychodzić okazje.")
    config = load("config.json", {})
    catalog = load("destinations.json", []) + config.get("custom", [])
    state = load("state.json", {"seen": {}, "fails": {}, "google_day": ""})
    old = load("data.json", {"offers": []})
    if state.get("v") != 2:
        # Jednorazowo: wcześniejsze alerty mogły trafić na zły temat ntfy lub mieć błędne ceny.
        state["seen"], state["v"] = {}, 2
    today = dt.date.today()
    serp = os.environ.get("SERPAPI_KEY")
    offers, status = [], {}
    # Darmowy limit SerpApi: 7 zapytań dziennie. Pierwszy kierunek (Bangkok) dostaje resztę po 1 dla pozostałych.
    google_ids = [d["id"] for d in catalog if d.get("iata")
                  and config.get("destinations", {}).get(d["id"], {"enabled": d.get("nowy")}).get("enabled")]
    google_stamp = f"{today.isoformat()}/{len(GOOGLE_DATES)}/{len(google_ids)}/typ"
    google_due = bool(serp) and state.get("google_day") != google_stamp
    # Więcej kierunków niż zapytań: pierwszy codziennie, pozostałe po kolei.
    google_today = google_ids
    if len(google_ids) > len(GOOGLE_DATES):
        rest, n = google_ids[1:], len(GOOGLE_DATES) - 1
        start = today.toordinal() * n % len(rest)
        google_today = google_ids[:1] + [rest[(start + i) % len(rest)] for i in range(n)]
    diag = {}
    for dest in catalog:
        rule = config.get("destinations", {}).get(dest["id"]) or ({"enabled": True, "max": 3000} if dest.get("feeds") or dest.get("nowy") else {})
        if not rule.get("enabled"):
            continue
        for url in dest.get("feeds", []):
            host = urllib.parse.urlparse(url).hostname
            label = f"Serwis {host.removeprefix('www.')}"
            try:
                if urllib.parse.urlparse(url).scheme != "https" or host not in ALLOWED_HOSTS:
                    raise ValueError("niedozwolony adres")
                page = get(url)
                try:
                    found, total = parse_feed(page, rule.get("max", 0))
                    if not total:
                        raise ValueError("brak wpisów")
                except (ET.ParseError, ValueError):
                    diag[label] = f"html={len(page)} | {page[:500]}"
                    raise ValueError("to nie jest kanał z wpisami")
                status[label] = f"{len(found)} pasujących" if found else "brak pasujących wpisów"
                for o in found:
                    offers.append({**o, "source": "Serwis", "dest": host.removeprefix("www."),
                                   "id": "Serwis:" + o["key"], "limit": rule.get("max", 0)})
            except Exception as e:
                status[label] = f"błąd: {e}"
            time.sleep(1)
        sources = [("Rainbow", u, parse_rainbow) for u in dest.get("rainbow", [])]
        sources += [("Itaka", u, parse_itaka) for u in dest.get("itaka", [])]
        sources += [("Itaka wycieczka", u, parse_packages) for u in dest.get("pakiety", [])]
        sources += [("TUI wycieczka", u, parse_tui) for u in dest.get("tui", [])]
        sources += [("Rainbow wycieczka", u, parse_rainbow_packages) for u in dest.get("rainbow_pakiety", [])]
        for name, url, parser in sources:
            label = f"{name} {dest['name']} {urllib.parse.urlparse(url).path.strip('/').replace('/last-minute', '').split('/')[-1]}"
            try:
                parts = urllib.parse.urlparse(url)
                if parts.scheme != "https" or parts.hostname not in ALLOWED_HOSTS:
                    raise ValueError("niedozwolony adres")
                page = get(url)
                text = to_text(page)
                empty = None
                if parser is parse_packages:
                    found, total = parse_packages(text, dest.get("targets", ()))
                    if total and not found:
                        empty = "brak ofert z Polski"
                elif parser in (parse_tui, parse_rainbow_packages):
                    found, total = (parse_tui(text) if parser is parse_tui
                                    else parse_rainbow_packages(text, dest.get("targets", ())))
                    if total and not found:
                        empty = "brak ofert z Polski"
                elif parser is parse_itaka:
                    found = parse_itaka(text, targets=dest.get("targets", ()))
                else:
                    found = parse_rainbow(text, page)
                    # Strona bez lotów w sprzedaży pokazuje same wycieczki (brak słowa "Wylot").
                    if not found and ("BRAK LOTÓW" in text or (dest.get("moze_brakowac") and "Wylot" not in text)):
                        empty = "brak lotów w sprzedaży"
                status[label] = f"{len(found)} ofert" if found else "0 ofert"
                if empty:
                    status[label] = empty
                elif not found:
                    diagnose(label, page)
                    i = max(text.find("dni)" if parser is parse_packages else "nocleg" if parser in (parse_tui, parse_rainbow_packages) else "zł") - 300, 0)
                    diag[label] = f"html={len(page)} tekst={len(text)} | {text[i:i + 700]}"
                    raise ValueError("nie znaleziono cen")
                state["fails"].pop(label, None)
                for o in found:
                    offers.append({**o, "url": url, "source": name, "dest": dest["name"],
                                   "id": f"{name}:{dest['id']}:{o['key']}", "limit": rule.get("max", 0)})
            except Exception as e:
                status[label] = f"błąd: {e}"
                state["fails"][label] = state["fails"].get(label, 0) + 1
                if state["fails"][label] == 6:
                    push("Źródło nie działa", f"{label}: {e}. Sprawdzaj tę stronę ręcznie.", url)
            time.sleep(1)

        if dest.get("iata") and serp:
            prefix = f"Google:{dest['id']}:"
            if google_due and dest["id"] in google_today:
                try:
                    found = google_flights(dest, serp, today,
                                           max(1, len(GOOGLE_DATES) - len(google_ids) + 1) if dest["id"] == google_ids[0] else 1,
                                           0 if dest["id"] == google_ids[0] else today.toordinal())
                    status[f"Google Flights {dest['name']}"] = f"{len(found)} ofert" if found else "brak lotów bez przesiadek w sprawdzonych terminach"
                    for o in found:
                        offers.append({**o, "source": "Google Flights", "dest": dest["name"],
                                       "id": prefix + o["key"], "limit": rule.get("max", 0)})
                except Exception as e:
                    status[f"Google Flights {dest['name']}"] = f"błąd: {type(e).__name__}"
            else:
                offers += [{**o, "limit": rule.get("max", 0)} for o in old["offers"] if o["id"].startswith(prefix)]
    if google_due:
        state["google_day"] = google_stamp

    # Ta sama oferta z dwóch stron nie może mieć dwóch cen, bo alert wracałby przy każdym sprawdzeniu.
    best = {}
    for o in offers:
        if o["id"] not in best or o["price"] < best[o["id"]]["price"]:
            best[o["id"]] = o
    offers = list(best.values())
    ids = set(best)
    # Wpisy szybko znikają z kanałów, więc w aplikacji trzymamy je przez 3 dni.
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=3)).isoformat(timespec="minutes")
    kept = [o for o in old["offers"] if o.get("source") == "Serwis" and o["id"] not in ids and o.get("date", "") > cutoff]
    mark_seen_at(offers, state, dt.datetime.now(dt.timezone.utc))
    new = select_new(offers, state["seen"])
    offers += kept
    now = dt.datetime.now(dt.timezone.utc)
    send_reminders(offers, state, now)  # przed nowymi alertami, żeby nie przypominać od razu
    by_dest = {}
    for o in new:
        by_dest.setdefault(o["dest"], []).append(o)
    for dest, items in by_dest.items():
        lines = [f"{o['price']} zł/os. {o['when']} ({o['source']})" + (f" – {price_note(o)}" if o.get("typical") else "")
                 for o in items[:5]]
        if len(items) > 5:
            lines.append(f"…i {len(items) - 5} więcej w aplikacji")
        title = f"Okazja: {dest} od {items[0]['price']} zł"
        if items[0]["source"] == "Serwis":
            title, lines = f"Nowe okazje: {dest}", [o["when"] + (f" (od ok. {o['hint']} zł)" if o.get("hint") else "") for o in items[:5]]
        if push(title, "\n".join(lines), items[0]["url"]):
            for o in items:
                state["seen"][o["id"]] = o["price"]
                if is_thai_flight(o):
                    state["remind"][o["id"]] = [o["price"], now.isoformat(timespec="seconds")]

    # Gdy oferta wróci powyżej progu, zapomnij ją – kolejny spadek znów powiadomi.
    for o in offers:
        if o["price"] > o["limit"]:
            state["seen"].pop(o["id"], None)

    offers.sort(key=lambda o: o["price"])
    save("state.json", state)
    save("data.json", {"checked": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
                       "status": status, "diag": diag, "offers": offers[:1500]})
    print(json.dumps(status, ensure_ascii=False, indent=1))
    if status and all(v.startswith(("błąd", "0 ")) for v in status.values()):
        sys.exit("Żadne źródło nie odpowiedziało poprawnie")


if __name__ == "__main__":
    main()
