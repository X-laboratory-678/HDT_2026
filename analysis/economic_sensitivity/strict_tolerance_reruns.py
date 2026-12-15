from __future__ import annotations
from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[3] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
GOAL = ROOT / "revision" / "goal_15"
SUP = GOAL / "supplement"
MODEL = ROOT / "py" / "UECstation" / "reviewer3_comment1_full35_capacity" / "run_corrected_ocp.py"
ROUTE_DIR = ROOT / "py" / "UECstation" / "route" / "kml"
PRICE_FILE = ROOT / "py" / "UECstation" / "price" / "prices.csv"
TRUCK_FILE = ROOT / "py" / "UECstation" / "truck.json"
RUNS = GOAL / "vehicle_runs" / "tariff_1p0" / "route_records"
BASE_PLANS = GOAL / "vehicle_runs" / "tariff_1p0" / "charging_plans"
OUT = SUP / "strict_tolerance_reruns"
TARGETS = ["g85", "g76", "g60", "g12", "g2", "g15"]
STRICT_REL_GAP = 1e-8
STRICT_ABS_GAP = 1e-8


def atomic_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def sha256(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def load_model():
    spec = importlib.util.spec_from_file_location("goal15_strict_ocp", MODEL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    mod.ADD_CAPACITY_CONSTRAINT = True
    original_factory = mod.SolverFactory

    def strict_factory(name, *args, **kwargs):
        solver = original_factory(name, *args, **kwargs)
        if str(name).lower() == "highs":
            solver.options["mip_rel_gap"] = STRICT_REL_GAP
            solver.options["mip_abs_gap"] = STRICT_ABS_GAP
        return solver

    mod.SolverFactory = strict_factory
    return mod


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    plans = OUT / "charging_plans"
    logs = OUT / "logs"
    records = OUT / "route_records"
    for d in [plans, logs, records]:
        d.mkdir(parents=True, exist_ok=True)
    checkpoint = OUT / "checkpoint.json"
    state = json.loads(checkpoint.read_text(encoding="utf-8")) if checkpoint.exists() else {
        "status": "running", "targets": TARGETS, "completed": {}, "failed": {},
        "strict_options": {"mip_rel_gap": STRICT_REL_GAP, "mip_abs_gap": STRICT_ABS_GAP},
        "source_model": str(MODEL), "source_model_sha256": sha256(MODEL),
        "truck_json_sha256": sha256(TRUCK_FILE), "prices_csv_sha256": sha256(PRICE_FILE),
    }
    state["targets"] = TARGETS
    if state.get("source_model_sha256") != sha256(MODEL):
        raise RuntimeError("Source model hash changed; refusing strict replay")
    if state.get("truck_json_sha256") != sha256(TRUCK_FILE) or state.get("prices_csv_sha256") != sha256(PRICE_FILE):
        raise RuntimeError("Vehicle or tariff input hash changed; refusing strict replay")

    mod = load_model()
    mod.OUTPUT_DIR = str(plans)
    price = pd.read_csv(PRICE_FILE)
    truck = json.loads(TRUCK_FILE.read_text(encoding="utf-8"))

    for rid in TARGETS:
        route_candidates = [p for p in ROUTE_DIR.glob("g*.csv") if re.match(r"(?i)^" + re.escape(rid) + r"(?=[^0-9]|$)", p.stem)]
        if len(route_candidates) != 1:
            raise RuntimeError(f"Expected one exact route for {rid}, found {[p.name for p in route_candidates]}")
        route_path = route_candidates[0]
        result_file = records / f"{route_path.stem}.json"
        plan_file = plans / f"charging_{route_path.stem}.csv"
        if route_path.name in state["completed"] and result_file.exists() and plan_file.exists():
            print(f"SKIP {route_path.name}: checkpoint already complete", flush=True)
            continue
        try:
            with (logs / f"{route_path.stem}.log").open("w", encoding="utf-8") as log, contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
                rec = mod.optimize_one_route(str(route_path), price, truck)
            if rec is None:
                raise RuntimeError("optimize_one_route returned None")
            baseline_path = RUNS / f"{route_path.stem}.json"
            baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
            out = dict(rec)
            out.update({
                "route_file": route_path.name,
                "route_id": rid,
                "tariff_multiplier": 1.0,
                "lifetime_factor_for_recheck": 1.5 if rid in ("g85", "g15") else None,
                "strict_mip_rel_gap": STRICT_REL_GAP,
                "strict_mip_abs_gap": STRICT_ABS_GAP,
                "baseline_goal15_UEC_yuan_per_km": baseline.get("UEC_yuan_per_km"),
                "baseline_goal15_relative_gap": baseline.get("relative_gap"),
                "strict_minus_goal15_UEC_yuan_per_km": float(rec.get("UEC_yuan_per_km")) - float(baseline.get("UEC_yuan_per_km")),
                "solver_source": "narrow strict-tolerance verification",
                "plan_file": str(plan_file),
            })
            atomic_json(result_file, out)
            state["completed"][route_path.name] = {
                "record": str(result_file), "plan": str(plan_file),
                "solver_status": rec.get("solver_status"),
                "termination_condition": rec.get("termination_condition"),
                "UEC_yuan_per_km": rec.get("UEC_yuan_per_km"),
                "relative_gap": rec.get("relative_gap"),
            }
            state["updated_route"] = route_path.name
            atomic_json(checkpoint, state)
            print(f"DONE {route_path.name}: {rec.get('termination_condition')} UEC={rec.get('UEC_yuan_per_km')} gap={rec.get('relative_gap')}", flush=True)
        except Exception as exc:
            state["failed"][route_path.name] = repr(exc)
            atomic_json(checkpoint, state)
            raise

    state["status"] = "complete" if not state["failed"] else "complete_with_failures"
    atomic_json(checkpoint, state)
    print(json.dumps({"status": state["status"], "completed": state["completed"], "failed": state["failed"]}, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
