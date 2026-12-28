# Plan lekcji LO XIII – nieoficjalna strona

Strona: **https://pieterekxd123.github.io/plan_lo_13/**

Czytelny plan lekcji klas, nauczycieli i sal LO nr XIII we Wrocławiu. Działa na telefonie, także bez internetu (po pierwszym otwarciu).

## Jak to działa (bez opieki)

- **Co tydzień** (w nocy z niedzieli na poniedziałek, ok. 2:17–3:17) automat GitHub Actions pobiera plany wszystkich klas ze strony szkoły i przebudowuje stronę.
- Jeśli szkoła wystawi plan z datą **„Obowiązuje od” w przyszłości**, strona pokaże przełącznik **Aktualny / NOWY plan**. W dniu wejścia nowy plan sam staje się aktualnym (sprawdza to telefon, więc działa nawet bez internetu).
- Automat zakłada **zgłoszenia (Issues)**, za które GitHub wysyła e-mail:
  - **„Nowy plan lekcji: od …”** – szkoła opublikowała nowy plan,
  - **„Brakujące nazwiska nauczycieli”** – w planie jest skrót bez nazwiska (zamyka się samo po uzupełnieniu),
  - **„Nie udało się pobrać planu ze strony szkoły”** – strona szkoły nie działa albo zmieniła format (zamyka się samo, gdy znowu działa).

## Co możesz zrobić sam (z telefonu, w przeglądarce)

**Zgłoszenia nauczycieli (formularz bez logowania):** na stronie planu, w zakładce Nauczyciele, jest przycisk *Zgłoś nauczyciela* (skrót, imię, nazwisko, przedmioty). Zgłoszenia przyjmuje mały serwer na Cloudflare (`plan-lo13-zgloszenia.piotr-piec.workers.dev`), a **codziennie ok. 18:00** automat (`zgloszenia.py`) je ocenia:
- **dodaje sam** – gdy skrót nie miał jeszcze nazwiska, litery skrótu pasują do imienia i nazwiska, a przedmioty do planu,
- **odrzuca** – żarty, wulgaryzmy, skróty spoza planu, zgłoszenia, w których nic się nie zgadza,
- **do sprawdzenia** – resztę (np. zmianę istniejącego nazwiska): powstaje zgłoszenie z etykietą *nauczyciel* – jeśli jest dobre, dodaj etykietę **zatwierdzone**, jeśli nie – zamknij.
Po każdej analizie przychodzi e-mail z podsumowaniem.

**Dopisać / poprawić nazwisko:** otwórz plik [`nauczyciele.txt`](nauczyciele.txt) → ołówek (*Edit*) → dopisz linię `SKRÓT = Imię Nazwisko` → *Commit changes*. Po kilku minutach strona się przebuduje.

**Sprawdzić plan od razu (nie czekając na noc z niedzieli na poniedziałek):** zakładka *Actions* → *Aktualizacja planu lekcji* → *Run workflow*.

**Przekazać stronę następcy:** *Settings* → *Collaborators* → *Add people* (np. młodszemu uczniowi). Osoba z dostępem może edytować nazwiska i dostaje zgłoszenia, jeśli obserwuje repozytorium (*Watch*).

**Powiadomienia e-mail:** muszą być włączone w ustawieniach konta GitHub: *Settings* → *Notifications* → *Watching* / *Participating* → *Email*.

## Pliki

| Plik | Co to jest |
|---|---|
| `nauczyciele.txt` | nazwiska do skrótów – **jedyny plik, który zwykle trzeba edytować** |
| `template.html` | wygląd i działanie strony |
| `build.py` | pobieranie planu ze strony szkoły i budowanie `index.html` |
| `zgloszenia.py` | codzienna analiza zgłoszeń nauczycieli z formularza |
| `data/plan.json` | zapisany plan aktualny i przyszły (zmienia go automat) |
| `index.html` | gotowa strona (zmienia ją automat – nie edytuj ręcznie) |
| `info.html` | informacje prawne i źródła danych |
| `sw.js`, `manifest.webmanifest` | działanie offline i ikona na ekranie telefonu |

Jeśli szkoła zmieni adres planu, popraw zmienną `BASE` na górze `build.py`.
