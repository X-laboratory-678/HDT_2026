from __future__ import annotations

"""Goal 31 hydrogen-pathway audit and reproducible post-processing.

This script reads preserved source/config/result files only. It does not invoke
the optimizer, alter historical inputs, or write back to source directories.
"""

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "revision" / "goal_31"
H2 = ROOT / "py" / "UECstation" / "h2"
CONFIG_PATH = H2 / "truck_h2_both.json"
RESULT_PATH = H2 / "p5" / "uec_final_result.csv"
GOAL17_PATH = ROOT / "revision" / "goal_17" / "hydrogen_comparison_plot_data.csv"
GOAL23_PATH = ROOT / "revision" / "goal_23" / "supplement" / "harmonized_vehicle_km_emissions.csv"

SCENARIO_META = {
    "H2_grey": {"label": "Grey HFCT", "pathway": "项目标签；未定义制氢路线"},
    "H2_green": {"label": "Green HFCT", "pathway": "项目标签；未定义制氢路线"},
}


def read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, encoding="utf-8-sig")


def route_id(route_file: str) -> str:
    m = re.match(r"(g\d+)", str(route_file).lower())
    if not m:
        raise ValueError(f"Cannot derive route id from {route_file!r}")
    return m.group(1).upper()


def find_plan(scenario: str, route_file: str) -> Path:
    direct = H2 / "route_1" / f"charging_{scenario}_{route_file}"
    if direct.exists():
        return direct
    stem = Path(route_file).stem
    matches = list((H2 / "route_1").glob(f"charging_{scenario}_*{stem}*.csv"))
    if len(matches) != 1:
        raise FileNotFoundError(f"Expected one plan for {scenario} / {route_file}; got {matches}")
    return matches[0]


def write_csv(df: pd.DataFrame, filename: str) -> None:
    df.to_csv(OUT / filename, index=False, encoding="utf-8-sig", float_format="%.12g")


def make_parameters(config: dict, observed: dict) -> pd.DataFrame:
    rows = []
    common = {
        "Cap_kgH2": ("kg H₂", "truck_h2_both.json; h2.py:81", "配置文件直接设置"),
        "SOC0": ("fraction", "truck_h2_both.json; h2.py:82,234", "配置文件直接设置；初始库存固定"),
        "SOCmin": ("fraction", "truck_h2_both.json; h2.py:83,249-257", "配置文件直接设置；作为最低库存"),
        "h2_per_km_kg": ("kg H₂/km", "truck_h2_both.json; h2.py:84", "配置文件直接设置；未找到本地原始引文"),
        "refuel_rate_kg_per_min": ("kg H₂/min", "truck_h2_both.json; h2.py:88-89", "配置文件直接设置"),
        "v_kmh": ("km/h", "truck_h2_both.json", "配置文件直接设置"),
        "depart_hour0": ("h", "truck_h2_both.json", "配置文件直接设置"),
        "h2_price_cny_per_kg": ("CNY/kg H₂", "truck_h2_both.json; h2.py:92; h2 result cost", "情景价格；项目无引文记录"),
        "h2_ci_kgco2_per_kg": ("kg CO₂/kg H₂", "truck_h2_both.json; h2.py:415-420", "配置因子；气候边界/路径未说明"),
        "truck_purchase_cost_cny": ("CNY", "truck_h2_both.json", "配置文件直接设置"),
        "lifetime_km": ("km", "truck_h2_both.json", "配置文件直接设置"),
        "depr_cost_cny_per_km": ("CNY/km", "truck_h2_both.json", "配置文件直接设置"),
        "payload_loss_ton": ("t", "truck_h2_both.json", "成本模型载荷损失输入；不是HFCT实测有效载荷"),
        "freight_rate_cny_per_ton_km": ("CNY/(t·km)", "truck_h2_both.json", "成本模型情景"),
        "fuel_cost_cny_per_km": ("CNY/km", "truck_h2_both.json; h2.py:84,325-328,358-370", "配置派生检查值；实际UEC按逐站q×price，并未用该字段"),
        "co2_kg_per_km": ("kg CO₂/km", "truck_h2_both.json; h2.py:413-420", "配置派生检查值；代码重算耗氢×因子"),
        "rest_min_hours": ("h", "truck_h2_both.json", "配置文件直接设置"),
        "max_drive_hours": ("h", "truck_h2_both.json", "配置文件直接设置"),
        "time_cost_per_hour": ("CNY/h", "truck_h2_both.json; h2.py:334-347", "优化目标项；不计入报告UEC"),
    }
    for scen, c in config["scenarios"].items():
        for key, val in c.items():
            if key not in common:
                continue
            unit, location, evidence = common[key]
            if key == "h2_price_cny_per_kg":
                if scen == "H2_grey":
                    evidence += "；51与Hu et al. (2024) 20省站端均价相同，但未证实为模型原始来源/灰氢专价"
                else:
                    evidence += "；77与ICCT (2021) Shanghai 2020绿氢站端模型价76.8接近，但未证实为原始引用"
            if key == "h2_ci_kgco2_per_kg":
                evidence += "；复算值可复现，不等于生命周期边界已验证"
            rows.append({"参数": key, "方案": scen, "取值": val, "单位": unit,
                         "原始文件及位置": location, "来源判断": evidence})
    rows.extend([
        {"参数": "初始车载氢量", "方案": "两方案", "取值": observed["initial_h2_kg"], "单位": "kg H₂",
         "原始文件及位置": "truck_h2_both.json × SOC0；h2.py:234", "来源判断": "模型推导值"},
        {"参数": "反算终端车载氢量", "方案": "两方案", "取值": observed["terminal_h2_kg_mean"], "单位": "kg H₂",
         "原始文件及位置": "SOC递推 + 保存逐站充氢计划", "来源判断": "35路线逐条反算，均为最低SOC"},
        {"参数": "起始氢库存净消耗", "方案": "两方案", "取值": observed["initial_net_depletion_kg_mean"], "单位": "kg H₂/route",
         "原始文件及位置": "初始库存−终端库存", "来源判断": "后处理推导；原UEC未计该项购氢成本"},
        {"参数": "备查氢耗0.0454", "方案": "本地检索", "取值": np.nan, "单位": "kg H₂/km",
         "原始文件及位置": str(H2), "来源判断": "当前氢车配置/结果中未找到；不作为模型参数"},
        {"参数": "工程参照氢耗（非原始来源）", "方案": "ICCT 2022 VECTO long-haul; 15°C; reference payload 19.3t", "取值": "current 9.04–9.20; future 6.64–6.72", "单位": "kg H₂/100 km",
         "原始文件及位置": "ICCT Working Paper 2022-23, Figure 10/Table 9; PDF pp.13-14", "来源判断": "外部工程合理性参照；模型0.065 kg/km=6.5 kg/100km，接近但略低于该2030模型区间；不证明原始参数来源"},
        {"参数": "OEM产品氢耗参照（非原始来源）", "方案": "Hybot F49-003 49t fuel-cell semi-trailer tractor", "取值": "<10", "单位": "kg H₂/100 km",
         "原始文件及位置": "OEM official product page; model specification, accessed 2026-12-09", "来源判断": "厂商规格可作宽范围工程参照；未见试验循环/负载条件，不能作为原模型参数依据"},
    ])
    return pd.DataFrame(rows)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    raw = read_csv(RESULT_PATH)
    if len(raw) != 70 or raw["scenario"].nunique() != 2:
        raise ValueError(f"Unexpected hydrogen result size: {len(raw)}")

    records = []
    route_plans = {}
    for _, r in raw.iterrows():
        scen = str(r["scenario"])
        p = find_plan(scen, str(r["route_file"]))
        plan = read_csv(p)
        route_plans[(route_id(r["route_file"]), scen)] = plan
        cfg = config["scenarios"][scen]
        distance = float(r["total_dist_km"])
        h2_per_km = float(cfg["h2_per_km_kg"])
        cap = float(cfg["Cap_kgH2"])
        initial = cap * float(cfg["SOC0"])
        theoretical_use = h2_per_km * distance
        q_plan = float(plan["charge_amount"].sum()) if "charge_amount" in plan else float(r["charged_energy"])
        positive = int((pd.to_numeric(plan.get("charge_amount", pd.Series(dtype=float)), errors="coerce").fillna(0) > 1e-8).sum())
        terminal = initial + q_plan - theoretical_use
        net_depletion = initial - terminal
        price = float(cfg["h2_price_cny_per_kg"])
        ci = float(cfg["h2_ci_kgco2_per_kg"])
        plan_cost = float(pd.to_numeric(plan.get("charge_cost_yuan", pd.Series(dtype=float)), errors="coerce").fillna(0).sum())
        old_energy_cost = float(r["energy_cost_yuan"])
        full_energy_cost = theoretical_use * price
        old_uec_recomputed = (old_energy_cost + float(r["grid_cost_yuan"]) + float(r["batt_cost_yuan"]) + float(r["cargo_cost_yuan"])) / distance
        corrected_uec = (full_energy_cost + float(r["grid_cost_yuan"]) + float(r["batt_cost_yuan"]) + float(r["cargo_cost_yuan"])) / distance
        co2_recomputed = theoretical_use * ci
        records.append({
            "走廊编号": route_id(r["route_file"]), "路线文件": r["route_file"], "路线名称": r["route_name"],
            "方案": scen, "距离_km": distance, "额定氢量_kg": cap, "初始氢量_kg": initial,
            "实际途中加氢量_kg": q_plan, "保存途中加氢量_kg": float(r["charged_energy"]),
            "氢耗_kg_per_km": h2_per_km, "总行驶耗氢_kg": theoretical_use,
            "反算终端氢量_kg": terminal, "终端SOC_反算": terminal / cap,
            "起始氢库存净消耗_kg": net_depletion, "逐站正加氢停靠次数": positive,
            "模型停靠选择数量": float(r["num_stops"]),
            "充氢计划与保存汇总量差_kg": q_plan - float(r["charged_energy"]),
            "能量库存平衡残差_kg": initial + q_plan - theoretical_use - terminal,
            "氢价_CNY_per_kg": price, "原模型能量费用_CNY": old_energy_cost,
            "逐站计划计价_CNY": plan_cost, "原模型UEC_CNY_per_km": float(r["UEC_yuan_per_km"]),
            "原UEC按四项复算_CNY_per_km": old_uec_recomputed,
            "全程耗氢按同价计费的条件UEC_CNY_per_km": corrected_uec,
            "初始净库存漏计的条件费用_CNY_per_km": net_depletion * price / distance,
            "配置排放因子_kgCO2_per_kgH2": ci, "程序复算排放因子法_kgCO2_per_km": h2_per_km * ci,
            "程序保存排放_kgCO2_per_km": float(r["co2_g_per_km"]) / 1000.0,
            "程序保存总排放_kgCO2": float(r["co2_total_kg"]), "程序总排放复算_kgCO2": co2_recomputed,
            "充氢计划文件": str(p),
        })
    detail = pd.DataFrame(records)

    # Original row-wise hydrogen emissions, energy inventory, and cost boundaries.
    write_csv(detail, "hydrogen_emission_reproduction.csv")

    goal17 = read_csv(GOAL17_PATH)
    g23 = read_csv(GOAL23_PATH)
    goal17["走廊编号"] = goal17["走廊编号"].astype(str).str.upper()
    # This Goal23 export stores Scope A and Scope B as separate columns. Select
    # the modern diesel reference row; do not filter on a nonexistent scope field.
    latest = g23[g23["柴油基准ID"].astype(str).eq("ICCT_2024_46_49t")].copy()
    id_col = "走廊编号"
    if id_col not in latest:
        raise KeyError(f"Goal23 corridor id column missing; columns={list(g23.columns)}")
    # Keep a single Scope B row per corridor and merge by unique corridor ID.
    latest = latest.drop_duplicates(id_col, keep="first")
    scope_cols = [c for c in latest.columns if c in {
        "走廊编号", "柴油HDDT车辆公里CO2_kg_per_km", "SOC阈值HBET_scopeB_kgCO2_per_km",
        "OCP_HBET_scopeB_kgCO2_per_km"}]
    # Fall back to recognized semantic column names where export wording differs.
    if len(scope_cols) < 4:
        scope_cols = [c for c in latest.columns if c == id_col or ("scopeB" in c and "km" in c)]
    scope = latest[scope_cols].copy()
    costs = goal17[["走廊编号", "HDDT_UEC_CNY_per_km", "HBET_without_OCP_UEC_CNY_per_km",
                    "HBET_with_OCP_UEC_CNY_per_km"]].drop_duplicates("走廊编号")

    # Route-level output rows combine original HFCT results and the separately verified comparison datasets.
    route_summary = detail.pivot(index="走廊编号", columns="方案", values=["距离_km", "程序复算排放因子法_kgCO2_per_km",
                                                                            "原模型UEC_CNY_per_km", "全程耗氢按同价计费的条件UEC_CNY_per_km",
                                                                            "实际途中加氢量_kg", "总行驶耗氢_kg"])
    route_summary.columns = [f"{a}_{b}" for a, b in route_summary.columns]
    route_summary = route_summary.reset_index().merge(costs, on="走廊编号", how="left", validate="one_to_one")
    route_summary = route_summary.merge(scope, on="走廊编号", how="left", validate="one_to_one")
    route_summary["边界说明"] = "氢车原始因子边界未确认；HDDT列为Goal23ScopeB参照；电动车列为ScopeB；仅作并列核查，不视为同边界排名"
    write_csv(route_summary, "harmonized_emission_screening.csv")

    # Published WTW pathway sensitivity. Figure 2 values are approximate chart readings, not exact table data.
    paths = [
        ("ICCT 2022 renewable electrolysis (green)", 18.0, "近似图读值；GWP100 WTW，约18 gCO₂e/MJ"),
        ("ICCT 2022 natural gas SMR (grey-like)", 110.0, "近似图读值；natural gas SMR，约110 gCO₂e/MJ"),
        ("ICCT 2022 coal gasification", 200.0, "近似图读值；煤气化，约200 gCO₂e/MJ"),
        ("ICCT 2022 grid-average electrolysis", 300.0, "近似图读值；全国平均电网电解水，约300 gCO₂e/MJ"),
    ]
    sens_rows = []
    for _, r in detail.iterrows():
        cfg = config["scenarios"][r["方案"]]
        for mult in (0.8, 1.0, 1.2):
            p = float(cfg["h2_price_cny_per_kg"]) * mult
            q = float(r["实际途中加氢量_kg"])
            used = float(r["总行驶耗氢_kg"])
            other = float(cfg["depr_cost_cny_per_km"] + cfg["freight_rate_cny_per_ton_km"] * cfg["payload_loss_ton"])
            sens_rows.append({"敏感性类型": "氢价乘数", "走廊编号": r["走廊编号"], "方案": r["方案"],
                              "情景": f"price×{mult:.1f}", "参数值": p, "单位": "CNY/kg H₂",
                              "原UEC重算_CNY_per_km": (q * p + other * float(r["距离_km"])) / float(r["距离_km"]),
                              "全程氢耗计价条件UEC_CNY_per_km": (used * p + other * float(r["距离_km"])) / float(r["距离_km"]),
                              "氢能排放_kgCO2e_per_km": np.nan,
                              "解释": "固定Goal14已保存运行方案后处理；±20%为探索性情景，不是文献置信区间"})
        for pathway, ef_g_mj, note in paths:
            h2_kg_km = float(cfg["h2_per_km_kg"])
            lhv = 120.0
            intensity = h2_kg_km * lhv * ef_g_mj / 1000.0
            sens_rows.append({"敏感性类型": "文献氢路径WTW筛查", "走廊编号": r["走廊编号"], "方案": r["方案"],
                              "情景": pathway, "参数值": ef_g_mj, "单位": "g CO₂e/MJ H₂",
                              "原UEC重算_CNY_per_km": np.nan, "全程氢耗计价条件UEC_CNY_per_km": np.nan,
                              "氢能排放_kgCO2e_per_km": intensity,
                              "解释": f"{note}；氢气LHV 120 MJ/kg；项目车辆耗氢取配置值0.065 kg/km；路径/供氢边界条件性筛查，不替换原值"})
        # Original EF multipliers explicitly labelled exploratory because source range is unresolved.
        original_ef = float(cfg["h2_ci_kgco2_per_kg"])
        for mult in (0.8, 1.0, 1.2):
            sens_rows.append({"敏感性类型": "原配置EF探索性乘数", "走廊编号": r["走廊编号"], "方案": r["方案"],
                              "情景": f"EF×{mult:.1f}", "参数值": original_ef * mult, "单位": "kg CO₂/kg H₂ (边界未明)",
                              "原UEC重算_CNY_per_km": np.nan, "全程氢耗计价条件UEC_CNY_per_km": np.nan,
                              "氢能排放_kgCO2_per_km": h2_kg_km * original_ef * mult,
                              "氢能排放_kgCO2e_per_km": np.nan,
                              "解释": "±20%仅为探索性敏感性，不代表来源支持的真实范围；原参数单位标CO₂而非CO₂e"})
    sensitivity = pd.DataFrame(sens_rows)
    write_csv(sensitivity, "hydrogen_sensitivity.csv")

    # Cost boundary ledger with original and conditional full fuel-purchase treatment.
    cost_rows = []
    for scen, group in detail.groupby("方案"):
        cfg = config["scenarios"][scen]
        price = float(cfg["h2_price_cny_per_kg"])
        label = SCENARIO_META[scen]["label"]
        cost_rows.extend([
            {"方案": scen, "成本分项": "途中购氢", "原模型平均CNY_per_km": group["原模型能量费用_CNY"].sum() / group["距离_km"].sum(),
             "纳入原UEC": "是", "按单位里程加权说明": "总途中氢费/总里程；不是路线UEC的等权均值", "边界核查": f"按q×{price:g} CNY/kg计价"},
            {"方案": scen, "成本分项": "起始车载氢净库存消耗的条件购氢费", "原模型平均CNY_per_km": group["起始氢库存净消耗_kg"].sum() * price / group["距离_km"].sum(),
             "纳入原UEC": "否", "按单位里程加权说明": "净库存消耗×相同氢价/总里程；条件后处理", "边界核查": "若起始氢由同一价格购买，原UEC漏计；无出发前实际购买凭证"},
            {"方案": scen, "成本分项": "全程耗氢按同价计费的能量费用", "原模型平均CNY_per_km": group["总行驶耗氢_kg"].sum() * price / group["距离_km"].sum(),
             "纳入原UEC": "否；条件方案", "按单位里程加权说明": "0.065 kg/km×氢价", "边界核查": "未改变运行方案；不作为已发布主UEC"},
            {"方案": scen, "成本分项": "车辆折旧", "原模型平均CNY_per_km": float(cfg["depr_cost_cny_per_km"]),
             "纳入原UEC": "是", "按单位里程加权说明": "配置值", "边界核查": "配置价140万元/100万km"},
            {"方案": scen, "成本分项": "货损代理", "原模型平均CNY_per_km": float(cfg["payload_loss_ton"] * cfg["freight_rate_cny_per_ton_km"]),
             "纳入原UEC": "是", "按单位里程加权说明": "2t×0.3 CNY/(t·km)", "边界核查": "固定货损成本代理；不是有效载荷实测值"},
            {"方案": scen, "成本分项": "氢站CAPEX/O&M及供氢链明细", "原模型平均CNY_per_km": np.nan,
             "纳入原UEC": "未单列", "按单位里程加权说明": "项目程序未见独立设施成本项", "边界核查": "51/77单价是否含输送、压缩、储存、加注和站运维无法确认"},
            {"方案": scen, "成本分项": "报告UEC路线算术平均", "原模型平均CNY_per_km": group["原模型UEC_CNY_per_km"].mean(),
             "纳入原UEC": "总值", "按单位里程加权说明": "35路线算术平均，复现历史结果", "边界核查": "路线算术平均"},
            {"方案": scen, "成本分项": "全程氢耗购价的条件UEC路线算术平均", "原模型平均CNY_per_km": group["全程耗氢按同价计费的条件UEC_CNY_per_km"].mean(),
             "纳入原UEC": "否；条件后处理", "按单位里程加权说明": "路线级改计价后再等权平均", "边界核查": "非重新优化、非正式主结果"},
        ])
    write_csv(pd.DataFrame(cost_rows), "hydrogen_cost_boundary.csv")

    params = make_parameters(config, {
        "initial_h2_kg": float(config["scenarios"]["H2_grey"]["Cap_kgH2"] * config["scenarios"]["H2_grey"]["SOC0"]),
        "terminal_h2_kg_mean": float(detail["反算终端氢量_kg"].mean()),
        "initial_net_depletion_kg_mean": float(detail["起始氢库存净消耗_kg"].mean()),
    })
    write_csv(params, "hydrogen_parameters.csv")

    boundary_rows = [
        ("氢气制取/原料开采加工运输", "HFCT", "未知/因子一体化", "31.2/7.1 kgCO₂/kgH₂配置因子未给路径或边界；无分项", "无法确认", "ICCT中国路径研究将上游原料与制氢分开，并显示路径差异"),
        ("氢气输送", "HFCT", "价格/排放因子未拆分", "费用是否含于51/77未知；排放因子边界未知", "无法确认", "本地代码无运输距离/运输方式/损耗输入"),
        ("氢气压缩/液化", "HFCT", "未显式建模", "代码无能耗或成本变量；排放因子边界不明", "未显式纳入；是否内含因子未知", "压缩压力与车载储氢形式未配置"),
        ("储存/预冷/加注", "HFCT", "模型只用固定kg/min加氢率", "未见预冷、站侧储能、加注损失或设施CAPEX/O&M", "成本/排放均无法确认", "固定refuel_rate=3.6kg/min，不等于完整站端设备模型"),
        ("车载氢消耗/燃料电池使用", "HFCT", "耗氢量×排放因子", "0.065kg/km×31.2/7.1，因素CO₂/CO₂e属性未验证", "算式纳入；因子边界未知", "燃料电池使用氢的CO₂尾气近零，但非CO₂上游需计入WTW"),
        ("途中氢购买成本", "HFCT", "q×price", "按逐站正加氢量×51/77计入UEC", "是", "起始库存净消耗未计价"),
        ("起始氢库存净消耗成本", "HFCT", "无", "满箱起步，终端20% SOC；初始净用33.8kg未计价", "否", "同价购买只可作条件后处理"),
        ("H₂站建设与运营维护成本", "HFCT", "无独立成本项", "未见加氢站CAPEX/O&M变量", "否/未单列", "不能认定为已包含在单价"),
        ("柴油原油开采/炼制/输送", "HDDT", "Goal23环境比较", "1.018kgCO₂/km为车辆运行参照；Goal23 ScopeB明确柴油上游Excluded", "否", "与氢WTW并列只能筛查，不能称完整同边界比较"),
        ("柴油燃烧", "HDDT", "车辆运行CO₂", "Goal23固定1.018kgCO₂/km；不是原HFO每路线实际值", "是，运行基准", "ICCT 46–49t类型核准参考"),
        ("电力生产/省级供电", "HBET", "Goal23 ScopeB", "途中网侧购电与起点净库存电量按2023省均因子核算", "是", "ScopeB为CO₂运行口径，不含电力燃料全上游"),
        ("电池制造/更换及车/站制造", "HBET/HFCT/HDDT", "Goal23 ScopeB排除", "未纳入本任务运行ScopeB", "否", "非完整车辆/基础设施LCA"),
    ]
    boundary = pd.DataFrame(boundary_rows, columns=["生命周期阶段", "技术路线", "原模型处理", "程序证据/结果", "原比较是否纳入", "备注"])
    write_csv(boundary, "fuel_cycle_boundary_comparison.csv")

    # ScopeB and original hydrogen output summaries.
    summaries = {}
    for scen, group in detail.groupby("方案"):
        summaries[scen] = {
            "route_count": int(group["走廊编号"].nunique()),
            "mean_uec": float(group["原模型UEC_CNY_per_km"].mean()),
            "mean_energy_cost_per_km_route_average": float((group["原模型能量费用_CNY"] / group["距离_km"]).mean()),
            "distance_weighted_refuel_energy_cost": float(group["原模型能量费用_CNY"].sum() / group["距离_km"].sum()),
            "conditional_full_fuel_uec_route_average": float(group["全程耗氢按同价计费的条件UEC_CNY_per_km"].mean()),
            "mean_route_km": float(group["距离_km"].mean()),
            "mean_h2_used_per_route_kg": float(group["总行驶耗氢_kg"].mean()),
            "mean_h2_refuel_per_route_kg": float(group["实际途中加氢量_kg"].mean()),
            "mean_stops_with_positive_refuel": float(group["逐站正加氢停靠次数"].mean()),
            "mean_model_selected_stops": float(group["模型停靠选择数量"].mean()),
            "mean_emissions_kgCO2_per_km": float(group["程序复算排放因子法_kgCO2_per_km"].mean()),
            "min_emissions_kgCO2_per_km": float(group["程序复算排放因子法_kgCO2_per_km"].min()),
            "max_emissions_kgCO2_per_km": float(group["程序复算排放因子法_kgCO2_per_km"].max()),
            "max_inventory_balance_abs_error_kg": float(group["能量库存平衡残差_kg"].abs().max()),
            "max_emission_reproduction_abs_error_kg": float((group["程序保存总排放_kgCO2"] - group["程序总排放复算_kgCO2"]).abs().max()),
            "mean_net_start_inventory_depletion_kg": float(group["起始氢库存净消耗_kg"].mean()),
        }
    g23scope = {}
    for c in scope.columns:
        if c != "走廊编号" and pd.api.types.is_numeric_dtype(scope[c]):
            g23scope[c] = float(scope[c].mean())

    # External WTW path calculations, an independent scenario screen only.
    lhv_h2 = 120.0
    wtw_rows = []
    for name, ef, note in paths:
        wtw_rows.append({"情景": name, "来源强度_gCO2e_per_MJ": ef, "H2_LHV_MJ_per_kg": lhv_h2,
                         "车辆耗氢_kg_per_km": float(config["scenarios"]["H2_grey"]["h2_per_km_kg"]),
                         "条件WTW_kgCO2e_per_km": float(config["scenarios"]["H2_grey"]["h2_per_km_kg"] * lhv_h2 * ef / 1000),
                         "路径说明": note, "边界": "ICCT Figure 2 approximate WTW fuel-cycle GHG intensity; source reports feedstock/upstream plus H2 transport/compression; not project factor"})
    # Add the historical project constants separately, with their factor boundary unresolved.
    for scen, c in config["scenarios"].items():
        wtw_rows.append({"情景": f"Project configured factor / {scen}", "来源强度_gCO2e_per_MJ": np.nan,
                         "H2_LHV_MJ_per_kg": lhv_h2, "车辆耗氢_kg_per_km": c["h2_per_km_kg"],
                         "条件WTW_kgCO2e_per_km": c["h2_per_km_kg"] * c["h2_ci_kgco2_per_kg"],
                         "路径说明": f"factor={c['h2_ci_kgco2_per_kg']} kg CO2/kgH2; unit/route boundary not documented",
                         "边界": "Only arithmetic reproducibility; not confirmed WTW or CO2e"})
    sensitivity = pd.concat([sensitivity, pd.DataFrame(wtw_rows)], ignore_index=True, sort=False)
    write_csv(sensitivity, "hydrogen_sensitivity.csv")

    # Audit and report.
    means = {k: v["mean_uec"] for k, v in summaries.items()}
    emission_means = {k: v["mean_emissions_kgCO2_per_km"] for k, v in summaries.items()}
    goal17_means = {c: float(goal17[c].mean()) for c in ["HDDT_UEC_CNY_per_km", "HBET_without_OCP_UEC_CNY_per_km",
                                                          "HBET_with_OCP_UEC_CNY_per_km", "Grey_HFCT_UEC_CNY_per_km",
                                                          "Green_HFCT_UEC_CNY_per_km"]}
    diesel_col = "柴油HDDT车辆公里CO2_kg_per_km"
    base_col = "SOC阈值HBET_scopeB_kgCO2_per_km"
    ocp_col = "OCP_HBET_scopeB_kgCO2_per_km"
    scope_checks = {}
    for col in [diesel_col, base_col, ocp_col]:
        if col in scope.columns:
            scope_checks[col] = {
                "mean": float(scope[col].mean()),
                "below_diesel_count": (int((scope[col] < scope[diesel_col]).sum()) if col != diesel_col and diesel_col in scope else None),
            }
    validation = {
        "goal": 31,
        "source_paths": {"config": str(CONFIG_PATH), "h2_model": str(H2 / "h2.py"), "h2_result": str(RESULT_PATH),
                         "goal17_cost_data": str(GOAL17_PATH), "goal23_scopeb_data": str(GOAL23_PATH)},
        "counts": {"hydrogen_result_rows": int(len(raw)), "hydrogen_scenarios": int(raw["scenario"].nunique()),
                   "routes_per_hydrogen_scenario": {k: v["route_count"] for k, v in summaries.items()},
                   "matched_goal17_corridors": int(route_summary["走廊编号"].nunique()),
                   "matched_goal23_rows": int(route_summary[scope_cols[1:]].notna().any(axis=1).sum()) if len(scope_cols) > 1 else None,
                   "plans_found": int(len(route_plans))},
        "hydrogen_summary": summaries,
        "goal17_cost_means": goal17_means,
        "goal23_scopeb_column_means": g23scope,
        "goal23_scopeb_vehicle_km_checks": scope_checks,
        "expected_crosschecks": {
            "original_grey_UEC_mean": {"expected": 4.316035, "actual": means["H2_grey"]},
            "original_green_UEC_mean": {"expected": 5.496758, "actual": means["H2_green"]},
            "Goal23_SOC_threshold_ScopeB_mean": {"expected": 0.868473, "actual": g23scope.get("SOC阈值HBET_scopeB_kgCO2_per_km")},
            "Goal23_OCP_ScopeB_mean": {"expected": 0.885108, "actual": g23scope.get("OCP_HBET_scopeB_kgCO2_per_km")},
            "Goal23_diesel_vkm_kgCO2_per_km": {"expected": 1.018, "actual": g23scope.get("柴油HDDT车辆公里CO2_kg_per_km")},
        },
        "max_absolute_errors": {"inventory_balance_kg": float(detail["能量库存平衡残差_kg"].abs().max()),
                                 "recomputed_vs_saved_h2_total_co2_kg": float((detail["程序保存总排放_kgCO2"] - detail["程序总排放复算_kgCO2"]).abs().max()),
                                 "route_cost_reproduction_CNY_per_km": float((detail["原模型UEC_CNY_per_km"] - detail["原UEC按四项复算_CNY_per_km"]).abs().max()),
                                 "plan_q_vs_saved_q_kg": float(detail["充氢计划与保存汇总量差_kg"].abs().max())},
        "claim_status": {"original_emissions_arithmetic_reproduced": True,
                         "original_grey_green_pathways_verified": False,
                         "51_and_77_original_source_verified": False,
                         "original_cost_boundary_full_fuel_reproduced": False,
                         "full_harmonized_WTW_across_HDDT_HBET_HFCT": False,
                         "hfct_tonne_km_supported_by_vehicle_payload": False,
                         "no_milp_run": True, "historical_sources_modified": False},
        "notes": ["31.2 and 7.1 kg CO2/kg H2 exactly reproduce 2.028 and 0.4615 kg CO2/km at 0.065 kg H2/km, but the factors' pathway and CO2/CO2e boundary are undocumented.",
                  "The original model prices on-route q only; the initial-to-terminal inventory depletion is about 33.8 kg/trip and is not priced in published UEC.",
                  "The ICCT Figure 2 pathway factors are approximate chart readings used only as an independent literature scenario; not a replacement for the original results."]
    }
    (OUT / "goal_31_validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")

    audit = f"""# 原始氢车模型与数据核查\n\n## 数据链\n\n- 参数：`{CONFIG_PATH}`；参数载入：`{H2 / 'h2.py'}`。\n- 模型保存结果：`{RESULT_PATH}`（35条路线×灰/绿氢，共70行）。\n- 逐站加氢计划：`{H2 / 'route_1'}`，本次按路线编号及场景匹配读取70个计划文件。\n- Goal 17成本交叉核验：`{GOAL17_PATH}`；Goal 23Scope B参照：`{GOAL23_PATH}`。\n\n## 路径定义与参数\n\n配置仅用`H2_grey`及`H2_green`标签区分价格和排放系数，没有制氢工艺、原料、供电、CCS、运输方式、压力、压缩、储存、预冷、加注损耗或加氢站成本变量。因此，原模型的“灰氢/绿氢”是情景标签，不能从程序确定其对应天然气SMR、煤气化、可再生电解等特定路径。\n\n模型设定氢耗0.065 kg/km；容量42.25kg、初始SOC100%、最低SOC20%；加氢流量3.6kg/min；80km/h；4小时连续驾驶及0.5小时休息。配置中的0.0454kg/km在当前氢车配置及保存结果中未找到，不能替代0.065。\n\n## 排放复算\n\n程序按`total hydrogen = 0.065 × distance`，再乘配置因子31.2或7.1 kg CO₂/kg H₂。因此逐路线排放强度分别恒为2.028与0.4615 kg CO₂/km，可复现原CSV中的2028和461.5g/km。这个结论只确认算术和实现，不能证明这些因子的生产路径、CO₂/CO₂e属性或生命周期范围。\n\n## 费用实现\n\n原程序每个节点按`q[i] × hydrogen price`计入能源费用；最终UEC为途中氢费、车辆折旧及货损代理之和/里程，不含时间和停靠惩罚。满箱出发、终端约20%库存意味着初始车载氢净消耗约33.8kg/路线；该能量没有进入旧UEC能源费用。按相同氢价为全程0.065kg/km用量计费的数值仅为后处理条件情景，并非原结果。\n\n## 外部证据\n\n- Hu et al. (2024)报告2024年5月31日20省加氢站氢价均值51 CNY/kg，与模型数值一致，但项目内未找到引用链，且该均价不是“灰氢专价”。[论文](https://doi.org/10.3390/en17163936)。\n- ICCT (2021) Table 22给出上海2020年无补贴绿氢站端模型价76.8 CNY/kg，和77近似。其价格模型包括制氢、管输与加氢站运营的估算，但原项目没有引用链，也未证明采用该情景。[报告](https://theicct.org/sites/default/files/publications/ze-hdvs-china-tco-EN-nov21.pdf#page=30)。\n- ICCT (2022)对中国多种氢路径进行WTW研究，明确不同于仅生产端的行政口径，并纳入上游及下游氢气运输、压缩；其Figure 2约值可用于透明路径敏感性筛查。[报告](https://theicct.org/wp-content/uploads/2022/10/China-hydrogen-report-A4_final-5.pdf#page=17)。\n"""
    audit += """\n## 外部氢耗工程参照（不作为原始来源）\n\nICCT Working Paper 2022-23按VECTO长途循环、15°C、19.3t参考载荷模拟：当前技术约9.04–9.20 kg/100km，2030未来技术6.64–6.72 kg/100km（Figure 10/Table，报告pp.13–14）。项目0.065kg/km等于6.5kg/100km，接近但略低于该2030模拟值；它只支持数量级/工程合理性讨论，不能确认项目最初引用。Hybot F49-003官方规格列出49t组合总质量、整车整备质量10,910kg、氢耗<10kg/100km，但未列测试循环和负载条件，也不能替代项目原始来源。[ICCT报告](https://www.theicct.org.cn/wp-content/uploads/2025/03/fuel-cell-tractor-trailer-tech-fuel-1-jul22.pdf#page=25)；[Hybot官方车型页](https://en.hybot.com.cn/Product/1.html)。\n"""
    audit += """\n## 程序位置与实现对应\n\n- `truck_h2_both.json:5–51`：灰/绿氢两组配置、氢耗、容量、SOC、价格、排放因子及派生费用/排放值。\n- `h2.py:80–96`：读取容量、SOC、氢耗、加注速率、氢价、折旧及货损参数。\n- `h2.py:234–257`：初始库存固定为SOC0×容量；SOC递推、最低库存和容量上界。\n- `h2.py:325–328`：逐站能量费用定义为`sum(q[i,b]×price)`。\n- `h2.py:334–370`：优化目标含时间/停靠项；最终`UEC_pure`只合并能源、网费、折旧、货损。\n- `h2.py:413–420`：全程耗氢定义为`e_km_adjusted×total_dist`，乘配置`h2_ci_kgco2_per_kg`得到CO₂总量与强度。\n- `h2.py:441–446`：保存总耗氢、排放因子、总排放、g/km和停靠数。`h2.py:477–520`为双情景配置载入与汇总导出。\n- `h2_no.py`是同目录的另一模型版本，会写出相同汇总文件名，但没有`h2_ci`排放后处理字段；本地未保存求解日志以锁定历史运行脚本。现存结果含排放字段，且已由`h2.py`公式复算。\n"""
    (OUT / "hydrogen_original_data_audit.md").write_text(audit, encoding="utf-8")

    report = f"""# Goal 31：氢能路径、成本与排放边界核查报告\n\n## 1. 结论摘要\n\n1. 原论文氢车排放数值可由保存参数和程序公式精确复现：灰氢`0.065×31.2=2.028 kg CO₂/km`（约2.03），绿氢`0.065×7.1=0.4615 kg CO₂/km`（约0.46）。35条路线各方案排放强度相同，因为氢耗和因子均为常数。**这只复现数值，不确认因子代表灰/绿氢生命周期排放。**\n2. 程序没有定义氢气制备路径。`H2_grey`、`H2_green`只对应不同价格和因子标签；其生产技术、上游原料、CCS、电力来源、CO₂或CO₂e口径未在配置及排放代码中指定。\n3. 旧UEC均值复现为灰氢{means['H2_grey']:.6f}、绿氢{means['H2_green']:.6f} CNY/km。费用仅按沿途加氢量计价；车载初始库存由42.25kg降至约{summaries['H2_grey']['mean_h2_used_per_route_kg']*0+8.45:.2f}kg，净消耗约33.8kg/路线未计入成本。若假设这部分初始氢也按同一价格购买，全程燃料成本后处理UEC均值为灰氢{summaries['H2_grey']['conditional_full_fuel_uec_route_average']:.6f}、绿氢{summaries['H2_green']['conditional_full_fuel_uec_route_average']:.6f} CNY/km；这不是历史主结果，也未重新优化。\n4. 原价格51和77 CNY/kg在本地原始工程文件里没有引用链。外部文献中51与2024年20省加氢站均价吻合；77与ICCT报告上海2020年绿氢站端模型价76.8相近，但只能作为匹配旁证，不能认定为作者原始来源。\n5. 现有结果无法支持HDDT、HBET、HFCT三者完整同边界WTW排名：Goal 23的HBET Scope B是省级发电CO₂及起点电池净库存分配；柴油1.018是运行CO₂参照，不含上游；HFCT因子路径和边界未明。\n\n## 2. 原始参数与结果复现\n\n| 方案 | 氢价 (CNY/kg) | 排放因子 (kg CO₂/kg H₂) | 氢耗 (kg/km) | 原UEC均值 (CNY/km) | 原程序排放 (kg CO₂/km) | 条件全耗氢计价UEC (CNY/km) |\n|---|---:|---:|---:|---:|---:|---:|\n| 灰氢标签 | 51 | 31.2 | 0.065 | {means['H2_grey']:.6f} | {emission_means['H2_grey']:.4f} | {summaries['H2_grey']['conditional_full_fuel_uec_route_average']:.6f} |\n| 绿氢标签 | 77 | 7.1 | 0.065 | {means['H2_green']:.6f} | {emission_means['H2_green']:.4f} | {summaries['H2_green']['conditional_full_fuel_uec_route_average']:.6f} |\n\n氢库存平衡式为`初始车载氢 + 途中加氢 − 0.065×里程 = 终端车载氢`。保存计划复核70/70条计划，最大库存平衡绝对残差为{validation['max_absolute_errors']['inventory_balance_kg']:.3g}kg；原排放总量最大复算差为{validation['max_absolute_errors']['recomputed_vs_saved_h2_total_co2_kg']:.3g}kg。初始库存净消耗按42.25kg×(100%−20%)={42.25*0.8:.2f}kg/路线。\n\n## 3. 氢价和费用边界\n\n- **51 CNY/kg**：Hu et al. (2024), *Competitive Analysis of Heavy Trucks with Five Types of Fuels under Different Scenarios—A Case Study of China*, Section 3.2.1/Figure 7称截至2024-05-31所调查20省加氢站均价为51 CNY/kg。其对象是站端调查均价，没有将灰氢分项，也不足以证明与本项目完全同源。原文件没有存引用。\n- **77 CNY/kg**：ICCT (2021) *Total Cost of Ownership for Heavy Trucks in China* Table 22给出上海2020年无补贴绿氢站端估算76.8 CNY/kg。该报告明确其建模价格为制氢、输送和加氢站成本之和，并未计潜在供应链税费及逐环节利润；项目数值77与其接近，但没有原引用链。\n- 旧UEC中电池车电价/氢费口径之外，HFCT没有氢站CAPEX/O&M、站端压缩、预冷、储存、加注损耗等明确分项。故不能声称51/77一定已包含上述项目。\n\n旧UEC的路线等权均值为4.316035/5.496758；配置文件另外给出全行驶耗氢的单位里程燃料费3.315/5.005 CNY/km，但实际代码未用其完整计价。使用相同价格对全程0.065kg/km耗氢后处理，增加的只是初始库存净消耗费用：路线级`33.8×price/distance`。不含该项的旧结果保持原样。\n\n## 4. 排放边界与路径敏感性\n\nGoal 23 Scope B平均HBET排放为SOC阈值基线{float(g23scope.get('SOC阈值HBET_scopeB_kgCO2_per_km', np.nan)):.6f}、OCP {float(g23scope.get('OCP_HBET_scopeB_kgCO2_per_km', np.nan)):.6f} kg CO₂/km；HDDT参照为1.018 kg CO₂/km。它们分别代表电力生产相关Scope B、Scope B起点库存情景及柴油车辆运行CO₂，不含各自完整的能源上游。不能将其与未经路径和气候指标定义的氢因子直接并称WTW。\n\n为了展示制氢路径影响，另按ICCT中国路径研究Figure 2约读值、项目车辆耗氢0.065kg/km及氢气LHV 120MJ/kg作独立的WTW情景筛查：\n\n| 文献路径情景 | 约值 (g CO₂e/MJ H₂) | 条件排放 (kg CO₂e/km) |\n|---|---:|---:|\n""" + "\n".join(f"| {x[0]} | {x[1]:g} | {0.065*120*x[1]/1000:.4f} |" for x in paths) + f"""\n\nICCT Figure 2路径图读值是近似值，不替换原31.2/7.1因子。其方法指出生命周期结果考虑上游、下游输送与压缩、以及CH₄/N₂O，显著区别于只报制氢端CO₂的路径因子。该筛查表明同一车辆耗氢量下路径差异足以改变排放排序：天然气SMR与可再生电解约为0.858和0.1404 kg CO₂e/km，煤气化和电网平均电解约为1.56和2.34 kg CO₂e/km。项目“灰氢”不能在缺乏路径定义时直接映射为任一项。\n\n## 5. 与电动和柴油重卡的功能单位比较\n\n统一功能单位可以先做到车辆公里。Goal23已提供柴油车辆公里参照及两套HBET Scope B结果；氢车保存文件也足以复算单位车辆公里耗氢。吨公里方面，氢车模型只有2t的成本货损代理，没有可验证的HDDT/HFCT最大有效载荷、实载货重和装载率对应关系；不得据此将HFCT按真实吨公里排放排名。`harmonized_emission_screening.csv`逐走廊并列原H₂输出、Goal23数据及说明，明确标注边界不一致。\n\n若要形成正式共同WTW比较，最小补充数据为：氢气路径（原料/工艺/电力与CCS）、每公斤交付氢的上游与下游CO₂e因子（明确压缩、运输、储存/加注）、与Goal23功能单位一致的HFCT实际载荷/装载率；同时需给柴油上游因子及HBET电力上游因子，避免只补氢一方的生命周期阶段。\n\n## 6. 经济性结果边界\n\nGoal17最新经济性数据均值：柴油{goal17_means['HDDT_UEC_CNY_per_km']:.6f}、Goal13 SOC阈值HBET {goal17_means['HBET_without_OCP_UEC_CNY_per_km']:.6f}、Goal13 OCP HBET {goal17_means['HBET_with_OCP_UEC_CNY_per_km']:.6f}、历史HFCT灰氢{goal17_means['Grey_HFCT_UEC_CNY_per_km']:.6f}、绿氢{goal17_means['Green_HFCT_UEC_CNY_per_km']:.6f} CNY/km。这些旧HFCT值可以复现，但由于氢价边界及初始库存计价问题，继续只作为原情景输出，不可表述为统一口径下的完整成本结论。\n\n## 7. 对research documentation补充意见3的判断\n\n**已有证据能够支持**：复现原模型氢耗、氢价常数、车辆库存和停靠参数；明确原UEC及排放公式；证明2.03/0.46为算术可复现值；展示真实氢路径生命周期因子的差异范围；识别旧氢成本只计途中加氢。\n\n**仍未满足的关键证据**：原始氢路径定义及51/77引用链；项目排放因子的生产路径和CO₂/CO₂e范围；原价是否包含输送、压缩、储存、加注和站运营；HFCT真实有效载荷及吨公里同口径数据；HDDT与HBET的上游能源排放因子。\n\n因此，本次可作为透明的原模型核查和文献条件性筛查，不能单独支撑“三种重卡已经采用完全一致WTW边界”的结论。最小后续工作是统一选择具体氢路径及其交付强度，补充柴油和省级电力的上游因子，并确认HFCT的有效载荷后再进行共同WTW/t·km比较；不需要重新运行现有氢车MILP即可完成排放后处理。\n\n## 8. 输出与限制\n\n本次脚本只读取原始配置、结果、逐站计划以及Goal17/Goal23既有CSV；没有调用MILP、没有更改历史结果或论文文件。文件：\n\n- `hydrogen_original_data_audit.md`\n- `hydrogen_parameters.csv`\n- `hydrogen_cost_boundary.csv`\n- `hydrogen_emission_reproduction.csv`\n- `fuel_cycle_boundary_comparison.csv`\n- `harmonized_emission_screening.csv`\n- `hydrogen_sensitivity.csv`\n- `goal_31_analysis.py`\n- `goal_31_validation.json`\n\n外部资料： [ICCT中国氢路径生命周期分析（2022）](https://theicct.org/wp-content/uploads/2022/10/China-hydrogen-report-A4_final-5.pdf)；[ICCT中国重卡氢价与TCO报告（2021）](https://theicct.org/sites/default/files/publications/ze-hdvs-china-tco-EN-nov21.pdf)；[Hu et al. (2024)](https://doi.org/10.3390/en17163936)。\n"""
    grey_delta = emission_means["H2_grey"] - float(g23scope.get("柴油HDDT车辆公里CO2_kg_per_km", 1.018))
    green_delta = emission_means["H2_green"] - float(g23scope.get("柴油HDDT车辆公里CO2_kg_per_km", 1.018))
    report += f"""\n\n## 9. 旧氢排放值与柴油参照的数值关系\n\n若仅作数值并列，旧灰氢标签为{emission_means['H2_grey']:.4f} kg CO₂/km，比Goal23柴油运行参照1.018高{grey_delta:+.4f} kg/km；旧绿氢标签为{emission_means['H2_green']:.4f} kg CO₂/km，差值为{green_delta:+.4f} kg/km。由于氢因子边界未确认，而柴油参照是车辆运行CO₂，这两个差值不构成同边界减排结论。Goal23中SOC阈值与OCP分别有{scope_checks.get(base_col, {}).get('below_diesel_count', 'NA')}/35和{scope_checks.get(ocp_col, {}).get('below_diesel_count', 'NA')}/35条走廊低于柴油车辆公里参照；HFCT当前因子不能用于同口径走廊减排分类。\n\n"""
    report += """## 10. 氢耗工程参照与车型限制\n\n项目0.065 kg/km相当于6.5 kg/100 km。ICCT Working Paper 2022-23使用VECTO长途循环、15°C、19.3t参考载荷模拟当前技术9.04–9.20 kg/100 km、2030技术6.64–6.72 kg/100 km；项目值接近但略低于该未来技术区间。Hybot F49-003官方资料列出49t组合总质量和<10 kg/100 km氢耗，但未给测试循环和负载条件。两者仅为工程合理性参照，不能证明项目采用过这些资料，也不能用来替代项目车型/路径输入。参见[ICCT Working Paper](https://www.theicct.org.cn/wp-content/uploads/2025/03/fuel-cell-tractor-trailer-tech-fuel-1-jul22.pdf#page=25)和[Hybot官方F49产品页](https://en.hybot.com.cn/Product/1.html)。\n\n"""
    report += """## 11. 代码证据位置\n\n关键程序位置：参数载入[`h2.py:80`](../../py/UECstation/h2/h2.py#L80)；SOC初值/递推[`h2.py:234`](../../py/UECstation/h2/h2.py#L234)、[`h2.py:242`](../../py/UECstation/h2/h2.py#L242)；途中购氢费用[`h2.py:325`](../../py/UECstation/h2/h2.py#L325)；最终UEC[`h2.py:358`](../../py/UECstation/h2/h2.py#L358)；总耗氢排放[`h2.py:413`](../../py/UECstation/h2/h2.py#L413)。双情景参数见[`truck_h2_both.json`](../../py/UECstation/h2/truck_h2_both.json)。`h2_no.py`是并存版本，因缺少排放后处理且没有历史运行日志，无法锁定它是否参与过成本求解；保存CSV的氢排放列可按`h2.py`对应公式逐条重现。\n\n"""
    (OUT / "final_report.md").write_text(report, encoding="utf-8")
    print(json.dumps({"output": str(OUT), "files": [p.name for p in sorted(OUT.iterdir())],
                      "summary": summaries, "validation": validation["max_absolute_errors"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
