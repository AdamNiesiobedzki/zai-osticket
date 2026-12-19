# Plan testów obciążeniowych – osTicket (Azure)

## 1. Cel

Sprawdzić, czy instancja osTicket wystawiona w Azure spełnia wymagane czasy odpowiedzi:
- przy **ruchu normalnym**: 100–200 aktywnych klientów i 50 pracowników helpdesku,
- przy **szczycie po awarii**: do 8000 aktywnych klientów i 50 pracowników.

Dodatkowo test ma pokazać, przy jakim obciążeniu czasy przestają mieścić się w wymaganiach albo pojawiają się błędy.

## 2. Zakres i środowisko

| Element | Wartość |
|---|---|
| System testowany | osTicket w Azure, adres w `config/target.properties` |
| Generator obciążenia | Apache JMeter 5.6.3 na Javie 21 (`~/tools/apache-jmeter`, `bin/setenv.sh` wskazuje `~/tools/jdk-21`) |
| Dane | `../seeded_data/*.csv` z `seed_osticket.py`: klienci, agenci, zgłoszenia, frazy wyszukiwania. Wszystkie hasła to `LoadTest123!` |
| Poza zakresem | wysyłka e-maili, cron, API, załączniki, panel administratora |

## 3. Model obciążenia

| Parametr | Normalny | Szczyt |
|---|---|---|
| Baza klientów | 10 000 | 10 000 |
| Równocześnie aktywni klienci | 150 (1,5%), zakres 100–200 | 8000 |
| Pracownicy helpdesku | 50 | 50 |
| Akcje w jednej sesji klienta | 4 | 15 (klienci odświeżają listę i czekają na odpowiedź) |
| Czas namysłu klienta | 10–30 s | 10–30 s |
| Czas namysłu pracownika | 3–10 s | 2–6 s |
| Sesje kończące się nowym zgłoszeniem | 20% | 50% |
| Szacowany ruch (transakcje/s) | ok. 8–10 | ok. 400 |
| Szacowana liczba nowych zgłoszeń | ok. 500/h | ok. 6/s (ok. 2 tys. w 5 min szczytu) |

„Aktywny” użytkownik to wątek JMetera. Wątek przechodzi cały scenariusz z czasem namysłu przed każdą akcją, więc odwzorowuje realnego człowieka. Nie jest to pojedyncze żądanie na sekundę.

## 4. Scenariusze użytkowników

### Klient
Wątek klienta powtarza sesje. Każda sesja to inny klient z `clients.csv` z czystymi ciasteczkami.
1. **T01 Logowanie**: `GET /login.php` (token CSRF) i `POST /login.php` (`luser`, `lpasswd`).
2. Z prawdopodobieństwem `create_pct`:
   - S02: `GET /open.php` i `GET /ajax.php/form/help-topic/{id}`, z których brane są pola formularza (ich nazwy to hashe zależne od sesji),
   - **T02 Utworzenie zgłoszenia**: `POST /open.php`, który ma przekierować na `tickets.php?id=…`.
3. Pętla `client_actions` razy:
   - **T03 Lista zgłoszeń**: `GET /tickets.php`,
   - **T04 Wyszukiwanie w KB** (`kb_pct`): `GET /kb/index.php?q=<fraza>`,
   - **T10 Profil** (`profile_pct`): `GET /profile.php`.
4. S99: wylogowanie.

### Pracownik helpdesku
Pracownik loguje się raz na wątek i dalej pracuje w jednej sesji.
1. **T01 Logowanie**: `GET` i `POST /scp/login.php`.
2. W pętli:
   - S08: kolejka domyślna `/scp/tickets.php`, z której losowane są zgłoszenie i kolejka,
   - **T08 Filtrowanie**: `/scp/tickets.php?queue=<id>` (przełączenie kolejki lub filtra),
   - **T06 Wyszukiwanie**: `/scp/tickets.php?a=search&query=<fraza>`,
   - **T07 Historia zgłoszenia**: `/scp/tickets.php?id=<id>` (widok z wątkiem),
   - **T09 Zakładki**: losowo zakładka „Zadania” zgłoszenia (AJAX), Użytkownicy, Zadania albo Baza wiedzy,
   - **T05 Zmiana statusu** (`status_pct`): okno statusu (AJAX) i `POST /scp/ajax.php/tickets/{id}/status` → 201,
     - S05: przywrócenie statusu Open, żeby kolejka się nie wyczerpała,
   - **T10 Profil** (`agent_profile_pct`): `/scp/profile.php`.

## 5. Wymagania i kryteria akceptacji

| Etykieta | Funkcja | Kto | Wymagany czas |
|---|---|---|---|
| T01 | Logowanie | klient / pracownik | 3 s |
| T02 | Utworzenie nowego zgłoszenia | klient | 2 s |
| T03 | Podgląd listy zgłoszeń klienta | klient | 3 s |
| T04 | Wyszukiwanie w bazie wiedzy | klient | 2 s |
| T05 | Zmiana statusu zgłoszenia | pracownik | 2 s |
| T06 | Wyszukiwanie zgłoszenia | pracownik | 3 s |
| T07 | Otwarcie historii zgłoszenia | pracownik | 3 s |
| T08 | Filtrowanie zgłoszeń | pracownik | 3 s |
| T09 | Otwieranie zakładek | pracownik | 0,5 s |
| T10 | Nawigacja na profil użytkownika | klient / pracownik | 0,5 s |

- Czas funkcji to czas całej transakcji, czyli wszystkich żądań HTTP danej akcji łącznie z przekierowaniami, bez czasu namysłu.
- Funkcja jest **zaliczona**, gdy **90. percentyl ≤ wymagany czas** i **błędy ≤ 1%** w fazie stałego obciążenia (bez rozbiegu).
- Raport HTML liczy APDEX dla każdej funkcji: próg „zadowolony” to wymagany czas, próg „tolerowany” to 4× ten czas.
- Etykiety `S*` to kroki pomocnicze. Są raportowane, ale nie oceniane.

## 6. Rodzaje testów (profile w `config/`)

| Profil | Cel | Obciążenie | Czas |
|---|---|---|---|
| `smoke` | sprawdzenie skryptu na instancji w Azure, oczekiwane 0 błędów | 1 klient i 1 pracownik, 1 iteracja ze 100% ścieżek | ok. 1 min |
| `light` | lekkie obciążenie, punkt odniesienia | 30 użytkowników: 22 klientów i 8 pracowników (proporcja jak w `normal`) | 2 min rozbiegu + 3 min = 5 min |
| `normal` | **test obciążeniowy** dla ruchu typowego | 150 klientów i 50 pracowników | 2 min rozbiegu + 8 min = 10 min |
| `peak` | **test szczytowy**: czy system wytrzyma 8000 klientów | narastanie do 8000 klientów przez 5 min + 50 pracowników | 5 min narastania + 5 min szczytu = 10 min |
| `spike` | **test skokowy**: nagła awaria | 150 klientów, po 3 min skok o 7850 w 1 min, szczyt do 8. min, potem 2 min powrotu | 10 min |

Kolejność: `smoke` → `light` → `normal` → `peak` → `spike`. Każdy następny test uruchamia się dopiero, gdy poprzedni nie ma błędów funkcjonalnych.

Każdy parametr można nadpisać z linii poleceń. Każdy test kończy się po `duration` sekundach (domyślnie 600 = 10 min). Przykład dłuższego testu wytrzymałościowego: `./run.sh normal -Jclients=200 -Jduration=7200`.

## 7. Uruchomienie

```bash
# 1. Wpisz adres aplikacji w config/target.properties (host, ewentualnie base_path)
# 2. Najpierw smoke:
./run.sh smoke
# 3. Właściwe testy:
./run.sh normal
python3 sla_check.py results/normal-*/results.jtl --skip 120   # ocena bez 2 min rozbiegu (peak: --skip 300)
```

Wyniki trafiają do `results/<profil>-<data>/`:
- `results.jtl`: surowe wyniki transakcji,
- `report/index.html`: raport HTML JMetera,
- `sla.txt`: tabela „wymóg / p90 / błędy / wynik”,
- `errors.xml`: błędne próbki z treścią żądań i odpowiedzi.

Plan można edytować w GUI (`~/tools/apache-jmeter/bin/jmeter -t osticket-load.jmx`). Testów nie uruchamiaj w GUI.

## 8. Monitorowanie po stronie Azure (w trakcie testu)

- App Service / VM: CPU, pamięć, liczba połączeń, `Http5xx`, czas odpowiedzi, liczba instancji przy autoskalowaniu.
- Azure Database for MySQL: CPU, IOPS, liczba połączeń, wolne zapytania (`slow_query_log`).
- Generator: CPU i RAM maszyny z JMeterem. Jeśli generator jest obciążony powyżej ok. 80%, wyniki są niewiarygodne.

## 9. Ryzyka i uwagi

1. **Za mało danych testowych w CSV.** Pliki CSV w repo mają 100 klientów i 5 agentów. Do testów trzeba zaseedować bazę w Azure pełnym wolumenem (10 000 klientów, 50 agentów, `--clients 10000 --agents 50`) i podmienić CSV. Inaczej tysiące wątków logują się na te same konta, co zaniża obciążenie bazy przez cache i blokady.
2. **8000 wątków z jednej maszyny.** Lokalnie jest 16 rdzeni, 14 GB RAM i domowe łącze. `peak` i `spike` mogą przeciążyć generator albo łącze. Zalecane jest **Azure Load Testing**, które uruchamia ten sam plik `.jmx` (CSV dołącza się jako pliki testu), albo tryb rozproszony JMetera (np. 4 generatory po 2000 wątków). Profile zostały już przeliczone tak, żeby dało się je przenieść.
3. **Test tworzy dane.** Każde uruchomienie dodaje zgłoszenia (`[loadtest] …`) i zmienia statusy. Zgłoszenia klientów `@loadtest.example` usuwa `seed_osticket.py --purge`.
4. **Ochrona i limity w Azure.** Należy sprawdzić limity planu App Service i bazy oraz reguły WAF / Front Door, bo mogą blokować ruch z jednego IP. Zgodnie z zasadami Azure testy dotyczą tylko własnych zasobów.
5. **Zgodność z wersją osTicket.** Ścieżki i pola formularzy odpowiadają osTicket 1.17/1.18. Plan sprawdzono na atrapie HTTP, nie na prawdziwym osTicket, więc **pierwszy `smoke` na Azure jest obowiązkowy**. Błędy pokaże `errors.xml`. Najbardziej wrażliwe miejsca:
   - formularz zgłoszenia (wymagane pola własne tematów pomocy),
   - ID statusów (`open_status_id`, `close_status_id`),
   - uprawnienia roli agentów do zamykania zgłoszeń.
6. **Konflikty przy zmianie statusu.** Dwóch agentów może trafić na to samo zgłoszenie. Wtedy pojawi się sporadyczny błąd „already set”, który jest oczekiwany przy dużym obciążeniu.
