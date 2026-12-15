from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from pyomo.environ import (
    Binary,
    ConcreteModel,
    Constraint,
    NonNegativeIntegers,
    NonNegativeReals,
    Objective,
    RangeSet,
    SolverFactory,
    Var,
    minimize,
    value,
)
from pyomo.opt import TerminationCondition


ROOT = Path(__file__).resolve().parents[2]
GOAL = ROOT / "revision" / "goal_11"
PROGRESS = GOAL / "goal_11_progress.json"
CHECKPOINT = ROOT / "revision" / "checkpoint.py"
BASE = ROOT / "py" / "UECstation"
ROUTE_FILE = BASE / "route" / "20" / "g2京沪高速.csv"
INVENTORY_FILE = GOAL / "g2_candidate_sites_20km.csv"
TRUCK_FILE = BASE / "truck.json"
TRAFFIC_FILE = BASE / "traffic_params.csv"
PRICE_FILE = BASE / "price" / "prices.csv"
PARAMETER_SOURCE_FILE = GOAL / "g2_joint_parameter_sources.csv"

SEG_INFO = [
    (0, 0, 0.0, 7.0),
    (1, 0, 23.0, 24.0),
    (2, 1, 7.0, 10.0),
    (3, 1, 15.0, 17.0),
    (4, 1, 21.0, 23.0),
    (5, 2, 10.0, 15.0),
    (6, 2, 17.0, 21.0),
]
SEG_IDS = [s[0] for s in SEG_INFO]
SEG_BAND = {s[0]: s[1] for s in SEG_INFO}
SEG_LOW = {s[0]: s[2] for s in SEG_INFO}
SEG_UP = {s[0]: s[3] for s in SEG_INFO}
BANDS = (0, 1, 2)

BASE_FACILITY_COST = {
    "charger_10k_cny_per_mw": 60.0,
    "ess_10k_cny_per_mwh": 100.0,
    "grid_10k_cny_per_mw": 25.0,
}
EXCHANGE_CNY_PER_USD = 7.1217
BATTERY_DOD = 0.8
BATTERY_REFERENCE_KWH = 750.0
BATTERY_MIN_KWH = 500.0
BATTERY_MAX_KWH = 1200.0
CAPITAL_LIFE_YEARS = 10.0

# The central case uses current China commercial-vehicle pack cost together
# with the local project's medium cycle-life/specific-energy literature case.
SCENARIOS = [
    {
        "case_id": "joint_base_2025_china_pack",
        "traffic_year": 2025,
        "battery_case": "China_2024_price_plus_PS2_life_mass",
        "battery_usd_per_kwh": 90.0,
        "battery_cycles": 3000.0,
        "specific_energy_wh_per_kg": 150.0,
        "price_scale": 1.0,
        "sizing_hours": 12.0,
        "charger_cost_10k_cny_per_mw": 60.0,
        "charger_land_multiplier": 1.5,
    },
    {
        "case_id": "joint_tariff_080",
        "traffic_year": 2025,
        "battery_case": "China_2024_price_plus_PS2_life_mass",
        "battery_usd_per_kwh": 90.0,
        "battery_cycles": 3000.0,
        "specific_energy_wh_per_kg": 150.0,
        "price_scale": 0.8,
        "sizing_hours": 12.0,
        "charger_cost_10k_cny_per_mw": 60.0,
        "charger_land_multiplier": 1.5,
    },
    {
        "case_id": "joint_tariff_120",
        "traffic_year": 2025,
        "battery_case": "China_2024_price_plus_PS2_life_mass",
        "battery_usd_per_kwh": 90.0,
        "battery_cycles": 3000.0,
        "specific_energy_wh_per_kg": 150.0,
        "price_scale": 1.2,
        "sizing_hours": 12.0,
        "charger_cost_10k_cny_per_mw": 60.0,
        "charger_land_multiplier": 1.5,
    },
    {
        "case_id": "joint_battery_ps1_conservative",
        "traffic_year": 2025,
        "battery_case": "project_literature_PS1",
        "battery_usd_per_kwh": 300.0,
        "battery_cycles": 1000.0,
        "specific_energy_wh_per_kg": 125.0,
        "price_scale": 1.0,
        "sizing_hours": 12.0,
        "charger_cost_10k_cny_per_mw": 60.0,
        "charger_land_multiplier": 1.5,
    },
    {
        "case_id": "joint_battery_ps2_moderate",
        "traffic_year": 2025,
        "battery_case": "project_literature_PS2",
        "battery_usd_per_kwh": 200.0,
        "battery_cycles": 3000.0,
        "specific_energy_wh_per_kg": 150.0,
        "price_scale": 1.0,
        "sizing_hours": 12.0,
        "charger_cost_10k_cny_per_mw": 60.0,
        "charger_land_multiplier": 1.5,
    },
    {
        "case_id": "joint_battery_ps3_optimistic",
        "traffic_year": 2025,
        "battery_case": "project_literature_PS3",
        "battery_usd_per_kwh": 100.0,
        "battery_cycles": 5000.0,
        "specific_energy_wh_per_kg": 175.0,
        "price_scale": 1.0,
        "sizing_hours": 12.0,
        "charger_cost_10k_cny_per_mw": 60.0,
        "charger_land_multiplier": 1.5,
    },
    {
        "case_id": "joint_traffic_2030",
        "traffic_year": 2030,
        "battery_case": "China_2024_price_plus_PS2_life_mass",
        "battery_usd_per_kwh": 90.0,
        "battery_cycles": 3000.0,
        "specific_energy_wh_per_kg": 150.0,
        "price_scale": 1.0,
        "sizing_hours": 12.0,
        "charger_cost_10k_cny_per_mw": 60.0,
        "charger_land_multiplier": 1.5,
    },
    {
        "case_id": "joint_traffic_2050",
        "traffic_year": 2050,
        "battery_case": "China_2024_price_plus_PS2_life_mass",
        "battery_usd_per_kwh": 90.0,
        "battery_cycles": 3000.0,
        "specific_energy_wh_per_kg": 150.0,
        "price_scale": 1.0,
        "sizing_hours": 12.0,
        "charger_cost_10k_cny_per_mw": 60.0,
        "charger_land_multiplier": 1.5,
    },
    {
        "case_id": "joint_charger_official_benchmark",
        "traffic_year": 2025,
        "battery_case": "China_2024_price_plus_PS2_life_mass",
        "battery_usd_per_kwh": 90.0,
        "battery_cycles": 3000.0,
        "specific_energy_wh_per_kg": 150.0,
        "price_scale": 1.0,
        "sizing_hours": 12.0,
        "charger_cost_10k_cny_per_mw": 19.0 / 0.36,
        "charger_land_multiplier": 1.0,
    },
    {
        "case_id": "joint_utilization_window_8h",
        "traffic_year": 2025,
        "battery_case": "China_2024_price_plus_PS2_life_mass",
        "battery_usd_per_kwh": 90.0,
        "battery_cycles": 3000.0,
        "specific_energy_wh_per_kg": 150.0,
        "price_scale": 1.0,
        "sizing_hours": 8.0,
        "charger_cost_10k_cny_per_mw": 60.0,
        "charger_land_multiplier": 1.5,
    },
    {
        "case_id": "joint_utilization_window_16h",
        "traffic_year": 2025,
        "battery_case": "China_2024_price_plus_PS2_life_mass",
        "battery_usd_per_kwh": 90.0,
        "battery_cycles": 3000.0,
        "specific_energy_wh_per_kg": 150.0,
        "price_scale": 1.0,
        "sizing_hours": 16.0,
        "charger_cost_10k_cny_per_mw": 60.0,
        "charger_land_multiplier": 1.5,
    },
    *[
        {
            "case_id": f"joint_capacity_profile_{capacity}kwh",
            "traffic_year": 2025,
            "battery_case": "China_2024_price_plus_PS2_life_mass",
            "battery_usd_per_kwh": 90.0,
            "battery_cycles": 3000.0,
            "specific_energy_wh_per_kg": 150.0,
            "price_scale": 1.0,
            "sizing_hours": 12.0,
            "charger_cost_10k_cny_per_mw": 60.0,
            "charger_land_multiplier": 1.5,
            "fixed_battery_capacity_kwh": float(capacity),
        }
        for capacity in (500, 600, 700, 750, 800, 900, 1000, 1200)
    ],
]


def atomic_csv(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8-sig", newline="", dir=path.parent, delete=False
    ) as stream:
        temporary = Path(stream.name)
    try:
        frame.to_csv(temporary, index=False)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def atomic_json(obj: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
    ) as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
        temporary = Path(stream.name)
    try:
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stage_valid(stage: str) -> bool:
    state = json.loads(PROGRESS.read_text(encoding="utf-8-sig"))
    record = state.get("goals", {}).get("goal_02", {}).get("steps", {}).get(stage)
    if not record or record.get("status") != "complete":
        return False
    for artifact in record.get("artifacts", []):
        path = ROOT / Path(artifact["path"])
        if not path.is_file() or path.stat().st_size != artifact.get("size_bytes"):
            return False
        if sha256(path) != artifact.get("sha256"):
            return False
    return True


def save_checkpoint(stage: str, note: str, artifacts: list[Path]) -> None:
    command = [
        sys.executable,
        str(CHECKPOINT),
        "save-stage",
        "--goal",
        "goal_02",
        "--stage",
        stage,
        "--note",
        note,
    ]
    for artifact in dict.fromkeys(artifacts):
        command.extend(["--artifact", artifact.resolve().relative_to(ROOT).as_posix()])
    subprocess.run(command, cwd=ROOT, check=True)


def band_for_hour(hour: int) -> int:
    h = int(hour)
    if h in (0, 1, 2, 3, 4, 5, 6, 23):
        return 0
    if h in (7, 8, 9, 15, 16, 21, 22):
        return 1
    return 2


def load_inputs() -> tuple[pd.DataFrame, dict, dict, pd.DataFrame]:
    route = pd.read_csv(ROUTE_FILE, encoding="utf-8-sig").sort_values("km_marker").reset_index(drop=True)
    inventory = pd.read_csv(INVENTORY_FILE, encoding="utf-8-sig").sort_values("km_marker").reset_index(drop=True)
    truck = json.loads(TRUCK_FILE.read_text(encoding="utf-8-sig"))
    traffic = pd.read_csv(TRAFFIC_FILE, encoding="utf-8-sig")
    prices = pd.read_csv(PRICE_FILE, encoding="utf-8-sig")
    if len(route) != 61 or len(inventory) != 61:
        raise ValueError(f"Expected all 61 user-designated G2 route/20 points; got route={len(route)}, inventory={len(inventory)}")
    if route["km_marker"].duplicated().any() or inventory["km_marker"].duplicated().any():
        raise ValueError("G2 route candidate km markers are not unique.")
    route_km = route["km_marker"].astype(float).tolist()
    inv_km = inventory["km_marker"].astype(float).tolist()
    if any(abs(a - b) > 1e-7 for a, b in zip(route_km, inv_km)):
        raise ValueError("Saved candidate inventory no longer matches the source G2 route/20 file.")
    row = traffic.loc[traffic["Route_ID"].astype(str).str.fullmatch(r"(?i)g2京沪高速")]
    if len(row) != 1:
        row = traffic.loc[traffic["Route_ID"].astype(str).str.match(r"(?i)^g2")]
    if len(row) != 1:
        raise ValueError(f"Expected one G2 traffic row, got {len(row)}")
    params = row.iloc[0].to_dict()
    return route, truck, params, prices


def scenario_stage(case_id: str) -> str:
    return case_id


def scenario_artifacts(case_id: str) -> list[Path]:
    return [
        GOAL / "g2_joint_site_battery_model.py",
        ROUTE_FILE,
        INVENTORY_FILE,
        TRUCK_FILE,
        TRAFFIC_FILE,
        PRICE_FILE,
        PARAMETER_SOURCE_FILE,
        GOAL / f"g2_joint_result_{case_id}.csv",
        GOAL / f"g2_joint_plan_{case_id}.csv",
        GOAL / f"g2_joint_config_{case_id}.json",
    ]


def build_and_solve(route: pd.DataFrame, truck: dict, traffic: dict, prices: pd.DataFrame, scenario: dict) -> tuple[dict, pd.DataFrame]:
    start_clock = time.perf_counter()
    n = len(route)
    km = [float(x) for x in route["km_marker"]]
    province = [str(x) for x in route["province"]]
    distance = km[-1] - km[0]
    segment_distance = [km[i + 1] - km[i] for i in range(n - 1)] + [0.0]
    drive_time = [d / float(truck["v_kmh"]) for d in segment_distance]

    battery_min = BATTERY_MIN_KWH
    battery_max = BATTERY_MAX_KWH
    e_km = float(truck["e_per_km_kWh"])
    eta = float(truck["eta_ch"])
    soc_min = float(truck["SOCmin"])
    charger_kw = float(truck["P_max_kW"])
    departure_hour = float(truck.get("depart_hour0", 6.0))
    minimum_rest = float(truck.get("rest_min_hours", 0.5))
    maximum_drive = float(truck.get("max_drive_hours", 4.0))
    stop_cost = float(truck.get("stop_cost_per_stop", 20.0))
    time_cost = float(truck.get("time_cost_per_hour", 80.0))
    grid_cost_per_kwh = float(truck.get("grid_cost_per_kWh", 0.158))
    freight_rate = float(truck.get("freight_rate_per_ton_km", 0.3))

    total_flow = float(traffic["Total_Traffic"])
    truck_ratio = float(traffic["Truck_Ratio"])
    penetration = float(traffic[f"Penet_{scenario['traffic_year']}"])
    capture_rate = float(traffic["Capture_Rate"])
    daily_ev_trucks = total_flow * truck_ratio * penetration * capture_rate
    land_factor = float(traffic["Land_Factor"])
    grid_factor = float(traffic["Grid_Factor"])
    climate_factor = float(traffic["Climate_Factor"])
    ess_ratio = 0.6 if daily_ev_trucks > 1000 else 0.4 if daily_ev_trucks > 200 else 0.2

    # Build the provincial time-of-use tariff lookup from the project schedule input.
    price_col = "price" if "price" in prices.columns else next(c for c in prices.columns if "price" in c.lower())
    tmp = prices.copy()
    tmp[price_col] = pd.to_numeric(tmp[price_col], errors="raise") * float(scenario["price_scale"])
    tmp["band"] = tmp["hour"].astype(int).map(band_for_hour)
    grouped = tmp.groupby(["province", "band"], as_index=False)[price_col].mean()
    tariffs = {(str(r["province"]), int(r["band"])): float(r[price_col]) for _, r in grouped.iterrows()}
    missing = sorted({(p, b) for p in province for b in BANDS if (p, b) not in tariffs})
    if missing:
        raise ValueError(f"Missing project TOU tariffs for G2 provinces/bands: {missing}")

    m = ConcreteModel(name=f"G2_joint_{scenario['case_id']}")
    m.I = RangeSet(0, n - 1)
    m.B = RangeSet(0, 2)
    m.SEG = RangeSet(0, len(SEG_INFO) - 1)
    m.Cap = Var(bounds=(battery_min, battery_max), within=NonNegativeReals)
    m.y = Var(m.I, within=Binary)
    m.r = Var(m.I, within=Binary)
    m.z = Var(m.I, m.B, within=Binary)
    m.s = Var(m.I, m.SEG, within=Binary)
    m.q = Var(m.I, within=NonNegativeReals)
    m.qb = Var(m.I, m.B, within=NonNegativeReals)
    m.SOC = Var(m.I, within=NonNegativeReals)
    m.t = Var(m.I, within=NonNegativeReals, bounds=(0, 96))
    m.kday = Var(m.I, within=NonNegativeIntegers, bounds=(0, 3))
    m.t_day = Var(m.I, within=NonNegativeReals, bounds=(0, 24))
    m.drive_acc = Var(m.I, within=NonNegativeReals, bounds=(0, maximum_drive))
    m.rest_time = Var(m.I, within=NonNegativeReals)
    m.Psite = Var(m.I, within=NonNegativeReals)
    m.extra_battery_kwh = Var(within=NonNegativeReals)
    if "fixed_battery_capacity_kwh" in scenario:
        m.Cap.fix(float(scenario["fixed_battery_capacity_kwh"]))

    # Origin is full at departure; the destination is not built as an en-route site.
    m.y[0].fix(0)
    m.y[n - 1].fix(0)
    m.r[0].fix(0)
    m.t[0].fix(departure_hour)
    m.kday[0].fix(0)
    m.t_day[0].fix(departure_hour % 24)
    m.drive_acc[0].fix(0)
    m.rest_time[0].fix(0)
    initial_soc_fraction = float(scenario.get("initial_soc_fraction", 1.0))
    m.c_start_soc = Constraint(expr=m.SOC[0] == initial_soc_fraction * m.Cap)
    m.q[0].fix(0.0)
    m.q[n - 1].fix(0.0)
    if "terminal_soc_fraction" in scenario:
        terminal_soc_fraction = float(scenario["terminal_soc_fraction"])
        m.c_terminal_soc = Constraint(expr=m.SOC[n - 1] == terminal_soc_fraction * m.Cap)

    fixed_station_km = scenario.get("fixed_station_km")
    if fixed_station_km is not None:
        fixed_km = {round(float(x), 6) for x in fixed_station_km}
        available_km = {round(x, 6): i for i, x in enumerate(km)}
        missing_sites = sorted(x for x in fixed_km if x not in available_km)
        if missing_sites:
            raise ValueError(f"Fixed baseline station markers absent from candidate route: {missing_sites}")
        if any(available_km[x] in (0, n - 1) for x in fixed_km):
            raise ValueError("Fixed baseline stations may not be at the origin or destination.")
        for i in range(1, n - 1):
            m.y[i].fix(1 if round(km[i], 6) in fixed_km else 0)

    m.c_extra_battery_lb = Constraint(expr=m.extra_battery_kwh >= m.Cap - BATTERY_REFERENCE_KWH)
    m.c_soc_dyn = Constraint(
        m.I,
        rule=lambda mm, i: Constraint.Skip
        if i == 0
        else mm.SOC[i] == mm.SOC[i - 1] - e_km * segment_distance[i - 1] + mm.q[i - 1],
    )
    m.c_soc_min = Constraint(m.I, rule=lambda mm, i: mm.SOC[i] >= soc_min * mm.Cap)
    m.c_soc_max = Constraint(m.I, rule=lambda mm, i: mm.SOC[i] <= mm.Cap)
    m.c_soc_postcharge_max = Constraint(m.I, rule=lambda mm, i: mm.SOC[i] + mm.q[i] <= mm.Cap)
    m.c_q_site = Constraint(m.I, rule=lambda mm, i: mm.q[i] <= battery_max * mm.y[i])
    m.c_qb_sum = Constraint(m.I, rule=lambda mm, i: mm.q[i] == sum(mm.qb[i, b] for b in mm.B))
    m.c_qb_site = Constraint(m.I, m.B, rule=lambda mm, i, b: mm.qb[i, b] <= battery_max * mm.z[i, b])
    m.c_pfv_sel = Constraint(m.I, rule=lambda mm, i: sum(mm.z[i, b] for b in mm.B) == mm.y[i])
    m.c_seg_sum = Constraint(
        m.I,
        m.B,
        rule=lambda mm, i, b: sum(mm.s[i, sid] for sid in SEG_IDS if SEG_BAND[sid] == b) == mm.z[i, b],
    )

    big_m = 1000.0
    eps = 1e-3
    m.c_seg_low = Constraint(
        m.I,
        m.SEG,
        rule=lambda mm, i, sid: mm.t_day[i] >= SEG_LOW[sid] - big_m * (1 - mm.s[i, sid]),
    )
    m.c_seg_high = Constraint(
        m.I,
        m.SEG,
        rule=lambda mm, i, sid: mm.t_day[i] <= SEG_UP[sid] - eps + big_m * (1 - mm.s[i, sid]),
    )
    m.c_time_day = Constraint(m.I, rule=lambda mm, i: mm.t[i] == 24.0 * mm.kday[i] + mm.t_day[i])
    m.c_time_dyn = Constraint(
        m.I,
        rule=lambda mm, i: Constraint.Skip
        if i == 0
        else mm.t[i] == mm.t[i - 1] + drive_time[i - 1] + mm.rest_time[i - 1],
    )
    if "deadline_duration_hours" in scenario:
        deadline_duration = float(scenario["deadline_duration_hours"])
        m.c_deadline = Constraint(expr=m.t[n - 1] <= departure_hour + deadline_duration)
    charge_time_coeff = 1.0 / (eta * charger_kw)
    m.c_rest_eq = Constraint(
        m.I,
        rule=lambda mm, i: mm.rest_time[i] == 0.0
        if i == 0
        else mm.rest_time[i] == charge_time_coeff * mm.q[i] + minimum_rest * mm.r[i],
    )
    m.c_reg_rest = Constraint(m.I, rule=lambda mm, i: mm.r[i] <= mm.y[i])
    m.c_drive_acc = Constraint(
        m.I,
        rule=lambda mm, i: Constraint.Skip
        if i == 0
        else mm.drive_acc[i] >= mm.drive_acc[i - 1] + drive_time[i - 1] - maximum_drive * mm.r[i],
    )

    # Replicate the project capacity heuristic as linear station-sizing inequalities.
    daily_power_coefficient = 1.2 / (float(scenario["sizing_hours"]) * 1000.0)
    m.c_p_site_min = Constraint(m.I, rule=lambda mm, i: mm.Psite[i] >= 0.5 * mm.y[i])
    m.c_p_site_demand = Constraint(
        m.I,
        rule=lambda mm, i: mm.Psite[i]
        >= daily_power_coefficient * daily_ev_trucks * climate_factor * mm.q[i],
    )

    charger_cost = float(scenario["charger_cost_10k_cny_per_mw"])
    charger_land_factor = float(scenario["charger_land_multiplier"])
    capex_units_per_mw = (
        charger_cost * charger_land_factor
        + ess_ratio * BASE_FACILITY_COST["ess_10k_cny_per_mwh"]
        + grid_factor * BASE_FACILITY_COST["grid_10k_cny_per_mw"]
    )
    capex_cny = sum(m.Psite[i] for i in m.I) * capex_units_per_mw * 10000.0
    allocated_route_capex_cny = capex_cny / (CAPITAL_LIFE_YEARS * 365.0 * daily_ev_trucks)

    battery_usd_per_kwh = float(scenario["battery_usd_per_kwh"])
    battery_cycles = float(scenario["battery_cycles"])
    specific_energy = float(scenario["specific_energy_wh_per_kg"])
    battery_cost_per_km = (
        battery_usd_per_kwh * EXCHANGE_CNY_PER_USD * e_km / (battery_cycles * BATTERY_DOD)
    )
    base_cargo_loss_tons = 3.5
    cargo_cost = (
        base_cargo_loss_tons + m.extra_battery_kwh / specific_energy
    ) * freight_rate * distance
    grid_purchase_kwh = sum(m.q[i] for i in m.I) / eta
    grid_charge_cost = grid_cost_per_kwh * grid_purchase_kwh
    time_band_energy_cost = sum(
        (tariffs[(province[i], b)] / eta) * m.qb[i, b]
        for i in range(n)
        for b in BANDS
    )
    battery_cost = battery_cost_per_km * distance
    stop_penalty = stop_cost * sum(m.y[i] for i in m.I)
    time_penalty = time_cost * (m.t[n - 1] - departure_hour)
    comparable_uec = (time_band_energy_cost + grid_charge_cost + battery_cost + cargo_cost + allocated_route_capex_cny) / distance
    full_objective = (time_band_energy_cost + grid_charge_cost + battery_cost + cargo_cost + allocated_route_capex_cny + stop_penalty + time_penalty) / distance
    m.OBJ = Objective(expr=full_objective, sense=minimize)

    solver = SolverFactory("highs")
    solver.options["time_limit"] = float(scenario.get("solver_time_limit_seconds", 600))
    solver.options["mip_rel_gap"] = float(scenario.get("solver_mip_relative_gap", 0.005))
    solver.options["threads"] = int(scenario.get("solver_threads", 2))
    if "solver_mip_heuristic_effort" in scenario:
        solver.options["mip_heuristic_effort"] = float(scenario["solver_mip_heuristic_effort"])
    solve_result = solver.solve(m, tee=False)
    term = solve_result.solver.termination_condition
    status = str(solve_result.solver.status)
    try:
        has_incumbent = value(m.OBJ, exception=False) is not None
    except Exception:
        has_incumbent = False
    if term not in (TerminationCondition.optimal, TerminationCondition.feasible) and not (
        term == TerminationCondition.maxTimeLimit and has_incumbent
    ):
        raise RuntimeError(f"{scenario['case_id']} failed: solver status={status}, termination={term}")

    cap = float(value(m.Cap))
    q_vals = [float(value(m.q[i])) for i in range(n)]
    y_vals = [float(value(m.y[i])) for i in range(n)]
    p_vals = [float(value(m.Psite[i])) for i in range(n)]
    soc_vals = [float(value(m.SOC[i])) for i in range(n)]
    q_band = [[float(value(m.qb[i, b])) for b in BANDS] for i in range(n)]
    station_indices = [i for i, v in enumerate(y_vals) if v > 0.5]
    total_capex = sum(p_vals[i] for i in range(n)) * capex_units_per_mw * 10000.0
    allocated_route_capex = total_capex / (CAPITAL_LIFE_YEARS * 365.0 * daily_ev_trucks)
    energy_cost_cny = sum(
        q_band[i][b] * tariffs[(province[i], b)] / eta for i in range(n) for b in BANDS
    )
    purchased_kwh = sum(q_vals) / eta
    grid_cost_cny = grid_cost_per_kwh * purchased_kwh
    extra_kwh = max(0.0, cap - BATTERY_REFERENCE_KWH)
    extra_payload_loss_tons = extra_kwh / specific_energy
    cargo_cost_cny = (base_cargo_loss_tons + extra_payload_loss_tons) * freight_rate * distance
    battery_cost_cny = battery_cost_per_km * distance
    stops_cost_cny = stop_cost * len(station_indices)
    time_h = float(value(m.t[n - 1])) - departure_hour
    time_cost_cny = time_cost * time_h
    core_total = energy_cost_cny + grid_cost_cny + battery_cost_cny + cargo_cost_cny + allocated_route_capex
    summary = {
        "case_id": scenario["case_id"],
        "solver_status": status,
        "termination_condition": str(term),
        "runtime_seconds": round(time.perf_counter() - start_clock, 3),
        "traffic_year": int(scenario["traffic_year"]),
        "daily_ev_trucks": daily_ev_trucks,
        "battery_case": scenario["battery_case"],
        "battery_usd_per_kwh": battery_usd_per_kwh,
        "battery_cny_per_kwh": battery_usd_per_kwh * EXCHANGE_CNY_PER_USD,
        "battery_cycles": battery_cycles,
        "battery_dod": BATTERY_DOD,
        "specific_energy_wh_per_kg": specific_energy,
        "optimized_battery_capacity_kwh": cap,
        "battery_capacity_mode": "fixed_profile" if "fixed_battery_capacity_kwh" in scenario else "jointly_optimized",
        "usable_range_at_socmin_km": cap * (1 - soc_min) / e_km,
        "incremental_payload_loss_vs_750kwh_t": extra_payload_loss_tons,
        "built_station_count": len(station_indices),
        "built_station_km": ";".join(f"{km[i]:.3f}" for i in station_indices),
        "total_battery_side_charge_kwh": sum(q_vals),
        "total_grid_purchase_kwh": purchased_kwh,
        "terminal_soc_kwh": soc_vals[-1],
        "time_h": time_h,
        "trip_time_hours": time_h,
        "station_rated_power_total_mw": sum(p_vals),
        "station_capex_cny": total_capex,
        "allocated_infrastructure_cost_per_vehicle_route_cny": allocated_route_capex,
        "electricity_uec_cny_per_km": energy_cost_cny / distance,
        "grid_variable_uec_cny_per_km": grid_cost_cny / distance,
        "battery_lifecycle_uec_cny_per_km": battery_cost_cny / distance,
        "cargo_and_incremental_payload_uec_cny_per_km": cargo_cost_cny / distance,
        "infrastructure_uec_cny_per_km": allocated_route_capex / distance,
        "comparable_uec_excluding_time_stop_cny_per_km": core_total / distance,
        "stop_penalty_used_in_optimization_cny_per_km": stops_cost_cny / distance,
        "time_penalty_used_in_optimization_cny_per_km": time_cost_cny / distance,
        "generalized_objective_cny_per_km": (core_total + stops_cost_cny + time_cost_cny) / distance,
        "initial_soc_fraction": initial_soc_fraction,
        "initial_soc_kwh": initial_soc_fraction * cap,
        "terminal_soc_target_fraction": float(scenario.get("terminal_soc_fraction", float("nan"))),
        "terminal_soc_target_kwh": float(scenario["terminal_soc_fraction"]) * cap if "terminal_soc_fraction" in scenario else float("nan"),
        "deadline_duration_hours": float(scenario.get("deadline_duration_hours", float("nan"))),
        "deadline_slack_hours": float(scenario["deadline_duration_hours"]) - time_h if "deadline_duration_hours" in scenario else float("nan"),
        "fixed_network": fixed_station_km is not None,
        "fixed_network_station_count": len(fixed_station_km) if fixed_station_km is not None else None,
        "tariff_scale": float(scenario["price_scale"]),
        "facility_sizing_window_hours": float(scenario["sizing_hours"]),
        "charger_cost_10k_cny_per_mw": charger_cost,
        "charger_land_multiplier": charger_land_factor,
        "ess_cost_10k_cny_per_mwh": BASE_FACILITY_COST["ess_10k_cny_per_mwh"],
        "grid_cost_10k_cny_per_mw": BASE_FACILITY_COST["grid_10k_cny_per_mw"],
        "ess_to_power_ratio": ess_ratio,
        "route_distance_km": distance,
        "simple_capex_life_years": CAPITAL_LIFE_YEARS,
        "note": "Goal 11 corrected common-SOC emissions rerun with an explicit post-charge battery-capacity limit.",
    }
    summary.update(
        {
            "solver_status": status,
            "solver_termination_condition": str(term),
            "solver_has_incumbent": bool(has_incumbent),
            "solver_time_limit_seconds": float(scenario.get("solver_time_limit_seconds", 600)),
            "solver_mip_relative_gap_target": float(scenario.get("solver_mip_relative_gap", 0.005)),
            "solver_threads": int(scenario.get("solver_threads", 2)),
            "solver_mip_heuristic_effort": float(scenario.get("solver_mip_heuristic_effort", 0.0)),
            "common_soc_emissions_case": True,
            "route_scope_note": "Goal 11 reuses the frozen Goal 9 35-route/3,542-node project-data scope; no claim of recovering the manuscript's unpublished 3,265-node roster.",
        }
    )

    plan_rows = []
    for i in range(n):
        if y_vals[i] <= 0.5 and q_vals[i] <= 1e-6:
            continue
        power_mw = p_vals[i]
        bess_mwh = power_mw * ess_ratio
        site_capex = power_mw * capex_units_per_mw * 10000.0
        plan_rows.append(
            {
                "case_id": scenario["case_id"],
                "site_id": f"{route.iloc[0]['route']}:{km[i]:.6f}",
                "km_marker": km[i],
                "province": province[i],
                "built": int(y_vals[i] > 0.5),
                "charge_battery_side_kwh": q_vals[i],
                "charge_grid_purchase_kwh": q_vals[i] / eta,
                "arrival_soc_kwh": soc_vals[i],
                "departure_soc_kwh": soc_vals[i] + q_vals[i],
                "rated_power_mw": power_mw,
                "ess_capacity_mwh": bess_mwh,
                "site_capex_cny": site_capex,
                "daily_ev_trucks_used_for_sizing": daily_ev_trucks,
                "charging_time_hours": q_vals[i] / (eta * charger_kw),
                "arrival_time_hours_from_departure": float(value(m.t[i])) - departure_hour,
            }
        )
    return summary, pd.DataFrame(plan_rows)


def run_case(route: pd.DataFrame, truck: dict, traffic: dict, prices: pd.DataFrame, scenario: dict) -> dict:
    case_id = str(scenario["case_id"])
    stage = scenario_stage(case_id)
    if stage_valid(stage):
        print(f"SKIP verified checkpoint: {case_id}")
        result_path = GOAL / f"g2_joint_result_{case_id}.csv"
        return pd.read_csv(result_path, encoding="utf-8-sig").iloc[0].to_dict()

    print(f"RUN {case_id}: traffic={scenario['traffic_year']} battery={scenario['battery_case']} tariff×{scenario['price_scale']} window={scenario['sizing_hours']}h")
    summary, plan = build_and_solve(route, truck, traffic, prices, scenario)
    summary_path = GOAL / f"g2_joint_result_{case_id}.csv"
    plan_path = GOAL / f"g2_joint_plan_{case_id}.csv"
    config_path = GOAL / f"g2_joint_config_{case_id}.json"
    atomic_csv(pd.DataFrame([summary]), summary_path)
    atomic_csv(plan, plan_path)
    atomic_json(scenario, config_path)
    save_checkpoint(
        stage,
        f"Completed corrected Goal 11 common-SOC case {case_id}; saved route plan and charging/emissions inputs.",
        scenario_artifacts(case_id),
    )
    print(
        f"DONE {case_id}: B={summary['optimized_battery_capacity_kwh']:.2f} kWh, "
        f"sites={summary['built_station_count']}, UEC={summary['comparable_uec_excluding_time_stop_cny_per_km']:.5f} CNY/km"
    )
    return summary


def main() -> None:
    route, truck, traffic, prices = load_inputs()
    summaries = []
    for scenario in SCENARIOS:
        summaries.append(run_case(route, truck, traffic, prices, scenario))
    summary_path = GOAL / "g2_joint_scenario_summary.csv"
    atomic_csv(pd.DataFrame(summaries), summary_path)
    source_artifacts = [
        GOAL / "g2_joint_site_battery_model.py",
        INVENTORY_FILE,
        PARAMETER_SOURCE_FILE,
        summary_path,
    ] + [GOAL / f"g2_joint_result_{s['case_id']}.csv" for s in SCENARIOS]
    save_checkpoint(
        "joint_scenario_aggregate",
        "Aggregated the corrected Goal 11 common-SOC route cases.",
        source_artifacts,
    )


if __name__ == "__main__":
    raise SystemExit("Use run_goal11_corrected.py; this model file exposes build_and_solve for the restartable route runner.")
