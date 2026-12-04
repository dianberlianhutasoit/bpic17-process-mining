"""Jalankan eksperimen Alpha dan Inductive pada satu file XES, simpan ke JSON.

Pemakaian (dari root repository):
    python -m src.run_discovery_eval "data/NAMA_FILE.xes.gz"
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from src.data_loader import load_xes
from src.discovery import SUPPORTED_ALGORITHMS, discover_model
from src.evaluation import DEFAULT_SOUNDNESS_TIMEOUT, evaluate_model


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("xes", help="path file .xes atau .xes.gz")
    parser.add_argument("--output", default="data/hasil_discovery_eval.json")
    parser.add_argument(
        "--soundness-timeout",
        type=float,
        default=DEFAULT_SOUNDNESS_TIMEOUT,
        help="batas detik soundness",
    )
    args = parser.parse_args()

    loaded = load_xes(args.xes)
    report = {
        "file": loaded.file_name,
        "case_count": loaded.total_cases,
        "event_count": loaded.total_events,
        "environment": loaded.environment,
        "models": [],
    }
    print(f"{loaded.file_name}: {loaded.total_cases} case, {loaded.total_events} event")

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    for algorithm in SUPPORTED_ALGORITHMS:
        print(f"\n== {algorithm} ==", flush=True)
        try:
            model = discover_model(loaded.dataframe, algorithm)
            entry = dict(model["metadata"])
            entry["places"] = len(model["net"].places)
            entry["transitions"] = len(model["net"].transitions)
            entry["arcs"] = len(model["net"].arcs)
            start = time.perf_counter()
            entry.update(evaluate_model(
                loaded.dataframe, model, soundness_timeout=args.soundness_timeout
            ))
            entry["evaluation_seconds"] = time.perf_counter() - start
        except Exception as exc:  # noqa: BLE001 - kendala eksperimen harus tercatat
            entry = {"algorithm": algorithm, "failed": f"{type(exc).__name__}: {exc}"}
        report["models"].append(entry)
        for key, value in entry.items():
            if key != "diagnostics":
                print(f"  {key}: {value}")
        # Simpan tiap selesai satu model agar hasil tidak hilang bila yang lain macet.
        output.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(f"\nHasil disimpan di {output}")


if __name__ == "__main__":
    main()
