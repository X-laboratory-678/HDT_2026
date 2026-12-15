from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import os
import glob
import json
import hashlib
import pandas as pd
import numpy as np
import argparse
from datetime import datetime, timezone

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

# Validation-only switch. False reproduces the original model; True adds only
# the post-charge battery-capacity constraint requested for this audit.
ADD_CAPACITY_CONSTRAINT = False
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "..", "py", "UECstation"))
OUTPUT_DIR = os.path.join(SCRIPT_DIR, "results", "g2_reproduction")
CHECKPOINT_FILE = os.path.join(SCRIPT_DIR, "results", "g2_reproduction", "g2_progress.json")


def atomic_json(path, payload):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp_path = path + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    os.replace(temp_path, path)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
SEG_IDS = [s[0] for s in SEG_INFO]
SEG_BAND = {s[0]: s[1] for s in SEG_INFO}
SEG_LOW = {s[0]: s[2] for s in SEG_INFO}
SEG_UP = {s[0]: s[3] for s in SEG_INFO}


def optimize_one_route(route_file, prices_df, truck):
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

    # 2. 读取车辆参数 (作为基准参数)
    Cap = float(truck["Cap_kWh"])
    SOC0 = float(truck["SOC0"])
    SOCm = float(truck["SOCmin"])

    # 【注意】这里的 e_km 视为“基准能耗” (假设搭载小电池时的能耗)
    e_km_base = float(truck["e_per_km_kWh"])

    eta = float(truck["eta_ch"])
    v_kmh = float(truck["v_kmh"])
    Pmax = float(truck["P_max_kW"])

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
    # 【修改点 1】：阶梯式载重损失 & 动态能耗修正
    # ============================================================
    freight_rate = 0.3  # 元/吨公里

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

    # 计算固定货运损失成本
    weight_loss_cost_total = loss_tons * freight_rate * total_dist

    print(f"  [参数修正] 里程: {total_dist:.1f}km")
    print(f"    -> 载重损失: {loss_tons}吨")
    print(f"    -> 修正后能耗: {e_km_adjusted:.3f} kWh/km (基准 {e_km_base})")
    # ============================================================

    # 3. 物理检查 (使用修正后的 e_km_adjusted)
    max_leg = max(dist[i] for i in range(N - 1)) if N > 1 else 0.0
    # 续航里程 = (可用电量) / (修正后的能耗)
    max_range_km = (Cap - SOCm * Cap) / e_km_adjusted

    if max_leg > max_range_km + 1e-6:
        print(
            f"  【诊断】单段最长 {max_leg:.1f}km > 车辆最大续航 {max_range_km:.1f}km (因电池增重导致续航下降)，无法完成。跳过。")
        return None

    # 4. 电价准备
    price_cols = [c for c in prices_df.columns if "price" in c.lower()]
    if not price_cols: return None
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

    charge_time_coeff = 1.0 / (eta * Pmax)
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

    # Validation-only addition: constrain battery energy immediately after
    # charging at the current node. This line is inactive in reproduction mode.
    if ADD_CAPACITY_CONSTRAINT:
        def post_charge_cap(m, i):
            return m.SOC[i] + m.q[i] <= Cap

        m.c_post_charge_cap = Constraint(m.I, rule=post_charge_cap)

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
        solver_results = solver.solve(m, tee=False)
    except Exception as e:
        print(f"  [Solver Error] {e}")
        return None

    solver_status = str(solver_results.solver.status)
    termination_condition = str(solver_results.solver.termination_condition)
    lower_bound = None
    upper_bound = None
    relative_gap = None
    try:
        raw_lb = float(solver_results.problem.lower_bound)
        if np.isfinite(raw_lb):
            lower_bound = raw_lb
    except Exception:
        pass
    try:
        raw_ub = float(solver_results.problem.upper_bound)
        if np.isfinite(raw_ub):
            upper_bound = raw_ub
    except Exception:
        pass
    if lower_bound is not None and upper_bound is not None:
        relative_gap = abs(upper_bound - lower_bound) / max(1.0, abs(upper_bound))

    # Reproduction-only instrumentation: record all solved node states and binaries.
    all_node_rows = []
    for i in m.I:
        chosen_band = next((b for b in m.B if value(m.z[i, b]) > 0.5), None)
        chosen_seg = next((sid for sid in m.SEG if value(m.s[i, sid]) > 0.5), None)
        q_i = value(m.q[i]) or 0.0
        arr = value(m.t[i])
        rest_i = value(m.rest_time[i]) or 0.0
        all_node_rows.append({
            "node_index": int(i), "km_marker": km[i], "province": prov[i],
            "arrival_clock_h": arr, "elapsed_h_from_departure": arr - depart_hour0,
            "hour_of_day": value(m.t_day[i]), "SOC_arrival_kWh": value(m.SOC[i]),
            "charge_battery_kWh": q_i, "SOC_post_charge_kWh": value(m.SOC[i]) + q_i,
            "charge_duration_h": q_i / (eta * Pmax), "rest_binary": int(round(value(m.r[i]) or 0)),
            "stop_binary": int(round(value(m.y[i]) or 0)), "rest_time_after_arrival_h": rest_i,
            "departure_clock_h": arr + rest_i, "drive_acc_h": value(m.drive_acc[i]),
            "selected_tariff_band": chosen_band, "selected_time_segment": chosen_seg,
            "qb_valley_kWh": value(m.qb[i, 0]), "qb_flat_kWh": value(m.qb[i, 1]),
            "qb_peak_kWh": value(m.qb[i, 2]), "charge_cost_yuan": value(m.cost_i[i]),
            "next_leg_energy_kWh": e_km_adjusted * dist[i] if i < N - 1 else 0.0,
        })
    detail_base = os.path.splitext(os.path.basename(route_file))[0]
    pd.DataFrame(all_node_rows).to_csv(
        os.path.join(OUTPUT_DIR, f"all_nodes_{detail_base}.csv"), index=False, encoding="utf-8-sig")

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
            "km_marker": km_i,
            "province": prov_i,
            "is_charge": 1 if qi > 1e-6 else 0,
            "charge_kWh": qi,
            "SOC_arrival_kWh": value(m.SOC[i]),
            "SOC_after_charge_kWh": value(m.SOC[i]) + qi,
            "next_leg_energy_kWh": e_km_adjusted * dist[i] if i < N - 1 else 0.0,
            "next_node_SOC_kWh": value(m.SOC[i + 1]) if i < N - 1 else value(m.SOC[i]),
            "charge_cost_yuan": cost_i,
            "is_stop": 1 if yi > 0.5 else 0,
            "time_h": value(m.t[i]) - depart_hour0
        })

    if rows:
        base = os.path.splitext(os.path.basename(route_file))[0]
        out_csv = f"charging_{base}.csv"
        pd.DataFrame(rows).to_csv(os.path.join(OUTPUT_DIR, out_csv), index=False, encoding="utf-8-sig")

    return {
        "route_file": os.path.basename(route_file),
        "route_name": route_name,
        "UEC_yuan_per_km": UEC_pure,

        "energy_cost_yuan": val_ene,
        "grid_cost_yuan": val_grid,
        "batt_cost_yuan": val_batt,
        "cargo_cost_yuan": val_cargo,

        "total_dist_km": total_dist,
        "total_time_h": val_time_h,
        "charged_energy_kWh": val_q,
        "num_charge_events": sum(1 for i in m.I if value(m.q[i]) > 1e-6),
        "num_stops": val_stops,
        "initial_SOC_kWh": value(m.SOC[0]),
        "terminal_SOC_kWh": value(m.SOC[N - 1]),
        "max_post_charge_SOC_kWh": max(value(m.SOC[i]) + value(m.q[i]) for i in m.I),
        "max_post_charge_km_marker": km[max(range(N), key=lambda i: value(m.SOC[i]) + value(m.q[i]))],
        "post_charge_capacity_ok": all(value(m.SOC[i]) + value(m.q[i]) <= Cap + 1e-6 for i in m.I),
        "optimization_objective_yuan_per_km": value(m.OBJ),
        "solver_status": solver_status,
        "termination_condition": termination_condition,
        "lower_bound": lower_bound,
        "upper_bound": upper_bound,
        "relative_gap": relative_gap,
        "base_cost_yuan": 0.0
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--capacity-constraint",
        action="store_true",
        help="Add SOC[i] + q[i] <= Cap; default runs the original unconstrained model.",
    )
    args = parser.parse_args()
    ADD_CAPACITY_CONSTRAINT = args.capacity_constraint

    BASE_DIR = SCRIPT_DIR

    PRICES_FILE = os.path.join(DATA_DIR, "price", "prices.csv")
    TRUCK_FILE = os.path.join(DATA_DIR, "truck.json")
    route_pattern = os.path.join(DATA_DIR, "route", "kml", "g*.csv")

    if not os.path.exists(PRICES_FILE):
        print(f"找不到电价文件: {PRICES_FILE}")
    else:
        prices_df = pd.read_csv(PRICES_FILE)

    if not os.path.exists(TRUCK_FILE):
        print(f"找不到车辆参数: {TRUCK_FILE}")
        truck_params = {}
    else:
        with open(TRUCK_FILE, "r", encoding="utf-8") as f:
            truck_params = json.load(f)

    route_files = [p for p in sorted(glob.glob(route_pattern), key=lambda path: os.path.basename(path).lower()) if os.path.basename(p).lower() == "g2京沪高速.csv"]

    if not route_files:
        print(f"找不到路线文件: {route_pattern}")
    else:
        if len(route_files) != 1:
            raise RuntimeError(f"本次仅允许复现G2，实际匹配{len(route_files)}条路线；停止")
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        input_files = [
            os.path.abspath(__file__), TRUCK_FILE, PRICES_FILE,

        ] + route_files
        manifest = {
            os.path.relpath(path, DATA_DIR).replace("\\", "/"): sha256_file(path)
            for path in sorted(set(input_files), key=lambda path: path.lower())
        }
        signature = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode("utf-8")).hexdigest()
        if os.path.exists(CHECKPOINT_FILE):
            with open(CHECKPOINT_FILE, "r", encoding="utf-8") as stream:
                checkpoint = json.load(stream)
            if checkpoint.get("input_signature") != signature:
                raise RuntimeError("原始输入哈希与检查点不一致；为避免混用结果，已停止。请备份旧results后另建结果目录。")
        else:
            checkpoint = {
                "task": "single G2 full-schedule reproduction with SOC[i]+q[i]<=Cap",
                "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "input_signature": signature,
                "input_sha256_manifest": manifest,
                "status": "running",
                "completed_routes": {},
            }
            atomic_json(CHECKPOINT_FILE, checkpoint)

        print(f"找到 {len(route_files)} 条路线，开始处理...（容量约束={ADD_CAPACITY_CONSTRAINT}）")

        summary = []
        completed = checkpoint.setdefault("completed_routes", {})
        for index, rf in enumerate(route_files, start=1):
            route_key = os.path.basename(rf)
            detail_name = f"charging_{os.path.splitext(route_key)[0]}.csv"
            detail_path = os.path.join(OUTPUT_DIR, detail_name)
            if route_key in completed and os.path.exists(detail_path):
                print(f"[{index}/1] 检查点已保存，跳过 {route_key}")
                summary.append(completed[route_key]["result"])
                continue

            checkpoint["active_route"] = route_key
            checkpoint["updated_at_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            atomic_json(CHECKPOINT_FILE, checkpoint)
            res = optimize_one_route(rf, prices_df, truck_params)
            if res is not None:
                summary.append(res)
                completed[route_key] = {"result": res, "detail_file": detail_name,
                                        "completed_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                checkpoint["last_completed_route"] = route_key
                checkpoint.pop("active_route", None)
                checkpoint["updated_at_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                atomic_json(CHECKPOINT_FILE, checkpoint)
                print(f"[{index}/1] 已保存路线检查点：{route_key}")
            else:
                checkpoint["status"] = "route_failed"
                checkpoint["failed_route"] = route_key
                atomic_json(CHECKPOINT_FILE, checkpoint)
                raise RuntimeError(f"OCP求解未返回结果：{route_key}；前序路线检查点已保留")

        if summary:
            if len(summary) != 1:
                raise RuntimeError(f"已汇总{len(summary)}条路线，预期仅1条G2")
            summary_df = pd.DataFrame(summary).sort_values("route_file").reset_index(drop=True)
            summary_df.to_csv(os.path.join(OUTPUT_DIR, "uec_final_result.csv"), index=False, encoding="utf-8-sig")
            checkpoint["status"] = "complete"
            checkpoint["completed_at_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            checkpoint["output_file"] = os.path.join(OUTPUT_DIR, "uec_final_result.csv")
            atomic_json(CHECKPOINT_FILE, checkpoint)
            print(f"\n===== G2修正OCP结果已导出: {OUTPUT_DIR} =====")
            # 打印部分预览
            cols = ["route_name", "UEC_yuan_per_km", "total_dist_km", "cargo_cost_yuan", "num_stops", "num_charge_events", "max_post_charge_SOC_kWh", "termination_condition"]
            print(summary_df[cols].to_string(index=False))
        else:
            print("没有成功优化的线路。")
