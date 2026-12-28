#!/usr/bin/env python3
"""Pobiera publiczne plany oddziałów LO XIII ze strony szkoły i buduje index.html.

Stan trzymany jest w data/plan.json:
  cur  – plan aktualny,
  next – plan przyszły (szkoła wystawiła plan z datą „Obowiązuje od” w przyszłości) albo null.
Gdy nadejdzie data planu przyszłego, staje się on aktualnym (robi to też sama strona w telefonie).

Do katalogu .out/ zapisywane są krótkie raporty dla automatu (nowy plan, brakujące nazwiska),
z których GitHub Actions tworzy zgłoszenia (Issues) z powiadomieniem e-mail.
Kod wyjścia: 0 – OK, 2 – strona szkoły niedostępna albo nieczytelna (strona i tak jest budowana).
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
STATE = HERE / "data" / "plan.json"
OUT = HERE / ".out"
MONTHS = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca",
          "sierpnia", "września", "października", "listopada", "grudnia"]
GROUP_T = {"religia": "BM"}  # musi się zgadzać z GROUP_T w template.html


# ---------- pobieranie i odczyt ----------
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
                if txt:
                    segs.append({"t": txt, "has_n": f.select_one(".n") is not None})
            days.append(segs)
        grid.append(days)
    m = re.search(r"Obowiązuje od:\s*([^<\r\n]+)", html)
    return name, hours, grid, (m.group(1).strip() if m else "")


def parse_pl_date(s):
    m = re.search(r"(\d{1,2})\s+([a-ząćęłńóśźż]+)\s+(\d{4})", s or "", re.I)
    if not m or m.group(2).lower() not in MONTHS:
        return None
    return datetime.date(int(m.group(3)), MONTHS.index(m.group(2).lower()) + 1, int(m.group(1)))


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
    raw = ";".join("|".join([str(l[0]), f"{l[1]}{l[2]}", str(subj.index(l[3])), l[4], l[5], l[6]]) for l in lines)
    return subj, raw


def scrape():
    session = requests.Session()
    session.headers["User-Agent"] = "plan_lo_13 (aktualizacja planu)"
    classes, hours, valid = [], [], ""
    for i in range(1, MAX_CLASSES + 1):
        html = fetch(i, session)
        if html is None:
            continue
        name, hrs, grid, v = parse_class(html)
        classes.append((name, hrs, grid))
        if len(hrs) > len(hours):
            hours = hrs
        valid = valid or v
    if len(classes) < MIN_CLASSES:
        raise RuntimeError(f"znaleziono tylko {len(classes)} klas")
    subj, raw = build_data(classes)
    d = parse_pl_date(valid)
    return {
        "valid": valid or "—",
        "from": d.isoformat() if d else "",
        "subj": subj,
        "cl": [c[0] for c in classes],
        "hrs": [re.sub(r"\s*-\s*", "–", h.strip()) for h in hours],
        "raw": raw,
    }


# ---------- porównywanie i stan ----------
def lessons(p):
    """Zbiór lekcji niezależny od kolejności przedmiotów – do porównywania planów."""
    if not p:
        return None
    out = set()
    for x in p["raw"].split(";"):
        c, dh, s, n, r, g = x.split("|")
        out.add((p["cl"][int(c)], dh, p["subj"][int(s)], n, r, g))
    return (frozenset(out), tuple(p["hrs"]))


def teacher_subjects(p):
    res = {}
    for x in p["raw"].split(";"):
        c, dh, s, n, r, g = x.split("|")
        base = re.sub(r"-\d/\d$", "", p["subj"][int(s)])
        if not n and g:
            n = GROUP_T.get(base, "")
        if n:
            res.setdefault(n, set()).add(base)
    return res


def load_names():
    """Czyta nauczyciele.txt: linie „SKRÓT = Imię Nazwisko”, # = komentarz."""
    tn = {}
    for ln in (HERE / "nauczyciele.txt").read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        if k.strip() and v.strip():
            tn[k.strip()] = v.strip()
    return tn


def pl_date(d):
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def render(tpl, state, tn):
    data = {"cur": state["cur"], "next": state["next"]}
    js = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    out = tpl.replace("__DATA__", js)
    out = out.replace("__TN__", json.dumps(tn, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/"))
    return out.replace("__STAND__", state["stand"])


def update(state, new, today):
    """Zwraca (czy_zmieniono, opis). new=None oznacza brak danych ze szkoły."""
    notes = []
    changed = False
    nxt = state.get("next")
    if nxt and nxt.get("from") and nxt["from"] <= today.isoformat():
        state["cur"], state["next"] = nxt, None
        changed = True
        notes.append(f"Plan od {nxt['valid']} stał się aktualnym.")
    if new is None:
        return changed, notes
    if lessons(new) == lessons(state["cur"]):
        if state.get("next"):
            state["next"] = None
            changed = True
            notes.append("Szkoła znowu pokazuje aktualny plan – usunięto plan przyszły.")
        elif new["valid"] != state["cur"]["valid"]:
            state["cur"]["valid"], state["cur"]["from"] = new["valid"], new["from"]
            changed = True
    elif new["from"] and new["from"] > today.isoformat():
        if lessons(new) != lessons(state.get("next")) or (state.get("next") or {}).get("valid") != new["valid"]:
            state["next"] = new
            changed = True
            notes.append(f"NOWY plan od {new['valid']}")
    else:
        state["cur"], state["next"] = new, None
        changed = True
        notes.append(f"Plan zaktualizowany (obowiązuje od {new['valid']}).")
    return changed, notes


def main():
    today = datetime.date.today()
    state = json.loads(STATE.read_text(encoding="utf-8"))
    tn = load_names()
    OUT.mkdir(exist_ok=True)
    for f in OUT.glob("*"):
        f.unlink()

    code = 0
    try:
        new = scrape()
    except Exception as e:  # strona szkoły nie działa / zmieniła format
        print(f"Nie udało się pobrać planu ze strony szkoły: {e}")
        (OUT / "blad.md").write_text(
            f"Automat nie mógł pobrać lub odczytać planu ze strony szkoły ({today.isoformat()}).\n\n"
            f"Błąd: `{e}`\n\nJeśli powtarza się przez kilka miesięcy, szkoła mogła zmienić adres lub format planu "
            f"(`{BASE.format(1)}`).", encoding="utf-8")
        new, code = None, 2

    changed, notes = update(state, new, today)
    if changed:
        state["stand"] = pl_date(today)
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    for n in notes:
        print(n)
    if any(n.startswith("NOWY plan") for n in notes):
        nx = state["next"]
        (OUT / "nowy-plan.md").write_text(
            f"Na stronie szkoły pojawił się nowy plan lekcji, który obowiązuje od **{nx['valid']}**.\n\n"
            f"Na stronie planu jest teraz przełącznik „NOWY plan”. Od {nx['valid']} nowy plan sam stanie się aktualnym.",
            encoding="utf-8")

    # brakujące nazwiska (w planie aktualnym i przyszłym)
    missing = {}
    for p in (state["cur"], state.get("next")):
        if p:
            for code_, subs in teacher_subjects(p).items():
                if code_ not in tn:
                    missing.setdefault(code_, set()).update(subs)
    (HERE / "data" / "brak-nazwisk.json").write_text(json.dumps(
        [{"skrot": c, "przedmioty": sorted(s - {"GW"}) or sorted(s)} for c, s in sorted(missing.items())],
        ensure_ascii=False, indent=1), encoding="utf-8")
    if missing:
        rows = "\n".join(f"| `{c}` | {', '.join(sorted(s))} |" for c, s in sorted(missing.items()))
        (OUT / "brak-nazwisk.md").write_text(
            "W planie są nauczyciele, których skrótów nie ma jeszcze w pliku `nauczyciele.txt`:\n\n"
            "| Skrót | Przedmiot |\n|---|---|\n" + rows +
            "\n\nJak dopisać nazwisko: otwórz plik `nauczyciele.txt` na GitHubie, kliknij ołówek (Edit), "
            "dopisz na końcu linię `SKRÓT = Imię Nazwisko` i zapisz (Commit changes). Strona przebuduje się sama "
            "w ciągu kilku minut, a to zgłoszenie zamknie się samo.", encoding="utf-8")
        print(f"Brak nazwisk dla: {', '.join(sorted(missing))}")

    tpl = (HERE / "template.html").read_text(encoding="utf-8")
    index = HERE / "index.html"
    html = render(tpl, state, tn)
    if not index.exists() or index.read_text(encoding="utf-8") != html:
        index.write_text(html, encoding="utf-8")
        print("index.html zaktualizowany.")
    else:
        print("index.html bez zmian.")
    return code


if __name__ == "__main__":
    sys.exit(main())
