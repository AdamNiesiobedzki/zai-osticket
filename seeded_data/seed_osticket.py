#!/usr/bin/env python3
"""
Seeder danych testowych dla osTicket (testy wydajnościowe).

Zapisuje dane bezpośrednio do bazy MySQL/MariaDB osTicket:
  * klientów (ost_user + ost_user_email + ost_user_account) z hasłem,
  * agentów helpdesku (ost_staff + ost_staff_dept_access),
  * bazę wiedzy (ost_faq_category + ost_faq),
  * zgłoszenia z historią (ost_ticket, ost_thread, ost_thread_entry,
    ost_thread_event, ost_form_entry(+_values), ost_ticket__cdata),
  * indeks wyszukiwania (ost__search), żeby wyszukiwanie działało od razu.

Skrypt sprawdza, jakie kolumny są w Twojej wersji osTicket (information_schema),
i wstawia tylko te, które istnieją, więc działa z wersjami 1.10–1.18.

Wszystkie dane testowe są oznaczone (domena e-mail @loadtest.example,
login agentów "lt.agent..", notatka "loadtest-seed" w KB), więc
można je usunąć poleceniem --purge.

Dodatkowo zapisuje pliki CSV dla narzędzia do testów (JMeter/Locust/k6):
  clients.csv, agents.csv, tickets.csv, search_terms.csv

Wymagania:  pip install pymysql bcrypt
Przykład:
  python3 seed_osticket.py --db osticket --user osticket --password '...'
  python3 seed_osticket.py --dry-run          # bez bazy, tylko generowanie CSV
  python3 seed_osticket.py --purge --db ...   # usuwa dane testowe
"""

import argparse
import csv
import json
import os
import random
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta

MARKER = "loadtest-seed"
EMAIL_DOMAIN = "loadtest.example"   # domena zarezerwowana (RFC 2606): poczta nigdzie nie wyjdzie
AGENT_PREFIX = "lt.agent"

# --------------------------------------------------------------------------- #
#  Słowniki do generowania treści
# --------------------------------------------------------------------------- #

FIRST_M = ["Jan", "Piotr", "Krzysztof", "Andrzej", "Tomasz", "Paweł", "Michał", "Marcin",
           "Jakub", "Adam", "Łukasz", "Mateusz", "Grzegorz", "Kamil", "Wojciech", "Rafał",
           "Bartosz", "Dariusz", "Marek", "Szymon"]
FIRST_F = ["Anna", "Maria", "Katarzyna", "Małgorzata", "Agnieszka", "Barbara", "Ewa",
           "Magdalena", "Joanna", "Aleksandra", "Monika", "Zofia", "Natalia", "Karolina",
           "Julia", "Paulina", "Marta", "Dorota", "Beata", "Alicja"]
LAST_BASE = [("Nowak", "Nowak"), ("Kowalski", "Kowalska"), ("Wiśniewski", "Wiśniewska"),
             ("Wójcik", "Wójcik"), ("Kowalczyk", "Kowalczyk"), ("Kamiński", "Kamińska"),
             ("Lewandowski", "Lewandowska"), ("Zieliński", "Zielińska"),
             ("Szymański", "Szymańska"), ("Woźniak", "Woźniak"), ("Dąbrowski", "Dąbrowska"),
             ("Kozłowski", "Kozłowska"), ("Jankowski", "Jankowska"), ("Mazur", "Mazur"),
             ("Kwiatkowski", "Kwiatkowska"), ("Krawczyk", "Krawczyk"), ("Piotrowski", "Piotrowska"),
             ("Grabowski", "Grabowska"), ("Nowakowski", "Nowakowska"), ("Pawłowski", "Pawłowska"),
             ("Michalski", "Michalska"), ("Król", "Król"), ("Wieczorek", "Wieczorek"),
             ("Jabłoński", "Jabłońska"), ("Wróbel", "Wróbel"), ("Majewski", "Majewska")]

# obiekty (mianownik, dopełniacz) — używane w tematach zgłoszeń i w KB
OBJECTS = [
    ("VPN", "VPN"), ("poczta Outlook", "poczty Outlook"), ("drukarka sieciowa", "drukarki sieciowej"),
    ("system ERP", "systemu ERP"), ("aplikacja CRM", "aplikacji CRM"), ("dysk sieciowy", "dysku sieciowego"),
    ("Microsoft Teams", "Microsoft Teams"), ("konto domenowe", "konta domenowego"),
    ("sieć WiFi", "sieci WiFi"), ("laptop służbowy", "laptopa służbowego"),
    ("telefon VoIP", "telefonu VoIP"), ("portal klienta", "portalu klienta"),
    ("faktury elektroniczne", "faktur elektronicznych"), ("system płatności", "systemu płatności"),
    ("aplikacja mobilna", "aplikacji mobilnej"), ("monitor", "monitora"),
    ("SharePoint", "SharePoint"), ("kopia zapasowa", "kopii zapasowej"),
]
SUBJECT_TEMPLATES = [
    "Nie działa {nom}", "Brak dostępu do {gen}", "Błąd podczas uruchamiania {gen}",
    "Bardzo wolne działanie {gen}", "Prośba o konfigurację {gen}", "Reset hasła do {gen}",
    "Awaria {gen}", "Komunikat o błędzie: {nom}", "Problem z logowaniem do {gen}",
    "Zgłoszenie dotyczące {gen}", "Pytanie dotyczące {gen}", "Nie mogę skonfigurować {gen}",
]
SUBJECT_SUFFIX = ["", "", "", " – pilne", " (piętro 2)", " – od rana", " po aktualizacji",
                  " w oddziale Kraków", " w oddziale Gdańsk", " – ponownie"]

CLIENT_SENTENCES = [
    "Dzień dobry, od dzisiejszego ranka mam problem opisany w temacie.",
    "Problem pojawia się po każdym ponownym uruchomieniu komputera.",
    "Wyświetla się komunikat o błędzie, którego nie rozumiem.",
    "Próbowałem już wylogować się i zalogować ponownie, ale nic to nie dało.",
    "Ten sam problem mają też osoby z mojego zespołu.",
    "Proszę o pilną pomoc, bo nie mogę kontynuować pracy.",
    "W załączeniu mógłbym przesłać zrzut ekranu, jeśli będzie potrzebny.",
    "Problem występuje tylko w sieci firmowej, z domu wszystko działa.",
    "Wczoraj wszystko działało poprawnie.",
    "Numer mojego stanowiska to {n}.",
]
CLIENT_FOLLOWUPS = [
    "Dziękuję, sprawdziłem i niestety problem nadal występuje.",
    "Po restarcie zadziałało, dziękuję za pomoc.",
    "Czy jest już jakaś informacja w tej sprawie?",
    "Przesyłam dodatkowe informacje: błąd pojawia się około godziny {h}:00.",
    "Potwierdzam, teraz wszystko działa poprawnie.",
]
AGENT_REPLIES = [
    "Dzień dobry, dziękujemy za zgłoszenie. Analizujemy problem.",
    "Proszę o ponowne uruchomienie komputera i informację, czy problem nadal występuje.",
    "Zresetowaliśmy ustawienia po naszej stronie. Proszę spróbować ponownie.",
    "Problem był związany z awarią serwera, który został już przywrócony.",
    "Proszę o przesłanie zrzutu ekranu z komunikatem błędu.",
    "Przekazaliśmy zgłoszenie do drugiej linii wsparcia.",
    "Uprawnienia zostały nadane, proszę wylogować się i zalogować ponownie.",
    "Zamykamy zgłoszenie. W razie dalszych problemów prosimy o odpowiedź na tę wiadomość.",
]
AGENT_NOTES = [
    "Sprawdzone w logach – błąd po stronie serwera aplikacyjnego.",
    "Klient ma nieaktualną wersję klienta VPN.",
    "Podobne zgłoszenia od kilku osób z tego samego oddziału.",
    "Do weryfikacji przez administratora sieci.",
    "Eskalowane do dostawcy oprogramowania.",
]

KB_CATEGORIES = [
    ("Konto i logowanie", "Hasła, konta domenowe, logowanie do systemów."),
    ("Poczta i komunikacja", "Outlook, Teams, telefony VoIP."),
    ("Sieć i VPN", "Połączenie z siecią firmową, WiFi, VPN."),
    ("Sprzęt", "Laptopy, monitory, drukarki."),
    ("Aplikacje biznesowe", "ERP, CRM, SharePoint, portal klienta."),
    ("Płatności i faktury", "Faktury elektroniczne, system płatności."),
    ("Bezpieczeństwo", "Kopie zapasowe, phishing, dobre praktyki."),
    ("Aplikacja mobilna", "Instalacja i konfiguracja aplikacji mobilnej."),
]
FAQ_TEMPLATES = [
    "Konfiguracja {gen} – krok po kroku", "Co zrobić, gdy nie działa {nom}?", "Jak uzyskać dostęp do {gen}?",
    "Jak zresetować hasło do {gen}?", "Dlaczego {nom} działa wolno?", "Jak zgłosić awarię {gen}?",
    "Jak zaktualizować ustawienia {gen}?", "Najczęstsze błędy {gen} i ich rozwiązania",
    "Wymagania techniczne {gen}", "Instrukcja pierwszego uruchomienia: {nom}",
    "Jak sprawdzić status {gen}?", "Jak zmienić ustawienia powiadomień {gen}?",
]


def ascii_fold(s):
    s = s.replace("ł", "l").replace("Ł", "L")
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def strip_html(s):
    return re.sub(r"<[^>]+>", " ", s).strip()


# --------------------------------------------------------------------------- #
#  Warstwa bazy danych
# --------------------------------------------------------------------------- #

class DB:
    def __init__(self, args):
        try:
            import pymysql
        except ImportError:
            sys.exit("Brak modułu pymysql: pip install pymysql")
        self.p = args.prefix
        self.conn = pymysql.connect(host=args.host, port=args.port, user=args.user,
                                    password=args.password, database=args.db,
                                    charset="utf8mb4", autocommit=False)
        self.cur = self.conn.cursor()
        self._cols = {}
        self._warned = set()
        self.counts = {}
        self.cur.execute("SET SESSION foreign_key_checks=0")
        self.cur.execute("SET SESSION unique_checks=0")

    def t(self, name):
        return f"`{self.p}{name}`"

    def query(self, sql, params=None):
        self.cur.execute(sql, params)
        return self.cur.fetchall()

    def execute(self, sql, params=None):
        return self.cur.execute(sql, params)

    def columns(self, table):
        if table not in self._cols:
            rows = self.query(
                "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s", (self.p + table,))
            self._cols[table] = {r[0] for r in rows}
        return self._cols[table]

    def table_exists(self, table):
        return bool(self.columns(table))

    def next_id(self, table, col):
        r = self.query(f"SELECT COALESCE(MAX(`{col}`), 0) FROM {self.t(table)}")
        return int(r[0][0]) + 1

    def insert(self, table, rows):
        if not rows:
            return
        cols_ok = self.columns(table)
        if not cols_ok:
            if table not in self._warned:
                print(f"  ! tabela {self.p}{table} nie istnieje – pomijam", file=sys.stderr)
                self._warned.add(table)
            return
        keys = [k for k in rows[0].keys() if k in cols_ok]
        dropped = set(rows[0].keys()) - set(keys)
        if dropped and table not in self._warned:
            print(f"  (i) {self.p}{table}: brak kolumn {sorted(dropped)} w tej wersji – pomijam je")
            self._warned.add(table)
        sql = (f"INSERT INTO {self.t(table)} (" + ",".join(f"`{k}`" for k in keys) +
               ") VALUES (" + ",".join(["%s"] * len(keys)) + ")")
        for i in range(0, len(rows), 1000):
            self.cur.executemany(sql, [tuple(r.get(k) for k in keys) for r in rows[i:i + 1000]])
        self.counts[table] = self.counts.get(table, 0) + len(rows)

    def commit(self):
        self.conn.commit()


class FakeDB(DB):
    """Do --dry-run: udaje bazę z domyślną instalacją osTicket."""

    def __init__(self, args):
        self.p = args.prefix
        self.counts = {}
        self._warned = set()

    def columns(self, table):
        return None  # None = akceptuj wszystkie kolumny

    def insert(self, table, rows):
        self.counts[table] = self.counts.get(table, 0) + len(rows)

    def table_exists(self, table):
        return True

    def next_id(self, table, col):
        return 1

    def commit(self):
        pass

    def execute(self, sql, params=None):
        return 0


def load_reference(db, dry):
    """Odczytuje działy, tematy, statusy, priorytety, formularze itp."""
    if dry:
        return dict(
            depts=[1, 2, 3], topics=[(1, 1), (2, 2), (10, 3), (11, 1)],
            open_status=[1], closed_status=[2, 3],
            priorities=[(1, "Low"), (2, "Normal"), (3, "High"), (4, "Emergency")],
            sla=1, role=1, ticket_form=2, user_form=1,
            ticket_fields={"subject": 20, "priority": 22}, events={"created": 1, "closed": 2},
            ticket_number_start=7000000,
        )
    t = db.t
    ref = {}
    dept_col = "id" if "id" in db.columns("department") else "dept_id"
    ref["depts"] = [r[0] for r in db.query(f"SELECT `{dept_col}` FROM {t('department')}")]
    ref["topics"] = [(r[0], r[1]) for r in db.query(f"SELECT topic_id, dept_id FROM {t('help_topic')}")]
    sts = db.query(f"SELECT id, state FROM {t('ticket_status')}")
    ref["open_status"] = [r[0] for r in sts if r[1] == "open"]
    ref["closed_status"] = [r[0] for r in sts if r[1] == "closed"]
    ref["priorities"] = [(r[0], r[1]) for r in
                         db.query(f"SELECT priority_id, priority_desc FROM {t('ticket_priority')}")]
    sla = db.query(f"SELECT id FROM {t('sla')} ORDER BY id LIMIT 1")
    ref["sla"] = sla[0][0] if sla else 0
    role = db.query(f"SELECT id FROM {t('role')} ORDER BY id LIMIT 1")
    ref["role"] = role[0][0] if role else 1
    tf = db.query(f"SELECT id FROM {t('form')} WHERE type='T' ORDER BY id LIMIT 1")
    uf = db.query(f"SELECT id FROM {t('form')} WHERE type='U' ORDER BY id LIMIT 1")
    ref["ticket_form"] = tf[0][0] if tf else None
    ref["user_form"] = uf[0][0] if uf else None
    ref["ticket_fields"] = {}
    if ref["ticket_form"]:
        for fid, name in db.query(f"SELECT id, name FROM {t('form_field')} WHERE form_id=%s",
                                  (ref["ticket_form"],)):
            ref["ticket_fields"][name] = fid
    ref["events"] = {}
    if db.table_exists("event"):
        ref["events"] = {r[1]: r[0] for r in db.query(f"SELECT id, name FROM {t('event')}")}
    mx = db.query(f"SELECT COALESCE(MAX(CAST(number AS UNSIGNED)),0) FROM {t('ticket')}")
    ref["ticket_number_start"] = max(int(mx[0][0]) + 1, 7000000)

    if not ref["depts"] or not ref["open_status"] or not ref["closed_status"] or not ref["priorities"]:
        sys.exit("Nie znaleziono działów/statusów/priorytetów – czy to na pewno baza osTicket "
                 f"i prefiks '{db.p}' jest poprawny?")
    if not ref["topics"]:
        ref["topics"] = [(0, d) for d in ref["depts"]]
    return ref


# --------------------------------------------------------------------------- #
#  Generowanie danych
# --------------------------------------------------------------------------- #

def password_hash(args):
    if args.passwd_hash:
        return args.passwd_hash
    try:
        import bcrypt
    except ImportError:
        sys.exit("Brak modułu bcrypt (pip install bcrypt) – albo podaj gotowy hash przez "
                 "--passwd-hash (skopiuj kolumnę passwd konta z ustawionym hasłem).")
    h = bcrypt.hashpw(args.test_password.encode(), bcrypt.gensalt(rounds=8)).decode()
    # osTicket (phpass) sprawdza hasło przez crypt(); PHP rozumie prefiks $2y$
    return "$2y$" + h[4:]


def random_name(rnd):
    if rnd.random() < 0.5:
        first, last = rnd.choice(FIRST_M), rnd.choice(LAST_BASE)[0]
    else:
        first, last = rnd.choice(FIRST_F), rnd.choice(LAST_BASE)[1]
    return first, last


def rand_dt(rnd, now, days):
    d = now - timedelta(days=rnd.random() * days)
    # większość zgłoszeń w godzinach pracy
    if rnd.random() < 0.85:
        d = d.replace(hour=rnd.randint(7, 17), minute=rnd.randint(0, 59), second=rnd.randint(0, 59))
    return min(d, now - timedelta(minutes=5))


def seed_clients(db, args, rnd, now, phash, ref):
    print(f"-> Klienci: {args.clients}")
    uid = db.next_id("user", "id")
    eid = db.next_id("user_email", "id")
    aid = db.next_id("user_account", "id")
    feid = db.next_id("form_entry", "id")
    users, emails, accounts, fentries, search = [], [], [], [], []
    clients = []
    for i in range(args.clients):
        first, last = random_name(rnd)
        name = f"{first} {last}"
        email = f"{ascii_fold(first).lower()}.{ascii_fold(last).lower()}.{i + 1}@{EMAIL_DOMAIN}"
        created = now - timedelta(days=args.days + rnd.random() * 365)
        users.append(dict(id=uid, org_id=0, default_email_id=eid, status=0, name=name,
                          created=created, updated=created))
        emails.append(dict(id=eid, user_id=uid, flags=0, address=email))
        accounts.append(dict(id=aid, user_id=uid, status=1, timezone="Europe/Warsaw",
                             lang=None, username=None, passwd=phash, backend=None,
                             extra=None, registered=created))
        if ref["user_form"]:
            fentries.append(dict(id=feid, form_id=ref["user_form"], object_id=uid,
                                 object_type="U", sort=1, extra=None, created=created,
                                 updated=created))
            feid += 1
        search.append(dict(object_type="U", object_id=uid, title=name, content=email))
        clients.append(dict(user_id=uid, email_id=eid, email=email, name=name, tickets=0))
        uid += 1; eid += 1; aid += 1
    for tbl, rows in (("user", users), ("user_email", emails), ("user_account", accounts),
                      ("form_entry", fentries), ("_search", search)):
        db.insert(tbl, rows)
    db.commit()
    return clients


def seed_agents(db, args, rnd, now, phash, ref):
    print(f"-> Agenci: {args.agents}")
    sid = db.next_id("staff", "staff_id")
    perms = json.dumps({"user.create": 1, "user.edit": 1, "user.delete": 1, "user.manage": 1,
                        "user.dir": 1, "org.create": 1, "org.edit": 1, "org.delete": 1,
                        "faq.manage": 1, "visibility.agents": 1, "visibility.departments": 1})
    staff, access, agents = [], [], []
    for i in range(args.agents):
        first, last = random_name(rnd)
        username = f"{AGENT_PREFIX}{i + 1:02d}"
        dept = ref["depts"][i % len(ref["depts"])]
        staff.append(dict(staff_id=sid, dept_id=dept, role_id=ref["role"], username=username,
                          firstname=first, lastname=last, passwd=phash, backend=None,
                          email=f"{username}@{EMAIL_DOMAIN}", phone="", phone_ext="", mobile="",
                          signature="", lang=None, timezone="Europe/Warsaw", locale=None,
                          notes=MARKER, isactive=1, isadmin=0, isvisible=1, onvacation=0,
                          assigned_only=0, show_assigned_tickets=0, change_passwd=0,
                          max_page_size=0, auto_refresh_rate=0, default_signature_type="none",
                          default_paper_size="A4", extra=None, permissions=perms,
                          created=now - timedelta(days=args.days + 30), lastlogin=None,
                          passwdreset=None, updated=now))
        for d in ref["depts"]:
            if d != dept:
                access.append(dict(staff_id=sid, dept_id=d, role_id=ref["role"], flags=1))
        agents.append(dict(staff_id=sid, username=username, email=f"{username}@{EMAIL_DOMAIN}",
                           name=f"{first} {last}", dept=dept))
        sid += 1
    db.insert("staff", staff)
    db.insert("staff_dept_access", access)
    db.commit()
    return agents


def seed_kb(db, args, rnd, now):
    print(f"-> Baza wiedzy: {len(KB_CATEGORIES)} kategorii, {args.faqs} artykułów")
    cid = db.next_id("faq_category", "category_id")
    fid = db.next_id("faq", "faq_id")
    cats, faqs, search, terms = [], [], [], set()
    cat_ids = []
    for name, desc in KB_CATEGORIES:
        cats.append(dict(category_id=cid, category_pid=None, ispublic=1, name=name,
                         description=f"<p>{desc}</p>", notes=MARKER, created=now, updated=now))
        cat_ids.append(cid)
        cid += 1
    combos = [(tpl, obj) for tpl in FAQ_TEMPLATES for obj in OBJECTS]
    rnd.shuffle(combos)
    for k in range(args.faqs):
        tpl, (nom, gen) = combos[k % len(combos)]
        q = tpl.format(nom=nom, gen=gen, acc=nom)
        if k >= len(combos):
            q += f" (wariant {k // len(combos) + 1})"
        answer = ("<p>" + " ".join(rnd.sample(AGENT_REPLIES, 3)) + "</p>"
                  f"<p>Jeśli problem z: {nom} nadal występuje, utwórz zgłoszenie w portalu.</p>")
        keywords = f"{nom}, {ascii_fold(nom).lower()}, pomoc, instrukcja"
        faqs.append(dict(faq_id=fid, category_id=rnd.choice(cat_ids), ispublished=1, question=q,
                         answer=answer, keywords=keywords, notes=MARKER, created=now, updated=now))
        search.append(dict(object_type="K", object_id=fid, title=q,
                           content=strip_html(answer) + " " + keywords))
        terms.add(nom.split()[-1])
        fid += 1
    db.insert("faq_category", cats)
    db.insert("faq", faqs)
    db.insert("_search", search)
    db.commit()
    return sorted(terms)


def seed_tickets(db, args, rnd, now, ref, clients, agents, out_dir):
    print(f"-> Zgłoszenia: {args.tickets} (otwarte ok. {args.open_ratio:.0%})")
    ids = dict(ticket=db.next_id("ticket", "ticket_id"), thread=db.next_id("thread", "id"),
               entry=db.next_id("thread_entry", "id"), event=db.next_id("thread_event", "id"),
               fentry=db.next_id("form_entry", "id"))
    number = ref["ticket_number_start"]

    # rozkład "kto zgłasza": część klientów zgłasza dużo, większość mało
    weights = [min(rnd.paretovariate(1.2), 25.0) for _ in clients]
    cum, s = [], 0.0
    for w in weights:
        s += w
        cum.append(s)
    owners = rnd.choices(clients, cum_weights=cum, k=args.tickets)

    ev_created = ref["events"].get("created", 1)
    ev_closed = ref["events"].get("closed", 2)
    f_subject = ref["ticket_fields"].get("subject")
    f_priority = ref["ticket_fields"].get("priority")
    has_cdata = db.table_exists("ticket__cdata")

    tf = open(os.path.join(out_dir, "tickets.csv"), "w", newline="", encoding="utf-8")
    tw = csv.writer(tf)
    tw.writerow(["ticket_id", "number", "client_email", "state", "staff_username", "subject"])
    agent_by_id = {a["staff_id"]: a for a in agents}

    buf = {k: [] for k in ("ticket", "thread", "thread_entry", "thread_event", "form_entry",
                           "form_entry_values", "ticket__cdata", "_search")}
    t0 = time.time()

    def flush():
        for tbl in ("ticket", "thread", "thread_entry", "thread_event", "form_entry",
                    "form_entry_values", "ticket__cdata", "_search"):
            if tbl == "ticket__cdata" and not has_cdata:
                buf[tbl].clear()
                continue
            db.insert(tbl, buf[tbl])
            buf[tbl].clear()
        db.commit()

    for n, client in enumerate(owners, 1):
        tid, thid = ids["ticket"], ids["thread"]
        created = rand_dt(rnd, now, args.days)
        age_days = (now - created).days
        # świeże zgłoszenia częściej są otwarte
        p_open = args.open_ratio * (3.5 if age_days < 30 else 0.6)
        is_open = rnd.random() < min(p_open, 0.95)
        topic_id, topic_dept = rnd.choice(ref["topics"])
        dept = topic_dept or rnd.choice(ref["depts"])
        prio_id, prio_desc = rnd.choices(ref["priorities"],
                                         weights=[3, 10, 4, 1][:len(ref["priorities"])] +
                                         [1] * max(0, len(ref["priorities"]) - 4))[0]
        agent = rnd.choice(agents) if (not is_open or rnd.random() < 0.7) else None
        nom, gen = rnd.choice(OBJECTS)
        subject = rnd.choice(SUBJECT_TEMPLATES).format(nom=nom, gen=gen) + rnd.choice(SUBJECT_SUFFIX)

        # --- historia (wątek) ---
        entries = []
        t = created
        body = " ".join(s.format(n=rnd.randint(100, 999), h=rnd.randint(8, 16))
                        for s in rnd.sample(CLIENT_SENTENCES, rnd.randint(2, 4)))
        entries.append(("M", t, body, subject))
        n_more = rnd.randint(1, 7) if not is_open else rnd.randint(0, 3)
        last_by_staff = False
        for k in range(n_more):
            t = t + timedelta(minutes=rnd.randint(10, 60 * 30))
            if t >= now:
                break
            if agent and (k % 2 == 0):
                if rnd.random() < 0.25:
                    entries.append(("N", t, rnd.choice(AGENT_NOTES), "Notatka wewnętrzna"))
                else:
                    entries.append(("R", t, rnd.choice(AGENT_REPLIES), None))
                    last_by_staff = True
            else:
                entries.append(("M", t, rnd.choice(CLIENT_FOLLOWUPS).format(h=rnd.randint(8, 16)), None))
                last_by_staff = False
        last_t = entries[-1][1]
        closed_at = None
        if not is_open:
            closed_at = min(last_t + timedelta(minutes=rnd.randint(5, 600)), now)
            if agent:
                entries.append(("R", closed_at, AGENT_REPLIES[-1], None))
                last_by_staff = True
        lastupdate = closed_at or last_t

        status = rnd.choice(ref["open_status"] if is_open else ref["closed_status"])
        buf["ticket"].append(dict(
            ticket_id=tid, ticket_pid=None, number=str(number), user_id=client["user_id"],
            user_email_id=0, status_id=status, dept_id=dept, sla_id=ref["sla"], topic_id=topic_id,
            staff_id=agent["staff_id"] if agent else 0, team_id=0, email_id=0, lock_id=0,
            flags=0, sort=0, ip_address=f"10.{rnd.randint(0, 255)}.{rnd.randint(0, 255)}.{rnd.randint(1, 254)}",
            source="Web", source_extra=None, isoverdue=0, isanswered=1 if last_by_staff else 0,
            duedate=None, est_duedate=created + timedelta(hours=48), reopened=None,
            closed=closed_at, lastupdate=lastupdate, created=created, updated=lastupdate))

        last_msg = max(e[1] for e in entries if e[0] == "M")
        resp = [e[1] for e in entries if e[0] == "R"]
        buf["thread"].append(dict(id=thid, object_id=tid, object_type="T", extra=None,
                                  lastresponse=max(resp) if resp else None,
                                  lastmessage=last_msg, created=created))
        for j, (typ, when, text, title) in enumerate(entries):
            staff = agent if typ in ("R", "N") else None
            poster = staff["name"] if staff else client["name"]
            html = f"<p>{text}</p>"
            buf["thread_entry"].append(dict(
                id=ids["entry"], pid=0, thread_id=thid,
                staff_id=staff["staff_id"] if staff else 0,
                user_id=0 if staff else client["user_id"], type=typ, flags=1 if j == 0 else 0,
                poster=poster, editor=None, editor_type=None, source="Web", title=title,
                body=html, format="html", ip_address="", extra=None, recipients=None,
                created=when, updated=when))
            buf["_search"].append(dict(object_type="H", object_id=ids["entry"],
                                       title=title or "", content=text))
            ids["entry"] += 1

        # zdarzenia (created / closed)
        buf["thread_event"].append(dict(
            id=ids["event"], thread_id=thid, thread_type="T", event_id=ev_created, state="created",
            staff_id=0, team_id=0, dept_id=dept, topic_id=topic_id, data=None,
            username=client["name"], uid=client["user_id"], uid_type="U", annulled=0, timestamp=created))
        ids["event"] += 1
        if closed_at:
            buf["thread_event"].append(dict(
                id=ids["event"], thread_id=thid, thread_type="T", event_id=ev_closed, state="closed",
                staff_id=agent["staff_id"] if agent else 0, team_id=0, dept_id=dept,
                topic_id=topic_id, data=None,
                username=agent["username"] if agent else "SYSTEM",
                uid=agent["staff_id"] if agent else 0, uid_type="S", annulled=0, timestamp=closed_at))
            ids["event"] += 1

        # dane formularza zgłoszenia (temat, priorytet)
        if ref["ticket_form"]:
            buf["form_entry"].append(dict(id=ids["fentry"], form_id=ref["ticket_form"], object_id=tid,
                                          object_type="T", sort=0, extra=None,
                                          created=created, updated=created))
            if f_subject:
                buf["form_entry_values"].append(dict(entry_id=ids["fentry"], field_id=f_subject,
                                                     value=subject, value_id=None))
            if f_priority:
                buf["form_entry_values"].append(dict(entry_id=ids["fentry"], field_id=f_priority,
                                                     value=prio_desc, value_id=prio_id))
            ids["fentry"] += 1
        buf["ticket__cdata"].append(dict(ticket_id=tid, subject=subject, priority=str(prio_id)))
        buf["_search"].append(dict(object_type="T", object_id=tid,
                                   title=f"{number} {subject}", content=""))

        client["tickets"] += 1
        tw.writerow([tid, number, client["email"], "open" if is_open else "closed",
                     agent["username"] if agent else "", subject])
        ids["ticket"] += 1
        ids["thread"] += 1
        number += 1

        if n % args.batch == 0:
            flush()
        if n % (args.batch * 10) == 0:
            rate = n / (time.time() - t0)
            print(f"   {n}/{args.tickets}  ({rate:.0f} zgł./s)")
    flush()
    tf.close()


def write_csvs(out_dir, args, clients, agents, kb_terms):
    with open(os.path.join(out_dir, "clients.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["email", "password", "user_id", "name", "ticket_count"])
        for c in sorted(clients, key=lambda c: -c["tickets"]):
            w.writerow([c["email"], args.test_password, c["user_id"], c["name"], c["tickets"]])
    with open(os.path.join(out_dir, "agents.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["username", "password", "staff_id", "email", "dept_id"])
        for a in agents:
            w.writerow([a["username"], args.test_password, a["staff_id"], a["email"], a["dept"]])
    with open(os.path.join(out_dir, "search_terms.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["term", "kind"])
        for t in kb_terms:
            w.writerow([t, "kb"])
        for nom, _ in OBJECTS:
            w.writerow([nom.split()[-1], "ticket"])
        for t in ("awaria", "hasła", "logowaniem", "pilne", "Kraków"):
            w.writerow([t, "ticket"])


# --------------------------------------------------------------------------- #
#  Usuwanie danych testowych
# --------------------------------------------------------------------------- #

def purge(db):
    t = db.t
    print("-> Usuwam dane testowe…")
    stmts = [
        f"CREATE TEMPORARY TABLE lt_u AS SELECT user_id AS id FROM {t('user_email')} WHERE address LIKE '%%@{EMAIL_DOMAIN}'",
        f"CREATE TEMPORARY TABLE lt_t AS SELECT ticket_id AS id FROM {t('ticket')} WHERE user_id IN (SELECT id FROM lt_u)",
        f"CREATE TEMPORARY TABLE lt_th AS SELECT id FROM {t('thread')} WHERE object_type='T' AND object_id IN (SELECT id FROM lt_t)",
        f"CREATE TEMPORARY TABLE lt_e AS SELECT id FROM {t('thread_entry')} WHERE thread_id IN (SELECT id FROM lt_th)",
        f"CREATE TEMPORARY TABLE lt_fe AS SELECT id FROM {t('form_entry')} WHERE (object_type='T' AND object_id IN (SELECT id FROM lt_t)) OR (object_type='U' AND object_id IN (SELECT id FROM lt_u))",
        f"DELETE FROM {t('_search')} WHERE object_type='H' AND object_id IN (SELECT id FROM lt_e)",
        f"DELETE FROM {t('_search')} WHERE object_type='T' AND object_id IN (SELECT id FROM lt_t)",
        f"DELETE FROM {t('_search')} WHERE object_type='U' AND object_id IN (SELECT id FROM lt_u)",
        f"DELETE FROM {t('_search')} WHERE object_type='K' AND object_id IN (SELECT faq_id FROM {t('faq')} WHERE notes='{MARKER}')",
        f"DELETE FROM {t('thread_entry')} WHERE id IN (SELECT id FROM lt_e)",
        f"DELETE FROM {t('thread_event')} WHERE thread_id IN (SELECT id FROM lt_th)",
        f"DELETE FROM {t('thread')} WHERE id IN (SELECT id FROM lt_th)",
        f"DELETE FROM {t('form_entry_values')} WHERE entry_id IN (SELECT id FROM lt_fe)",
        f"DELETE FROM {t('form_entry')} WHERE id IN (SELECT id FROM lt_fe)",
        f"DELETE FROM {t('ticket__cdata')} WHERE ticket_id IN (SELECT id FROM lt_t)",
        f"DELETE FROM {t('ticket')} WHERE ticket_id IN (SELECT id FROM lt_t)",
        f"DELETE FROM {t('user_account')} WHERE user_id IN (SELECT id FROM lt_u)",
        f"DELETE FROM {t('user_email')} WHERE user_id IN (SELECT id FROM lt_u)",
        f"DELETE FROM {t('user')} WHERE id IN (SELECT id FROM lt_u)",
        f"DELETE FROM {t('staff_dept_access')} WHERE staff_id IN (SELECT staff_id FROM {t('staff')} WHERE username LIKE '{AGENT_PREFIX}%%')",
        f"DELETE FROM {t('staff')} WHERE username LIKE '{AGENT_PREFIX}%%'",
        f"DELETE FROM {t('faq')} WHERE notes='{MARKER}'",
        f"DELETE FROM {t('faq_category')} WHERE notes='{MARKER}'",
    ]
    for s in stmts:
        tbl = re.search(r"(?:FROM|TABLE) (`[^`]+`|\w+)", s).group(1)
        if "ticket__cdata" in s and not db.table_exists("ticket__cdata"):
            continue
        n = db.execute(s.replace("%%", "%"))
        if s.startswith("DELETE"):
            print(f"   {tbl}: {n}")
    db.commit()
    print("Gotowe.")


# --------------------------------------------------------------------------- #

def main():
    ap = argparse.ArgumentParser(description="Seeder danych testowych osTicket")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=3306)
    ap.add_argument("--user", default="osticket")
    ap.add_argument("--password", default=os.environ.get("OST_DB_PASS", ""),
                    help="hasło do MySQL (lub zmienna OST_DB_PASS)")
    ap.add_argument("--db", default="osticket")
    ap.add_argument("--prefix", default="ost_", help="TABLE_PREFIX z include/ost-config.php")
    ap.add_argument("--clients", type=int, default=10000)
    ap.add_argument("--agents", type=int, default=50)
    ap.add_argument("--tickets", type=int, default=50000)
    ap.add_argument("--faqs", type=int, default=200)
    ap.add_argument("--days", type=int, default=365, help="z ilu dni wstecz generować historię")
    ap.add_argument("--open-ratio", type=float, default=0.12)
    ap.add_argument("--test-password", default="LoadTest123!",
                    help="wspólne hasło wszystkich kont testowych")
    ap.add_argument("--passwd-hash", help="gotowy hash bcrypt zamiast liczenia go (bez pakietu bcrypt)")
    ap.add_argument("--batch", type=int, default=1000, help="co ile zgłoszeń robić commit")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", default="loadtest-data")
    ap.add_argument("--skip", default="", help="np. 'kb' albo 'agents,kb' – pomija sekcje")
    ap.add_argument("--dry-run", action="store_true", help="bez bazy: tylko generuje dane i CSV")
    ap.add_argument("--purge", action="store_true", help="usuwa wcześniej zaseedowane dane")
    ap.add_argument("--yes", action="store_true", help="nie pytaj o potwierdzenie")
    args = ap.parse_args()

    if args.purge:
        if not args.yes and input(f"Usunąć dane testowe z bazy {args.db}? [t/N] ").lower() != "t":
            return
        purge(DB(args))
        return

    rnd = random.Random(args.seed)
    now = datetime.now().replace(microsecond=0)
    os.makedirs(args.out, exist_ok=True)
    skip = set(filter(None, args.skip.split(",")))

    db = FakeDB(args) if args.dry_run else DB(args)
    if not args.dry_run:
        existing = db.query(f"SELECT COUNT(*) FROM {db.t('user_email')} WHERE address LIKE %s",
                            (f"%@{EMAIL_DOMAIN}",))[0][0]
        if existing:
            sys.exit(f"W bazie jest już {existing} kont testowych. Najpierw uruchom z --purge.")
        if not args.yes and input(f"Seedować bazę {args.db} na {args.host}? "
                                  "Zrób wcześniej kopię (mysqldump). [t/N] ").lower() != "t":
            return
    phash = "$2y$08$dryrun" if args.dry_run and not args.passwd_hash else password_hash(args)

    t0 = time.time()
    ref = load_reference(db, args.dry_run)
    clients = seed_clients(db, args, rnd, now, phash, ref)
    agents = seed_agents(db, args, rnd, now, phash, ref) if "agents" not in skip else []
    if not agents:
        sys.exit("Do generowania zgłoszeń potrzebni są agenci.")
    kb_terms = seed_kb(db, args, rnd, now) if "kb" not in skip else []
    if "tickets" not in skip:
        seed_tickets(db, args, rnd, now, ref, clients, agents, args.out)
    write_csvs(args.out, args, clients, agents, kb_terms)

    print(f"\nGotowe w {time.time() - t0:.0f} s. Wstawione wiersze:")
    for tbl, n in sorted(db.counts.items()):
        print(f"   {args.prefix}{tbl:<22} {n:>9}")
    print(f"Pliki CSV dla testów: {os.path.abspath(args.out)}/")


if __name__ == "__main__":
    main()
