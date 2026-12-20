#!/usr/bin/env python3
"""Pobiera publiczne plany oddziałów LO XIII ze strony szkoły i buduje index.html.

Uruchamiany przez GitHub Actions (raz w miesiącu albo ręcznie).
Jeśli plan się nie zmienił, index.html zostaje bez zmian.
Gdy strona szkoły nie działa albo zwraca za mało klas, nic nie jest nadpisywane.
"""
import datetime
import json
import re
import sys
import time
from pathlib import Path

import requests
from bs4 import BeautifulSoup

BASE = "https://www.lo13.wroc.pl/plan_nowa/plany/o{}.html"
MAX_CLASSES = 80
MIN_CLASSES = 20
HERE = Path(__file__).resolve().parent
MONTHS = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca",
          "sierpnia", "września", "października", "listopada", "grudnia"]


def fetch(i, session):
    for attempt in range(4):
        try:
            r = session.get(BASE.format(i), timeout=30)
            break
        except requests.RequestException:
            if attempt == 3:
                raise
            time.sleep(10 * (attempt + 1))
    if r.status_code == 404:
        return None
    r.raise_for_status()
    r.encoding = "utf-8"
    return r.text


def parse_class(html):
    soup = BeautifulSoup(html, "html.parser")
    name = soup.select_one(".tytulnapis").get_text(strip=True)
    rows = soup.select("table.tabela tr")[1:]
    hours, grid = [], []
    for tr in rows:
        tds = tr.find_all("td", recursive=False)
        hours.append(tds[1].get_text().strip())
        days = []
        for td in tds[2:]:
            segs = []
            for frag in re.split(r"<br\s*/?>", td.decode_contents(), flags=re.I):
                f = BeautifulSoup(frag, "html.parser")
                txt = f.get_text().replace("\xa0", " ").strip()
                if not txt:
                    continue
                segs.append({"t": txt, "has_n": f.select_one(".n") is not None})
            days.append(segs)
        grid.append(days)
    m = re.search(r"Obowiązuje od:\s*([^<\r\n]+)", html)
    valid = m.group(1).strip() if m else ""
    return name, hours, grid, valid


def build_data(classes):
    lines = []
    for ci, (_, _, grid) in enumerate(classes):
        for h, row in enumerate(grid):
            for day, segs in enumerate(row):
                for s in segs:
                    tk = s["t"].split()
                    room = tk.pop()
                    n = g = ""
                    if s["has_n"]:
                        n = tk.pop()
                    else:
                        g = tk.pop()
                    lines.append([ci, day, h, " ".join(tk), n, room, g])
    subj = []
    for l in lines:
        if l[3] not in subj:
            subj.append(l[3])
    comp = ";".join("|".join([str(l[0]), f"{l[1]}{l[2]}", str(subj.index(l[3])), l[4], l[5], l[6]]) for l in lines)
    return subj, comp


def render(tpl, subj, cl, comp, hrs, tn, valid, stand):
    out = tpl
    for k, v in {
        "__SUBJ__": "~".join(subj),
        "__CL__": ",".join(cl),
        "__RAW__": comp,
        "__HRS__": json.dumps(hrs, ensure_ascii=False),
        "__TN__": json.dumps(tn, ensure_ascii=False, separators=(",", ":")),
        "__VALID__": valid,
        "__STAND__": stand,
    }.items():
        out = out.replace(k, v)
    return out


def main():
    session = requests.Session()
    session.headers["User-Agent"] = "plan_lo_13 (aktualizacja planu)"
    classes, hours, valid = [], [], ""
    for i in range(1, MAX_CLASSES + 1):
        try:
            html = fetch(i, session)
        except requests.RequestException as e:
            print(f"Błąd pobierania o{i}: {e}. Przerywam bez zmian.")
            return 1
        if html is None:
            continue
        name, hrs, grid, v = parse_class(html)
        classes.append((name, hrs, grid))
        if len(hrs) > len(hours):
            hours = hrs
        valid = valid or v
    if len(classes) < MIN_CLASSES:
        print(f"Znaleziono tylko {len(classes)} klas – za mało, nic nie zmieniam.")
        return 1

    subj, comp = build_data(classes)
    hrs = [re.sub(r"\s*-\s*", "–", h.strip()) for h in hours]
    cl = [c[0] for c in classes]
    tn = json.loads((HERE / "nauczyciele.json").read_text(encoding="utf-8"))
    tpl = (HERE / "template.html").read_text(encoding="utf-8")
    index = HERE / "index.html"
    current = index.read_text(encoding="utf-8") if index.exists() else ""

    # Zachowaj dotychczasową datę „stan na”, jeśli nic poza nią by się nie zmieniło.
    m = re.search(r"stan na ([^)<]+?)\)", current)
    old_stand = m.group(1) if m else ""
    candidate = render(tpl, subj, cl, comp, hrs, tn, valid or "—", old_stand)
    if candidate == current:
        print(f"Bez zmian ({len(classes)} klas, {comp.count(';') + 1} lekcji).")
        return 0
    d = datetime.date.today()
    stand = f"{d.day} {MONTHS[d.month - 1]} {d.year}"
    index.write_text(render(tpl, subj, cl, comp, hrs, tn, valid or "—", stand), encoding="utf-8")
    print(f"Zaktualizowano: {len(classes)} klas, {comp.count(';') + 1} lekcji, stan na {stand}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
