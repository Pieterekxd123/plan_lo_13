#!/usr/bin/env python3
"""Codzienna analiza zgłoszeń nazwisk nauczycieli (formularz na stronie, bez logowania).

Zgłoszenia przyjmuje Cloudflare Worker (ZGL_URL). Skrypt pobiera nowe zgłoszenia i ocenia każde:
  • odrzucone  – żart / wulgaryzm / skrót, którego nie ma w planie / nic się nie zgadza,
  • dodane     – nieznany dotąd skrót, litery skrótu pasują do imienia i nazwiska, przedmioty pasują do planu,
  • do sprawdzenia – wszystko pomiędzy (np. poprawka istniejącego nazwiska) → data/do-sprawdzenia.json,
                     skąd pokazuje je panel „XIII Zgłoszenia” (admin.html) z przyciskami Zatwierdź / Odrzuć.
Decyzje z panelu zapisuje Worker; ten skrypt (uruchamiany w nocy z --decyzje) wprowadza je do nauczyciele.txt.
Analiza nowych zgłoszeń: codziennie ok. 14:00 (--zgloszenia). Bez opcji – oba kroki (np. przy ręcznym uruchomieniu).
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

API = "https://plan-lo13-zgloszenia.piotr-piec.workers.dev"
PENDING = Path(__file__).resolve().parent / "data" / "do-sprawdzenia.json"
HERE = Path(__file__).resolve().parent
STATE = HERE / "data" / "zgloszenia.json"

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


def read_lines():
    return (HERE / "nauczyciele.txt").read_text(encoding="utf-8").splitlines()


def write_lines(lines):
    (HERE / "nauczyciele.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def set_name(lines, code, full):
    for i, ln in enumerate(lines):
        if not ln.lstrip().startswith("#") and "=" in ln and ln.split("=", 1)[0].strip() == code:
            lines[i] = f"{code} = {full}"
            return
    lines.append(f"{code} = {full}")


def remove_name(lines, code, full):
    return [ln for ln in lines if ln.lstrip().startswith("#") or "=" not in ln
            or not (ln.split("=", 1)[0].strip() == code and (not full or fold(ln.split("=", 1)[1].strip()) == fold(full)))]


def get(path, od):
    r = requests.get(API + path, params={"od": od}, timeout=30)
    r.raise_for_status()
    return r.json()


def apply_decisions(state, pending, lines):
    """Wprowadza decyzje z panelu. Zwraca listę opisów zmian."""
    done = []
    for d in get("/decyzje", state.get("dec_od", 0))["decyzje"]:
        state["dec_od"] = max(state.get("dec_od", 0), d["ts"])
        code, full, dec = d["skrot"], d.get("osoba", ""), d["decyzja"]
        if dec == "zatwierdz" and full:
            set_name(lines, code, full)
            done.append(("zatwierdzone", code, full))
        elif dec == "usun":
            lines[:] = remove_name(lines, code, full)
            done.append(("usunięte", code, full))
        else:
            done.append(("odrzucone ręcznie", code, full))
        pending[:] = [p for p in pending if p["id"] != d.get("zgloszenie")]
        state["historia"].append({"ts": d["ts"], "skrot": code, "osoba": full, "decyzja": done[-1][0]})
    return done


def main():
    only_decisions = "--decyzje" in sys.argv
    only_submissions = "--zgloszenia" in sys.argv
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"od": 0, "historia": []}
    pending = json.loads(PENDING.read_text(encoding="utf-8")) if PENDING.exists() else []
    lines = read_lines()
    before = list(lines)

    try:
        done = [] if only_submissions else apply_decisions(state, pending, lines)
        items = [] if only_decisions else get("/zgloszenia", state["od"])["zgloszenia"]
    except Exception as e:
        print(f"Nie udało się połączyć z serwerem zgłoszeń: {e}")
        return 2
    for x in done:
        print("Decyzja z panelu:", *x)

    if items:
        plan = json.loads((HERE / "data" / "plan.json").read_text(encoding="utf-8"))
        codes = {}
        for p in (plan["cur"], plan.get("next")):
            if p:
                for c, s in build.teacher_subjects(p).items():
                    codes.setdefault(c, set()).update(s)
        tn = {ln.split("=", 1)[0].strip(): ln.split("=", 1)[1].strip()
              for ln in lines if "=" in ln and not ln.lstrip().startswith("#")}
        added_now = {}
        for z in items:
            dec, code, full, why = analyse(z, codes, {**tn, **added_now})
            if dec == "dodaj" and code in added_now and fold(added_now[code]) != fold(full):
                dec, why = "sprawdz", why + [f"w tym samym dniu zgłoszono też: {added_now[code]}"]
            if dec == "dodaj":
                added_now[code] = full
                set_name(lines, code, full)
            if dec == "sprawdz":
                pending.append({"id": z["id"], "ts": z["ts"], "skrot": code, "osoba": full,
                                "przedmioty": z.get("przedmioty", ""), "powody": why})
            state["historia"].append({"ts": z["ts"], "skrot": code, "osoba": full,
                                      "decyzja": {"dodaj": "dodane automatycznie", "sprawdz": "do sprawdzenia",
                                                  "odrzuc": "odrzucone automatycznie", "bez_zmian": "bez zmian"}[dec],
                                      "powody": why})
            state["od"] = max(state["od"], z["ts"])
            print(f"{dec:9} {code:4} {full} | {'; '.join(why)}")
    elif not only_decisions:
        print("Brak nowych zgłoszeń.")

    state["historia"] = state["historia"][-300:]
    if lines != before:
        write_lines(lines)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    PENDING.write_text(json.dumps(pending, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
