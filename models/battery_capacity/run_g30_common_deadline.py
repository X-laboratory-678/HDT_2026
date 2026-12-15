#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Re-evaluate G30 minimum capacity at the saved Goal13 terminal-matched baseline time.

This helper reads the previously saved Goal13 baseline and OCP source inputs; it does
not edit or overwrite any source or Goal13 result file. Each MILP is checkpointed by
goal19_capacity_experiments.solve_min_capacity.
"""
from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import importlib.util
import json
from pathlib import Path

import pandas as pd


HERE = Path(__file__).resolve().parent
MODULE_PATH = HERE / "goal19_capacity_experiments.py"
SPEC = importlib.util.spec_from_file_location("goal19_capacity_experiments", MODULE_PATH)
GOAL19 = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(GOAL19)

BASELINE_DIR = (
    GOAL19.BASE
    / "reviewer3_comment1_full35_capacity"
    / "results"
    / "terminal_matched_baseline"
)
RESULTS = pd.read_csv(BASELINE_DIR / "terminal_matched_baseline_results.csv", encoding="utf-8-sig")
DETAIL = pd.read_csv(BASELINE_DIR / "terminal_matched_charging_detail.csv", encoding="utf-8-sig")
row = RESULTS.loc[RESULTS["route_key"].astype(str).str.lower().eq("g30")]
if len(row) != 1:
    raise ValueError(f"Expected one saved G30 baseline row, found {len(row)}")
row = row.iloc[0]
route = GOAL19.route_file_for("g30连霍高速")
charge_rows = DETAIL.loc[
    DETAIL["route_file"].astype(str).str.lower().str.contains(r"g\s*30")
    & (DETAIL["charge_kWh"].astype(float) > 1e-6)
]
baseline_sites = sorted(set(float(x) for x in charge_rows["km_marker"]))
deadline = float(row["baseline_transport_time_h"])
ocp_sites = GOAL19.markers_from_plan(GOAL19.plan_for(route))

GOAL19.checkpoint["g30_common_deadline_h"] = deadline
GOAL19.checkpoint["g30_common_deadline_source"] = (
    "Saved Goal13 terminal-matched SOC-threshold baseline: "
    + str(BASELINE_DIR / "terminal_matched_baseline_results.csv")
)
GOAL19.save_checkpoint()

out = {
    "route": "G30连霍高速",
    "route_distance_km": float(row["distance_km"]),
    "common_deadline_h": deadline,
    "deadline_source": str(BASELINE_DIR / "terminal_matched_baseline_results.csv"),
    "unoptimized_baseline_sites_km": baseline_sites,
    "ocp_sites_km": ocp_sites,
    "baseline_sites_equal_latest_rule_sites": baseline_sites
    == json.loads((HERE / "experiments" / "g30_station_networks.json").read_text(encoding="utf-8-sig"))[
        "reconstructed_latest_rule_charge_sites_km"
    ],
    "source_baseline_UEC_yuan_per_km": float(row["baseline_UEC_yuan_per_km"]),
    "source_baseline_charged_kWh": float(row["baseline_total_charged_kWh"]),
    "source_baseline_charge_stops": int(row["baseline_charge_count"]),
    "source_baseline_transport_time_h": deadline,
}
atomic_json = GOAL19.atomic_json
atomic_json(HERE / "experiments" / "g30_common_deadline_source.json", out)

cases = {}
cases["C_unoptimized_network"] = GOAL19.solve_min_capacity(
    "G30_C_min_capacity_saved_baseline_network_common_deadline",
    route,
    baseline_sites,
    deadline,
)
cases["D_OCP_network"] = GOAL19.solve_min_capacity(
    "G30_D_min_capacity_OCP_network_saved_baseline_common_deadline",
    route,
    ocp_sites,
    deadline,
)
atomic_json(HERE / "experiments" / "g30_common_deadline_results.json", {**out, "cases": cases})
print(json.dumps({"deadline_h": deadline, "baseline_sites_km": baseline_sites,
                  "cases": {k: {"capacity_kWh": v.get("battery_capacity_kWh"),
                                "transport_time_h": v.get("transport_time_h"),
                                "termination": v.get("capacity_min_stage", {}).get("termination_condition")
                                if v.get("capacity_min_stage") else v.get("solver", {}).get("termination_condition")}
                             for k, v in cases.items()}}, ensure_ascii=False, indent=2))
