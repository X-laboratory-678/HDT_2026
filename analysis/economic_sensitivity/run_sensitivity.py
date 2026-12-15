from __future__ import annotations
from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import contextlib, hashlib, importlib.util, json, os, shutil, sys, traceback
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
UEC = ROOT / "py" / "UECstation"
GOAL = ROOT / "revision" / "goal_15"
MODEL = UEC / "reviewer3_comment1_full35_capacity" / "run_corrected_ocp.py"
MODEL_RESULTS = UEC / "reviewer3_comment1_full35_capacity" / "results" / "ocp_capacity_corrected"
BASELINE_CSV = MODEL_RESULTS / "uec_final_result.csv"
COMPARE = UEC / "reviewer3_comment1_full35_capacity" / "results" / "35走廊完整经济性对照表_中文列名.csv"
PRICE = UEC / "price" / "prices.csv"
TRUCK = UEC / "truck.json"
PROGRESS_SOURCE = UEC / "reviewer3_comment1_full35_capacity" / "results" / "ocp_capacity_progress.json"
ROUTE_DIR = UEC / "route" / "kml"
RUNS = GOAL / "vehicle_runs"
FACTORS = (0.8, 1.0, 1.2)
LIFE_FACTORS = (0.5, 1.0, 1.5)

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()

def json_safe(x):
    if hasattr(x, "item"):
        try: return x.item()
        except Exception: pass
    if isinstance(x, Path): return str(x)
    return str(x)

def atomic_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=json_safe) + "\n", encoding="utf-8")
    os.replace(tmp, path)

def atomic_csv(path: Path, df: pd.DataFrame):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    df.to_csv(tmp, index=False, encoding="utf-8-sig")
    os.replace(tmp, path)

def load_module():
    spec = importlib.util.spec_from_file_location("goal13_corrected_ocp", MODEL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    mod.ADD_CAPACITY_CONSTRAINT = True
    return mod

def get_input_signature(route_files):
    prog = json.loads(PROGRESS_SOURCE.read_text(encoding="utf-8"))
    manifest = prog["input_sha256_manifest"]
    current = {}
    for rel, expected in manifest.items():
        p = UEC / Path(rel)
        got = sha256(p)
        if got != expected:
            raise RuntimeError(f"Goal 13 base input changed: {rel}; expected {expected}, got {got}")
        current[rel] = got
    current["reviewer3_comment1_full35_capacity/run_corrected_ocp.py"] = sha256(MODEL)
    current["truck.json"] = sha256(TRUCK)
    current["price/prices.csv"] = sha256(PRICE)
    current["comparison_table"] = sha256(COMPARE)
    return hashlib.sha256(json.dumps(current, sort_keys=True).encode()).hexdigest(), current

def main():
    GOAL.mkdir(parents=True, exist_ok=True)
    route_files = sorted(ROUTE_DIR.glob("g*.csv"), key=lambda p: p.name.lower())
    if len(route_files) != 35:
        raise RuntimeError(f"Expected 35 routes, found {len(route_files)}")
    sig, manifest = get_input_signature(route_files)
    base = pd.read_csv(BASELINE_CSV)
    compare = pd.read_csv(COMPARE, encoding="utf-8-sig")
    if len(base) != 35 or len(compare) != 35:
        raise RuntimeError("Expected 35 saved baseline and comparison rows")
    diesel = dict(zip(compare["路线文件"], compare["原论文柴油车UEC_元每km"]))
    cmp_ocp = dict(zip(compare["路线文件"], compare["容量约束修正OCP_元每km"]))
    base_by_file = {r["route_file"]: r for r in base.to_dict(orient="records")}
    max_base_diff = max(abs(float(base_by_file[r]["UEC_yuan_per_km"]) - float(cmp_ocp[r])) for r in base_by_file)
    if max_base_diff > 1e-8:
        raise RuntimeError(f"Goal 13 comparison and saved corrected OCP disagree: max difference={max_base_diff}")
    if set(base_by_file) != {p.name for p in route_files} or set(diesel) != set(base_by_file):
        raise RuntimeError("Route filenames do not match exactly between model and comparison data")

    cfg = json.loads(TRUCK.read_text(encoding="utf-8"))
    rate = float(cfg["batt_cost_per_km"])
    declared_life = cfg.get("lifetime_km")
    prices = pd.read_csv(PRICE)
    price_cols = [c for c in prices.columns if "price" in c.lower()]
    if not price_cols:
        raise RuntimeError("No price column in prices.csv")
    price_col = price_cols[0]
    mod = load_module()
    meta = {
        "scope": "Goal15 vehicle UEC sensitivity only",
        "input_signature": sig,
        "input_manifest_sha256": manifest,
        "source_model": str(MODEL),
        "source_model_sha256": sha256(MODEL),
        "capacity_constraint_enabled": True,
        "tariff_multipliers": list(FACTORS),
        "battery_life_relative_factors": list(LIFE_FACTORS),
        "battery_depreciation_base_cny_per_km": rate,
        "truck_json_declared_lifetime_km_not_linked_by_code": declared_life,
        "battery_cost_formula": "0.72 / life_factor; proportional inverse-lifetime proxy, no absolute life-km claim",
        "grid_variable_fee_multiplier": 1.0,
        "solver": "Pyomo SolverFactory(highs), Goal13 Python environment; no new solver options",
        "baseline_reuse": "Goal13 corrected OCP saved result and charging plans; no re-solve at tariff 1.0",
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    atomic_json(GOAL / "vehicle_sensitivity_parameters.json", meta)

    # Reuse the Goal 13 exact 1.0x solution and copy its plan into Goal 15.
    factor = 1.0
    out = RUNS / "tariff_1p0"
    plans = out / "charging_plans"
    plans.mkdir(parents=True, exist_ok=True)
    raw_dir = out / "route_records"
    raw_dir.mkdir(parents=True, exist_ok=True)
    for route_file, r in base_by_file.items():
        plan_src = MODEL_RESULTS / f"charging_{Path(route_file).stem}.csv"
        plan_dst = plans / plan_src.name
        if not plan_src.exists():
            raise RuntimeError(f"Missing Goal13 saved plan: {plan_src}")
        if not plan_dst.exists(): shutil.copy2(plan_src, plan_dst)
        rr = dict(r)
        rr.update({"tariff_multiplier": 1.0, "solver_source": "reused_goal13", "model_input_signature": sig})
        atomic_json(raw_dir / f"{Path(route_file).stem}.json", rr)
    base_state = {"status": "complete", "input_signature": sig, "scenario": 1.0, "completed_routes": sorted(base_by_file), "source": str(MODEL_RESULTS)}
    atomic_json(RUNS / "tariff_1p0_checkpoint.json", base_state)
    print(f"Tariff 1.0x reused: 35/35, max Goal13 table diff={max_base_diff:.3g} CNY/km", flush=True)

    for mult in (0.8, 1.2):
        scenario = RUNS / f"tariff_{str(mult).replace('.', 'p')}"
        schedule_dir = scenario / "charging_plans"
        records_dir = scenario / "route_records"
        logs_dir = scenario / "logs"
        for d in (schedule_dir, records_dir, logs_dir): d.mkdir(parents=True, exist_ok=True)
        state_path = RUNS / f"tariff_{str(mult).replace('.', 'p')}_checkpoint.json"
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if state.get("input_signature") != sig or float(state.get("scenario")) != mult:
                raise RuntimeError(f"Checkpoint signature mismatch for {mult}")
        else:
            state = {"status": "running", "scenario": mult, "input_signature": sig, "completed_routes": {}, "failed_routes": {}, "started_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            atomic_json(state_path, state)
        mod.OUTPUT_DIR = str(schedule_dir)
        mod.ADD_CAPACITY_CONSTRAINT = True
        scenario_prices = prices.copy()
        scenario_prices[price_col] = scenario_prices[price_col].astype(float) * mult
        for i, route_path in enumerate(route_files, 1):
            route_key = route_path.name
            rec_path = records_dir / f"{route_path.stem}.json"
            if route_key in state["completed_routes"] and rec_path.exists():
                continue
            logfile = logs_dir / f"{route_path.stem}.log"
            try:
                with logfile.open("w", encoding="utf-8") as log, contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
                    result = mod.optimize_one_route(str(route_path), scenario_prices, cfg)
                if result is None:
                    rec = {"route_file": route_key, "route_name": "", "solver_status": "no_result", "termination_condition": "failed_or_no_solution", "error": "optimize_one_route returned None", "UEC_yuan_per_km": None, "tariff_multiplier": mult, "solver_source": "new_solve"}
                    state["failed_routes"][route_key] = rec
                else:
                    rec = dict(result)
                    rec.update({"tariff_multiplier": mult, "solver_source": "new_solve", "model_input_signature": sig})
                    plan = schedule_dir / f"charging_{route_path.stem}.csv"
                    if not plan.exists():
                        rec["plan_warning"] = "solver returned result but charging plan CSV is missing"
                atomic_json(rec_path, rec)
                state["completed_routes"][route_key] = {"record": str(rec_path), "plan": str(schedule_dir / f"charging_{route_path.stem}.csv"), "solver_status": rec.get("solver_status"), "termination_condition": rec.get("termination_condition"), "UEC_yuan_per_km": rec.get("UEC_yuan_per_km")}
                state["updated_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                atomic_json(state_path, state)
                print(f"{mult:.1f}x tariff: {len(state['completed_routes'])}/35 saved; {route_key}: {rec.get('termination_condition')} UEC={rec.get('UEC_yuan_per_km')}", flush=True)
            except Exception as e:
                rec = {"route_file": route_key, "route_name": "", "solver_status": "exception", "termination_condition": "failed", "error": repr(e), "traceback": traceback.format_exc(), "UEC_yuan_per_km": None, "tariff_multiplier": mult, "solver_source": "new_solve"}
                atomic_json(rec_path, rec)
                state["failed_routes"][route_key] = rec
                state["completed_routes"][route_key] = {"record": str(rec_path), "plan": None, "solver_status": "exception", "termination_condition": "failed", "UEC_yuan_per_km": None}
                state["updated_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                atomic_json(state_path, state)
                print(f"{mult:.1f}x tariff FAILED {route_key}: {e}", flush=True)
        state["status"] = "complete_with_failures" if state["failed_routes"] else "complete"
        state["finished_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        atomic_json(state_path, state)

    print("All tariff schedule evaluations/checkpoints completed. Use finalize_goal15.py to create 315 evaluation cases.", flush=True)

if __name__ == "__main__":
    main()
