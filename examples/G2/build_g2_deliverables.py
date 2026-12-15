from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import csv
import json
import math
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
GOAL = ROOT / "revision" / "goal_13"
UEC = ROOT / "py" / "UECstation"
FULL = UEC / "reviewer3_comment1_full35_capacity"
OUT = GOAL / "results"
OUT.mkdir(parents=True, exist_ok=True)


def read_csv(path: Path):
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, headers, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=headers, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def band_for_hour(hour):
    h = int(hour)
    if h in [0, 1, 2, 3, 4, 5, 6, 23]:
        return 0
    if h in [7, 8, 9, 15, 16, 21, 22]:
        return 1
    return 2


def day_clock(hour):
    departure = 6.0
    elapsed = float(hour) - departure
    day = math.floor(max(0.0, float(hour)) / 24.0)
    tod = float(hour) % 24.0
    whole_seconds = int(round(tod * 3600)) % 86400
    hh, rem = divmod(whole_seconds, 3600)
    mm, ss = divmod(rem, 60)
    return f"D+{day} {hh:02d}:{mm:02d}:{ss:02d}"


truck = json.loads((UEC / "truck.json").read_text(encoding="utf-8"))
traffic = next(r for r in read_csv(UEC / "traffic_params.csv") if r["Route_ID"].lower() == "g2京沪高速")
route = read_csv(UEC / "route" / "kml" / "g2京沪高速.csv")
prices = read_csv(UEC / "price" / "prices.csv")
price_values = defaultdict(list)
for row in prices:
    price_values[(row["province"], band_for_hour(row["hour"]))].append(float(row["price"]))
price_mean = {k: sum(v) / len(v) for k, v in price_values.items()}

all_nodes_path = GOAL / "results" / "g2_reproduction" / "all_nodes_g2京沪高速.csv"
all_nodes = read_csv(all_nodes_path)
saved_result = read_csv(GOAL / "results" / "g2_reproduction" / "uec_final_result.csv")[0]
old_g2 = next(r for r in read_csv(FULL / "results" / "ocp_capacity_corrected" / "uec_final_result.csv") if r["route_name"] == "g2京沪高速")

# Input register: distinguish operational OCP inputs from post-optimization traffic sizing inputs.
route_km = float(route[-1]["km_marker"])
loss_tons = 2.0 if route_km < 1000 else (3.5 if route_km < 2000 else 5.0)
adjusted_e = float(truck["e_per_km_kWh"]) + max(0.0, loss_tons - 2.0) * 0.04
daily_ev = {
    year: float(traffic["Total_Traffic"]) * float(traffic["Truck_Ratio"]) * float(traffic[f"Penet_{year}"]) * float(traffic["Capture_Rate"])
    for year in (2025, 2030, 2050)
}
inputs = []

def add_input(name, symbol, value, unit, in_ocp, source, note=""):
    inputs.append({"参数": name, "符号": symbol, "值": value, "单位": unit,
                   "进入容量修正OCP": in_ocp, "来源": source, "说明": note})

src_truck = "py/UECstation/truck.json；run_corrected_ocp.py:81-100"
for name, sym, key, unit, desc in [
    ("额定电池容量", "Cap", "Cap_kWh", "kWh", "充电后SOC受Cap约束"),
    ("初始SOC比例", "SOC0", "SOC0", "比例", "固定初始SOC=SOC0×Cap"),
    ("最低SOC比例", "SOCmin", "SOCmin", "比例", "所有节点SOC下界"),
    ("基准能耗", "e_base", "e_per_km_kWh", "kWh/km", "按路线长度分档后修正"),
    ("充电效率", "eta", "eta_ch", "比例", "代码用于充电时间；电费公式未除以效率"),
    ("车速", "v", "v_kmh", "km/h", "路段行驶时间=路段距离/车速"),
    ("最大充电功率", "Pmax", "P_max_kW", "kW", "充电时间系数=1/(eta×Pmax)"),
    ("出发时刻", "t0", "depart_hour0", "h，小时制", "以06:00作为绝对模型时钟起点"),
    ("电池费用率", "c_bat", "batt_cost_per_km", "元/km", "最终UEC四项之一"),
    ("电网服务费用率", "c_grid", "grid_cost_per_kWh", "元/kWh", "乘模型电量q总和"),
    ("停靠惩罚", "c_stop", "stop_cost_per_stop", "元/次", "进入优化目标，不进入最终UEC"),
    ("最短休息时长", "Rmin", "rest_min_hours", "h", "r=1时加在充电时长之外"),
    ("连续驾驶上限", "Dmax", "max_drive_hours", "h", "累计驾驶时间约束"),
    ("时间成本率", "c_time", "time_cost_per_hour", "元/h", "进入优化目标，不进入最终UEC"),
]:
    add_input(name, sym, truck[key], unit, "是", src_truck, desc)
add_input("路线里程", "L", route_km, "km", "是", "route/kml/g2京沪高速.csv；代码:73-103", "由终点km_marker确定")
add_input("OCP候选节点数（含起终点）", "N", len(route), "节点", "是", "route/kml/g2京沪高速.csv", "每60km布点，另含终点")
add_input("修正后分档载重", "loss_tons", loss_tons, "t", "是", "run_corrected_ocp.py:108-125", "G2里程在1000-2000km区间")
add_input("载重损失费率", "freight_rate", 0.3, "元/(t·km)", "是", "run_corrected_ocp.py:108-125", "硬编码参数")
add_input("单位增重能耗惩罚", "e_penalty", 0.04, "kWh/(km·t)", "是", "run_corrected_ocp.py:110-122", "硬编码参数")
add_input("G2修正后能耗", "e_adj", adjusted_e, "kWh/km", "是", "由truck.json及里程分档按代码公式得到")
add_input("货运损失总成本", "C_cargo", float(loss_tons) * 0.3 * route_km, "元/单程", "是", "run_corrected_ocp.py:124-125", "固定项，按分档载重×运价×里程")
add_input("日均道路交通量", "Total_Traffic", traffic["Total_Traffic"], "车辆/日（文件未注明单位）", "否", "traffic_params.csv；Charging facilities.py:274-305", "只进入独立的设施容量后处理")
add_input("货车比例", "Truck_Ratio", traffic["Truck_Ratio"], "比例", "否", "traffic_params.csv", "只用于设施后处理")
for year in (2025, 2030, 2050):
    add_input(f"{year}渗透率", f"Penet_{year}", traffic[f"Penet_{year}"], "比例", "否", "traffic_params.csv", "只用于设施后处理")
add_input("走廊捕获率", "Capture_Rate", traffic["Capture_Rate"], "比例", "否", "traffic_params.csv", "只用于设施后处理")
for year, val in daily_ev.items():
    add_input(f"{year}假设电动重卡流量", f"N_EV_{year}", val, "辆/日", "否", "Charging facilities.py:287-305", "Total_Traffic×Truck_Ratio×Penet×Capture_Rate；不进入OCP")
for key, label, unit in [("alpha", "alpha", "比例"), ("cargo_loss_cost_total", "cargo_loss_cost_total", "元"), ("battery_mfg_emission", "battery_mfg_emission", "kg CO2/kWh"), ("lifetime_km", "lifetime_km", "km"), ("default_grid_emission", "default_grid_emission", "kg CO2/kWh")]:
    if key in truck:
        add_input(f"truck.json中的{key}", key, truck[key], unit, "否", src_truck, "存在于配置文件，但不被本OCP目标或约束读取")
write_csv(OUT / "G2可复现案例输入参数.csv", list(inputs[0]), inputs)

# Tariff schedule and node inventory for all actual G2 OCP nodes.
candidate_rows = []
charged_kms = {round(float(r["km_marker"]), 6) for r in all_nodes if float(r["charge_battery_kWh"]) > 1e-6}
for i, node in enumerate(route):
    prov = node["province"]
    candidate_rows.append({
        "模型节点序号（0起）": i, "路线": node["route"], "里程标记_km": node["km_marker"],
        "经度_deg": node["lon"], "纬度_deg": node["lat"], "省份": prov,
        "谷段均价_元每kWh": price_mean.get((prov, 0), ""),
        "平段均价_元每kWh": price_mean.get((prov, 1), ""),
        "峰段均价_元每kWh": price_mean.get((prov, 2), ""),
        "本次模型节点": "是", "本次求解有充电": "是" if round(float(node["km_marker"]), 6) in charged_kms else "否",
        "候选点含义": "60km路线离散节点；模型未设置独立站点建设变量",
    })
write_csv(OUT / "G2候选节点及分时电价.csv", list(candidate_rows[0]), candidate_rows)

band_label = {0: "谷", 1: "平", 2: "峰"}
schedule = []
for node in all_nodes:
    q = float(node["charge_battery_kWh"])
    if q <= 1e-6:
        continue
    band = int(float(node["selected_tariff_band"]))
    prov = node["province"]
    p = price_mean[(prov, band)]
    charge_h = float(node["charge_duration_h"])
    arrival = float(node["arrival_clock_h"])
    departure = float(node["departure_clock_h"])
    schedule.append({
        "路线": "g2京沪高速", "节点序号（0起）": node["node_index"], "里程标记_km": node["km_marker"], "省份": prov,
        "到达时刻（求解变量）": day_clock(arrival), "充电开始时刻（按到达即开始解释）": day_clock(arrival),
        "充电结束时刻（按q/(eta×Pmax)推得）": day_clock(arrival + charge_h),
        "离开时刻（到达时刻+程序rest_time）": day_clock(departure),
        "充电前SOC_kWh": node["SOC_arrival_kWh"], "充电量_电池侧kWh": q,
        "充电后SOC_kWh": node["SOC_post_charge_kWh"], "最大充电功率_kW": truck["P_max_kW"],
        "充电效率": truck["eta_ch"], "充电持续时间_h": charge_h,
        "电价时段（按到达时刻选段）": band_label[band], "该省该段平均电价_元每kWh": p,
        "谷段分配电量_kWh": node["qb_valley_kWh"], "平段分配电量_kWh": node["qb_flat_kWh"],
        "峰段分配电量_kWh": node["qb_peak_kWh"], "节点充电费用_元（程序值）": node["charge_cost_yuan"],
        "强制休息变量r": node["rest_binary"], "充电后附加休息_h": max(0.0, float(node["rest_time_after_arrival_h"]) - charge_h),
        "该节点总停留时间_h": node["rest_time_after_arrival_h"], "下一路段能耗_kWh": node["next_leg_energy_kWh"],
        "说明": "模型无独立充电开始/结束时刻变量；时刻据到达、q/(eta×Pmax)与rest_time推算。电费按程序q_b×电价核算，未对效率折算。",
    })
write_csv(OUT / "G2完整充电计划.csv", list(schedule[0]), schedule)

# 35 corridor solver evidence from the saved capacity-corrected experiment; no rerun.
full_rows = read_csv(FULL / "results" / "ocp_capacity_corrected" / "uec_final_result.csv")
solver_rows = []
for r in full_rows:
    lb, ub = float(r["lower_bound"]), float(r["upper_bound"])
    solver_rows.append({
        "走廊": r["route_name"], "求解器状态": r["solver_status"], "终止条件": r["termination_condition"],
        "修正后UEC_元每km": r["UEC_yuan_per_km"], "优化目标值_元每km": r["optimization_objective_yuan_per_km"],
        "最优下界_元每km": lb, "可行上界_元每km": ub, "绝对最优性间隙_元每km": abs(ub-lb),
        "相对最优性间隙（程序口径）": r["relative_gap"],
        "最大充电后SOC_kWh": r["max_post_charge_SOC_kWh"], "容量约束满足": r["post_charge_capacity_ok"],
    })
write_csv(OUT / "35走廊求解状态及最优性间隙.csv", list(solver_rows[0]), solver_rows)

# Single-row G2 economic and solve summary.
dist = float(saved_result["total_dist_km"])
total_time = float(saved_result["total_time_h"])
drive_h = dist / float(truck["v_kmh"])
charge_h = sum(float(r["charge_duration_h"]) for r in all_nodes)
rest_h = sum(float(r["rest_time_after_arrival_h"]) for r in all_nodes) - charge_h
stop_cost = float(truck["stop_cost_per_stop"]) * float(saved_result["num_stops"])
time_cost = float(truck["time_cost_per_hour"]) * total_time
costs = [float(saved_result[k]) for k in ("energy_cost_yuan", "grid_cost_yuan", "batt_cost_yuan", "cargo_cost_yuan")]
pure_total = sum(costs)
absolute_gap = abs(float(saved_result["upper_bound"]) - float(saved_result["lower_bound"]))
cost_row = {
    "路線": "g2京沪高速", "路线长度_km": dist, "日均道路交通量_车辆每日（原文件单位未注明）": traffic["Total_Traffic"],
    "2025假设电动重卡流量_辆每日（设施后处理公式）": daily_ev[2025], "OCP初始SOC_kWh": saved_result["initial_SOC_kWh"],
    "OCP实际终端SOC_kWh": saved_result["terminal_SOC_kWh"], "总充电量_电池侧kWh": saved_result["charged_energy_kWh"],
    "充电次数": saved_result["num_charge_events"], "总行驶时间_h": drive_h, "总充电时间_h": charge_h,
    "充电后附加休息时间_h": rest_h, "总运输时间_h（含充电与休息）": total_time,
    "电能费用_元": saved_result["energy_cost_yuan"], "电网服务费用_元": saved_result["grid_cost_yuan"],
    "电池费用_元": saved_result["batt_cost_yuan"], "货运损失费用_元": saved_result["cargo_cost_yuan"],
    "UEC四项成本合计_元": pure_total, "最终UEC_元每km": saved_result["UEC_yuan_per_km"],
    "优化目标中的停靠惩罚_元（不计最终UEC）": stop_cost,
    "优化目标中的时间成本_元（不计最终UEC）": time_cost,
    "优化目标值_元每km": saved_result["optimization_objective_yuan_per_km"],
    "求解器状态": saved_result["solver_status"], "终止条件": saved_result["termination_condition"],
    "最优下界_元每km": saved_result["lower_bound"], "可行上界_元每km": saved_result["upper_bound"],
    "绝对最优性间隙_元每km": absolute_gap, "相对最优性间隙": saved_result["relative_gap"],
    "最大充电后SOC_kWh": saved_result["max_post_charge_SOC_kWh"], "容量约束满足": saved_result["post_charge_capacity_ok"],
    "同一充电配置的站点额定功率及电网容量结果": "无；未找到与该修正后G2配置一一对应的保存结果，本次未计算",
    "复现对照原35条G2的UEC完全一致": abs(float(saved_result["UEC_yuan_per_km"])-float(old_g2["UEC_yuan_per_km"])) < 1e-10,
}
write_csv(OUT / "G2成本及求解结果.csv", list(cost_row), [cost_row])

