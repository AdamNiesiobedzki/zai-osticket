#!/usr/bin/env python3
"""Tabela: liczba aktywnych wątków -> przepustowość, p90, błędy (okna 30 s, wg czasu zakończenia próbki).
Użycie: ramp_analyze.py results.jtl [okno_s] [prefiks_grupy, np. Pracownicy]"""
import csv, sys, collections
rows = [r for r in csv.DictReader(open(sys.argv[1], encoding="utf-8")) if r.get("success") is not None]
t_all = min(int(r["timeStamp"]) for r in rows)
if len(sys.argv) > 3:
    rows = [r for r in rows if r["threadName"].startswith(sys.argv[3])]
win = int(sys.argv[2]) if len(sys.argv) > 2 else 30
t0 = t_all
b = collections.defaultdict(list)
for r in rows:
    b[(int(r["timeStamp"]) + int(r["elapsed"]) - t0) // (win * 1000)].append(r)
print(f"{'od s':>5} {'wątki':>6} {'tx/s':>6} {'ok tx/s':>7} {'błędy%':>7} {'p50':>7} {'p90':>7}  T01 p90")
for k in sorted(b):
    rs = b[k]
    el = sorted(int(r["elapsed"]) for r in rs)
    ok = sum(r["success"] == "true" for r in rs)
    t01 = sorted(int(r["elapsed"]) for r in rs if r["label"].startswith("T01"))
    p = lambda a, q: a[min(len(a) - 1, int(len(a) * q))] if a else 0
    print(f"{k*win:5d} {max(int(r['allThreads']) for r in rs):6d} {len(rs)/win:6.1f} {ok/win:7.1f} "
          f"{100*(len(rs)-ok)/len(rs):6.1f}% {p(el,.5):6d}ms {p(el,.9):6d}ms  {p(t01,.9)}ms")
