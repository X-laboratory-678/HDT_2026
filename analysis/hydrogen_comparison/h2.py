from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[3] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import os
import glob
import json
import pandas as pd
import numpy as np

from pyomo.environ import (
    ConcreteModel, RangeSet, Var, NonNegativeReals, Binary, NonNegativeIntegers,
    Objective, Constraint, SolverFactory, value, minimize
)


# ------------------ 峰 / 平 / 谷 时间段定义 ------------------
def assign_pfv_band(hour: int) -> int:
    h = int(hour)
    if h in [0, 1, 2, 3, 4, 5, 6, 23]:
        return 0  # 谷
    elif h in [7, 8, 9, 15, 16, 21, 22]:
        return 1  # 平
    else:
        return 2  # 峰


SEG_INFO = [
    (0, 0, 0.0, 7.0), (1, 0, 23.0, 24.0),
    (2, 1, 7.0, 10.0), (3, 1, 15.0, 17.0), (4, 1, 21.0, 23.0),
    (5, 2, 10.0, 15.0), (6, 2, 17.0, 21.0),
]
SEG_IDS = [s[0] for s in SEG_INFO]
SEG_BAND = {s[0]: s[1] for s in SEG_INFO}
SEG_LOW = {s[0]: s[2] for s in SEG_INFO}
SEG_UP = {s[0]: s[3] for s in SEG_INFO}


def _safe_slug(s: str) -> str:
    s = str(s)
    out = []
    for ch in s:
        if ch.isalnum() or ch in ["-", "_"]:
            out.append(ch)
        else:
            out.append("_")
    return "".join(out).strip("_") or "scenario"


def _is_h2_truck(truck: dict) -> bool:
    # Minimal, robust detection for hydrogen scenario configs
    ft = str(truck.get("fuel_type", "")).lower()
    return (
        "cap_kgh2" in {k.lower() for k in truck.keys()} or
        "h2_per_km_kg" in truck or
        ft.startswith("h2")
    )


def optimize_one_route(route_file, prices_df, truck, scenario_name: str = ""):
    print(f"\n===== 正在优化线路: {os.path.basename(route_file)} =====")

    # 1. 读取路线
    try:
        route_df = pd.read_csv(route_file).sort_values("km_marker").reset_index(drop=True)
    except Exception as e:
        print(f"  读取失败: {e}")
        return None

    N = len(route_df)
    if N == 0: return None

    route_name = str(route_df.loc[0, "route"])
    prov = {i: str(route_df.loc[i, "province"]) for i in range(N)}
    km = {i: float(route_df.loc[i, "km_marker"]) for i in range(N)}
    dist = {i: (km[i + 1] - km[i]) if i < N - 1 else 0.0 for i in range(N)}

    # 2. 读取车辆参数 (保持优化结构不变，只切换“能量口径”)：
    #    - 电车: kWh
    #    - 氢车: kgH2
    is_h2 = _is_h2_truck(truck)
    energy_unit = "kgH2" if is_h2 else "kWh"

    if is_h2:
        Cap = float(truck["Cap_kgH2"])
        SOC0 = float(truck["SOC0"])
        SOCm = float(truck["SOCmin"])
        e_km_base = float(truck["h2_per_km_kg"])  # kgH2/km
        v_kmh = float(truck.get("v_kmh", 80.0))

        # 氢车补能时间：用加注速率 (kg/min) 映射到小时/ kg
        refuel_rate = float(truck.get("refuel_rate_kg_per_min", 3.6))
        charge_time_coeff = 1.0 / (refuel_rate * 60.0)  # h/kg

        # 氢价：常数 (不依赖省份/时段)，保持 band 结构但价格函数常数化
        h2_price = float(truck["h2_price_cny_per_kg"])
        grid_cost_per_kWh = 0.0  # 氢车不再叠加“电网电费项”

        # 固定成本：复用 batt_cost_per_km 位置（结构不变）
        batt_cost_per_km = float(truck.get("depr_cost_cny_per_km", truck.get("batt_cost_per_km", 0.0)))
        stop_cost_per_stop = float(truck.get("stop_cost_per_stop", 20.0))
        depart_hour0 = float(truck.get("depart_hour0", 6.0))

        # 载重/货损：氢车按你要求固定扣 2 吨（或 JSON 指定）
        freight_rate = float(truck.get("freight_rate_cny_per_ton_km", 0.3))
        loss_tons = float(truck.get("payload_loss_ton", 2.0))

    else:
        Cap = float(truck["Cap_kWh"])
        SOC0 = float(truck["SOC0"])
        SOCm = float(truck["SOCmin"])

        # 【注意】这里的 e_km 视为“基准能耗” (假设搭载小电池时的能耗)
        e_km_base = float(truck["e_per_km_kWh"])

        eta = float(truck["eta_ch"])
        v_kmh = float(truck["v_kmh"])
        Pmax = float(truck["P_max_kW"])
        charge_time_coeff = 1.0 / (eta * Pmax)  # h/kWh

        batt_cost_per_km = float(truck.get("batt_cost_per_km", 0.0))
        grid_cost_per_kWh = float(truck.get("grid_cost_per_kWh", 0.0))
        stop_cost_per_stop = float(truck.get("stop_cost_per_stop", 20.0))
        depart_hour0 = float(truck.get("depart_hour0", 6.0))

    rest_min = float(truck.get("rest_min_hours", 0.5))
    max_drive = float(truck.get("max_drive_hours", 4.0))
    time_cost_per_hour = float(truck.get("time_cost_per_hour", 80.0))

    drive_time = {i: dist[i] / v_kmh for i in range(N)}
    total_dist = sum(dist[i] for i in range(N - 1))

    # ============================================================
    # 【载重损失 & 能耗修正】
    # - 电车：保留原“阶梯式电池增重 + 能耗惩罚”逻辑
    # - 氢车：按 JSON 固定扣载重（例如 2 吨），不套用电池增重惩罚
    # ============================================================
    if not is_h2:
        # 电车默认货损单价（也允许从 JSON 覆盖）
        freight_rate = float(truck.get("freight_rate_cny_per_ton_km", 0.3))

        # 假设每增加 1 吨电池，每公里能耗增加 0.04 kWh
        # (这是基于重卡动力学的经验值：Rolling Resistance 增加)
        energy_penalty_per_ton = 0.04

        if total_dist < 1000:
            loss_tons = 2.0  # 基准 (Small Battery)
            e_km_adjusted = e_km_base  # 不增加能耗
        elif total_dist < 2000:
            loss_tons = 3.5  # Medium Battery (多了 1.5 吨)
            e_km_adjusted = e_km_base + (3.5 - 2.0) * energy_penalty_per_ton
        else:
            loss_tons = 5.0  # Large Battery (多了 3.0 吨)
            e_km_adjusted = e_km_base + (5.0 - 2.0) * energy_penalty_per_ton
    else:
        e_km_adjusted = e_km_base

    # 计算固定货运损失成本
    weight_loss_cost_total = loss_tons * freight_rate * total_dist

    print(f"  [参数修正] 里程: {total_dist:.1f}km")
    print(f"    -> 载重损失: {loss_tons}吨")
    print(f"    -> 修正后能耗: {e_km_adjusted:.6f} {energy_unit}/km (基准 {e_km_base})")
    # ============================================================

    # 3. 物理检查 (使用修正后的 e_km_adjusted)
    max_leg = max(dist[i] for i in range(N - 1)) if N > 1 else 0.0
    # 续航里程 = (可用电量) / (修正后的能耗)
    max_range_km = (Cap - SOCm * Cap) / e_km_adjusted

    if max_leg > max_range_km + 1e-6:
        if is_h2:
            msg = f"  【诊断】单段最长 {max_leg:.1f}km > 车辆最大续航 {max_range_km:.1f}km，无法完成。跳过。"
        else:
            msg = (
                f"  【诊断】单段最长 {max_leg:.1f}km > 车辆最大续航 {max_range_km:.1f}km "
                f"(因电池增重导致续航下降)，无法完成。跳过。"
            )
        print(msg)
        return None

    # 4. 能源价格准备
    # - 电车：省份 + PFV 分段均值电价
    # - 氢车：常数氢价（仍保留 band 结构，但 price_band 不依赖 province/hour）
    if is_h2:
        def price_band(_p_name, _b_val):
            return h2_price
    else:
        if prices_df is None:
            print("  【错误】电车场景缺少 prices_df，无法获取电价。")
            return None

        price_cols = [c for c in prices_df.columns if "price" in c.lower()]
        if not price_cols:
            print("  【错误】prices.csv 中找不到包含 'price' 的列。")
            return None
        price_col = price_cols[0]

        tmp = prices_df.copy()
        tmp["band"] = tmp["hour"].astype(int).apply(assign_pfv_band)
        grouped = tmp.groupby(["province", "band"], as_index=False)[price_col].mean()

        price_pfv = {}
        for _, row in grouped.iterrows():
            k = (str(row["province"]), int(row["band"]))
            price_pfv[k] = float(row[price_col])

        def price_band(p_name, b_val):
            return price_pfv.get((p_name, int(b_val)), 0.0)

    # 5. 建模
    m = ConcreteModel()
    m.I = RangeSet(0, N - 1)
    m.B = RangeSet(0, 2)
    m.SEG = RangeSet(0, len(SEG_INFO) - 1)

    m.y = Var(m.I, within=Binary)
    m.r = Var(m.I, within=Binary)
    m.z = Var(m.I, m.B, within=Binary)
    m.s = Var(m.I, m.SEG, within=Binary)

    m.q = Var(m.I, within=NonNegativeReals)
    m.qb = Var(m.I, m.B, within=NonNegativeReals)

    m.SOC = Var(m.I, within=NonNegativeReals)
    m.t = Var(m.I, within=NonNegativeReals)
    m.kday = Var(m.I, within=NonNegativeIntegers)
    m.t_day = Var(m.I, within=NonNegativeReals, bounds=(0, 24))

    m.drive_acc = Var(m.I, within=NonNegativeReals)
    m.rest_time = Var(m.I, within=NonNegativeReals)
    m.cost_i = Var(m.I, within=NonNegativeReals)

    M_big = 1e4
    eps = 1e-3

    m.t[0].fix(depart_hour0)
    m.SOC[0].fix(SOC0 * Cap)
    m.drive_acc[0].fix(0.0)
    m.rest_time[0].fix(0.0)
    m.r[0].fix(0)
    m.kday[0].fix(0)
    m.t_day[0].fix(depart_hour0 % 24)

    # Constraints
    def soc_dyn(m, i):
        if i == 0: return Constraint.Skip
        # 【修改点 2】：SOC 消耗使用修正后的 e_km_adjusted
        return m.SOC[i] == m.SOC[i - 1] - e_km_adjusted * dist[i - 1] + m.q[i - 1]

    m.c_soc_dyn = Constraint(m.I, rule=soc_dyn)

    def soc_min(m, i):
        return m.SOC[i] >= SOCm * Cap

    m.c_soc_min = Constraint(m.I, rule=soc_min)

    def soc_max(m, i):
        return m.SOC[i] <= Cap

    m.c_soc_max = Constraint(m.I, rule=soc_max)

    def time_dyn(m, i):
        if i == 0: return Constraint.Skip
        return m.t[i] == m.t[i - 1] + drive_time[i - 1] + m.rest_time[i - 1]

    m.c_time_dyn = Constraint(m.I, rule=time_dyn)

    def t_day_link(m, i):
        return m.t[i] == 24.0 * m.kday[i] + m.t_day[i]

    m.c_t_day = Constraint(m.I, rule=t_day_link)

    def pfv_sel(m, i):
        return sum(m.z[i, b] for b in m.B) == m.y[i]

    m.c_pfv_sel = Constraint(m.I, rule=pfv_sel)

    def seg_sel_sum(m, i, b):
        relevant_segs = [sid for sid in SEG_IDS if SEG_BAND[sid] == b]
        return sum(m.s[i, sid] for sid in relevant_segs) == m.z[i, b]

    m.c_seg_sum = Constraint(m.I, m.B, rule=seg_sel_sum)

    def seg_time_lo(m, i, sid):
        low = SEG_LOW[sid]
        return m.t_day[i] >= low - M_big * (1 - m.s[i, sid])

    m.c_seg_lo = Constraint(m.I, m.SEG, rule=seg_time_lo)

    def seg_time_up(m, i, sid):
        up = SEG_UP[sid]
        return m.t_day[i] <= (up - eps) + M_big * (1 - m.s[i, sid])

    m.c_seg_up = Constraint(m.I, m.SEG, rule=seg_time_up)

    def qb_sum(m, i):
        return m.q[i] == sum(m.qb[i, b] for b in m.B)

    m.c_qb_sum = Constraint(m.I, rule=qb_sum)

    def qb_lim(m, i, b):
        return m.qb[i, b] <= Cap * m.z[i, b]

    m.c_qb_lim = Constraint(m.I, m.B, rule=qb_lim)

    def rest_eq(m, i):
        if i == 0: return m.rest_time[i] == 0
        return m.rest_time[i] == charge_time_coeff * m.q[i] + rest_min * m.r[i]

    m.c_rest_eq = Constraint(m.I, rule=rest_eq)

    def reg_rest_logic(m, i):
        return m.r[i] <= m.y[i]

    m.c_reg_rest = Constraint(m.I, rule=reg_rest_logic)

    def drv_acc_dyn(m, i):
        if i == 0: return Constraint.Skip
        return m.drive_acc[i] >= m.drive_acc[i - 1] + drive_time[i - 1] - max_drive * m.r[i]

    m.c_drv_dyn = Constraint(m.I, rule=drv_acc_dyn)

    def drv_lim(m, i):
        return m.drive_acc[i] <= max_drive

    m.c_drv_lim = Constraint(m.I, rule=drv_lim)

    def cost_def(m, i):
        return m.cost_i[i] == sum(m.qb[i, b] * price_band(prov[i], b) for b in m.B)

    m.c_cost_def = Constraint(m.I, rule=cost_def)

    # 目标函数：包含惩罚项以引导行为
    def obj_rule(m):
        c_ene = sum(m.cost_i[i] for i in m.I)
        total_q = sum(m.q[i] for i in m.I)
        c_grid = grid_cost_per_kWh * total_q
        c_batt = batt_cost_per_km * total_dist

        # 惩罚项 (不计入最终UEC，只用于优化)
        c_stop = stop_cost_per_stop * sum(m.y[i] for i in m.I)
        c_time = time_cost_per_hour * (m.t[N - 1] - depart_hour0)

        # 货运损失 (固定，加进去为了让目标函数数值也是总成本的量级)
        c_cargo = weight_loss_cost_total

        total = c_ene + c_grid + c_batt + c_cargo + c_stop + c_time
        return total / (total_dist + 1e-6)

    m.OBJ = Objective(rule=obj_rule, sense=minimize)

    # 6. 求解
    solver = SolverFactory("highs")
    try:
        solver.solve(m, tee=False)
    except Exception as e:
        print(f"  [Solver Error] {e}")
        return None

    # 7. 整理结果 (计算纯UEC)
    val_ene = sum(value(m.cost_i[i]) for i in m.I)
    val_q = sum(value(m.q[i]) for i in m.I)
    val_grid = grid_cost_per_kWh * val_q
    val_batt = batt_cost_per_km * total_dist
    val_cargo = weight_loss_cost_total

    # 辅助信息
    val_stops = sum(value(m.y[i]) for i in m.I)
    val_time_h = value(m.t[N - 1]) - depart_hour0

    # 【修改点 3】：最终报告的 UEC 只包含 4 部分 (不含时间和停靠)
    pure_cost = val_ene + val_grid + val_batt + val_cargo
    UEC_pure = pure_cost / (total_dist + 1e-9)

    print(f"  优化完成: UEC(4项)={UEC_pure:.4f} 元/km, Dist={total_dist:.1f} km")

    # 【修改点 4】：导出单条线路详情
    rows = []
    cum_charge_cost = 0.0
    for i in range(N):
        yi = value(m.y[i])
        qi = value(m.q[i])
        if yi is None: continue
        # 只要有数据就记录
        if yi <= 0.5 and qi <= 1e-6: continue

        km_i = km[i]
        prov_i = prov[i]
        cost_i = value(m.cost_i[i]) or 0.0
        cum_charge_cost += cost_i

        rows.append({
            "route": route_name,
            "scenario": scenario_name,
            "km_marker": km_i,
            "province": prov_i,
            "is_charge": 1 if qi > 1e-6 else 0,
            # Backward compatible name (historically used for kWh; for H2 it stores kgH2)
            "charge_kWh": qi,
            "charge_amount": qi,
            "charge_unit": energy_unit,
            "charge_cost_yuan": cost_i,
            "is_stop": 1 if yi > 0.5 else 0,
            "time_h": value(m.t[i]) - depart_hour0
        })

    if rows:
        base = os.path.splitext(os.path.basename(route_file))[0]
        scen = _safe_slug(scenario_name) if scenario_name else "base"
        out_csv = f"charging_{scen}_{base}.csv"
        pd.DataFrame(rows).to_csv(out_csv, index=False, encoding="utf-8-sig")


    # ---------------- CO2 emissions (post-processing; does NOT affect optimization) ----------------
    # Actual energy used for driving is distance * adjusted specific consumption.
    fuel_used_total = e_km_adjusted * total_dist
    if is_h2:
        emission_factor = float(truck.get('h2_ci_kgco2e_per_kg', 0.0))  # kgCO2e per kgH2
        emission_total_kg = fuel_used_total * emission_factor
        emission_kg_per_km = emission_total_kg / (total_dist + 1e-9)
        emission_g_per_km = 1000.0 * emission_kg_per_km
        emission_fields = {
            "fuel_ci_kgco2e_per_unit": emission_factor,
            "co2e_total_kg": emission_total_kg,
            "co2e_g_per_km": emission_g_per_km,
        }
    else:
        # Operational electricity-related CO2 factor, in kg CO2/kWh.
        emission_factor = float(truck.get('default_grid_emission', truck.get('default_grid_emission_kg_per_kWh', 0.0)))
        emission_total_kg = fuel_used_total * emission_factor
        emission_kg_per_km = emission_total_kg / (total_dist + 1e-9)
        emission_g_per_km = 1000.0 * emission_kg_per_km
        emission_fields = {
            "emission_factor_kg_per_unit": emission_factor,
            "co2_total_kg": emission_total_kg,
            "co2_g_per_km": emission_g_per_km,
        }
    return {
        "scenario": scenario_name,
        "energy_unit": energy_unit,
        "fuel_type": str(truck.get("fuel_type", "")),
        "route_file": os.path.basename(route_file),
        "route_name": route_name,
        "UEC_yuan_per_km": UEC_pure,

        "energy_cost_yuan": val_ene,
        "grid_cost_yuan": val_grid,
        "batt_cost_yuan": val_batt,
        "cargo_cost_yuan": val_cargo,

        "total_dist_km": total_dist,
        "total_time_h": val_time_h,
        # Backward compatible name (historically used for kWh; for H2 it stores kgH2)
        "charged_energy_kWh": val_q,
        "charged_energy": val_q,
        "charged_energy_unit": energy_unit,
        "fuel_used_total": fuel_used_total,
        "fuel_used_unit": energy_unit,
        **emission_fields,
        "num_stops": val_stops,
        "base_cost_yuan": 0.0
    }


def _load_truck_config(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _extract_scenarios(truck_cfg: dict) -> list:
    """Return a list of (scenario_name, scenario_dict) in the run order."""
    if isinstance(truck_cfg, dict) and "scenarios" in truck_cfg and isinstance(truck_cfg["scenarios"], dict):
        scenarios = truck_cfg["scenarios"]
        default = truck_cfg.get("default_scenario")
        items = list(scenarios.items())
        if default in scenarios:
            # run default first, then the rest in stable order
            items = [(default, scenarios[default])] + [(k, v) for (k, v) in items if k != default]
        return items

    # Backward compatible: single scenario
    name = str(truck_cfg.get("fuel_type", "base")) if isinstance(truck_cfg, dict) else "base"
    return [(name, truck_cfg)]


if __name__ == "__main__":
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

    PRICES_FILE = os.path.join(os.path.dirname(BASE_DIR), "price", "prices.csv")
    # Prefer the combined multi-scenario JSON if present
    TRUCK_FILE = os.path.join(BASE_DIR, "truck_h2_both.json")
    if not os.path.exists(TRUCK_FILE):
        TRUCK_FILE = os.path.join(BASE_DIR, "truck.json")
    PROJECT_DIR = os.path.dirname(BASE_DIR)  # .../UECstation
    route_pattern = os.path.join(PROJECT_DIR, "route", "kml", "g*.csv")

    if not os.path.exists(TRUCK_FILE):
        print(f"找不到车辆参数: {TRUCK_FILE}")
        truck_cfg = {}
    else:
        truck_cfg = _load_truck_config(TRUCK_FILE)

    scenarios = _extract_scenarios(truck_cfg)
    if not scenarios:
        print("车辆参数为空，无法运行。")
        raise SystemExit(1)

    # Only load prices.csv if any scenario is electric
    needs_prices = any(not _is_h2_truck(t) for _, t in scenarios)
    prices_df = None
    if needs_prices:
        if not os.path.exists(PRICES_FILE):
            print(f"找不到电价文件: {PRICES_FILE}")
            print("存在电车场景但缺少 prices.csv，无法运行电车场景。")
            raise SystemExit(1)
        prices_df = pd.read_csv(PRICES_FILE)

    route_files = sorted(glob.glob(route_pattern))

    if not route_files:
        print(f"找不到路线文件: {route_pattern}")
    else:
        print(f"找到 {len(route_files)} 条路线，开始处理...")

        summary = []
        for rf in route_files:
            for scen_name, truck_params in scenarios:
                res = optimize_one_route(rf, prices_df, truck_params, scenario_name=scen_name)
                if res is not None:
                    summary.append(res)

        if summary:
            summary_df = pd.DataFrame(summary)
            summary_df.to_csv("uec_final_result.csv", index=False, encoding="utf-8-sig")
            print("\n===== 结果已导出: uec_final_result.csv =====")
            # 打印部分预览
            cols = ["scenario", "route_name", "UEC_yuan_per_km", "total_dist_km", "cargo_cost_yuan", "num_stops"]
            print(summary_df[cols].to_string(index=False))
        else:
            print("没有成功优化的线路。")