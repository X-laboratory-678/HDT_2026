#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reproducible SOC-triggered baseline.

This standalone script reads the original OCP inputs and saved OCP outputs,
does not import or execute the OCP solver, and checkpoints after every route.
"""

from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[3] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import csv
import hashlib
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd


SCRIPT_DIR = Path(__file__).resolve().parent
UEC_DIR = SCRIPT_DIR.parent
RESULT_DIR = SCRIPT_DIR / "results" / "terminal_matched_baseline"
CHECKPOINT_FILE = RESULT_DIR / "baseline_progress_checkpoint.json"
ROUTE_DIR = UEC_DIR / "route" / "kml"
TRUCK_FILE = UEC_DIR / "truck.json"
PRICE_FILE = UEC_DIR / "price" / "prices.csv"
OCP_RESULT_FILE = SCRIPT_DIR / "results" / "ocp_capacity_corrected" / "uec_final_result.csv"
P2B_FILE = UEC_DIR / "p2b" / "p2b.csv"
OCP_DETAIL_DIR = SCRIPT_DIR / "results" / "ocp_capacity_corrected"
OCP_SOURCE_FILE = SCRIPT_DIR / "run_corrected_ocp.py"

SCHEMA_VERSION = 1
EPS = 1e-8
CHARGE_EPS = 1e-6

PFV_SEGMENTS = (
    (0, 0.0, 7.0),
    (0, 23.0, 24.0),
    (1, 7.0, 10.0),
    (1, 15.0, 17.0),
    (1, 21.0, 23.0),
    (2, 10.0, 15.0),
    (2, 17.0, 21.0),
)


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(content, encoding="utf-8")
    os.replace(temp_path, path)


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def atomic_write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    pd.DataFrame(rows).to_csv(temp_path, index=False, encoding="utf-8-sig")
    os.replace(temp_path, path)


def route_key(value: str) -> str:
    match = re.search(r"(?i)g\s*(\d+)", str(value))
    if not match:
        raise ValueError(f"无法从路线标识中解析G编号：{value}")
    return f"g{int(match.group(1))}"


def assign_pfv_band(hour: int) -> int:
    hour = int(hour)
    if hour in [0, 1, 2, 3, 4, 5, 6, 23]:
        return 0
    if hour in [7, 8, 9, 15, 16, 21, 22]:
        return 1
    return 2


def make_input_manifest(route_files: list[Path], ocp_detail_files: list[Path]) -> dict[str, str]:
    files = [OCP_SOURCE_FILE, TRUCK_FILE, PRICE_FILE, OCP_RESULT_FILE, P2B_FILE]
    files.extend(route_files)
    files.extend(ocp_detail_files)
    manifest = {}
    for path in sorted(set(files), key=lambda p: str(p).lower()):
        if not path.is_file():
            raise FileNotFoundError(path)
        manifest[str(path.relative_to(UEC_DIR)).replace("\\", "/")] = sha256_file(path)
    return manifest


def load_inputs() -> tuple[dict[str, Any], dict[tuple[str, int], float], dict[str, dict[str, Any]], dict[str, dict[str, Any]], list[Path], list[Path], dict[str, str]]:
    truck = json.loads(TRUCK_FILE.read_text(encoding="utf-8"))
    required = [
        "Cap_kWh", "SOC0", "SOCmin", "e_per_km_kWh", "eta_ch", "v_kmh",
        "P_max_kW", "depart_hour0", "batt_cost_per_km", "grid_cost_per_kWh",
        "rest_min_hours", "max_drive_hours",
    ]
    missing = [key for key in required if key not in truck]
    if missing:
        raise ValueError(f"truck.json缺少原OCP所需参数：{missing}")

    route_files = sorted(ROUTE_DIR.glob("g*.csv"), key=lambda p: int(route_key(p.stem)[1:]))
    if len(route_files) != 35:
        raise ValueError(f"预期35条原路线文件，实际找到{len(route_files)}条")

    prices = pd.read_csv(PRICE_FILE)
    if "province" not in prices or "hour" not in prices:
        raise ValueError("prices.csv缺少province或hour字段")
    price_col_candidates = [column for column in prices.columns if "price" in column.lower()]
    if not price_col_candidates:
        raise ValueError("prices.csv中没有名称包含price的列")
    price_col = price_col_candidates[0]  # 与原OCP取第一列price字段的规则一致
    prices = prices.copy()
    prices["band"] = prices["hour"].astype(int).map(assign_pfv_band)
    grouped = prices.groupby(["province", "band"], as_index=False)[price_col].mean()
    price_map = {
        (str(row.province), int(row.band)): float(getattr(row, price_col))
        for row in grouped.itertuples(index=False)
    }

    ocp = pd.read_csv(OCP_RESULT_FILE)
    p2b = pd.read_csv(P2B_FILE)
    if len(ocp) != 35 or len(p2b) != 35:
        raise ValueError(f"原始OCP结果和p2b数据均应为35条，实际为{len(ocp)}和{len(p2b)}")
    ocp_by_key = {}
    for row in ocp.to_dict(orient="records"):
        key = route_key(row["route_file"])
        if key in ocp_by_key:
            raise ValueError(f"原OCP结果存在重复路线：{key}")
        ocp_by_key[key] = row
    p2b_by_key = {}
    for row in p2b.to_dict(orient="records"):
        key = route_key(row["Route_ID"])
        if key in p2b_by_key:
            raise ValueError(f"p2b.csv存在重复路线：{key}")
        p2b_by_key[key] = row

    route_keys = {route_key(path.stem) for path in route_files}
    if route_keys != set(ocp_by_key) or route_keys != set(p2b_by_key):
        raise ValueError("路线CSV、60km OCP结果与p2b.csv的G编号集合不完全一致")

    detail_files = sorted(
        OCP_DETAIL_DIR.glob("charging_g*.csv"),
        key=lambda p: int(route_key(p.stem.removeprefix("charging_"))[1:]),
    )
    details_by_key = {route_key(path.stem.removeprefix("charging_")): path for path in detail_files}
    if set(details_by_key) != route_keys:
        missing_details = sorted(route_keys - set(details_by_key))
        raise ValueError(f"原OCP充电明细文件不完整，缺少：{missing_details}")

    manifest = make_input_manifest(route_files, detail_files)
    return truck, price_map, ocp_by_key, p2b_by_key, route_files, detail_files, manifest


def read_ocp_charge_schedule(detail_path: Path, route_df: pd.DataFrame) -> dict[int, float]:
    detail = pd.read_csv(detail_path)
    q_by_index = {i: 0.0 for i in range(len(route_df))}
    for row in detail.to_dict(orient="records"):
        marker = float(row["km_marker"])
        nearest = min(range(len(route_df)), key=lambda i: abs(float(route_df.iloc[i]["km_marker"]) - marker))
        if abs(float(route_df.iloc[nearest]["km_marker"]) - marker) > 1e-5:
            raise ValueError(f"OCP充电明细节点不在原路线候选点：{detail_path.name} km={marker}")
        q_by_index[nearest] += float(row["charge_kWh"])
    return q_by_index


def simulate_baseline(route_file: Path, truck: dict[str, Any], price_map: dict[tuple[str, int], float], ocp_row: dict[str, Any], p2b_row: dict[str, Any], ocp_detail_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    route_df = pd.read_csv(route_file).sort_values("km_marker").reset_index(drop=True)
    if len(route_df) < 2:
        raise ValueError(f"路线节点少于2个：{route_file.name}")
    if not {"route", "km_marker", "province"}.issubset(route_df.columns):
        raise ValueError(f"路线文件缺少route/km_marker/province字段：{route_file.name}")

    cap = float(truck["Cap_kWh"])
    soc0_pct = float(truck["SOC0"])
    soc_min_pct = float(truck["SOCmin"])
    eta = float(truck["eta_ch"])
    speed = float(truck["v_kmh"])
    pmax = float(truck["P_max_kW"])
    departure = float(truck["depart_hour0"])
    rest_min = float(truck["rest_min_hours"])
    max_drive = float(truck["max_drive_hours"])
    batt_rate = float(truck["batt_cost_per_km"])
    grid_rate = float(truck["grid_cost_per_kWh"])
    min_soc = cap * soc_min_pct
    max_soc = cap

    km = [float(value) for value in route_df["km_marker"]]
    provinces = [str(value) for value in route_df["province"]]
    segments = [km[i + 1] - km[i] for i in range(len(km) - 1)]
    if any(distance <= 0 for distance in segments):
        raise ValueError(f"路线里程节点未严格递增：{route_file.name}")
    total_dist = sum(segments)

    # Exact distance tiers and energy adjustment in uec_loss_change.py.
    freight_rate = 0.3
    energy_penalty_per_ton = 0.04
    if total_dist < 1000:
        loss_tons = 2.0
        energy_per_km = float(truck["e_per_km_kWh"])
    elif total_dist < 2000:
        loss_tons = 3.5
        energy_per_km = float(truck["e_per_km_kWh"]) + (3.5 - 2.0) * energy_penalty_per_ton
    else:
        loss_tons = 5.0
        energy_per_km = float(truck["e_per_km_kWh"]) + (5.0 - 2.0) * energy_penalty_per_ton

    target_terminal_soc = float(ocp_row["terminal_SOC_kWh"])

    max_segment_energy = max(segments) * energy_per_km
    if max_segment_energy > cap - min_soc + 1e-7:
        raise ValueError(f"存在单段能耗超过可用电量的物理不可行路线：{route_file.name}")

    arrival_soc = soc0_pct * cap
    arrival_time = departure
    drive_acc = 0.0
    energy_cost = 0.0
    total_charge = 0.0
    charge_count = 0
    rest_count = 0
    stop_count = 0
    detail_rows: list[dict[str, Any]] = []
    min_seen_soc = arrival_soc
    max_seen_soc = arrival_soc
    violations: list[str] = []

    for i, marker in enumerate(km):
        has_next_segment = i < len(segments)
        next_energy = segments[i] * energy_per_km if has_next_segment else 0.0
        projected_soc = arrival_soc - next_energy
        q = 0.0
        remaining_route_energy = sum(segments[i:]) * energy_per_km if has_next_segment else 0.0
        target_charge_soc = min(max_soc, remaining_route_energy + target_terminal_soc)
        if has_next_segment and projected_soc < min_soc - EPS:
            # Deterministic end-energy rule: charge only to the lesser of pack
            # capacity and remaining route energy plus the corrected OCP's
            # actual terminal energy. No price or station search is performed.
            q = max(0.0, target_charge_soc - arrival_soc)
            if q <= CHARGE_EPS:
                violations.append(f"节点{marker:g}触发充电但目标电量不高于到站电量")
                q = 0.0

        soc_after_charge = arrival_soc + q
        if soc_after_charge > max_soc + 1e-6:
            violations.append(f"节点{marker:g}充电后SOC超过电池容量")

        charge_time = q / (eta * pmax) if q > CHARGE_EPS else 0.0
        tariff_band = assign_pfv_band(math.floor((arrival_time % 24.0) + 1e-10))
        tariff = 0.0
        if q > CHARGE_EPS:
            key = (provinces[i], tariff_band)
            if key not in price_map:
                violations.append(f"节点{marker:g}缺少{provinces[i]}省第{tariff_band}档电价")
            else:
                tariff = price_map[key]
            energy_cost += q * tariff
            total_charge += q
            charge_count += 1

        # Mirror the original OCP rule: a break is required if the accumulated
        # driving time would exceed 4 h; the OCP adds rest_min to charging time.
        must_rest = drive_acc > max_drive + EPS
        drive_after_rest = drive_acc
        if must_rest:
            rest_count += 1
            drive_after_rest = max(0.0, drive_acc - max_drive)
            if drive_after_rest > max_drive + 1e-6:
                violations.append(f"节点{marker:g}休息后连续驾驶状态仍超过上限")

        if q > CHARGE_EPS or must_rest:
            stop_count += 1

        detail_rows.append({
            "route_file": route_file.name,
            "route_name": str(route_df.loc[0, "route"]),
            "km_marker": marker,
            "province": provinces[i],
            "arrival_time_h_from_departure": arrival_time - departure,
            "arrival_clock_hour": arrival_time % 24.0,
            "soc_before_charge_kWh": arrival_soc,
            "charge_kWh": q,
            "remaining_route_energy_kWh": remaining_route_energy,
            "target_terminal_SOC_kWh": target_terminal_soc,
            "rule_target_charge_SOC_kWh": target_charge_soc if q > CHARGE_EPS else "",
            "charge_tariff_band": tariff_band if q > CHARGE_EPS else "",
            "charge_tariff_yuan_per_kWh": tariff if q > CHARGE_EPS else 0.0,
            "charge_cost_yuan": q * tariff if q > CHARGE_EPS else 0.0,
            "charge_time_h": charge_time,
            "required_rest": int(must_rest),
            "rest_time_h": rest_min if must_rest else 0.0,
            "soc_after_charge_kWh": soc_after_charge,
        })

        min_seen_soc = min(min_seen_soc, arrival_soc)
        max_seen_soc = max(max_seen_soc, soc_after_charge)
        if arrival_soc < min_soc - 1e-6:
            violations.append(f"节点{marker:g}到达SOC低于最低SOC")

        if has_next_segment:
            # At the destination, no post-arrival dwell is included in trip time.
            arrival_time += charge_time + (rest_min if must_rest else 0.0) + segments[i] / speed
            drive_acc = drive_after_rest + segments[i] / speed
            arrival_soc = soc_after_charge - next_energy
            min_seen_soc = min(min_seen_soc, arrival_soc)
            if arrival_soc < min_soc - 1e-6:
                violations.append(f"km={km[i + 1]:g}到达SOC低于最低SOC")
            if arrival_soc > max_soc + 1e-6:
                violations.append(f"km={km[i + 1]:g}到达SOC超过电池容量")

    terminal_soc = arrival_soc
    terminal_pct = terminal_soc / cap * 100.0
    terminal_soc_error = terminal_soc - target_terminal_soc
    terminal_soc_match = abs(terminal_soc_error) <= 1e-3
    if terminal_soc < min_soc - 1e-6:
        violations.append("终端SOC低于最低SOC")
    if terminal_soc > max_soc + 1e-6:
        violations.append("终端SOC超过电池容量")

    battery_cost = batt_rate * total_dist
    grid_service_cost = grid_rate * total_charge
    cargo_cost = loss_tons * freight_rate * total_dist
    # Match the original reported UEC: energy + grid service + battery + cargo.
    # OCP time and stop penalties guide the optimization objective but are not
    # included in the final reported UEC.
    baseline_total_cost = energy_cost + grid_service_cost + battery_cost + cargo_cost
    baseline_uec = baseline_total_cost / total_dist

    ocp_q_by_index = read_ocp_charge_schedule(ocp_detail_path, route_df)
    ocp_total_charge_detail = sum(ocp_q_by_index.values())
    ocp_total_charge_saved = float(ocp_row["charged_energy_kWh"])
    if abs(ocp_total_charge_detail - ocp_total_charge_saved) > 1e-3:
        violations.append(
            f"原OCP充电明细合计{ocp_total_charge_detail:.6f}与汇总{ocp_total_charge_saved:.6f} kWh不一致"
        )

    # Reconstruct saved OCP SOC through the original recurrence. Also check the
    # charging headroom at the actual node before accepting the scheduled q.
    ocp_soc = soc0_pct * cap
    ocp_state_min = ocp_soc
    ocp_state_max = ocp_soc
    ocp_precharge_overcap_kwh = 0.0
    ocp_precharge_overcap_nodes = 0
    ocp_soc_bound_ok = True
    ocp_charge_headroom_ok = True
    for i, distance in enumerate(segments):
        q_ocp = ocp_q_by_index[i]
        if ocp_soc + q_ocp > cap + 1e-6:
            ocp_precharge_overcap_kwh += ocp_soc + q_ocp - cap
            ocp_precharge_overcap_nodes += 1
            ocp_charge_headroom_ok = False
        # Original uec_loss_change.py recurrence: SOC[i+1]=SOC[i]-e*d+q[i].
        ocp_soc = ocp_soc - energy_per_km * distance + q_ocp
        ocp_state_min = min(ocp_state_min, ocp_soc)
        ocp_state_max = max(ocp_state_max, ocp_soc)
        if ocp_soc < min_soc - 1e-5 or ocp_soc > cap + 1e-5:
            ocp_soc_bound_ok = False

    if abs(ocp_soc - (soc0_pct * cap - energy_per_km * total_dist + ocp_total_charge_saved)) > 1e-4:
        raise ValueError(f"{route_file.name}：原OCP终端SOC重建与总充电量恒等式不一致")

    baseline_key = route_key(route_file.stem)
    row = {
        "Route_ID": str(p2b_row["Route_ID"]),
        "route_name": str(route_df.loc[0, "route"]),
        "route_file": route_file.name,
        "distance_km": total_dist,
        "baseline_UEC_yuan_per_km": baseline_uec,
        "original_OCP_UEC_yuan_per_km": float(ocp_row["UEC_yuan_per_km"]),
        "diesel_UEC_yuan_per_km": float(p2b_row["HDDT_diesel_benchmark_UEC_CNY_per_km"]),
        "baseline_charge_electricity_cost_yuan": energy_cost,
        "baseline_grid_service_cost_yuan": grid_service_cost,
        "baseline_battery_cost_yuan": battery_cost,
        "baseline_cargo_loss_cost_yuan": cargo_cost,
        "baseline_charge_count": charge_count,
        "baseline_total_charged_kWh": total_charge,
        "baseline_initial_SOC_pct": soc0_pct * 100.0,
        "baseline_initial_SOC_kWh": soc0_pct * cap,
        "baseline_terminal_SOC_pct": terminal_pct,
        "baseline_terminal_SOC_kWh": terminal_soc,
        "corrected_OCP_terminal_SOC_target_kWh": target_terminal_soc,
        "baseline_terminal_SOC_error_kWh": terminal_soc_error,
        "baseline_terminal_SOC_match": terminal_soc_match,
        "baseline_transport_time_h": arrival_time - departure,
        "baseline_rest_count": rest_count,
        "baseline_total_stop_count": stop_count,
        "baseline_SOC_min_seen_kWh": min_seen_soc,
        "baseline_SOC_max_seen_kWh": max_seen_soc,
        "baseline_constraints": "通过" if not violations else "未通过",
        "baseline_constraint_notes": "；".join(violations),
        "OCP_total_charged_kWh_saved": ocp_total_charge_saved,
        "OCP_charge_count_from_detail": sum(1 for q in ocp_q_by_index.values() if q > CHARGE_EPS),
        "OCP_initial_SOC_pct": soc0_pct * 100.0,
        "OCP_terminal_SOC_pct_reconstructed": ocp_soc / cap * 100.0,
        "OCP_terminal_SOC_kWh_reconstructed": ocp_soc,
        "OCP_reported_transport_time_h": float(ocp_row["total_time_h"]),
        "OCP_SOC_state_bounds_reconstructed": "通过" if ocp_soc_bound_ok else "未通过",
        "OCP_charge_headroom_physical_check": "通过" if ocp_charge_headroom_ok else "存在超容量充电",
        "OCP_precharge_overcap_nodes": ocp_precharge_overcap_nodes,
        "OCP_precharge_overcap_total_kWh": ocp_precharge_overcap_kwh,
        "charge_delta_baseline_minus_OCP_kWh": total_charge - ocp_total_charge_saved,
        "terminal_SOC_delta_baseline_minus_OCP_pct": terminal_pct - ocp_soc / cap * 100.0,
        "baseline_minus_OCP_UEC_yuan_per_km": baseline_uec - float(ocp_row["UEC_yuan_per_km"]),
        "baseline_below_diesel": int(baseline_uec < float(p2b_row["HDDT_diesel_benchmark_UEC_CNY_per_km"])),
        "route_key": baseline_key,
    }
    return row, detail_rows


def write_terminal_report(rows: list[dict[str, Any]], detail_rows: list[dict[str, Any]], manifest: dict[str, str]) -> None:
    rows = sorted(rows, key=lambda row: int(route_key(row["Route_ID"])[1:]))
    detail_rows = sorted(detail_rows, key=lambda row: (int(route_key(row["route_file"])[1:]), float(row["km_marker"])))
    machine_file = RESULT_DIR / "terminal_matched_baseline_results.csv"
    chinese_file = RESULT_DIR / "35走廊终端SOC匹配基线.csv"
    detail_file = RESULT_DIR / "terminal_matched_charging_detail.csv"
    atomic_write_csv(machine_file, rows)
    names = {
        "Route_ID": "走廊编号", "route_name": "路线名称", "route_file": "路线文件", "distance_km": "路线里程_km",
        "baseline_UEC_yuan_per_km": "新基线UEC_元每km", "diesel_UEC_yuan_per_km": "HDDT_diesel_benchmark_UEC_CNY_per_km",
        "baseline_charge_electricity_cost_yuan": "充电电费_元", "baseline_grid_service_cost_yuan": "电网服务费_元",
        "baseline_battery_cost_yuan": "电池费用_元", "baseline_cargo_loss_cost_yuan": "货运损失费用_元",
        "baseline_charge_count": "充电次数", "baseline_total_charged_kWh": "总充电量_kWh",
        "baseline_initial_SOC_pct": "初始SOC_pct", "baseline_initial_SOC_kWh": "初始SOC_kWh",
        "baseline_terminal_SOC_pct": "实际终端SOC_pct", "baseline_terminal_SOC_kWh": "实际终端SOC_kWh",
        "corrected_OCP_terminal_SOC_target_kWh": "修正OCP目标终端电量_kWh",
        "baseline_terminal_SOC_error_kWh": "终端电量匹配误差_kWh", "baseline_terminal_SOC_match": "终端电量匹配",
        "baseline_transport_time_h": "运输时间_h", "baseline_rest_count": "休息次数",
        "baseline_total_stop_count": "总停靠次数", "baseline_SOC_min_seen_kWh": "最低观测SOC_kWh",
        "baseline_SOC_max_seen_kWh": "最高观测SOC_kWh", "baseline_constraints": "物理约束检查",
        "baseline_constraint_notes": "约束备注", "OCP_total_charged_kWh_saved": "修正OCP总充电量_kWh",
        "OCP_terminal_SOC_kWh_reconstructed": "修正OCP终端SOC_kWh", "OCP_reported_transport_time_h": "修正OCP运输时间_h",
        "OCP_charge_headroom_physical_check": "修正OCP充电容量约束检查",
        "OCP_precharge_overcap_nodes": "修正OCP超容量节点数", "OCP_precharge_overcap_total_kWh": "修正OCP超容量差值_kWh",
        "charge_delta_baseline_minus_OCP_kWh": "充电量差_基线减修正OCP_kWh",
        "terminal_SOC_delta_baseline_minus_OCP_pct": "终端SOC差_基线减修正OCP_百分点",
        "baseline_minus_OCP_UEC_yuan_per_km": "UEC差_基线减修正OCP_元每km",
        "baseline_below_diesel": "新基线低于柴油车_1是0否", "route_key": "路线匹配键",
    }
    atomic_write_csv(chinese_file, [{names.get(key, key): value for key, value in row.items()} for row in rows])
    atomic_write_csv(detail_file, detail_rows)

    n = len(rows)
    mean_uec = sum(float(row["baseline_UEC_yuan_per_km"]) for row in rows) / n
    mean_q = sum(float(row["baseline_total_charged_kWh"]) for row in rows) / n
    mean_time = sum(float(row["baseline_transport_time_h"]) for row in rows) / n
    matched = [row for row in rows if row["baseline_terminal_SOC_match"]]
    unmatched = [row["Route_ID"] for row in rows if not row["baseline_terminal_SOC_match"]]
    constraint_failures = [row["Route_ID"] for row in rows if row["baseline_constraints"] != "通过"]
    below_diesel = sum(int(row["baseline_below_diesel"]) for row in rows)
    summary = {
        "route_count": n,
        "mean_baseline_UEC_yuan_per_km": mean_uec,
        "mean_charged_energy_kWh": mean_q,
        "mean_transport_time_h": mean_time,
        "terminal_SOC_matched_routes": len(matched),
        "terminal_SOC_unmatched_routes": unmatched,
        "baseline_physical_constraint_failures": constraint_failures,
        "baseline_routes_below_diesel": below_diesel,
    }
    atomic_write_json(RESULT_DIR / "terminal_matched_baseline_summary.json", summary)
    atomic_write_text(RESULT_DIR / "terminal_matched_baseline_input_sha256.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")

    report = f"""# 35条走廊终端SOC匹配未优化基线报告

## 方法和统一条件

沿用既有SOC阈值规则：只在当前SOC行驶下一路段将低于20%时，于当前60 km候选节点充电；不搜索充电位置、不等待低价时段、不优化充电时机。每次触发时的充电后目标SOC为 `min(750 kWh, 当前节点至终点剩余路线能耗 + 对应修正OCP实际终端电量)`。若规则无法实现终端匹配，按原计算结果记录差异和物理约束状态，不事后调整。

使用原 truck.json、路线、分档载重损失与能耗、省级分时电价、充电效率、功率、车速、出发时间、驾驶休息规则和四项UEC口径；不设置全程交付截止时间。电费效率折算沿用原代码，没有修正其此前发现的折算口径问题。OCP目标函数的时间和停靠惩罚不计入最终UEC。

每条路线每个收费节点的SOC、剩余能耗、目标充电SOC、q、费用、充电时长和休息情况见 `terminal_matched_charging_detail.csv`。结果和SHA-256输入清单分别见 `terminal_matched_baseline_results.csv`、`35走廊终端SOC匹配基线.csv` 及 `terminal_matched_baseline_input_sha256.json`。断点文件为 `baseline_progress_checkpoint.json`，逐路线原子保存，重启后依据输入哈希续跑。

## 汇总

- 路线数：{n}。
- 新基线平均UEC：{mean_uec:.6f} 元/km。
- 新基线低于HDDT diesel benchmark UEC的走廊：{below_diesel}/{n}。
- 终端电量与对应修正OCP匹配：{len(matched)}/{n}；未匹配路线：{', '.join(unmatched) if unmatched else '无'}。
- 新基线物理约束异常：{', '.join(constraint_failures) if constraint_failures else '无'}。
- 平均充电量：{mean_q:.3f} kWh；平均运输时间：{mean_time:.3f} h。

若有未匹配路线，应以逐路线 `baseline_terminal_SOC_error_kWh`、约束备注及充电节点明细为准；未通过改写充电量强行匹配。
"""
    atomic_write_text(RESULT_DIR / "terminal_matched_baseline_report_zh.md", report)


def main() -> int:
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    truck, price_map, ocp_by_key, p2b_by_key, route_files, detail_files, manifest = load_inputs()
    signature = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode("utf-8")).hexdigest()

    if CHECKPOINT_FILE.exists():
        checkpoint = json.loads(CHECKPOINT_FILE.read_text(encoding="utf-8"))
        if checkpoint.get("input_signature") != signature:
            raise RuntimeError(
                "检查点对应的原始输入哈希已变化；为避免混用不同输入，本脚本停止。"
                "请先备份现有 results，再单独启动新版本结果目录。"
            )
    else:
        checkpoint = {
            "schema_version": SCHEMA_VERSION,
            "input_signature": signature,
            "input_sha256_manifest": manifest,
            "started_at_utc": now_utc(),
            "status": "running",
            "completed_routes": {},
        }
        atomic_write_json(CHECKPOINT_FILE, checkpoint)

    completed = checkpoint.setdefault("completed_routes", {})
    detail_by_key = {route_key(path.stem.removeprefix("charging_")): path for path in detail_files}
    for index, route_file in enumerate(route_files, start=1):
        key = route_key(route_file.stem)
        if key in completed:
            print(f"[{index}/{len(route_files)}] 已有检查点，跳过 {route_file.name}")
            continue
        row, details = simulate_baseline(
            route_file,
            truck,
            price_map,
            ocp_by_key[key],
            p2b_by_key[key],
            detail_by_key[key],
        )
        completed[key] = {"summary": row, "charging_detail": details, "completed_at_utc": now_utc()}
        checkpoint["last_completed_route"] = key
        checkpoint["updated_at_utc"] = now_utc()
        atomic_write_json(CHECKPOINT_FILE, checkpoint)
        print(
            f"[{index}/{len(route_files)}] 保存检查点 {route_file.name}: "
            f"UEC={row['baseline_UEC_yuan_per_km']:.6f} 元/km, "
            f"约束={row['baseline_constraints']}"
        )

    if len(completed) != 35:
        raise RuntimeError(f"检查点已完成路线数为{len(completed)}，预期35条")

    rows = [entry["summary"] for entry in completed.values()]
    details = [detail for entry in completed.values() for detail in entry["charging_detail"]]
    write_terminal_report(rows, details, manifest)
    checkpoint["status"] = "complete"
    checkpoint["completed_at_utc"] = now_utc()
    checkpoint["output_files"] = [
        "terminal_matched_baseline_results.csv",
        "35走廊终端SOC匹配基线.csv",
        "terminal_matched_charging_detail.csv",
        "terminal_matched_baseline_summary.json",
        "terminal_matched_baseline_report_zh.md",
        "terminal_matched_baseline_input_sha256.json",
    ]
    atomic_write_json(CHECKPOINT_FILE, checkpoint)
    print(f"完成：{RESULT_DIR}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        raise
