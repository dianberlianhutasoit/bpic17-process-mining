"""Angka acuan UAS BPIC 2012 (soal A1-A7, B, C), dihitung terpisah dari aplikasi.

Pemakaian (dari folder proyek):
    .venv/Scripts/python.exe scripts/uas_reference_bpic2012.py data/BPI_Challenge_2012.xes.gz hasil_acuan [detik_timeout_soundness]

Hasil: hasil_acuan/uas_reference.json. Ringkasannya ada di docs/uas_reference_bpic2012.md.
Skrip ini sengaja tidak memakai modul src/ agar bisa jadi pembanding hasil aplikasi.

Membaca XES langsung (xml iterparse) agar zona waktu asli tiap event diambil dari
teks timestamp. Urutan event per case: waktu (UTC), seri mengikuti urutan file.
Bagian B dan C memakai PM4Py dengan parameter default.
"""

import gzip
import json
import multiprocessing as mp
import sys
import time
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path

import pandas as pd

warnings.simplefilter("ignore")
SRC = Path(sys.argv[1])
OUT = Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
SOUND_TIMEOUT = float(sys.argv[3]) if len(sys.argv) > 3 else 120.0
CID, ACT, TS, LC, RES = "case:concept:name", "concept:name", "time:timestamp", "lifecycle:transition", "org:resource"


def parse(path: Path) -> pd.DataFrame:
    """Parser sederhana: atribut trace = anak langsung <trace>, atribut event = anak <event>."""
    tree_rows = []
    pos = 0
    with gzip.open(path, "rb") as fh:
        context = ET.iterparse(fh, events=("end",))
        for _, el in context:
            if el.tag.split("}")[-1] != "trace":
                continue
            case_attrs = {}
            events = []
            for child in el:
                ctag = child.tag.split("}")[-1]
                if ctag == "event":
                    events.append({c.get("key"): c.get("value") for c in child})
                else:
                    case_attrs[child.get("key")] = child.get("value")
            cid = case_attrs.get("concept:name")
            for e in events:
                row = {CID: cid, **{"case:" + k: v for k, v in case_attrs.items() if k != "concept:name"}, **e, "_pos": pos}
                pos += 1
                tree_rows.append(row)
            el.clear()
    df = pd.DataFrame(tree_rows)
    df["ts_raw"] = df[TS]
    df[TS] = pd.to_datetime(df["ts_raw"], utc=True, format="ISO8601")
    df["local_date"] = df["ts_raw"].str.slice(0, 10)  # tanggal dalam zona waktu asli
    df = df.sort_values([CID, TS, "_pos"], kind="mergesort").reset_index(drop=True)
    return df


def variants(df: pd.DataFrame) -> pd.Series:
    return df.groupby(CID, sort=False)[ACT].agg(tuple)


def stats(df: pd.DataFrame) -> dict:
    return {
        "cases": int(df[CID].nunique()),
        "events": int(len(df)),
        "activities": int(df[ACT].nunique()),
        "variants": int(variants(df).nunique()) if len(df) else 0,
    }


def cases_with(df: pd.DataFrame, act: str) -> set:
    return set(df.loc[df[ACT] == act, CID])


def keep_cases(df: pd.DataFrame, ids) -> pd.DataFrame:
    return df[df[CID].isin(set(ids))]


def pct(part: int, whole: int) -> float:
    return round(100.0 * part / whole, 4) if whole else 0.0


def soundness_child(conn, net, im, fm):
    import pm4py
    try:
        res = pm4py.check_soundness(net, im, fm)
        conn.send(("ok", bool(res[0]) if isinstance(res, tuple) else bool(res), ""))
    except Exception as exc:  # noqa
        conn.send(("err", None, f"{type(exc).__name__}: {exc}"))


def soundness(net, im, fm):
    a, b = mp.Pipe(duplex=False)
    p = mp.Process(target=soundness_child, args=(b, net, im, fm), daemon=True)
    p.start()
    if not a.poll(SOUND_TIMEOUT):
        p.terminate(); p.join()
        return {"sound": None, "note": f"timeout {SOUND_TIMEOUT:g} detik"}
    status, val, note = a.recv(); p.join()
    return {"sound": val, "note": note}


def net_structure(net):
    silent = [t for t in net.transitions if t.label is None]
    return {"places": len(net.places), "transitions": len(net.transitions),
            "visible": len(net.transitions) - len(silent), "silent": len(silent), "arcs": len(net.arcs)}


def relation(net, labels):
    """Pre/post place tiap transisi berlabel, untuk membaca sekuensial/paralel/pilihan."""
    out = {}
    names = {p: p.name for p in net.places}
    for t in net.transitions:
        if t.label in labels:
            out[t.label] = {
                "in": sorted(names[a.source] for a in t.in_arcs),
                "out": sorted(names[a.target] for a in t.out_arcs),
            }
    return out


def main():
    t0 = time.perf_counter()
    df = parse(SRC)
    R = {"original": stats(df), "parse_seconds": round(time.perf_counter() - t0, 1)}
    print("original", R["original"], flush=True)

    # A1 event-level: aktivitas berawalan A_
    a = df[df[ACT].str.startswith("A_")]
    R["A1"] = {**stats(a), "cancelled_cases": len(cases_with(a, "A_CANCELLED")),
               "cancelled_events": int((a[ACT] == "A_CANCELLED").sum()),
               "activities_list": sorted(a[ACT].unique())}
    print("A1", R["A1"], flush=True)

    # A2 event-level: lifecycle COMPLETE
    c = df[df[LC].str.upper() == "COMPLETE"]
    gone = sorted(set(df[ACT]) - set(c[ACT]))
    R["A2"] = {**stats(c), "activities_gone": gone,
               "lifecycles_of_gone": {g: sorted(df.loc[df[ACT] == g, LC].unique()) for g in gone}}
    print("A2", R["A2"], flush=True)

    # A3 atribut case AMOUNT_REQ 10000..20000 inklusif
    amount = pd.to_numeric(df["case:AMOUNT_REQ"], errors="coerce")
    g3 = df[(amount >= 10000) & (amount <= 20000)]
    n3 = g3[CID].nunique(); ap3 = len(cases_with(g3, "A_APPROVED"))
    R["A3"] = {**stats(g3), "approved_cases": ap3, "approved_pct_of_group": pct(ap3, n3),
               "approved_pct_of_original": pct(ap3, R["original"]["cases"]),
               "amount_non_numeric": int(amount.isna().sum())}
    print("A3", R["A3"], flush=True)

    # A4 case berisi A_APPROVED, trace utuh; tanpa O_ACCEPTED
    g4 = keep_cases(df, cases_with(df, "A_APPROVED"))
    without = sorted(set(g4[CID]) - cases_with(g4, "O_ACCEPTED"), key=lambda s: (len(s), s))
    R["A4"] = {**stats(g4), "without_O_ACCEPTED": len(without), "case_ids": without}
    print("A4", {k: v for k, v in R["A4"].items() if k != "case_ids"}, without[:20], flush=True)

    # A5 pada sublog A: start A_SUBMITTED, end A_DECLINED; berisi A_PREACCEPTED
    first = a.groupby(CID, sort=False)[ACT].first(); last = a.groupby(CID, sort=False)[ACT].last()
    ids5 = set(first[(first == "A_SUBMITTED")].index) & set(last[last == "A_DECLINED"].index)
    g5 = keep_cases(a, ids5)
    R["A5"] = {**stats(g5), "with_A_PREACCEPTED": len(cases_with(g5, "A_PREACCEPTED"))}
    print("A5", R["A5"], flush=True)

    # A6 case dimulai November 2011 (zona waktu asli), trace utuh
    first_local = df.groupby(CID, sort=False)["local_date"].first()
    last_local = df.groupby(CID, sort=False)["local_date"].max()
    ids6 = set(first_local[first_local.str.startswith("2011-11")].index)
    g6 = keep_cases(df, ids6)
    after = [cid for cid in ids6 if last_local[cid] > "2011-11-30"]
    # pembanding UTC: seberapa beda bila zona waktu diabaikan
    first_utc = df.groupby(CID, sort=False)[TS].first()
    ids6_utc = set(first_utc[(first_utc >= pd.Timestamp("2011-11-01", tz="UTC")) & (first_utc < pd.Timestamp("2011-12-01", tz="UTC"))].index)
    R["A6"] = {**stats(g6), "with_event_after_november": len(after),
               "utc_cases_if_timezone_ignored": len(ids6_utc),
               "differs_from_utc": sorted(ids6 ^ ids6_utc)}
    print("A6", R["A6"], flush=True)

    # A7 lima variant terbanyak; % case berisi A_DECLINED
    var = variants(df)
    counts = var.value_counts()
    top = counts.head(5)
    tie = int(counts.iloc[5]) == int(counts.iloc[4]) if len(counts) > 5 else False
    ids7 = set(var[var.isin(set(top.index))].index)
    g7 = keep_cases(df, ids7)
    d7 = len(cases_with(g7, "A_DECLINED"))
    R["A7"] = {**stats(g7), "top5_counts": [int(x) for x in top.values],
               "top5_variants": [" > ".join(v) for v in top.index], "tie_at_rank5": tie,
               "rank6_count": int(counts.iloc[5]) if len(counts) > 5 else None,
               "declined_cases": d7, "declined_pct_of_result": pct(d7, len(ids7))}
    print("A7", {k: v for k, v in R["A7"].items() if k != "top5_variants"}, flush=True)

    # B dan C pada sublog A
    import pm4py
    log_a = a.drop(columns=["ts_raw", "local_date", "_pos"])
    log_a = log_a[[CID, ACT, TS, LC, RES]].copy()
    models = {}
    t = time.perf_counter(); models["alpha"] = pm4py.discover_petri_net_alpha(log_a)
    models["alpha_s"] = time.perf_counter() - t
    t = time.perf_counter(); models["heuristics"] = pm4py.discover_petri_net_heuristics(log_a)
    models["heuristics_s"] = time.perf_counter() - t
    t = time.perf_counter(); models["inductive"] = pm4py.discover_petri_net_inductive(log_a)
    models["inductive_s"] = time.perf_counter() - t
    labels = {"A_APPROVED", "A_REGISTERED", "A_ACTIVATED"}
    R["B"] = {}; R["C"] = {}
    for name in ("alpha", "heuristics", "inductive"):
        net, im, fm = models[name]
        R["B"][name] = {**net_structure(net), "discovery_s": round(models[name + "_s"], 3),
                        "im": [p.name for p in im], "fm": [p.name for p in fm],
                        "relation": relation(net, labels)}
        print("B", name, {k: v for k, v in R["B"][name].items() if k != "relation"}, flush=True)
        ev = {}
        t = time.perf_counter(); ev["soundness"] = soundness(net, im, fm); ev["soundness_s"] = round(time.perf_counter() - t, 1)
        for metric, fn in (
            ("fitness", lambda: pm4py.fitness_token_based_replay(log_a, net, im, fm)["log_fitness"]),
            ("precision", lambda: pm4py.precision_token_based_replay(log_a, net, im, fm)),
            ("generalization", lambda: pm4py.generalization_tbr(log_a, net, im, fm)),
            ("simplicity", lambda: pm4py.simplicity_petri_net(net, im, fm)),
        ):
            t = time.perf_counter()
            try:
                ev[metric] = round(float(fn()), 4)
            except Exception as exc:  # noqa
                ev[metric] = f"N/A: {type(exc).__name__}: {exc}"
            ev[metric + "_s"] = round(time.perf_counter() - t, 1)
        R["C"][name] = ev
        print("C", name, ev, flush=True)

    # Urutan relatif tiga aktivitas pada log (pembanding untuk analisis B)
    trip = a[a[ACT].isin(labels)].groupby(CID, sort=False)[ACT].agg(" > ".join).value_counts()
    R["B_log_orders"] = {k: int(v) for k, v in trip.head(10).items()}
    R["pm4py"] = pm4py.__version__
    (OUT / "uas_reference.json").write_text(json.dumps(R, indent=2, ensure_ascii=False), encoding="utf-8")
    print("total", round(time.perf_counter() - t0, 1), "s", flush=True)


if __name__ == "__main__":
    main()
