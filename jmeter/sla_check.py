#!/usr/bin/env python3
"""
Porównuje wyniki JMetera (plik .jtl w CSV) z wymaganymi czasami odpowiedzi.

Funkcje rozpoznawane są po prefiksie etykiety transakcji (T01..T10).
Kryterium zaliczenia funkcji: percentyl (domyślnie 90.) <= wymagany czas
oraz odsetek błędów <= --max-error (domyślnie 1%).

Użycie:
  python3 sla_check.py results.jtl [--percentile 95] [--skip 300] [--max-error 1]
Kod wyjścia: 0 = wszystkie funkcje spełniają wymagania, 1 = nie.
"""
import argparse
import csv
import math
import sys
from collections import defaultdict

SLA_MS = {
    "T01": ("Logowanie", 3000),
    "T02": ("Utworzenie nowego zgłoszenia", 2000),
    "T03": ("Podgląd listy zgłoszeń klienta", 3000),
    "T04": ("Wyszukiwanie w bazie wiedzy", 2000),
    "T05": ("Zmiana statusu zgłoszenia", 2000),
    "T06": ("Wyszukiwanie zgłoszenia", 3000),
    "T07": ("Otwarcie historii zgłoszenia", 3000),
    "T08": ("Filtrowanie zgłoszeń", 3000),
    "T09": ("Otwieranie zakładek", 500),
    "T10": ("Nawigacja na profil użytkownika", 500),
}


def pct(values, p):
    if not values:
        return float("nan")
    s = sorted(values)
    k = max(0, math.ceil(p / 100 * len(s)) - 1)
    return s[k]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("jtl")
    ap.add_argument("--percentile", type=float, default=90)
    ap.add_argument("--skip", type=int, default=0,
                    help="pomiń pierwsze N sekund testu (rozbieg)")
    ap.add_argument("--max-error", type=float, default=1.0, help="dopuszczalny %% błędów")
    a = ap.parse_args()

    rows = defaultdict(list)
    start = None
    with open(a.jtl, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                ts, el = int(r["timeStamp"]), int(r["elapsed"])
            except (KeyError, ValueError):
                continue
            start = ts if start is None else min(start, ts)
            rows[r["label"]].append((ts, el, r["success"] == "true"))

    if start is None:
        sys.exit("Brak próbek w pliku " + a.jtl)
    cutoff = start + a.skip * 1000

    p = a.percentile
    hdr = f"{'Transakcja':45} {'Wymóg':>7} {'Próbek':>7} {'Błędy%':>7} {'Śr.':>7} {'p' + format(p, 'g'):>7} {'Max':>7}  Wynik"
    print(hdr)
    print("-" * len(hdr))
    failed = 0
    for label in sorted(rows):
        data = [x for x in rows[label] if x[0] >= cutoff]
        if not data:
            continue
        n = len(data)
        times = [x[1] for x in data]
        errs = sum(1 for x in data if not x[2])
        err_pct = 100 * errs / n
        sla = SLA_MS.get(label[:3])
        pv = pct(times, p)
        avg = sum(times) / n
        if sla:
            ok = pv <= sla[1] and err_pct <= a.max_error
            failed += not ok
            verdict = "OK" if ok else "NIE SPEŁNIA"
            req = f"{sla[1] / 1000:g}s"
        else:
            verdict, req = "(pomocnicze)", "-"
        print(f"{label[:45]:45} {req:>7} {n:>7} {err_pct:>6.2f}% {avg:>6.0f}ms {pv:>5.0f}ms {max(times):>5}ms  {verdict}")

    missing = [k for k in SLA_MS if not any(l.startswith(k) for l in rows)]
    if missing:
        print("\nUWAGA: brak próbek dla: " + ", ".join(f"{k} {SLA_MS[k][0]}" for k in missing))
        failed += len(missing)
    print(f"\nKryterium: p{p:g} <= wymagany czas i błędy <= {a.max_error:g}%  ->  "
          + ("WSZYSTKIE FUNKCJE SPEŁNIAJĄ WYMAGANIA" if not failed else f"{failed} pozycji nie spełnia"))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
