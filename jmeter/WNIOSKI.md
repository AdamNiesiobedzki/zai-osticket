# Wnioski z testów wydajnościowych osTicket (Azure), 19.12.2026

## 1. Podsumowanie

- Początkowa konfiguracja (1 vCPU / 1 GiB) **nie spełniała wymagań** ani dla ruchu normalnego (150 klientów i 50 pracowników), ani dla szczytu (8000 klientów).
- Granica wydajności wynosiła **ok. 200 jednoczesnych użytkowników przy ok. 6 transakcjach/s**. Poniżej tej granicy p90 nie przekracza 0,5 s. Powyżej niemal wszystkie żądania kończą się błędem.
- **Przyczyna: brak pamięci RAM.** Testowana VM miała 1 vCPU i 1 GiB RAM. Pod obciążeniem wolne zostaje 5% pamięci, system zaczyna używać swapu i bardzo intensywnie czyta z dysku. CPU ma przy tym zapas (30–50%).
- **Po zmianie rozmiaru VM na 2 vCPU / 4 GiB** (sekcja 7) granica przesunęła się do **ok. 370–400 wątków i ok. 17 tx/s**. Przy 200 wątkach jest 0,3% błędów, a p90 wynosi 0,3 s, więc ruch normalny prawdopodobnie mieści się w wymaganiach (do potwierdzenia testem `normal`). Szczyt 8000 użytkowników nadal jest poza zasięgiem.

## 2. Przebieg testów

| Test | Obciążenie | Wynik | Wyniki |
|---|---|---|---|
| smoke | 1 klient + 1 pracownik | **zaliczony**, 60–480 ms, 0 błędów | `results/smoke-20261212-094028` |
| normal | 150 klientów + 50 pracowników, 10 min | **niezaliczony**, 80–100% błędów po dojściu do pełnego obciążenia | `results/normal-20261219-132700` |
| ramp | narastanie 0 → 650 wątków przez 9 min | granica przy ok. 200 wątkach i ok. 6 tx/s | `results/ramp-20261219-133713` |
| peak / spike / capacity | 2500–8000 klientów | **niezaliczone**, 90–100% błędów | `results/peak-*`, `spike-*`, `capacity-*` (12.12); nowy peak: sekcja 8 |

Przebieg `normal` z 19.12 o 13:15 został odrzucony, bo w jego trakcie generator stracił połączenie z internetem. Powtórka przy stabilnym łączu dała ten sam wynik.

### Test normal (150 klientów + 50 pracowników)

| Okno | Wątki | Udane tx/s | Błędy | p90 |
|---|---|---|---|---|
| 0–60 s | ~130 | 2,7–4,9 | 0% | 0,9–2,2 s |
| 60–120 s | 200 | 0,1–0,2 | 81–98% | ~52 s |
| 2–10 min | 200 | 0–4 | 50–100% | 10–60 s |

Według `sla_check.py` (bez 2 min rozbiegu) **nie spełnia wymagań** żadna z ocenianych funkcji. Logowanie klientów kończy się błędem w 92% prób.

### Test ramp (szukanie granicy wydajności)

| Okno | Wątki | Udane tx/s | Błędy | p90 |
|---|---|---|---|---|
| 0–30 s | 129 | 2,7 | 1% | 0,46 s |
| 30–60 s | 136 | **6,1** | 2% | **0,27 s** |
| 60–90 s | 206 | 2,6 | 5% | 0,5 s (logowanie: 60 s) |
| od 90 s | 237 → 650 | ~0 | ~100% | 10–60 s |

## 3. Diagnoza

### Zachowanie systemu
- **Spadek jest nagły, a nie stopniowy.** Przed granicą czasy odpowiedzi są dobre, zaraz za nią prawie 100% żądań kończy się błędem. Tak wygląda wyczerpanie zasobu, a nie zwykłe spowolnienie.
- **Logowanie załamuje się pierwsze**, bo to najcięższa operacja (hashowanie hasła).
- **Pod obciążeniem system nie wraca do pracy.** Po zdjęciu obciążenia potrzebuje ok. 1 min, żeby znów odpowiadać.
- **Typy błędów to błędy infrastruktury, nie aplikacji:**
  - `ConnectTimeoutException` (10 s): serwer nie przyjmuje nowych połączeń,
  - `SocketTimeoutException` (60 s): połączenie przyjęte, ale odpowiedź nie przychodzi,
  - `500` z pustą treścią po 60–73 s: timeout PHP lub serwera WWW.

### Metryki Azure (VM)
| Metryka | Bez obciążenia | W trakcie testu |
|---|---|---|
| Available Memory | ok. 500 MB (45%) | **ok. 50 MB (5%)** |
| CPU | niskie | 30–50% |
| Disk read | niewielki | **ok. 7,5 GiB** |

### Łańcuch przyczyn
> ok. 200 użytkowników → za dużo procesów Apache/PHP (każdy zajmuje 30–60 MB) → koniec RAM (5% wolnej pamięci) → swap i ciągłe ponowne wczytywanie plików oraz danych MySQL z dysku (7,5 GiB odczytu) → żądania czekają na dysk → timeouty i błędy 500, mimo że CPU ma zapas.

VM miała 1 vCPU i 1 GiB RAM, a działały na niej jednocześnie system, Apache/PHP i MySQL. Przy ok. 500 MB wolnej pamięci mieściło się w niej tylko ok. 10 równocześnie obsługiwanych żądań.

## 4. Rekomendacje

1. **Zwiększyć RAM VM**, np. do B2s (4 GiB), i powtórzyć `./run.sh ramp`. Oczekiwany efekt: granica wydajności wyraźnie powyżej 200 wątków i dużo mniejszy odczyt z dysku.
2. **Ograniczyć liczbę procesów** (`MaxRequestWorkers` / `pm.max_children`) do tylu, ile mieści się w RAM:
   (wolna pamięć − zapas) / pamięć jednego procesu. Rozmiar procesu sprawdza `ps -o rss,cmd -C apache2,php-fpm --sort=-rss`.
   Nadmiarowe żądania czekają wtedy w kolejce, zamiast zatrzymać cały serwer.
3. Sprawdzić, czy działa **OPcache** w PHP i czy `innodb_buffer_pool_size` w MySQL jest ustawiony rozsądnie. Rozważyć przeniesienie bazy do Azure Database for MySQL.
4. Do testów 8000 użytkowników użyć **Azure Load Testing** lub kilku generatorów. Wymagany ruch w szczycie (ok. 400 tx/s) to ok. 60 razy więcej niż obecna wydajność.
5. **Zaseedować pełne dane** (10 000 klientów, 50 agentów). Obecnie testy używają 100 kont klientów i 5 agentów.

## 5. Gdzie to widać w raporcie HTML JMetera

Raport: `results/<test>/report/index.html`, w menu **Charts**.

| Wniosek | Wykres |
|---|---|
| Czasy odpowiedzi skaczą do 10 s i 60 s (limity JMetera) | Over Time → **Response Times Over Time** |
| Kiedy przybywa użytkowników | Over Time → **Active Threads Over Time** |
| Serwer przestaje przyjmować połączenia | Over Time → **Connect Time Over Time** |
| Udział błędów w czasie (proporcja linii success i failure) | Throughput → **Total Transactions Per Second** |
| Rodzaje błędów w czasie (500, timeouty) | Throughput → **Codes Per Second** |
| Granica wydajności przy ok. 200 wątkach | Response Times → **Time Vs Threads** |
| Zestawienie błędów | Dashboard → **Errors**, **Top 5 Errors by sampler** |

JMeter nie ma gotowego wykresu „% błędów w czasie”. Tabele w sekcji 2 pochodzą z:
`python3 ramp_analyze.py results/<test>/results.jtl` (okna po 30 s: wątki, tx/s, błędy, p50, p90).

## 6. Ograniczenia testów

- Jeden generator (laptop, domowe łącze). Przy 200–650 wątkach nie był wąskim gardłem, ale przy 8000 mógłby nim być.
- Dane testowe są mniejsze niż w założeniach (100 klientów zamiast 10 000).
- Metryki Azure odczytano ręcznie z portalu; do raportu warto dołączyć zrzuty ekranu z czasu testów (13:28–13:30 i 13:38–13:40).

## 7. Zmiana konfiguracji: większa maszyna (19.12.2026, ok. 14:55)

Na podstawie diagnozy z sekcji 3 **zmieniono rozmiar VM z 1 vCPU / 1 GiB RAM na 2 vCPU / 4 GiB RAM** (resize w Azure z restartem maszyny). Aplikacja, baza danych i ich konfiguracja pozostały bez zmian.

- Smoke po zmianie (`results/smoke-20261219-145752`): **zaliczony**, wszystkie funkcje OK, czasy 70–640 ms.
- Test ramp po zmianie: `results/ramp-20261219-145808` (ten sam profil co przed zmianą).

### Wyniki ramp po zmianie

| Okno | Wątki | Udane tx/s | Błędy | p50 | p90 |
|---|---|---|---|---|---|
| 0–30 s | 140 | 2,7 | 0% | 316 ms | 472 ms |
| 60–90 s | 201 | 10,6 | 0,3% | 146 ms | 301 ms |
| 120–150 s | 267 | 13,4 | 1,0% | 136 ms | 313 ms |
| 210–240 s | 372 | 12,5 | 2,3% | 180 ms | 371 ms |
| 240–270 s | 407 | 14,8 | 6,1% | 181 ms | 1238 ms |
| 300–330 s | 474 | 17,2 | 4,3% | 1061 ms | 2228 ms |
| 360–390 s | 546 | 14,7 | 23% | 732 ms | 10 s |
| 450–480 s | 645 | 10,8 | 46% | 7,5 s | 10,6 s |
| 480–570 s | 650 | 15–17 | 23–32% | 3,6–4,8 s | 10–13 s |

### Porównanie przed i po

| | 1 vCPU / 1 GiB | 2 vCPU / 4 GiB |
|---|---|---|
| Liczba wątków, przy której p90 pozostaje poniżej 0,5 s | ok. 130–200 | **ok. 370** |
| Maksymalna liczba udanych tx/s | ok. 6 | **ok. 17** (prawie 3× więcej) |
| 200 wątków (ruch normalny) | 81–100% błędów | **0,3% błędów, p90 0,3 s** |
| Zachowanie po przekroczeniu granicy | nagłe załamanie do 100% błędów, brak powrotu | **stopniowe spowolnienie**, system dalej obsługuje 15–17 tx/s |
| Główny typ błędów powyżej granicy | timeouty 60 s i 10 s, błędy 500 | timeouty połączenia 10 s (nowe połączenia odrzucane, zaczęte żądania kończą się) |

### Wnioski po zmianie
- **Diagnoza się potwierdziła.** Przy tej samej aplikacji i tym samym teście większa pamięć przesunęła granicę wydajności z ok. 200 do ok. 370–400 wątków. System przestał się też zawieszać.
- **Ruch normalny (200 wątków) prawdopodobnie mieści się teraz w wymaganiach** (p90 ok. 0,3 s, błędy 0,3%). Potwierdzić to musi osobny 10-minutowy test `normal`.
- Przy ok. 400 wątkach czasy zaczynają rosnąć (p90 > 1 s), a od ok. 550 wątków błędy przekraczają 20%. To nowa granica wydajności.
- Pojedyncze błędy pracowników już od ok. 240 wątków:
  - timeouty 60 s przy kolejce, wyszukiwaniu i historii zgłoszeń. Do sprawdzenia, czy to ciężkie zapytania SQL, czy blokady sesji PHP.
  - błędy zmiany statusu (T05, odpowiedzi 200/400). To prawdopodobnie oczekiwane konflikty, gdy dwóch agentów zmienia to samo zgłoszenie (README, ryzyko nr 6).
- **Szczyt (8000 użytkowników) nadal jest poza zasięgiem.** Potrzebny ruch (ok. 400 tx/s) to ok. 20× więcej niż obecna wydajność. Wymaga to skalowania poziomego (kilka instancji za load balancerem, osobna baza), a nie tylko większej maszyny.

### Następne kroki
1. `./run.sh normal`: formalne potwierdzenie wymagań dla ruchu normalnego.
2. Metryki Azure z czasu tego testu (14:59–15:09): czy przy nowej granicy ograniczeniem jest CPU (2 vCPU), czy nadal pamięć lub dysk.
3. Przeanalizować błędy pracowników (timeouty kolejki i wyszukiwania).

## 8. Test szczytu po awarii (2 vCPU / 4 GiB, 19.12.2026 15:21)

### Założenia
Z wymagań: 50 pracowników helpdesku obsługuje 10 000 klientów. Normalnie aktywnych jest 1–2% klientów (100–200), w szczycie po awarii do 8000.

| Założenie | Wartość |
|---|---|
| Aktywni klienci w szczycie | 8000 + 50 pracowników |
| Namysł klienta / pracownika | 10–30 s / 2–6 s |
| Sesja klienta | 15 akcji, 70% wyszukiwań w bazie wiedzy, w 50% sesji nowe zgłoszenie |
| Ruch, jakiego wymaga szczyt | **ok. 400 tx/s**, ok. 6 nowych zgłoszeń/s (8000 klientów / średnio 20 s namysłu) |
| Zmierzona wydajność (sekcja 7) | ok. 17 tx/s, czyli szczyt wymaga **ok. 20×** więcej |

Profil `peak` przebudowano tak, żeby oprócz „czy wytrzyma” odpowiadał też na pytania ważne po awarii:

| Czas | Faza |
|---|---|
| 0–2 min | ruch normalny: 150 klientów + 50 pracowników (punkt odniesienia) |
| 2–7 min | narastanie do 8000 klientów (ok. 26 nowych/s) |
| 7–9 min | utrzymanie 8000 klientów |
| 9–12 min | koniec szczytu, powrót do ruchu normalnego |

Wyniki: `results/peak-20261219-152105`.

### Wyniki (wszyscy użytkownicy, okna 30 s)

| Faza | Wątki | Próby tx/s | Udane tx/s | Błędy | p90 |
|---|---|---|---|---|---|
| ruch normalny | 200 | 5–12 | 5–12 | 0,7–1,4% | 0,4–0,5 s |
| początek narastania | 860–1400 | 16–17 | 15,5–16,6 | ~3% | 0,25–0,3 s |
| granica | ~2500 | 22,8 | 22,1 | 3% | **5,8 s** |
| przeciążenie | 3100 | 26 | 11 | 57% | 13 s |
| szczyt | 4000–8050 | 54–260 | **2–5** | **90–99%** | 10–60 s |
| po szczycie, pierwsza minuta | 3100 → 236 | 17–109 | 16–35 | 9–68% | 2–39 s |
| po szczycie, od ok. 1,5 min | 200 | 18 | 18 | 2–3% | **0,17–0,19 s** |

Liczba wątków przy granicy jest wyższa niż w teście ramp, bo nowi klienci przez pierwsze 10–30 s tylko „myślą” i niczego nie wysyłają. Lepszą miarą jest przepustowość: **system obsługuje ok. 17–22 tx/s, a szczyt wymaga ok. 400 tx/s.**

### Pracownicy helpdesku w trakcie szczytu (okna 60 s)

| Faza | Udane tx/s | Błędy | p90 |
|---|---|---|---|
| przed szczytem | 4,8–10,9 | 2–4% | 0,2–0,4 s |
| w szczycie | **0,6–1,1** | **66–85%** | 10–60 s |
| po szczycie | 9,7–10,4 | 4–8% | 0,2–1,3 s |

### Wnioski
1. **Wymaganie szczytu (8000 klientów) nie jest spełnione.** Przez cały szczyt 99% żądań kończy się błędem, a udaje się tylko ok. 2 tx/s.
2. **SLA przestaje być spełnione przy ok. 20 tx/s** (ok. 2500 wątków przy szybkim narastaniu). To ten sam limit co w teście ramp.
3. **Helpdesk jest sparaliżowany w trakcie szczytu.** Pracownicy wykonują ok. 1 udaną akcję/s zamiast ok. 10, a 66–85% ich akcji kończy się błędem. Klienci i pracownicy korzystają z tego samego serwera, a ruch pracowników nie ma żadnego pierwszeństwa. Po awarii to najgorszy scenariusz: ci, którzy mają rozwiązywać zgłoszenia, nie mogą pracować.
4. **Typ błędów w szczycie:** prawie wyłącznie `ConnectTimeoutException` (ok. 59 tys.), czyli serwer nie przyjmuje nowych połączeń. W przeciwieństwie do konfiguracji 1 GiB nie ma błędów 500 ani zawieszenia aplikacji.
5. **Powrót do normy jest szybki:** ok. 1–1,5 min po zakończeniu szczytu czasy wracają do poziomu sprzed szczytu (p90 ok. 0,2 s). Większa maszyna nie zawiesza się trwale.
6. **Drobne błędy przy ruchu normalnym (1–3%)** to głównie pracownicy:
   - `NoHttpResponseException`: serwer zamyka nieużywane połączenie keep-alive, a JMeter próbuje go jeszcze użyć. To raczej artefakt narzędzia (ustawienie keep-alive Apache kontra `httpclient4.idletimeout` w JMeterze).
   - błędy asercji przy kolejce, filtrowaniu i zmianie statusu (T05), prawdopodobnie konflikty dwóch agentów na tym samym zgłoszeniu.
   Mogą jednak przekroczyć próg 1% w ocenie SLA, więc warto je wyjaśnić przed formalnym testem `normal`.

### Rekomendacje dla szczytu
- **Skalowanie poziome:** kilka instancji aplikacji za load balancerem (VM Scale Set lub App Service z autoskalowaniem), osobna zarządzana baza danych (Azure Database for MySQL) i wspólne przechowywanie sesji. Przy ok. 17–20 tx/s na instancję 2 vCPU / 4 GiB szczyt wymagałby ok. 20–25 takich instancji. Realniej: mocniejsze instancje, OPcache i cache.
- **Ochrona helpdesku:** osobna instancja lub pula dla panelu pracowników (`/scp`), żeby szczyt klientów ich nie blokował.
- **Ograniczenie ruchu w szczycie:** strona z komunikatem o awarii (statyczna, z CDN), rate limiting logowania i kolejkowanie zamiast odrzucania połączeń.
- **Do weryfikacji 8000 użytkowników użyć Azure Load Testing.** W tym teście laptop wysyłał do ok. 260 prób/s, ale przy działającym serwerze (400 tx/s z pełnymi odpowiedziami) domowe łącze mogłoby nie wystarczyć.
- Działanie przy szczycie przetestować na **pełnych danych** (10 000 kont klientów), a nie 100.

### Metryki Azure w trakcie szczytu (2 vCPU / 4 GiB)
| Metryka | Maksimum w teście |
|---|---|
| CPU | ok. 40% |
| Available Memory | ok. 2,5 GiB wolne przez cały test |

**Ani CPU, ani pamięć nie są wąskim gardłem**, a mimo to serwer odrzuca połączenia (`ConnectTimeoutException`) już przy ok. 17–22 tx/s. Ograniczeniem jest więc najpewniej **limit w konfiguracji**, a nie sprzęt. Kandydaci (do potwierdzenia na VM):
- `pm.max_children` w PHP-FPM (w Ubuntu/Debianie domyślnie 5 procesów: przy ok. 0,2 s na żądanie daje to ok. 25 żądań/s, co pasuje do zmierzonej przepustowości),
- `MaxRequestWorkers` w Apache (domyślnie 150), szczególnie w trybie prefork z keep-alive, gdzie każde połączenie blokuje proces na czas `KeepAliveTimeout`,
- kolejka nowych połączeń (listen backlog), `max_connections` w MySQL,
- przy maszynach serii B: ograniczenie CPU po wyczerpaniu kredytów (metryka *CPU Credits Remaining*).

Większa maszyna usunęła problem z pamięcią. Teraz przepustowość ogranicza konfiguracja serwera WWW lub PHP, a sprzęt ma jeszcze zapas.
