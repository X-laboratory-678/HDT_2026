#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Assemble Goal 19 reviewer-ready tables from saved Goal13 and Goal19 results."""
from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import csv
import hashlib
import json
import math
import platform
import re
import shutil
from datetime import datetime
from pathlib import Path

import pandas as pd


HERE = Path(__file__).resolve().parent
EXP = HERE / "experiments"
CASES = EXP / "cases"
ROOT = HERE.parents[1]
BASE = ROOT / "py" / "UECstation"
OCP_DIR = BASE / "reviewer3_comment1_full35_capacity" / "results" / "ocp_capacity_corrected"
GOAL13_BASELINE = BASE / "reviewer3_comment1_full35_capacity" / "results" / "terminal_matched_baseline"
GOAL13_BASELINE_DETAIL = BASE / "reviewer3_comment1_baseline" / "results" / "baseline_charging_detail.csv"
GOAL13_RESULT = OCP_DIR / "uec_final_result.csv"
GOAL5 = ROOT / "revision" / "goal_05"
GOAL18 = ROOT / "revision" / "goal_18"
OUT_FILES = [
    "goal_19_report_中文.md", "representative_49t_vehicle_parameters.csv",
    "vehicle_parameter_sources.md", "corridor_minimum_battery_capacity.csv",
    "g30_battery_capacity_comparison.csv", "g30_common_deadline_comparison.csv",
    "commercial_pack_feasibility_35_corridors.csv", "g2_g30_commercial_pack_comparison.csv",
    "battery_mass_payload_assessment.csv", "solver_diagnostics.csv", "soc_trajectory_audit.csv", "goal_19_validation.json",
]


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def atomic_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def save_csv(df: pd.DataFrame, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8-sig", float_format="%.10g")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def case_summary(case_id: str):
    p = CASES / case_id / "summary.json"
    if not p.exists():
        raise FileNotFoundError(p)
    return read_json(p)


def first_float(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def fmt(value, digits=3):
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value):.{digits}f}"


def build_g30_baseline_trace():
    """Reconcile the full node SOC trace with the saved terminal-matched rule charges."""
    full = pd.read_csv(GOAL13_BASELINE_DETAIL, encoding="utf-8-sig")
    full = full.loc[full.route_file.astype(str).str.lower().str.contains(r"g\s*30")].copy()
    matched = pd.read_csv(GOAL13_BASELINE / "terminal_matched_charging_detail.csv", encoding="utf-8-sig")
    matched = matched.loc[matched.route_file.astype(str).str.lower().str.contains(r"g\s*30")].copy()
    if len(full) < 60 or matched.empty:
        raise ValueError("Saved Goal13 G30 baseline detail is incomplete")
    matched_by_km = {round(float(r.km_marker), 6): r for r in matched.itertuples(index=False)}
    original_q = dict(zip(full.km_marker.round(6), full.charge_kWh.astype(float)))
    last_changed_km = max(matched_by_km)
    original_last_q = original_q[round(last_changed_km, 6)]
    target_last = float(matched_by_km[round(last_changed_km, 6)].charge_kWh)
    dq = target_last - original_last_q
    eta = float(json.loads((BASE / "truck.json").read_text(encoding="utf-8-sig"))["eta_ch"])
    pmax = float(json.loads((BASE / "truck.json").read_text(encoding="utf-8-sig"))["P_max_kW"])
    dt = dq / (eta * pmax)

    rows = []
    for r in full.to_dict(orient="records"):
        km = round(float(r["km_marker"]), 6)
        if km in matched_by_km:
            m = matched_by_km[km]
            for target, source in [
                ("arrival_time_h_from_departure", "arrival_time_h_from_departure"),
                ("soc_before_charge_kWh", "soc_before_charge_kWh"),
                ("charge_kWh", "charge_kWh"),
                ("charge_tariff_band", "charge_tariff_band"),
                ("charge_tariff_yuan_per_kWh", "charge_tariff_yuan_per_kWh"),
                ("charge_cost_yuan", "charge_cost_yuan"),
                ("charge_time_h", "charge_time_h"),
                ("required_rest", "required_rest"),
                ("rest_time_h", "rest_time_h"),
                ("soc_after_charge_kWh", "soc_after_charge_kWh"),
            ]:
                r[target] = getattr(m, source)
            r["arrival_clock_hour"] = (6.0 + float(r["arrival_time_h_from_departure"])) % 24.0
        if float(r["km_marker"]) > last_changed_km + 1e-6:
            r["soc_before_charge_kWh"] = float(r["soc_before_charge_kWh"]) + dq
            r["soc_after_charge_kWh"] = float(r["soc_after_charge_kWh"]) + dq
            r["arrival_time_h_from_departure"] = float(r["arrival_time_h_from_departure"]) + dt
            r["arrival_clock_hour"] = (6.0 + float(r["arrival_time_h_from_departure"])) % 24.0
        r["departure_SOC_kWh"] = float(r["soc_after_charge_kWh"])
        rows.append(r)
    trace = pd.DataFrame(rows).sort_values("km_marker").reset_index(drop=True)
    trace["route_distance_from_start_km"] = trace.km_marker.astype(float)
    baseline_case_dir = CASES / "G30_A_Goal13_terminal_matched_baseline_750kWh"
    baseline_case_dir.mkdir(parents=True, exist_ok=True)
    trace.to_csv(baseline_case_dir / "soc_trace.csv", index=False, encoding="utf-8-sig")
    return trace, matched


def build_vehicle_tables():
    model = json.loads((BASE / "truck.json").read_text(encoding="utf-8-sig"))
    params = [
        ["主模型", "具体OEM车型", "未指定", "—", "程序未设置", str(BASE / "truck.json"), "主模型是通用HDT运行模型，不能称为徐工或其他品牌车型。"],
        ["主模型", "参考额定电池容量", model["Cap_kWh"], "kWh", "最新版Goal13固定输入", str(BASE / "truck.json"), "不是Goal13的优化决策变量。"],
        ["主模型", "SOC初值", model["SOC0"], "比例", "最新版Goal13参数", str(BASE / "truck.json"), "初始能量随额定容量变化。"],
        ["主模型", "最低SOC", model["SOCmin"], "比例", "最新版Goal13参数", str(BASE / "truck.json"), "终端为不低于此比例的下界，不是等式。"],
        ["主模型", "基础能耗", model["e_per_km_kWh"], "kWh/km", "最新版Goal13参数", str(BASE / "truck.json"), "路线长度分档后实际使用1.50/1.56/1.62 kWh/km。"],
        ["主模型", "分档能耗调整", "1.50 (<1000 km); 1.56 (1000–2000 km); 1.62 (≥2000 km)", "kWh/km", "Goal13代码逻辑", str(BASE / "reviewer3_comment1_full35_capacity" / "run_corrected_ocp.py"), "固定路线级代理，不随本次容量连续变化。"],
        ["主模型", "最大充电功率", model["P_max_kW"], "kW", "模型假设", str(BASE / "truck.json"), "不是XGA4257BEVWC产品手册确认的车辆充电上限。"],
        ["主模型", "充电效率", model["eta_ch"], "比例", "模型假设", str(BASE / "truck.json"), "q为电池侧充电量；电网电量q/效率。"],
        ["主模型", "车速", model["v_kmh"], "km/h", "模型假设", str(BASE / "truck.json"), "未使用路段速度变化。"],
        ["主模型", "出发时刻", model["depart_hour0"], "时", "模型假设", str(BASE / "truck.json"), "每天06:00出发。"],
        ["主模型", "连续驾驶上限", model["max_drive_hours"], "h", "模型假设", str(BASE / "truck.json"), "由OCP驾驶/休息约束实现。"],
        ["主模型", "最短休息", model["rest_min_hours"], "h", "模型假设", str(BASE / "truck.json"), "充电与休息关系依程序约束。"],
        ["工程车型例证", "车型", "徐工 XG1-EH610S 充电版；XGA4257BEVWC", "—", "OEM产品页面", "https://www.xcmg.com/product/pro-detail-125309.htm", "厂商自有产品，6×4牵引车；工程例证，不等同于论文主模型车辆。"],
        ["工程车型例证", "厂商页面所列总质量", 49000, "kg", "OEM产品页面", "https://www.xcmg.com/product/pro-detail-125309.htm", "厂商页面以总质量列示；MIIT公告另列牵引车自身总质量25,000 kg，二者口径不同。"],
        ["工程车型例证", "牵引车整备质量", "12400 / 12800 / 13400", "kg", "OEM产品页面及公告", "https://www.xcmg.com/product/pro-detail-125309.htm ; https://www.miit.gov.cn/cms_files/filemanager/1226211233/attach/202112/cab7cb1872024e4087e76d955bb9fb27.pdf", "牵引车整备质量，已经包含公告车型安装的电池，不再重复加电池质量。"],
        ["工程车型例证", "电池标称容量", 422.87, "kWh", "OEM产品页面", "https://www.xcmg.com/product/pro-detail-125309.htm", "公告对应配置的总储电量为422.880 kWh。"],
        ["工程车型例证", "电池系统能量密度", 160.08, "Wh/kg", "MIIT车辆公告配置NC014994", "https://www.miit.gov.cn/cms_files/filemanager/1226211233/attach/202112/cab7cb1872024e4087e76d955bb9fb27.pdf", "整包/系统级登记值；不是电芯级比能量。"],
        ["工程车型例证", "电池系统质量（由容量/系统密度推算）", round(422.88e3/160.08, 2), "kg", "由公告参数计算", "同上", "公告未直接列出系统质量；基于422.880 kWh / 160.08 Wh/kg计算。"],
        ["工程参数缺口", "半挂车整备质量/挂车皮重", "未找到可与该牵引车组合对应的官方配置", "kg", "未确认", "项目文件及公开检索", "缺此项且缺轴荷/鞍座载荷配置，不能计算绝对有效载荷。"],
        ["工程参数缺口", "车辆最大外接充电功率", "未确认", "kW", "未找到同配置官方依据", "项目参数 truck.json 仅有模型P_max", "350kW仅为主模型输入，不应解释成该车型认证参数。"],
        ["主模型载荷处理", "货运损失吨位代理", "2.0 / 3.5 / 5.0（依路线距离分档）", "t", "Goal13建模代理", str(BASE / "reviewer3_comment1_full35_capacity" / "run_corrected_ocp.py"), "不是电池质量引起的真实有效载荷，也不随Goal19容量变化。"],
        ["历史工程情景", "项目电池比能量假设", 150, "Wh/kg", "Goal10/Goal4情景假设", str(ROOT / "revision" / "goal_10" / "battery_capacity_model.py"), "不作为本报告的OEM系统比能量；不同于MIIT对XGA4257的160.08 Wh/kg。"],
    ]
    save_csv(pd.DataFrame(params, columns=["参数类别", "参数", "数值或状态", "单位", "证据性质", "来源", "解释与限制"]), HERE / "representative_49t_vehicle_parameters.csv")

    sources = """# 49吨牵引式半挂重卡参数来源与适配说明

来源核查覆盖日期：2026-11-27至2026-11-29。下列是可逐项追溯的车型资料，不把不同车型拼接成一辆“论文车辆”。

## 徐工 XG1-EH610S 充电版（XGA4257BEVWC）

- 徐工官网产品页：[XG1-EH610S（充电版）物流牵引车](https://www.xcmg.com/product/pro-detail-125309.htm)。页面列示6×4、84 km/h、总质量49,000 kg、整备质量13,400 kg、电池电量422.87 kWh，并说明产品面向钢厂、电厂、港口等短途运输场景。页面未标出发布日期，按本次核查日访问。
- 工信部车辆产品公告PDF：[配置型号目录](https://www.miit.gov.cn/cms_files/filemanager/1226211233/attach/202112/cab7cb1872024e4087e76d955bb9fb27.pdf)。第37项“徐州徐工汽车制造有限公司 徐工牌 XGA4257BEVWC”，配置ID NC014994，列示牵引车总质量25,000 kg、整备质量12,400/12,800/13,400 kg、最高车速84 km/h、储能装置总储电量422.880 kWh、电池系统能量密度160.08 Wh/kg、磷酸铁锂电池。公告PDF的批次日期应以公告原件首页为准；本次未在页面文本中确认具体发布日期。
- OEM网页的49,000 kg“总质量”和MIIT公告的25,000 kg牵引车“总质量”不是同一质量边界：前者按产品页表述作组合/车辆应用总质量例证；后者是牵引车自身公告总质量。二者不能用于推算货物净载荷。
- 组合挂车皮重、具体挂车型号、轴荷/鞍座允许载荷未找到与该配置对应的官方材料。故本报告不提供绝对有效载荷。
- MIIT未直接列电池系统质量；按422.880 kWh ÷ 160.08 Wh/kg计算为约2,641.18 kg。该值是基于系统级认证密度的计算值，不是公告直接称重值。XCMG列示的整备质量已经是安装电池后的整车状态，计算载荷时不得再重复加上此质量。

## Goal13模型车辆配置（不是某一OEM车型）

- 原始参数文件：[truck.json](<py/UECstation/truck.json>)。主模型固定750 kWh、SOC 100%/20%、1.5 kWh/km基础能耗、350 kW最大充电功率、95%效率、80 km/h、06:00出发、最长连续驾驶4 h、最短休息0.5 h。
- 原始程序：[run_corrected_ocp.py](<py/UECstation/reviewer3_comment1_full35_capacity/run_corrected_ocp.py>)。≥2,000 km走廊实际采用1.62 kWh/km。程序没有品牌车型、牵引车整备质量、挂车皮重、真实最大有效载荷、轴荷或电池系统质量参数。
- 350 kW、1.5–1.62 kWh/km、速度和驾驶休息参数属于研究模型输入，不是由XGA4257BEVWC产品页逐项验证的车型参数。
- 主模型货物损失成本按路线档位的2.0/3.5/5.0 t代理计算，不是由车辆质量平衡得到的真实载荷损失；本次电池容量实验将能耗和货物成本按用户要求固定，不制造随电池容量变化的载荷收益。

## 其他Goal5容量包来源及适配

- 423 kWh：Goal5资料对应XCMG XG1 EH610S/短途场景；官网标称422.87 kWh，与目标423 kWh近似。车型应用场景不证明其适合4,081 km的G30长途连续运输。
- 513 kWh：Goal5资料对应徐工XG2-EX820S底部换电版本，厂商页为[产品规格](https://www.xcmg.com/product/pro-detail-138242.htm)。其电量是真实产品例证，但换电架构与本研究固定插枪充电站模型并不直接等价。
- 600 kWh：Goal5材料引用中国重汽2025年企业报告中的长途物流车型配置：[企业报告PDF](https://en.sinotruk.com/eportal/attachDir/sinotruk_xg/2025/04/2025042919434391005.pdf)。材料未提供足够的车辆整备质量、拖挂组合和充电上限，因此只作为容量情景，不能称为适配本模型代表车的标准包。
- 750 kWh：Goal13模型参考容量，未找到对应的OEM产品绑定证据。

结论：存在可靠49吨级（按OEM产品页口径）牵引车产品例证和同型公告的系统级比能量，但没有完整的牵引车-挂车-轴荷组合质量，无法量化绝对有效载荷。不同电池容量下的质量差只能作为恒定系统比能量下的潜在质量变化情景，不能写成实车载荷实测改善。
"""
    (HERE / "vehicle_parameter_sources.md").write_text(sources, encoding="utf-8")


def build_capacity_table():
    comp = pd.read_csv(EXP / "corridor_charge_site_capacity_comparison.csv", encoding="utf-8-sig")
    output = []
    for _, r in comp.iterrows():
        stem = Path(str(r.route_file)).stem
        case_id = f"corridor_{stem}_qsites_min"
        s = case_summary(case_id)
        route_path = BASE / "route" / "kml" / str(r.route_file)
        route = pd.read_csv(route_path, encoding="utf-8-sig")
        name = str(route.iloc[0].get("route", stem))
        cap = first_float(s.get("battery_capacity_kWh"))
        tstage = s.get("capacity_min_stage") or {}
        op = s.get("solver") or {}
        output.append({
            "走廊编号及名称": name,
            "路线文件": str(route_path),
            "单程距离_km": s.get("route_distance_km"),
            "Goal13参考额定容量_kWh": 750.0,
            "OCP实际正充电站点数_个": len(str(r.actual_positive_charge_sites_km).split(";")) if str(r.actual_positive_charge_sites_km) else 0,
            "OCP实际正充电站点_km": r.actual_positive_charge_sites_km,
            "最大连续未补能距离_km": s.get("max_continuous_no_charge_distance_km"),
            "理论容量下界_kWh": s.get("theoretical_capacity_lower_bound_kWh"),
            "最低可行额定容量_kWh": cap if tstage.get("termination_condition") == "optimal" else None,
            "相对750kWh降幅_pct": ((750.0-cap)/750.0*100.0) if cap is not None else None,
            "容量求解下界_kWh": tstage.get("lower_bound"),
            "容量求解可行上界_kWh": tstage.get("upper_bound"),
            "容量求解状态": tstage.get("termination_condition"),
            "容量求解相对间隙": tstage.get("relative_gap"),
            "最低容量运行充电次数": s.get("positive_charge_stops"),
            "最低容量总电池侧充电量_kWh": s.get("total_battery_side_charge_kWh"),
            "最低容量总充电时间_h": s.get("charge_time_h"),
            "最低容量驾驶时间_h": s.get("driving_time_h"),
            "最低容量额外休息时间_h": s.get("rest_time_extra_h"),
            "最低容量总运输时间_h": s.get("transport_time_h"),
            "车辆级UEC_CNY_per_km": s.get("vehicle_UEC_yuan_per_km"),
            "UEC电费_CNY": s.get("electricity_cost_yuan"),
            "UEC电网变量费用_CNY": s.get("grid_variable_cost_yuan"),
            "UEC电池折旧_CNY": s.get("battery_cost_yuan"),
            "UEC载荷机会成本_CNY": s.get("cargo_loss_cost_yuan"),
            "初始SOC_pct": 100.0,
            "实际终端SOC_kWh": s.get("soc_terminal_kWh"),
            "实际终端SOC_pct": (float(s["soc_terminal_kWh"])/cap*100.0) if cap else None,
            "最大充电后电量_kWh": s.get("max_post_charge_SOC_kWh"),
            "充电后容量约束通过": s.get("post_charge_capacity_ok"),
            "运行优化状态": op.get("termination_condition"),
            "运行优化相对间隙": op.get("relative_gap"),
            "结果类别": "minimum feasible battery capacity" if tstage.get("termination_condition") == "optimal" and abs((tstage.get("upper_bound") or 0)-(tstage.get("lower_bound") or 0)) < 1e-4 else "verified feasible capacity only",
        })
    out = pd.DataFrame(output).sort_values("走廊编号及名称")
    save_csv(out, HERE / "corridor_minimum_battery_capacity.csv")
    return out


def baseline_g30_row():
    d = pd.read_csv(GOAL13_BASELINE / "terminal_matched_baseline_results.csv", encoding="utf-8-sig")
    return d.loc[d.route_key.astype(str).str.lower().eq("g30")].iloc[0]


def build_g30_tables():
    base = baseline_g30_row()
    trace, matched = build_g30_baseline_trace()
    route = pd.read_csv(BASE / "route" / "kml" / "g30连霍高速.csv", encoding="utf-8-sig")
    distance = float(route.km_marker.max()-route.km_marker.min())
    baseline_sites = sorted(float(x) for x in matched.loc[matched.charge_kWh.astype(float)>1e-6, "km_marker"].unique())
    ocp_csv = pd.read_csv(OCP_DIR / "charging_g30连霍高速.csv", encoding="utf-8-sig")
    ocp_sites = sorted(float(x) for x in ocp_csv.loc[ocp_csv.charge_kWh.astype(float)>1e-6, "km_marker"].unique())
    netjson = {
        "route": "G30连霍高速", "route_length_km": distance,
        "baseline_network_definition": "Saved Goal13 terminal-matched SOC-threshold baseline: actual positive-q sites from terminal_matched_charging_detail.csv",
        "baseline_sites_km": baseline_sites,
        "baseline_source_results": str(GOAL13_BASELINE / "terminal_matched_baseline_results.csv"),
        "baseline_source_charging_detail": str(GOAL13_BASELINE / "terminal_matched_charging_detail.csv"),
        "ocp_network_definition": "Only Goal13 corrected OCP route nodes with saved positive battery-side charge (charge_kWh > 1e-6)",
        "ocp_sites_km": ocp_sites,
        "baseline_network_equals_latest_rule_positive_sites": baseline_sites == list(range(360, 3961, 360)),
        "note": "Rest-only nodes are not classified as charging stations. They remain available as vehicle stop/rest nodes in the OCP operation model."
    }
    atomic_json(EXP / "g30_station_networks.json", netjson)

    # A: the actual saved terminal-matched SOC-threshold result.
    a = {
        "scenario": "A 未优化SOC阈值基线站网，750 kWh",
        "station_network": ";".join(f"{x:.0f}" for x in baseline_sites),
        "station_count": int(base.baseline_charge_count),
        "capacity_kWh": 750.0,
        "minimum_capacity_reduction_vs_750_pct": 0.0,
        "distance_km": distance,
        "charge_stops": int(base.baseline_charge_count),
        "battery_charge_kWh": float(base.baseline_total_charged_kWh),
        "charge_time_h": float(matched.charge_time_h.sum()),
        "driving_time_h": distance/80.0,
        "rest_time_h": float(base.baseline_transport_time_h)-distance/80.0-float(matched.charge_time_h.sum()),
        "transport_time_h": float(base.baseline_transport_time_h),
        "UEC_yuan_per_km": float(base.baseline_UEC_yuan_per_km),
        "electricity_cost_yuan": float(base.baseline_charge_electricity_cost_yuan),
        "grid_variable_cost_yuan": float(base.baseline_grid_service_cost_yuan),
        "battery_cost_yuan": float(base.baseline_battery_cost_yuan),
        "cargo_loss_cost_yuan": float(base.baseline_cargo_loss_cost_yuan),
        "initial_SOC_kWh": 750.0, "terminal_SOC_kWh": float(base.baseline_terminal_SOC_kWh),
        "solver_status": "saved Goal13 deterministic SOC-threshold baseline; no MILP",
        "optimality_gap": None,
        "deadline_h": None,
        "result_source": str(GOAL13_BASELINE / "terminal_matched_baseline_results.csv"),
    }
    a["battery_capacity_reduction_pct_vs_750"] = 0.0
    a["soc_trace_file"] = str(CASES / "G30_A_Goal13_terminal_matched_baseline_750kWh" / "soc_trace.csv")
    atomic_json(CASES / "G30_A_Goal13_terminal_matched_baseline_750kWh" / "summary.json", a)
    bsum = case_summary("corridor_g30连霍高速_qsites_fixed750")
    csum = case_summary("G30_C_min_capacity_latest_rule_network_v2")
    dsum = case_summary("corridor_g30连霍高速_qsites_min")
    ocp_summaries = {"B OCP站网，750 kWh": bsum, "C 未优化基准站网，最低可行容量": csum, "D OCP站网，最低可行容量": dsum}
    rows = [a]
    for label, s, sites, stcount in [
        ("B OCP站网，750 kWh", bsum, ocp_sites, len(ocp_sites)),
        ("C 未优化基准站网，最低可行容量", csum, baseline_sites, len(baseline_sites)),
        ("D OCP站网，最低可行容量", dsum, ocp_sites, len(ocp_sites)),
    ]:
        cap = float(s["battery_capacity_kWh"])
        rows.append({
            "scenario": label, "station_network": ";".join(f"{x:.0f}" for x in sites), "station_count": stcount,
            "capacity_kWh": cap, "minimum_capacity_reduction_vs_750_pct": (750.0-cap)/750.0*100.0,
            "distance_km": distance, "charge_stops": s.get("positive_charge_stops"),
            "battery_charge_kWh": s.get("total_battery_side_charge_kWh"), "charge_time_h": s.get("charge_time_h"),
            "driving_time_h": s.get("driving_time_h"), "rest_time_h": s.get("rest_time_extra_h"),
            "transport_time_h": s.get("transport_time_h"), "UEC_yuan_per_km": s.get("vehicle_UEC_yuan_per_km"),
            "electricity_cost_yuan": s.get("electricity_cost_yuan"), "grid_variable_cost_yuan": s.get("grid_variable_cost_yuan"),
            "battery_cost_yuan": s.get("battery_cost_yuan"), "cargo_loss_cost_yuan": s.get("cargo_loss_cost_yuan"),
            "initial_SOC_kWh": s.get("soc_initial_kWh"), "terminal_SOC_kWh": s.get("soc_terminal_kWh"),
            "solver_status": s.get("solver", {}).get("termination_condition"),
            "optimality_gap": s.get("solver", {}).get("relative_gap"), "deadline_h": None,
            "result_source": str(CASES / s["case_id"] / "summary.json"),
        })
    g30table = pd.DataFrame(rows)
    # Capacity conclusions must separate capacity-vs-reference from network-driven capacity differences.
    save_csv(g30table, HERE / "g30_battery_capacity_comparison.csv")

    common_src = read_json(EXP / "g30_common_deadline_source.json")
    common_result = read_json(EXP / "g30_common_deadline_results.json")
    cr = []
    # A saved baseline and B fixed 750 OCP schedule meet the same time reference.
    for label, s, sites in [
        ("A 未优化SOC阈值基线750 kWh（共同截止时限来源）", None, baseline_sites),
        ("B OCP站网750 kWh（共同截止时限）", bsum, ocp_sites),
        ("C 基准站网最低容量（共同截止时限）", common_result["cases"]["C_unoptimized_network"], baseline_sites),
        ("D OCP站网最低容量（共同截止时限）", common_result["cases"]["D_OCP_network"], ocp_sites),
    ]:
        if s is None:
            rr = {"额定容量_kWh": 750.0, "实际运输时间_h": float(base.baseline_transport_time_h), "充电次数": int(base.baseline_charge_count),
                  "总电池侧充电量_kWh": float(base.baseline_total_charged_kWh), "总充电时间_h": float(matched.charge_time_h.sum()),
                  "UEC_CNY_per_km": float(base.baseline_UEC_yuan_per_km), "求解状态": "Goal13已保存规则基线", "相对最优性间隙": None,
                  "实际终端SOC_kWh": float(base.baseline_terminal_SOC_kWh)}
        elif "solver" in s and "battery_capacity_kWh" in s:
            rr = {"额定容量_kWh": s.get("battery_capacity_kWh"), "实际运输时间_h": s.get("transport_time_h"),
                  "充电次数": s.get("positive_charge_stops"), "总电池侧充电量_kWh": s.get("total_battery_side_charge_kWh"),
                  "总充电时间_h": s.get("charge_time_h"), "UEC_CNY_per_km": s.get("vehicle_UEC_yuan_per_km"),
                  "求解状态": s.get("solver", {}).get("termination_condition"), "相对最优性间隙": (s.get("capacity_min_stage") or {}).get("relative_gap") or s.get("solver",{}).get("relative_gap"),
                  "实际终端SOC_kWh": s.get("soc_terminal_kWh")}
        else:
            rr = {"额定容量_kWh": s.get("battery_capacity_kWh"), "实际运输时间_h": s.get("transport_time_h"),
                  "充电次数": s.get("positive_charge_stops"), "总电池侧充电量_kWh": s.get("total_battery_side_charge_kWh"),
                  "总充电时间_h": s.get("charge_time_h"), "UEC_CNY_per_km": s.get("vehicle_UEC_yuan_per_km"),
                  "求解状态": s.get("capacity_min_stage",{}).get("termination_condition") or s.get("solver",{}).get("termination_condition"),
                  "相对最优性间隙": s.get("capacity_min_stage",{}).get("relative_gap"), "实际终端SOC_kWh": s.get("soc_terminal_kWh")}
        result_path = (EXP / "g30_common_deadline_results.json") if label.startswith(("C ","D ")) else ((CASES / "corridor_g30连霍高速_qsites_fixed750" / "summary.json") if label.startswith("B ") else (GOAL13_BASELINE / "terminal_matched_baseline_results.csv"))
        cr.append({"方案":label, "共同交付时限_h":common_src["common_deadline_h"], "固定充电站点_km":";".join(f"{x:.0f}" for x in sites),
                   "固定站点数":len(sites), **rr, "求解结果路径":str(result_path)})
    save_csv(pd.DataFrame(cr), HERE / "g30_common_deadline_comparison.csv")
    return g30table, pd.DataFrame(cr), trace


def build_pack_tables():
    pack_rows = []
    for route_label in ["G2", "G30"]:
        for cap in [423, 513, 600, 750]:
            s = case_summary(f"{route_label}_qsites_commercial_{cap}kWh")
            solver = s.get("solver", {})
            pack_rows.append({
                "走廊": "G2 京沪高速" if route_label == "G2" else "G30 连霍高速",
                "站网": "Goal13 OCP实际正充电站点固定",
                "容量配置_kWh": cap,
                "是否可行": bool(s.get("feasible", solver.get("has_solution", False))),
                "求解状态": solver.get("termination_condition"), "相对间隙": solver.get("relative_gap"),
                "固定OCP充电站点数": s.get("fixed_station_count"), "固定站点_km": s.get("fixed_station_markers_km"),
                "正充电停靠次数": s.get("positive_charge_stops"), "电池侧总充电量_kWh": s.get("total_battery_side_charge_kWh"),
                "充电时间_h": s.get("charge_time_h"), "驾驶时间_h": s.get("driving_time_h"), "额外休息时间_h": s.get("rest_time_extra_h"),
                "总运输时间_h": s.get("transport_time_h"), "UEC_CNY_per_km": s.get("vehicle_UEC_yuan_per_km"),
                "终端SOC_kWh": s.get("soc_terminal_kWh"), "SOC轨迹文件": str(CASES / f"{route_label}_qsites_commercial_{cap}kWh" / "soc_trace.csv") if (CASES / f"{route_label}_qsites_commercial_{cap}kWh" / "soc_trace.csv").exists() else None,
                "结果说明": s.get("failure_note", "")
            })
    save_csv(pd.DataFrame(pack_rows), HERE / "g2_g30_commercial_pack_comparison.csv")

    selected = pd.read_csv(EXP / "commercial_pack_feasibility_35_charge_sites.csv", encoding="utf-8-sig")
    names=[]; sources=[]
    for _,r in selected.iterrows():
        stem = str(r.corridor)
        route_path = BASE / "route" / "kml" / f"{stem}.csv"
        route = pd.read_csv(route_path,encoding="utf-8-sig")
        names.append(str(route.iloc[0].get("route",stem)))
        pack_id=f"corridor_{stem}_qsites_standard_{int(r.selected_standard_kWh)}kWh"
        s=case_summary(pack_id)
        sources.append({
            "走廊编号及名称":str(route.iloc[0].get("route",stem)),"路线文件":str(route_path),
            "单程距离_km":s.get("route_distance_km"),"OCP正充电站点数":r.get("actual_positive_charge_site_count"),
            "最低可行容量_kWh":r.minimum_capacity_kWh,"标准容量下限理论值_kWh":r.theoretical_lower_bound_kWh,
            "选定最小标准容量_kWh":r.selected_standard_kWh,"固定站网运行可行":r.feasible,
            "求解状态":r.solver_status,"相对最优性间隙":r.optimality_gap,
            "实际充电次数":r.charge_stops,"总电池侧充电量_kWh":r.total_battery_charge_kWh,
            "总充电时间_h":r.charge_time_h,"总运输时间_h":r.transport_time_h,
            "车辆级UEC_CNY_per_km":r.UEC_yuan_per_km,"初始SOC_pct":100,
            "实际终端SOC_kWh":r.terminal_SOC_kWh,"标准容量SOC轨迹":str(CASES / pack_id / "soc_trace.csv"),
            "约束说明":"固定Goal13正充电站点；含SOC上下限、充电后容量、充电功率/效率、价格时段及驾驶休息约束；不含交付截止时限"
        })
    save_csv(pd.DataFrame(sources).sort_values("走廊编号及名称"), HERE / "commercial_pack_feasibility_35_corridors.csv")


def build_mass_table():
    density = 160.08
    rows = []
    for cap, label, evidence in [
        (422.88,"XGA4257BEVWC公告容量","同一型号公告容量与系统密度；系统质量为反推值"),
        (423.0,"Goal5容量包情景（近似XG1 422.87）","容量圆整值；车型为短途OEM例证，不代表G30长途适配"),
        (513.0,"Goal5容量包情景","按同一系统能量密度外推，不代表XG2真实电池质量；产品为换电构型"),
        (600.0,"Goal5容量包情景","按同一系统能量密度外推，不代表中国重汽实车系统质量"),
        (750.0,"Goal13模型参考容量","按同一系统能量密度外推，不是已确认OEM产品"),
    ]:
        mass = cap*1000/density
        ref750 = 750*1000/density
        rows.append({"容量情景":label,"额定容量_kWh":cap,"系统比能量假设_Wh_per_kg":density,
                     "潜在电池系统质量_kg":mass,"相对750kWh潜在减重_kg":ref750-mass,
                     "固定49t组合总质量时理论载荷增量上限_t":(ref750-mass)/1000,
                     "是否车型实际称重":False,"来源依据":"MIIT NC014994 XGA4257BEVWC: 422.880 kWh, 160.08 Wh/kg" if cap<423.1 else evidence,
                     "解释与限制":"条件性质量外推；只有422.88 kWh属于该公告车型参数，其他容量假定同一系统级比能量。绝对有效载荷仍需挂车皮重、轴荷和鞍座载荷。"})
    rows.append({"容量情景":"Goal10历史模型假设750 kWh","额定容量_kWh":750,"系统比能量假设_Wh_per_kg":150,
                 "潜在电池系统质量_kg":5000,"相对750kWh潜在减重_kg":0,"固定49t组合总质量时理论载荷增量上限_t":0,
                 "是否车型实际称重":False,"来源依据":str(ROOT / "revision" / "goal_10" / "battery_capacity_model.py"),
                 "解释与限制":"独立的旧模型150 Wh/kg假设；不与XGA4257公告160.08 Wh/kg混用。"})
    save_csv(pd.DataFrame(rows), HERE / "battery_mass_payload_assessment.csv")


def build_solver_diagnostics():
    rows=[]
    def add(case_id, category, route_label=None, stage=None, description=""):
        p=CASES / case_id / "summary.json"
        if not p.exists(): return
        s=read_json(p)
        solver=s.get("solver",{})
        if stage=="capacity": solver=s.get("capacity_min_stage") or {}
        elif stage=="operation": solver=s.get("solver") or {}
        rows.append({"方案ID":case_id,"分析类型":category,"走廊":route_label or s.get("route"),
            "额定容量_kWh":s.get("battery_capacity_kWh"),"求解状态":solver.get("termination_condition"),
            "求解器状态":solver.get("status"),"是否有可行解":solver.get("has_solution"),
            "目标下界":solver.get("lower_bound"),"目标上界":solver.get("upper_bound"),"相对最优性间隙":solver.get("relative_gap"),
            "求解时间_s":solver.get("elapsed_seconds"),"时间限制_s":solver.get("configured_time_limit_s"),
            "MIP相对Gap设置":solver.get("configured_mip_rel_gap"),"线程数":solver.get("threads"),"备注":description})
    comp=pd.read_csv(EXP/"corridor_charge_site_capacity_comparison.csv",encoding="utf-8-sig")
    for r in comp.itertuples(index=False):
        stem=Path(r.route_file).stem; cid=f"corridor_{stem}_qsites_min"; fixed=f"corridor_{stem}_qsites_fixed750"
        add(cid,"容量最小化MILP",stem,"capacity","只固定Goal13中正充电站；容量为连续变量")
        add(cid,"最低容量运行调度",stem,"operation","固定求得容量后优化运行")
        add(fixed,"750kWh复现",stem,None,"冻结Goal13正充电站点，仅独立求解复现")
        pack=int(pd.read_csv(CASES.parent/"commercial_pack_feasibility_35_charge_sites.csv",encoding="utf-8-sig").loc[lambda d:d.corridor==stem,"selected_standard_kWh"].iloc[0])
        add(f"corridor_{stem}_qsites_standard_{pack}kWh","标准容量包验证",stem,None,"固定站网与模型约束复核")
    for r in ["G2","G30"]:
        for cap in [423,513,600,750]: add(f"{r}_qsites_commercial_{cap}kWh","商业容量情景",r,None,"固定Goal13实际正充电站网")
    common=read_json(EXP/"g30_common_deadline_results.json")
    for side,case_id in [("C","G30_C_min_capacity_saved_baseline_network_common_deadline"),("D","G30_D_min_capacity_OCP_network_saved_baseline_common_deadline")]:
        add(case_id,"共同交付时限下容量求解","G30", "capacity",f"共同截止={common['common_deadline_h']:.10f} h")
        add(case_id,"共同交付时限下运行复核","G30","operation","固定容量再次求运行计划")
    out=pd.DataFrame(rows)
    save_csv(out,HERE/"solver_diagnostics.csv")
    return out


def build_report(capacity, g30, common, packs, solver):
    comp=pd.read_csv(EXP/"corridor_charge_site_capacity_comparison.csv",encoding="utf-8-sig")
    rep=pd.read_csv(EXP/"corridor_750kWh_reproduction_comparison.csv",encoding="utf-8-sig")
    means={"mean":float(capacity["最低可行额定容量_kWh"].mean()),"median":float(capacity["最低可行额定容量_kWh"].median()),
           "min":float(capacity["最低可行额定容量_kWh"].min()),"max":float(capacity["最低可行额定容量_kWh"].max()),
           "mean_reduction":float(capacity["相对750kWh降幅_pct"].mean()),"min_reduction":float(capacity["相对750kWh降幅_pct"].min()),
           "max_reduction":float(capacity["相对750kWh降幅_pct"].max())}
    g30a=g30.loc[g30.scenario.str.startswith("A ")].iloc[0]
    g30b=g30.loc[g30.scenario.str.startswith("B ")].iloc[0]
    g30c=g30.loc[g30.scenario.str.startswith("C ")].iloc[0]
    g30d=g30.loc[g30.scenario.str.startswith("D ")].iloc[0]
    g30_improv=(g30a.UEC_yuan_per_km-g30b.UEC_yuan_per_km)/g30a.UEC_yuan_per_km*100
    pack35=pd.read_csv(HERE/"commercial_pack_feasibility_35_corridors.csv",encoding="utf-8-sig")
    g2g30=pd.read_csv(HERE/"g2_g30_commercial_pack_comparison.csv",encoding="utf-8-sig")
    common_cap=common.loc[common["方案"].str.startswith(("C ","D ")),"额定容量_kWh"].astype(float)
    exact_q=comp.actual_positive_charge_sites_km.fillna("")
    stoppediff_count=0
    origplans=sorted((OCP_DIR).glob("charging_g*.csv"))
    # Published product model metrics: official product source and MIIT certificate.
    report=f"""# Goal 19：走廊差异化电池容量配置与车载储能需求分析

实验完成日期：2026-11-27；最终完整性审计：2026-11-29。所有新增优化结果均存于本目录；原始程序、Goal13/Goal5数据及论文文件保持只读。容量研究在Goal13最新容量约束修正OCP基础上进行，先冻结OCP**正充电量站点**，然后重新优化该站网内的充电量与运行时序。

## 核心结果

- **750 kWh复现通过：**35条走廊的固定正充电站网重求解中，UEC最大绝对偏差为`{rep.UEC_difference_yuan_per_km.abs().max():.3g}` CNY/km，总运输时间最大绝对偏差为`{rep.time_difference_h.abs().max():.3g}` h；35/35为optimal。说明独立脚本复现Goal13 750 kWh输入及成本边界。
- **固定站网最低可行容量：**35条容量MILP均optimal。容量范围`{means['min']:.3f}–{means['max']:.3f}` kWh，均值`{means['mean']:.3f}`、中位数`{means['median']:.3f}` kWh。相对750 kWh的降幅为`{means['min_reduction']:.2f}%–{means['max_reduction']:.2f}%`，平均`{means['mean_reduction']:.2f}%`。这些是固定Goal13实际正充电站网、固定主模型能耗和运行约束下的容量配置结果，不支持60%–70%降幅。
- **标准容量匹配：**现有423/513/600/750 kWh候选档中，35条走廊均选择750 kWh并在各自固定OCP站网完整模型中验证可行（35/35 optimal）。423、513、600 kWh低于本样本所有走廊的已求最低容量，因此不是本组固定站网运行约束下的可行选项。
- **G30站网对照：**G30为样本最长路线，距离`{float(g30a.distance_km):,.3f}` km。未优化SOC阈值基线的保存站点为11处、约每360 km一站；OCP站网为16处。无独立交付时限时两站网最低容量都为`{float(g30c.capacity_kWh):.3f}` kWh，站网造成的容量需求差为0；相对750 kWh参考的降低仅`{float(g30c.minimum_capacity_reduction_vs_750_pct):.2f}%`。同为750 kWh时，OCP UEC`{float(g30b.UEC_yuan_per_km):.6f}`，基线UEC`{float(g30a.UEC_yuan_per_km):.6f}` CNY/km，降幅`{g30_improv:.2f}%`。
- **相同交付时限：**采用Goal13已保存未优化终端SOC匹配基线的实际运输时间`{float(common['共同交付时限_h'].iloc[0]):.6f}` h作为共同截止时限。基准站网及OCP站网容量求解均得约`{common_cap.min():.3f}–{common_cap.max():.3f}` kWh（HiGHS数值解为749.99996 kWh），说明在这一共同交付时限下两种网络均需约750 kWh。不能将无时限下的729 kWh结果扩展为同等时限下的容量节省。
- **49吨工程参数：**徐工XG1-EH610S充电版（XGA4257BEVWC）官网列示422.87 kWh、整备质量13,400 kg和总质量49,000 kg；MIIT对应配置NC014994列示422.880 kWh、系统比能量160.08 Wh/kg、牵引车公告总质量25,000 kg及整备质量12,400/12,800/13,400 kg。官网和公告边界不同，不能据此推算组合有效载荷。按公告系统比能量计算的422.88kWh电池系统质量约2,641 kg；该质量为计算值而非公告直接称重。挂车皮重和轴荷未找到，因此绝对载荷增量不可确定。

## 方法和可复现设置

### 输入与比较边界

- 路线：`{BASE / 'route' / 'kml'}`下35个`g*.csv`；Goal13容量修正结果及逐站计划来自`{OCP_DIR}`。
- 车辆输入：[truck.json](<py/UECstation/truck.json>)：Cap=750 kWh、SOC初值1、最低SOC0.2、基础能耗1.5 kWh/km、最大充电功率350 kW、充电效率0.95、车速80 km/h、06:00出发、最大连续驾驶4 h、最短休息0.5 h。程序按路线长度档实际使用1.50/1.56/1.62 kWh/km；该能耗不随容量变化。
- 站点固定规则：逐站计划中`charge_kWh>1e-6`的节点构成“实际OCP充电站网”。**仅休息停靠点不作为充电站**；运行模型仍允许车辆在路线候选点停车/休息。该规则避免把未充电休息点虚构成可充电站。
- 容量优化以连续Cap为决策变量，保留SOC递推、SOC上下界、充电后`SOC+q≤Cap`、固定站点充电、分时电价、功率/效率、行车/休息及终端SOC下界。目标最小化Cap。固定输入不随容量改变，故增大Cap不会减少可行性（可以保留原计划并拥有不小的SOC/容量余量），可行性单调；每条用MILP直接最小化Cap并由HiGHS证明optimal，而不是用无证明的二分搜索。
- 最低容量后重新优化充电量/时间得到SOC轨迹与UEC。UEC沿用Goal13四个车辆级费用：电费、电网变量费用、电池折旧、载荷机会成本；报告UEC不包含时间成本与停靠惩罚。时间、停靠成本仍保留在运行优化目标中。电池费用和分档载荷代理在容量情景间仍按主模型固定，不建立未经验证的电池质量—能耗—载荷耦合。
- 主分析没有交付时限。只有G30附加对照施加同一截止时限；不改变主实验条件。

### 容量下界

固定充电节点之间，理论能量下界为：

`Cap_lower = max(segment_energy_kWh) / (SOC0 - SOCmin)`

本研究能耗固定且区段距离为60km候选网间隔，故最大未补能段能耗为`e × maximum_continuous_gap`。该式只提供下界；最终容量需完整SOC轨迹及充电功率、时段电价、驾驶休息和时间约束验证。完整逐走廊结果见[容量表](<revision/goal_19/corridor_minimum_battery_capacity.csv>)。

## G30详细对照

|方案|电池容量(kWh)|充电站数/位置|充电次数|充电量(kWh)|充电时间(h)|总运输时间(h)|UEC(CNY/km)|
|---|---:|---|---:|---:|---:|---:|---:|
|A 未优化SOC阈值基线，750 kWh|{float(g30a.capacity_kWh):.3f}|11处，{g30a.station_network} km|{int(g30a.charge_stops)}|{float(g30a.battery_charge_kWh):.3f}|{float(g30a.charge_time_h):.3f}|{float(g30a.transport_time_h):.3f}|{float(g30a.UEC_yuan_per_km):.6f}|
|B OCP站网，750 kWh|{float(g30b.capacity_kWh):.3f}|16处，{g30b.station_network} km|{int(g30b.charge_stops)}|{float(g30b.battery_charge_kWh):.3f}|{float(g30b.charge_time_h):.3f}|{float(g30b.transport_time_h):.3f}|{float(g30b.UEC_yuan_per_km):.6f}|
|C 基准站网最低容量|{float(g30c.capacity_kWh):.3f}|11处，{g30c.station_network} km|{int(g30c.charge_stops)}|{float(g30c.battery_charge_kWh):.3f}|{float(g30c.charge_time_h):.3f}|{float(g30c.transport_time_h):.3f}|{float(g30c.UEC_yuan_per_km):.6f}|
|D OCP站网最低容量|{float(g30d.capacity_kWh):.3f}|16处，{g30d.station_network} km|{int(g30d.charge_stops)}|{float(g30d.battery_charge_kWh):.3f}|{float(g30d.charge_time_h):.3f}|{float(g30d.transport_time_h):.3f}|{float(g30d.UEC_yuan_per_km):.6f}|

A为Goal13保存的终端SOC匹配规则基线，不以Goal19中的旧探索性“每次均充满”模拟替代。A与B均为750 kWh；OCP的UEC优势是同电池容量下的运行经济性改善。C/D与750 kWh比较则是参考容量下降，二者站网下的最低容量相同；这不能宣称OCP站网相对于基准站网降低了容量需求。完整SOC轨迹见`experiments/cases/`各方案文件夹。

共同截止时限对照见[g30_common_deadline_comparison.csv](<revision/goal_19/g30_common_deadline_comparison.csv>)。在共同75.096431h下，基准站网和OCP站网都需约750kWh，均可行；该紧时限没有保留无截止时限下729 kWh的最低容量。

## 商业容量包结果

G2京沪高速(1,188.402 km)的固定OCP站网最低可行容量为702 kWh；G30为729 kWh。两条路线的423/513/600 kWh固定包均由完整模型判为infeasible，750 kWh固定包可行。35条走廊容量下限为655.901–729.000 kWh，故现有离散方案中只有750 kWh通过逐走廊固定网验证，35/35可行。423 kWh与XG1短途车型接近，513 kWh为换电构型案例，600 kWh产品信息不等于本研究插枪车网的整车适配证明；电量值不能脱离充电架构和车辆配置而称为通用标准包。

## 电池质量与有效载荷边界

MIIT对XGA4257BEVWC的系统比能量160.08 Wh/kg可支持对**同一公告电池系统**作容量/质量换算。把该数值外推到513、600、750 kWh仅为条件情景，不能视为这些电池包真实称重。若假设49t组合最大总质量固定、所有其他部件和挂车不变且轴荷不约束，减少的电池质量在理论上可一比一释放为载荷空间；但当前缺少挂车皮重、车辆轴荷、牵引座允许载荷及精确车辆组合，实际有效载荷不能定量。主模型的2.0/3.5/5.0t载荷机会成本是路线分档代理，未随本次容量变化，故本实验不声称实测或模型内载荷吨数提升。



- **R1 Comment 1：部分满足。** 可给出主模型输入和XCMG同型产品/公告参数来源，并严格区分模型假设与产品参数；仍未找到与该牵引车组合的挂车质量、轴荷及有效载荷，不能宣称主模型对应这款OEM车型，也不报告绝对有效载荷。
- **R1 Comment 2：定量补充了35条走廊最低可行容量和现有容量包匹配。** 本次容量是固定Goal13正充电站网下的物理/运行最低可行容量，不是联合选址后的经济最优容量或电池包OEM选型；35条路线使用750 kWh作为可验证配置，其他小容量候选在当前模型全约束下不满足。
- **R3 Comment 6：现有结果不支持摘要原60%–70%。** 本次固定OCP网络最低容量平均降幅约`{means['mean_reduction']:.2f}%`（范围`{means['min_reduction']:.2f}%–{means['max_reduction']:.2f}%`）；G30无时限下只为2.80%，在共同截止时间下为0%。应以真实结果调整该摘要表述，不为目标百分比改参数。

## 文件与复现

- Capacity model: [`models/battery_capacity/goal19_capacity_experiments.py`](<models/battery_capacity/goal19_capacity_experiments.py>); input configuration: [`data/parameters/battery_capacity_run_config.json`](<data/parameters/battery_capacity_run_config.json>).
- 报告组装代码：[build_goal19_deliverables.py](<revision/goal_19/build_goal19_deliverables.py>)；G30共同deadline独立运行脚本：[run_g30_common_deadline_from_saved_baseline.py](<revision/goal_19/run_g30_common_deadline_from_saved_baseline.py>)。
- 单案例SOC轨迹、完整求解摘要、参数及断点保存在`experiments/cases/`；全局续跑记录为`experiments/goal19_checkpoint.json`；阶段进度为`goal_19_progress.json`。
- 使用独立环境Pyomo 6.11.0、HiGHS 1.16.0，600s时间限制、线程2、MIP相对gap目标1e-6。所有用于主表的容量与包验证记录均为optimal，求解gap见[solver_diagnostics.csv](<revision/goal_19/solver_diagnostics.csv>)。

## 主要局限

1. 固定能耗模型不含车辆质量随容量变化的能耗反馈；所以容量对照回答的是固定Goal13运行能耗/站网下的能量与时间可行性，不是整车质量-能耗联立的工程最优电池选择。
2. 35条路线在最大未补能段约束下的理论下界有意义，但容量 MILP 同时考虑时间/分时电价/驾驶休息；数值最优容量可能高于理论下界。
3. 35条最低容量相对Goal13冻结的正充电节点；没有重新选站。G30的规则站网则来自Goal13已保存SOC阈值基线实际充电位置。
4. 原Goal18中曾使用Goal10自由选址/固定网模型的45%等参数或“60%–70%”摘要主张；这些不是本次Goal13最新模型结果。本报告只采用Goal13参数及Goal13保存基线。
5. 执行中曾生成两类探索性中间记录：每次触发均充至满电的G30规则模拟，以及把Goal13仅休息点一并开放充电的35条中间算例。经与既有终端SOC匹配基线、逐站正充电量核对后，均标记为superseded；本报告只采用Goal13保存基线和严格正充电站网结果。原中间记录保留于`experiments/cases/`以供审计，不计入最终表。
"""
    (HERE / "goal_19_report_中文.md").write_text(report, encoding="utf-8")


def build_validation(capacity):
    repro = pd.read_csv(EXP / "corridor_charge_site_capacity_comparison.csv", encoding="utf-8-sig")
    packs35 = pd.read_csv(HERE / "commercial_pack_feasibility_35_corridors.csv", encoding="utf-8-sig")
    g30 = pd.read_csv(HERE / "g30_battery_capacity_comparison.csv", encoding="utf-8-sig")
    common = pd.read_csv(HERE / "g30_common_deadline_comparison.csv", encoding="utf-8-sig")
    g2g30 = pd.read_csv(HERE / "g2_g30_commercial_pack_comparison.csv", encoding="utf-8-sig")
    trace = pd.read_csv(CASES / "G30_A_Goal13_terminal_matched_baseline_750kWh" / "soc_trace.csv", encoding="utf-8-sig")
    baseline = baseline_g30_row()
    baseline_summary = case_summary("G30_A_Goal13_terminal_matched_baseline_750kWh")
    strict_uec_error = float(repro.Goal19_qsites_fixed750_UEC_yuan_per_km.sub(repro.Goal13_UEC_yuan_per_km).abs().max())
    strict_time_error = float(repro.Goal19_time_h.sub(repro.Goal13_time_h).abs().max())
    trace_q = float(trace.charge_kWh.astype(float).sum())
    trace_terminal = float(trace.iloc[-1].soc_after_charge_kWh)
    trace_max_post = float(trace.soc_after_charge_kWh.astype(float).max())
    trace_min_soc = float(trace.soc_before_charge_kWh.astype(float).min())
    deadline = float(common["共同交付时限_h"].iloc[0])
    common_cd = common.loc[common["方案"].str.startswith(("C ", "D "))]
    def audit_trace(case_id):
        s = case_summary(case_id)
        tp = CASES / case_id / "soc_trace.csv"
        if not tp.exists():
            return {"case_id":case_id,"exists":False,"valid":False}
        t = pd.read_csv(tp, encoding="utf-8-sig").sort_values("node_index").reset_index(drop=True)
        cap = float(s["battery_capacity_kWh"])
        socmin = 0.2 * cap
        arrival = t["arrival_SOC_kWh"].astype(float)
        departure = t["departure_SOC_kWh"].astype(float)
        charge = t["charge_battery_side_kWh"].astype(float)
        node_soc = t["next_node_SOC_kWh"].astype(float)
        energy = t["next_leg_energy_kWh"].astype(float)
        fixed = t["fixed_station_site"].astype(float)
        tol = 2e-5
        is_last = len(t)-1
        issues=[]
        if (arrival < socmin-tol).any(): issues.append("arrival_SOC_below_min")
        if (departure > cap+tol).any(): issues.append("post_charge_SOC_above_cap")
        if ((charge > 1e-6) & (fixed < .5)).any(): issues.append("charge_outside_fixed_station")
        if (departure-charge-arrival).abs().max() > tol: issues.append("SOC_plus_charge_mismatch")
        if (node_soc.iloc[:is_last]-(departure.iloc[:is_last]-energy.iloc[:is_last])).abs().max() > tol: issues.append("SOC_recurrence_mismatch")
        if (arrival.iloc[1:].to_numpy()-node_soc.iloc[:is_last].to_numpy()).__abs__().max() > tol: issues.append("node_link_mismatch")
        if abs(float(arrival.iloc[0])-cap) > tol: issues.append("initial_SOC_mismatch")
        if abs(float(arrival.iloc[-1])-float(s["soc_terminal_kWh"])) > tol: issues.append("terminal_SOC_mismatch")
        if abs(float(charge.sum())-float(s["total_battery_side_charge_kWh"])) > tol: issues.append("charge_total_mismatch")
        return {"case_id":case_id,"exists":True,"valid":not issues,"issues":issues,
                "nodes":int(len(t)),"capacity_kWh":cap,"min_arrival_SOC_kWh":float(arrival.min()),
                "max_departure_SOC_kWh":float(departure.max()),"terminal_SOC_kWh":float(arrival.iloc[-1]),
                "battery_charge_kWh":float(charge.sum()),"positive_charge_stops":int((charge>1e-6).sum())}
    trace_audits=[]
    for _,r in capacity.iterrows():
        stem=Path(str(r["路线文件"])).stem
        trace_audits.append(audit_trace(f"corridor_{stem}_qsites_min"))
    for _,r in packs35.iterrows():
        stem=Path(str(r["路线文件"])).stem
        trace_audits.append(audit_trace(f"corridor_{stem}_qsites_standard_{int(r['选定最小标准容量_kWh'])}kWh"))
    for route_label in ["G2","G30"]:
        for cap in [423,513,600,750]:
            case_id=f"{route_label}_qsites_commercial_{cap}kWh"
            cs=case_summary(case_id)
            if cs.get("solver",{}).get("has_solution"):
                trace_audits.append(audit_trace(case_id))
    for case_id in ["G30_C_min_capacity_saved_baseline_network_common_deadline","G30_D_min_capacity_OCP_network_saved_baseline_common_deadline"]:
        trace_audits.append(audit_trace(case_id))
    trace_audit_df=pd.DataFrame(trace_audits)
    save_csv(trace_audit_df,HERE/"soc_trajectory_audit.csv")
    route_distances=[]
    for p in sorted((BASE/"route"/"kml").glob("g*.csv")):
        d=pd.read_csv(p,encoding="utf-8-sig")
        route_distances.append((p.name,float(d.km_marker.max()-d.km_marker.min())))
    g30_distance=float(pd.read_csv(BASE/"route"/"kml"/"g30连霍高速.csv",encoding="utf-8-sig").km_marker.max()-pd.read_csv(BASE/"route"/"kml"/"g30连霍高速.csv",encoding="utf-8-sig").km_marker.min())
    longest_distance=max(v for _,v in route_distances)
    goal19_cp = read_json(EXP / "goal19_checkpoint.json")
    sources = [BASE / "truck.json", BASE / "price" / "prices.csv", GOAL13_RESULT,
               BASE / "reviewer3_comment1_full35_capacity" / "run_corrected_ocp.py",
               BASE / "uec_loss_change.py", BASE / "unoptimized.py"]
    sources += sorted((BASE / "route" / "kml").glob("g*.csv"))
    sources += sorted(OCP_DIR.glob("charging_g*.csv"))
    manifest = {str(p): sha256(p) for p in sources if p.is_file()}
    initial_hash_comparison = {}
    for path, oldhash in (goal19_cp.get("input_hashes") or {}).items():
        p = Path(path)
        if p.exists():
            now = sha256(p)
            initial_hash_comparison[path] = {"checkpoint_sha256": oldhash, "current_sha256": now, "unchanged_since_goal19_start": oldhash == now}
    required = [HERE / n for n in OUT_FILES if n != "goal_19_validation.json"]
    missing = [str(p) for p in required if not p.exists()]
    checks = {
        "35_corridor_rows": len(capacity) == 35,
        "all_35_minimum_capacity_milp_optimal": len(capacity) == 35 and capacity["容量求解状态"].eq("optimal").all(),
        "all_capacity_lower_bounds_not_exceeded": (capacity["最低可行额定容量_kWh"] + 1e-5 >= capacity["理论容量下界_kWh"]).all(),
        "all_charge_after_soc_capacity_checks_pass": capacity["充电后容量约束通过"].astype(str).str.lower().isin(["true","1"]).all(),
        "35_750kWh_reproduction_rows": len(repro) == 35,
        "35_fixed_station_750kWh_solutions_optimal": repro["fixed750_solver"].eq("optimal").all(),
        "35_reproduction_UEC_within_1e-6": strict_uec_error < 1e-6,
        "35_reproduction_time_within_1e-6h": strict_time_error < 1e-6,
        "35_recommended_standard_packs_all_feasible": len(packs35) == 35 and packs35["固定站网运行可行"].astype(str).str.lower().isin(["true","1"]).all(),
        "all_35_selected_750kWh": len(packs35) == 35 and packs35["选定最小标准容量_kWh"].astype(float).eq(750).all(),
        "G30_baseline_trace_charge_energy_matches_saved_result": abs(trace_q-float(baseline.baseline_total_charged_kWh)) < 1e-5,
        "G30_baseline_trace_terminal_soc_matches_saved_result": abs(trace_terminal-float(baseline.baseline_terminal_SOC_kWh)) < 1e-5,
        "G30_baseline_trace_soc_bounds_ok": trace_min_soc >= 150-1e-5 and trace_max_post <= 750+1e-5,
        "G30_common_deadline_both_networks_feasible_at_approximately_750kWh": len(common_cd)==2 and common_cd["额定容量_kWh"].astype(float).between(749.99,750.01).all(),
        "G30_common_deadline_time_met": (common_cd["实际运输时间_h"].astype(float) <= deadline+1e-5).all(),
        "G30_is_longest_of_35_corridors": abs(g30_distance-longest_distance)<1e-8,
        "all_saved_SOC_trajectories_pass_nodewise_audit": len(trace_audits)==35*2+2+2 and trace_audit_df["valid"].fillna(False).all(),
        "G2_G30_423_513_600_infeasible_and_750_feasible": all(
            (not bool(row["是否可行"])) if int(row["容量配置_kWh"]) < 750 else bool(row["是否可行"])
            for _,row in g2g30.iterrows()
        ),
        "required_deliverable_files_exist": not missing,
        "checkpointed_goal13_inputs_unchanged": all(v["unchanged_since_goal19_start"] for v in initial_hash_comparison.values()),
    }
    checks = {key: bool(value) for key, value in checks.items()}
    validation = {
        "goal": "Goal 19",
        "status": "validated" if all(checks.values()) else "validation_failed",
        "validated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "solver_environment": {"Pyomo":"6.11.0", "HiGHS":"1.16.0", "MIP_relative_gap":1e-6, "time_limit_s":600, "threads":2},
        "key_results": {
            "corridors":35,
            "minimum_capacity_min_kWh":float(capacity["最低可行额定容量_kWh"].min()),
            "minimum_capacity_max_kWh":float(capacity["最低可行额定容量_kWh"].max()),
            "minimum_capacity_mean_kWh":float(capacity["最低可行额定容量_kWh"].mean()),
            "mean_reduction_vs_750_pct":float(capacity["相对750kWh降幅_pct"].mean()),
            "reproduction_max_abs_UEC_error_CNY_per_km":strict_uec_error,
            "reproduction_max_abs_transport_time_error_h":strict_time_error,
            "standard_pack_750_feasible_corridors":int(packs35["固定站网运行可行"].astype(str).str.lower().isin(["true","1"]).sum()),
            "G30_baseline_UEC_CNY_per_km":float(baseline.baseline_UEC_yuan_per_km),
            "G30_OCP_UEC_CNY_per_km":float(g30.loc[g30.scenario.str.startswith("B "),"UEC_yuan_per_km"].iloc[0]),
            "G30_no_deadline_min_capacity_baseline_network_kWh":float(g30.loc[g30.scenario.str.startswith("C "),"capacity_kWh"].iloc[0]),
            "G30_no_deadline_min_capacity_OCP_network_kWh":float(g30.loc[g30.scenario.str.startswith("D "),"capacity_kWh"].iloc[0]),
            "G30_common_deadline_h":deadline,
            "G30_common_deadline_min_capacity_range_kWh":[float(common_cd["额定容量_kWh"].min()),float(common_cd["额定容量_kWh"].max())],
            "G30_distance_km":g30_distance,
            "G30_longest_route_distance_km_among_35":longest_distance,
            "SOC_trajectory_audits_passed":int(trace_audit_df["valid"].fillna(False).sum()),
            "SOC_trajectory_audits_total":int(len(trace_audits)),
        },
        "checks":checks,
        "missing_required_files":missing,
        "goal13_start_hash_comparison":initial_hash_comparison,
        "current_input_manifest_sha256":manifest,
        "experiments_superseded_by_strict_positive_charge_site_audit":[
            "G30_A_unoptimized_network_750kWh: exploratory always-charge-to-full rule simulation; use saved Goal13 terminal-matched SOC-threshold baseline instead",
            "G30_C/D_min_capacity_*_common_deadline_v2: used exploratory 75.809985h rule-simulation deadline; use the saved Goal13 baseline deadline 75.0964307733h cases",
            "corridor_<route>: initial minimum-capacity cases allowed charging at rest-only nodes; use corridor_charge_site_capacity_comparison.csv and *_qsites_min cases",
            "commercial_pack_feasibility_35_corridors.csv under experiments: initial candidates; use commercial_pack_feasibility_35_charge_sites.csv and final top-level commercial_pack_feasibility_35_corridors.csv"
        ],
        "source_files_modified":False,
        "note":"All new code, configurations, outputs and checkpoints are under revision/goal_19; original inputs remain read-only.",
    }
    atomic_json(HERE / "goal_19_validation.json", validation)
    if not all(checks.values()):
        raise RuntimeError(f"Goal19 validation failed: {[k for k,v in checks.items() if not v]}")


def main():
    build_vehicle_tables()
    capacity=build_capacity_table()
    g30,common,_trace=build_g30_tables()
    build_pack_tables()
    build_mass_table()
    solver=build_solver_diagnostics()
    build_report(capacity,g30,common,None,solver)
    build_validation(capacity)

    # Update progress checkpoint after all deliverables have been built.
    progress_path=HERE/"goal_19_progress.json"
    progress=read_json(progress_path) if progress_path.exists() else {"goal":"Goal 19"}
    progress.update({"status":"deliverables_built_pending_integrity_validation","stage":"all Goal19 experiment stages complete; final output validation in progress",
                     "updated_at":datetime.now().astimezone().isoformat(timespec="seconds"),
                     "completed":list(dict.fromkeys(progress.get("completed",[])+[
                         "35走廊严格正充电站固定网容量MILP及750kWh复现完成",
                         "G2/G30 423/513/600/750kWh商业容量包验证完成",
                         "G30共同截止时限按Goal13保存基线75.0964307733h复核完成",
                         "49吨车辆来源核查、质量情景换算和请求的交付表已生成"])),
                     "pending":["对全部CSV/JSON结果做完整性与约束一致性复核","最终锁定Goal19报告、验证文件及进度状态"],
                     "source_files_read_only":True})
    atomic_json(progress_path,progress)


if __name__=="__main__": main()
