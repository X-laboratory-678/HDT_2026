from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import os
import glob
import json
import re
import pandas as pd
import numpy as np

from pyomo.environ import (
    ConcreteModel, RangeSet, Var, NonNegativeReals, Binary, NonNegativeIntegers,
    Objective, Constraint, SolverFactory, value, minimize
)

# ================= [配置] 基础设施造价参数 (万元) =================
COST_PARAMS = {
    "Charger_per_MW": 60.0,  # 灰色：充电桩及土建成本
    "BESS_per_MWh": 100.0,  # 黄色：储能电池成本
    "Grid_per_MW_Base": 25.0,  # 蓝色：电网扩容基础费
}

TARGET_YEARS = [2025, 2030, 2050]


# ------------------ 辅助函数 ------------------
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


def extract_g_number(text):
    if not isinstance(text, str): return "DEFAULT"
    match = re.search(r'(G\d+)', text, re.IGNORECASE)
    return match.group(1).upper() if match else "DEFAULT"


def load_traffic_params(csv_path):
    traffic_map = {}
    if not os.path.exists(csv_path):
        print(f"[警告] 找不到流量配置文件: {csv_path}，使用默认参数。")
        return {}
    try:
        # 读取 CSV，pandas 会自动读取 Grid_Factor 等新列
        df = pd.read_csv(csv_path, dtype={'Route_ID': str})
        for _, row in df.iterrows():
            raw_id = row['Route_ID']
            key = extract_g_number(raw_id)
            if key == "DEFAULT" and "DEFAULT" in str(raw_id).upper(): key = "DEFAULT"
            traffic_map[key] = row.to_dict()
    except Exception as e:
        print(f"[错误] 读取流量文件失败: {e}")
    return traffic_map


def estimate_station_config(p_rated_mw, daily_trucks):
    # 根据车流量估算储能配比
    if daily_trucks > 1000:
        return (p_rated_mw * 0.3) * 2.0
    elif daily_trucks > 200:
        return (p_rated_mw * 0.2) * 2.0
    else:
        return (p_rated_mw * 0.1) * 2.0


def optimize_one_route(route_file, prices_df, truck, traffic_map):
    # ============================================================
    # 第一部分：优化建模 (100% 还原 uec_loss_change.py)
    # ============================================================
    route_basename = os.path.basename(route_file)
    print(f"\n===== 正在优化线路: {route_basename} =====")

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

    Cap = float(truck["Cap_kWh"])
    SOC0 = float(truck["SOC0"])
    SOCm = float(truck["SOCmin"])
    e_km_base = float(truck["e_per_km_kWh"])
    eta = float(truck["eta_ch"])
    v_kmh = float(truck["v_kmh"])
    Pmax = float(truck["P_max_kW"])

    depart_hour0 = float(truck.get("depart_hour0", 6.0))
    rest_min = float(truck.get("rest_min_hours", 0.5))
    max_drive = float(truck.get("max_drive_hours", 4.0))

    # 【修复点】：补上 drive_time 计算
    drive_time = {i: dist[i] / v_kmh for i in range(N)}

    # 载重与能耗修正
    total_dist = sum(dist[i] for i in range(N - 1))
    freight_rate = 0.3
    energy_penalty_per_ton = 0.04
    if total_dist < 1000:
        loss_tons = 2.0
        e_km_adjusted = e_km_base
    elif total_dist < 2000:
        loss_tons = 3.5
        e_km_adjusted = e_km_base + (3.5 - 2.0) * energy_penalty_per_ton
    else:
        loss_tons = 5.0
        e_km_adjusted = e_km_base + (5.0 - 2.0) * energy_penalty_per_ton

    weight_loss_cost_total = loss_tons * freight_rate * total_dist

    # 物理检查
    max_leg = max(dist[i] for i in range(N - 1)) if N > 1 else 0.0
    max_range = (Cap - SOCm * Cap) / e_km_adjusted
    if max_leg > max_range + 1e-6:
        print(f"  [跳过] 间距 {max_leg:.1f} > 续航 {max_range:.1f}")
        return None

    # 电价
    price_cols = [c for c in prices_df.columns if "price" in c.lower()]
    if not price_cols: return None
    price_col = price_cols[0]
    tmp = prices_df.copy()
    tmp["band"] = tmp["hour"].astype(int).apply(assign_pfv_band)
    grouped = tmp.groupby(["province", "band"], as_index=False)[price_col].mean()
    price_pfv = {(str(r["province"]), int(r["band"])): float(r[price_col]) for _, r in grouped.iterrows()}

    def price_band(p, b):
        return price_pfv.get((p, int(b)), 0.0)

    # Pyomo 建模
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

    charge_time_coeff = 1.0 / (eta * Pmax)
    M_big = 1e4  # 保持原值
    eps = 1e-3

    m.t[0].fix(depart_hour0)
    m.SOC[0].fix(SOC0 * Cap)
    m.drive_acc[0].fix(0.0)
    m.rest_time[0].fix(0.0)
    m.r[0].fix(0)
    m.kday[0].fix(0)
    m.t_day[0].fix(depart_hour0 % 24)

    # 约束
    def soc_dyn(m, i):
        if i == 0: return Constraint.Skip
        return m.SOC[i] == m.SOC[i - 1] - e_km_adjusted * dist[i - 1] + m.q[i - 1]

    m.c_soc_dyn = Constraint(m.I, rule=soc_dyn)
    m.c_soc_min = Constraint(m.I, rule=lambda m, i: m.SOC[i] >= SOCm * Cap)
    m.c_soc_max = Constraint(m.I, rule=lambda m, i: m.SOC[i] <= Cap)

    def time_dyn(m, i):
        if i == 0: return Constraint.Skip
        return m.t[i] == m.t[i - 1] + drive_time[i - 1] + m.rest_time[i - 1]

    m.c_time_dyn = Constraint(m.I, rule=time_dyn)
    m.c_t_day = Constraint(m.I, rule=lambda m, i: m.t[i] == 24.0 * m.kday[i] + m.t_day[i])
    m.c_pfv_sel = Constraint(m.I, rule=lambda m, i: sum(m.z[i, b] for b in m.B) == m.y[i])

    def seg_sel_sum(m, i, b):
        relevant = [sid for sid in SEG_IDS if SEG_BAND[sid] == b]
        return sum(m.s[i, sid] for sid in relevant) == m.z[i, b]

    m.c_seg_sum = Constraint(m.I, m.B, rule=seg_sel_sum)

    # 分拆上下界约束
    def seg_time_lo(m, i, sid):
        low = SEG_LOW[sid]
        return m.t_day[i] >= low - M_big * (1 - m.s[i, sid])

    m.c_seg_lo = Constraint(m.I, m.SEG, rule=seg_time_lo)

    def seg_time_up(m, i, sid):
        up = SEG_UP[sid]
        return m.t_day[i] <= (up - eps) + M_big * (1 - m.s[i, sid])

    m.c_seg_up = Constraint(m.I, m.SEG, rule=seg_time_up)

    m.c_qb_sum = Constraint(m.I, rule=lambda m, i: m.q[i] == sum(m.qb[i, b] for b in m.B))
    m.c_qb_lim = Constraint(m.I, m.B, rule=lambda m, i, b: m.qb[i, b] <= Cap * m.z[i, b])

    def rest_eq(m, i):
        if i == 0: return m.rest_time[i] == 0
        return m.rest_time[i] == charge_time_coeff * m.q[i] + rest_min * m.r[i]

    m.c_rest_eq = Constraint(m.I, rule=rest_eq)
    m.c_reg_rest = Constraint(m.I, rule=lambda m, i: m.r[i] <= m.y[i])

    def drv_acc_dyn(m, i):
        if i == 0: return Constraint.Skip
        return m.drive_acc[i] >= m.drive_acc[i - 1] + drive_time[i - 1] - max_drive * m.r[i]

    m.c_drv_dyn = Constraint(m.I, rule=drv_acc_dyn)
    m.c_drv_lim = Constraint(m.I, rule=lambda m, i: m.drive_acc[i] <= max_drive)

    # 辅助成本参数
    grid_cost_per_kWh = float(truck.get("grid_cost_per_kWh", 0.0))
    batt_cost_per_km = float(truck.get("batt_cost_per_km", 0.0))
    stop_cost_per_stop = float(truck.get("stop_cost_per_stop", 20.0))
    time_cost_per_hour = float(truck.get("time_cost_per_hour", 80.0))

    def cost_def(m, i):
        return m.cost_i[i] == sum(m.qb[i, b] * price_band(prov[i], b) for b in m.B)

    m.c_cost_def = Constraint(m.I, rule=cost_def)

    def obj_rule(m):
        c_ene = sum(m.cost_i[i] for i in m.I)
        total_q = sum(m.q[i] for i in m.I)
        c_grid = grid_cost_per_kWh * total_q
        c_batt = batt_cost_per_km * total_dist
        c_stop = stop_cost_per_stop * sum(m.y[i] for i in m.I)
        c_time = time_cost_per_hour * (m.t[N - 1] - depart_hour0)
        c_cargo = weight_loss_cost_total
        total = c_ene + c_grid + c_batt + c_cargo + c_stop + c_time
        return total / (total_dist + 1e-6)

    m.OBJ = Objective(rule=obj_rule, sense=minimize)

    solver = SolverFactory("highs")
    try:
        solver.solve(m, tee=False)
    except Exception as e:
        print(f"  [Solver Error] {e}")
        return None

    # ============================================================
    # 第二部分：构图数据提取 (应用新系数)
    # ============================================================
    file_key = extract_g_number(route_basename)
    params = traffic_map.get(file_key, traffic_map.get("DEFAULT", {}))

    total_flow = float(params.get('Total_Traffic', 10000))
    truck_ratio = float(params.get('Truck_Ratio', 0.4))
    capture_rate = float(params.get('Capture_Rate', 0.2))

    # [关键] 读取系数，默认值为 1.0
    grid_factor = float(params.get('Grid_Factor', 1.0))
    land_factor = float(params.get('Land_Factor', 1.0))
    climate_factor = float(params.get('Climate_Factor', 1.0))

    print(f"  -> 参数匹配: {file_key}, Grid={grid_factor}, Land={land_factor}, Climate={climate_factor}")

    source_data_rows = []

    for i in m.I:
        try:
            qi = value(m.q[i])
        except:
            qi = 0.0

        if qi > 1.0:
            km_marker = km[i]
            for year in TARGET_YEARS:
                col_name = f'Penet_{year}'
                penetration = float(params.get(col_name, 0.2))

                daily_ev_trucks = total_flow * truck_ratio * penetration * capture_rate

                # 1. 功率需求修正：应用 Climate_Factor
                adjusted_demand_mwh = (qi * daily_ev_trucks * climate_factor) / 1000.0
                p_rated_mw = max(0.5, (adjusted_demand_mwh / 12.0) * 1.2)

                bess_mwh = estimate_station_config(p_rated_mw, daily_ev_trucks)

                # 2. 成本计算修正：应用 Land 和 Grid Factors

                # [灰色] 充电设施：受 Land_Factor 影响
                unit_cost_gray_final = COST_PARAMS["Charger_per_MW"] * land_factor
                cost_gray = p_rated_mw * unit_cost_gray_final

                # [黄色] 储能：标准品，保持不变
                cost_yellow = bess_mwh * COST_PARAMS["BESS_per_MWh"]

                # [蓝色] 电网：受 Grid_Factor 影响
                base_difficulty = 1.5 if daily_ev_trucks < 200 else 1.0
                total_difficulty = base_difficulty * grid_factor
                cost_blue = p_rated_mw * COST_PARAMS["Grid_per_MW_Base"] * total_difficulty

                # 归一化输出
                source_data_rows.append({
                    "Year": year,
                    "Route": file_key,
                    "Original_Name": route_name,
                    "Station_KM": km_marker,
                    "Traffic_Daily_EV": round(daily_ev_trucks, 1),
                    "Rated_Power_MW": round(p_rated_mw, 2),
                    "Unit_Cost_Gray": round(cost_gray / p_rated_mw, 2),
                    "Unit_Cost_Yellow": round(cost_yellow / p_rated_mw, 2),
                    "Unit_Cost_Blue": round(cost_blue / p_rated_mw, 2)
                })

    return source_data_rows


if __name__ == "__main__":
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    PRICES_FILE = os.path.join(BASE_DIR, "price", "prices.csv")
    TRUCK_FILE = os.path.join(BASE_DIR, "truck.json")
    TRAFFIC_FILE = os.path.join(BASE_DIR, "traffic_params.csv")
    route_pattern = os.path.join(BASE_DIR, "route", "kml", "g*.csv")

    if not os.path.exists(PRICES_FILE): exit(f"Missing: {PRICES_FILE}")
    if not os.path.exists(TRUCK_FILE): exit(f"Missing: {TRUCK_FILE}")
    if not os.path.exists(TRAFFIC_FILE): exit(f"Missing: {TRAFFIC_FILE}")

    prices_df = pd.read_csv(PRICES_FILE)
    with open(TRUCK_FILE, "r", encoding="utf-8") as f:
        truck_params = json.load(f)
    traffic_map = load_traffic_params(TRAFFIC_FILE)

    route_files = sorted(glob.glob(route_pattern))
    print(f"流量参数: {len(traffic_map)} 条, 路线文件: {len(route_files)} 个")

    all_stations_data = []
    for rf in route_files:
        rows = optimize_one_route(rf, prices_df, truck_params, traffic_map)
        if rows: all_stations_data.extend(rows)

    if all_stations_data:
        out_file = "plot_source_data.csv"
        df_out = pd.DataFrame(all_stations_data)
        df_out.sort_values(by=["Year", "Traffic_Daily_EV"], inplace=True)
        df_out.to_csv(out_file, index=False, encoding="utf-8-sig")
        print(f"\n[成功] 数据已导出: {out_file}")
    else:
        print("未生成数据。")