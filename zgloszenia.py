#!/usr/bin/env python3
"""Codzienna analiza zgłoszeń nazwisk nauczycieli (formularz na stronie, bez logowania).

Zgłoszenia przyjmuje Cloudflare Worker (ZGL_URL). Skrypt pobiera nowe zgłoszenia i ocenia każde:
  • odrzucone  – żart / wulgaryzm / skrót, którego nie ma w planie / nic się nie zgadza,
  • dodane     – nieznany dotąd skrót, litery skrótu pasują do imienia i nazwiska, przedmioty pasują do planu,
  • do sprawdzenia – wszystko pomiędzy (np. poprawka istniejącego nazwiska) → zgłoszenie na GitHubie,
                     które właściciel zatwierdza etykietą „zatwierdzone”.
Wyniki dla automatu trafiają do .out/zgl/ (patrz .github/workflows/zgloszenia-codzienne.yml).
"""
import datetime
import json
import re
import sys
import unicodedata
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402  (load_names, teacher_subjects)

ZGL_URL = "https://plan-lo13-zgloszenia.piotr-piec.workers.dev/zgloszenia"
HERE = Path(__file__).resolve().parent
STATE = HERE / "data" / "zgloszenia.json"
OUT = HERE / ".out" / "zgl"

BAD = ["kurw", "chuj", "huj", "pizd", "jeba", "jebi", "pierdol", "cipa", "kutas", "fiut", "szmat", "cwel",
       "pedal", "gown", "sraj", "dupa", "dupek", "debil", "idiot", "kretyn", "penis", "sex", "seks", "xd",
       "lol", "hitler", "stalin", "putin", "nigg", "fuck", "shit", "bitch", "asd", "qwe", "test"]
NAME_RE = re.compile(r"^[A-ZĄĆĘŁŃÓŚŹŻ][a-ząćęłńóśźżäöüßéèáàíóú'’]+(?:[- ][A-ZĄĆĘŁŃÓŚŹŻa-ząćęłńóśźż][a-ząćęłńóśźżäöüßéèáàíóú'’]+)*$")
# słowa-klucze przedmiotów (po złożeniu do małych liter bez ogonków)
STEMS = {
    "j.angielski": ["angiel", "ang"], "j.niemiecki": ["niemie", "niem"], "j.polski": ["polsk", "pol"],
    "j.francuski": ["franc"], "j.hiszpański": ["hiszp"], "j.rosyjski": ["rosyj", "ros"],
    "matematyka": ["mat"], "fizyka": ["fiz"], "chemia": ["chem"], "biologia": ["biol"], "geografia": ["geog"],
    "historia": ["hist"], "WOS": ["wos", "wiedza o spol"], "informatyka": ["inf"], "WF": ["wf", "w-f", "wych", "fizyczn", "sport"],
    "religia": ["relig", "katech"], "etyka": ["etyk"], "muzyka": ["muz"], "EdB": ["edb", "bezpiecz"],
    "EZ": ["zdrow", "ez"], "EO": ["eo", "obywat"], "BiZ": ["biz", "zarzadz"], "D_Zaw.": ["doradz", "zawod"],
    "rys.arch.": ["rysun", "arch"], "w_plast.": ["plast"], "w_dziennik": ["dzienn"], "w_medial.": ["medial", "media"],
}


def fold(s):
    s = (s or "").replace("ł", "l").replace("Ł", "L")
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c)).lower()


def subseq(code, text):
    it = iter(text)
    return all(ch in it for ch in code)


def titlecase(s):
    s = " ".join(s.split())
    return re.sub(r"[A-Za-zĄĆĘŁŃÓŚŹŻąćęłńóśźżäöüßéèáàíóú'’]+", lambda m: m.group(0)[0].upper() + m.group(0)[1:].lower()
                  if m.group(0).islower() or m.group(0).isupper() else m.group(0), s)


def analyse(z, codes, tn):
    """Zwraca (decyzja, skrót, 'Imię Nazwisko', powody). decyzja: dodaj / sprawdz / odrzuc / bez_zmian."""
    imie, nazw = titlecase(z.get("imie", "")), titlecase(z.get("nazwisko", ""))
    full = f"{imie} {nazw}".strip()
    code = (z.get("skrot") or "").strip()
    why = []
    ftxt = fold(" ".join([imie, nazw, z.get("przedmioty", ""), code]))
    if any(b in re.sub(r"[^a-z]", "", ftxt) for b in BAD if len(b) > 3) or any(re.search(rf"\b{b}\b", ftxt) for b in BAD):
        return "odrzuc", code, full, ["niedozwolone lub żartobliwe słowo"]
    if not (NAME_RE.match(imie) and NAME_RE.match(nazw)) or len(imie) < 2 or len(nazw) < 2:
        return "odrzuc", code, full, ["imię lub nazwisko nie wygląda na prawdziwe"]
    if code not in codes:
        alt = [c for c in codes if c.lower() == code.lower()]
        if len(alt) == 1:
            why.append(f"poprawiono wielkość liter skrótu ({code} → {alt[0]})")
            code = alt[0]
        else:
            return "odrzuc", code, full, ["takiego skrótu nie ma w planie"]
    fc = fold(code)
    letters = subseq(fc, fold(imie + nazw)) or subseq(fc, fold(nazw + imie))
    why.append("litery skrótu pasują do imienia i nazwiska" if letters else "litery skrótu NIE pasują do imienia i nazwiska")
    plan_subj = {s for s in codes[code] if s != "GW"} or codes[code]
    given = fold(z.get("przedmioty", ""))
    if not given.strip():
        subj_ok = None
        why.append("nie podano przedmiotów")
    else:
        subj_ok = any(any(st in given for st in STEMS.get(s, [fold(s)[:4]])) for s in plan_subj)
        why.append(("przedmioty pasują do planu" if subj_ok else "przedmioty NIE pasują do planu")
                   + f" (w planie: {', '.join(sorted(plan_subj))})")
    others = [c for c, n in tn.items() if c != code and fold(n.replace("?", "")) == fold(full)]
    if others:
        why.append(f"ta osoba ma już skrót {', '.join(others)}")
    if not letters and subj_ok is False:
        return "odrzuc", code, full, why
    known = tn.get(code)
    if known and fold(known.replace("?", "")) == fold(full):
        return "bez_zmian", code, full, why + ["to nazwisko już jest na stronie"]
    if known:
        return "sprawdz", code, full, why + [f"zmiana istniejącego nazwiska: {known} → {full}"]
    if letters and subj_ok and not others:
        return "dodaj", code, full, why
    return "sprawdz", code, full, why


def main():
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"od": 0, "historia": []}
    OUT.mkdir(parents=True, exist_ok=True)
    for f in OUT.glob("*"):
        f.unlink()
    try:
        r = requests.get(ZGL_URL, params={"od": state["od"]}, timeout=30)
        r.raise_for_status()
        items = r.json()["zgloszenia"]
    except Exception as e:
        print(f"Nie udało się pobrać zgłoszeń: {e}")
        return 2
    if not items:
        print("Brak nowych zgłoszeń.")
        return 0

    plan = json.loads((HERE / "data" / "plan.json").read_text(encoding="utf-8"))
    codes = {}
    for p in (plan["cur"], plan.get("next")):
        if p:
            for c, s in build.teacher_subjects(p).items():
                codes.setdefault(c, set()).update(s)
    tn = build.load_names()
    names_path = HERE / "nauczyciele.txt"
    lines = names_path.read_text(encoding="utf-8").splitlines()

    res = {"dodaj": [], "sprawdz": [], "odrzuc": [], "bez_zmian": []}
    added_now = {}
    for z in items:
        dec, code, full, why = analyse(z, codes, {**tn, **added_now})
        if dec == "dodaj" and code in added_now and fold(added_now[code]) != fold(full):
            dec, why = "sprawdz", why + [f"w tym samym dniu zgłoszono też: {added_now[code]}"]
        if dec == "dodaj":
            added_now[code] = full
        res[dec].append((z, code, full, why))
        state["historia"].append({"ts": z["ts"], "skrot": code, "osoba": full, "decyzja": dec})
        state["od"] = max(state["od"], z["ts"])
    state["historia"] = state["historia"][-300:]

    for code, full in added_now.items():
        lines.append(f"{code} = {full}")
    if added_now:
        names_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")

    for i, (z, code, full, why) in enumerate(res["sprawdz"]):
        imie, nazw = full.split(" ", 1) if " " in full else (full, "")
        (OUT / f"sprawdz-{i}.md").write_text(
            f"### Skrót z planu\n\n{code}\n\n### Imię i nazwisko\n\n{full}\n\n"
            f"### Przedmiot (opcjonalnie)\n\n{z.get('przedmioty') or '_No response_'}\n\n"
            f"### Wynik automatycznej analizy\n\n" + "\n".join(f"- {w}" for w in why) +
            "\n\nZgłoszenie z formularza na stronie planu. Jeśli jest prawdziwe, dodaj etykietę **zatwierdzone** – "
            "nazwisko trafi na stronę. Jeśli nie, po prostu zamknij zgłoszenie.\n", encoding="utf-8")
        (OUT / f"sprawdz-{i}.title").write_text(f"Nauczyciel: {code} – do sprawdzenia", encoding="utf-8")

    def block(title, rows):
        if not rows:
            return ""
        return f"\n**{title} ({len(rows)})**\n\n" + "\n".join(
            f"- `{c}` – {f}  \n  <sub>{'; '.join(w)}</sub>" for _, c, f, w in rows) + "\n"
    summary = (f"Zgłoszenia z formularza na stronie planu – analiza z {datetime.date.today():%d.%m.%Y}.\n"
               + block("Dodane automatycznie", res["dodaj"])
               + block("Do sprawdzenia (osobne zgłoszenia z etykietą „nauczyciel”)", res["sprawdz"])
               + block("Odrzucone", res["odrzuc"])
               + block("Bez zmian (nazwisko już było)", res["bez_zmian"]))
    (OUT / "podsumowanie.md").write_text(summary, encoding="utf-8")
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
