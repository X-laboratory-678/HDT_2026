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
GOAL = ROOT / "revision" / "goal_13" / "supplement_01"
RESULTS = ROOT / "py" / "UECstation" / "reviewer3_comment1_full35_capacity" / "results"
UEC = ROOT / "py" / "UECstation"


def read_csv(path):
    with Path(path).open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path, fields, rows):
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


# Apply only the literal post-processing equations from Charging facilities.py.
traffic = next(r for r in read_csv(UEC / "traffic_params.csv") if r["Route_ID"] == "g2京沪高速")
charges = read_csv(GOAL.parent / "results" / "G2完整充电计划.csv")
total_traffic = float(traffic["Total_Traffic"])
truck_ratio = float(traffic["Truck_Ratio"])
capture = float(traffic["Capture_Rate"])
climate = float(traffic["Climate_Factor"])
grid_factor = float(traffic["Grid_Factor"])
rows = []
for site in charges:
    q = float(site["充电量_电池侧kWh"])
    for year in (2025, 2030, 2050):
        penetration = float(traffic[f"Penet_{year}"])
        daily_ev = total_traffic * truck_ratio * penetration * capture
        daily_mwh = (q * daily_ev * climate) / 1000.0
        rated_mw = max(0.5, (daily_mwh / 12.0) * 1.2)
        if daily_ev > 1000:
            storage_mwh = (rated_mw * 0.3) * 2.0
            storage_rule = "daily_ev_trucks>1000: (P_rated×0.3)×2"
        elif daily_ev > 200:
            storage_mwh = (rated_mw * 0.2) * 2.0
            storage_rule = "daily_ev_trucks>200: (P_rated×0.2)×2"
        else:
            storage_mwh = (rated_mw * 0.1) * 2.0
            storage_rule = "otherwise: (P_rated×0.1)×2"
        base_difficulty = 1.5 if daily_ev < 200 else 1.0
        rows.append({
            "年份": year,
            "路线": "g2京沪高速",
            "位置_km": site["里程标记_km"],
            "省份": site["省份"],
            "单车充电量_电池侧kWh": q,
            "日均道路交通量_Total_Traffic_辆每日（输入文件未注明单位）": total_traffic,
            "货车比例_Truck_Ratio": truck_ratio,
            "电动重卡渗透率": penetration,
            "充电服务捕获率_Capture_Rate": capture,
            "日均服务电动重卡数量_辆每日": daily_ev,
            "Climate_Factor": climate,
            "Climate_Factor来源": "py/UECstation/traffic_params.csv 中 g2京沪高速行；未记录外部数据源",
            "日均充电需求_MWh每日": daily_mwh,
            "额定充电功率_MW": rated_mw,
            "储能容量_MWh": storage_mwh,
            "储能分档公式": storage_rule,
            "Grid_Factor": grid_factor,
            "base_difficulty": base_difficulty,
            "total_difficulty（Charging facilities.py）": base_difficulty * grid_factor,
            "电网接入容量_MW": "未计算：原程序无电网接入容量变量/公式",
            "电网接入约束": "无硬约束；Grid_Factor仅进入费用代理项",
            "参数/公式来源": "Charging facilities.py:274-305, 316-319; COST_PARAMS:13-18",
        })
fields = list(rows[0])
write_csv(GOAL / "G2充电站设施配置.csv", fields, rows)

# Read the seven requested Highs defaults in the exact Python environment used for G2.
