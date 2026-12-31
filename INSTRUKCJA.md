# Okazje lotów – uruchomienie (ok. 20–30 min, najlepiej na komputerze)

## Jak to działa
GitHub (darmowe konto), uruchamiany co 5 minut przez cron-job.org, sprawdza strony Rainbow i Itaki. Gdy cena w obie strony
spadnie do Twojego progu, dostajesz powiadomienie z aplikacji **ntfy**. Ustawienia zmieniasz
w aplikacji "Okazje lotów" na ekranie telefonu.

## 1. Repozytorium
1. Załóż konto na github.com.
2. New repository → nazwa `loty` → **Public** → Create.
3. "uploading an existing file" → przeciągnij wszystkie pliki z folderu `loty` (bez `.github`) → Commit.
4. Add file → Create new file → jako nazwę wpisz `.github/workflows/monitor.yml`,
   wklej zawartość pliku `monitor.yml` z paczki → Commit.
   (Folder `.github` bywa ukryty; na Macu pokaż go skrótem Cmd+Shift+kropka.)

## 2. Powiadomienia
1. Zainstaluj na iPhonie **ntfy** z App Store.
2. W ntfy dodaj temat o długiej, losowej nazwie, np. `loty-` i 20 przypadkowych znaków.
   Kto zna nazwę, może czytać i wysyłać wiadomości, więc nikomu jej nie podawaj.
3. W repozytorium: Settings → Secrets and variables → Actions → New repository secret:
   nazwa `NTFY_TOPIC`, wartość = nazwa tematu.
4. Actions → Sprawdz loty → Run workflow → zaznacz "Wyslij testowe powiadomienie" → Run. Powinien przyjść test.
5. W ustawieniach iPhone'a zezwól ntfy na powiadomienia i dodaj ją do wyjątków trybu skupienia.

## 2a. Szybkie uruchamianie co 5 minut (ważne)
Sam harmonogram GitHuba potrafi się spóźniać o wiele godzin, więc automat uruchamiamy z zewnątrz.
1. GitHub → Settings konta → Developer settings → Fine-grained tokens → Generate.
   Tylko repozytorium `loty`, Permissions → **Actions: Read and write**. To osobny token niż w punkcie 3.
   Zanotuj datę wygaśnięcia: po niej szybkie sprawdzanie przestanie działać.
2. Załóż darmowe konto na cron-job.org → Create cronjob, co 5 minut.
3. URL: `https://api.github.com/repos/TWOJA-NAZWA/loty/actions/workflows/monitor.yml/dispatches`
4. W ustawieniach zaawansowanych: metoda **POST**, body `{"ref":"main"}`, nagłówki:
   `Authorization: Bearer TWÓJ_TOKEN` oraz `Accept: application/vnd.github+json`
5. Włącz powiadomienie e-mail o błędach. Po zapisaniu sprawdź w zakładce Actions,
   czy pojawiają się nowe uruchomienia co 5 minut (odpowiedź 204 lub 200 oznacza sukces).

## 3. Aplikacja
1. Settings → Pages → Deploy from a branch → `main` / `(root)` → Save.
2. Na GitHubie: Settings konta → Developer settings → Fine-grained tokens → Generate.
   Repository access: tylko `loty`. Permissions → Contents: **Read and write**. Skopiuj token.
3. Na iPhonie otwórz w Safari `https://TWOJA-NAZWA.github.io/loty/` → Udostępnij →
   **Do ekranu początkowego**. Otwórz ikonę i wklej token na dole.

## 4. LOT i inne loty rejsowe (opcjonalnie)
Załóż darmowe konto na serpapi.com i dodaj klucz jako secret `SERPAPI_KEY`. Raz dziennie
sprawdzane są ceny Google Flights bez przesiadek z Warszawy (Bangkok, terminy za 4, 8 i 12 tygodni,
pobyt 14 dni). To próbka terminów, nie cały kalendarz. Darmowy limit to 250 zapytań miesięcznie,
a jeden kierunek z kodem lotniska zużywa ok. 90, więc zmieszczą się dwa.

## Ograniczenia
- Bez punktu 2a alerty mogą się spóźniać o wiele godzin.
- Rainbow: śledzona jest najniższa cena w każdym miesiącu i najtańsza oferta z datami.
- Itaka: śledzone są terminy widoczne na stronie z lotami.
- Cena na stronie może się różnić po dodaniu osób i opłat. Sprawdź ją przed płatnością.
- Gdy strona się zmieni lub zablokuje automat, po 6 nieudanych próbach dostaniesz ostrzeżenie.
- TUI i Coral Travel nie są jeszcze podłączone.
