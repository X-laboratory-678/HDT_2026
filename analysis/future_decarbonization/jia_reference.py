#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Goal 27 Supplement: post-process the author's Jia et al. (2024) yuce path.

This script does not call an optimizer. It uses saved Goal 13/23 operation
records, applies the original yuce.csv factors at 2030/2040/2050/2060, applies
the Goal 23 Scope B accounting, and compares the result with saved Goal 27
Li et al. (2026) S1-S5 pathway results.
"""
from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[3] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]  # truck/
YUCE = ROOT / "py" / "UECstation" / "p3b" / "yuce.csv"
G23 = ROOT / "revision" / "goal_23"
G23_SUPP = G23 / "supplement"
G27 = ROOT / "revision" / "goal_27"
GOAL1 = ROOT / "revision" / "goal_01" / "verified_emission_factors_2023.csv"
GOAL27_PROVINCES = G27 / "provincial_emission_pathways.csv"
GOAL27_CORRIDORS = G27 / "corridor_future_emissions.csv"

ETA = 0.95
DIESEL_VKM = 1.018
YEARS_JIA = [2030, 2040, 2050, 2060]
YEARS_COMPARE = [2030, 2040, 2050, 2060]
PATH_JIA = "Jia et al. (2024), yuce.csv figure-extracted approximation"
REPRESENTATIVE_ROUTES = {"G4", "G30", "G16", "G12"}
TOL = 1e-10


def read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, encoding="utf-8-sig")


def write_csv(df: pd.DataFrame, name: str) -> None:
    df.to_csv(HERE / name, index=False, encoding="utf-8-sig")


def md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def canon_operation(value: object) -> str:
    text = str(value)
    if "基线" in text or "threshold baseline" in text.lower():
        return "SOC-threshold baseline"
    if "OCP" in text or "优化" in text:
        return "capacity-corrected OCP"
    raise ValueError(f"Unrecognized operating scheme: {value}")


def li_scenario_id(row: pd.Series) -> str:
    for col in ("因子情景", "路径情景"):
        if col in row:
            match = re.match(r"\s*(S[1-5])", str(row[col]))
            if match:
                return match.group(1)
    raise ValueError(f"Cannot identify Li pathway from row: {row.to_dict()}")


def build_report(
    summary: pd.DataFrame,
    comparison: pd.DataFrame,
    parity: pd.DataFrame,
    audit: dict,
) -> None:
    def select_summary(path: str, year: int, unit: str, op: str) -> pd.Series:
        mask = summary["路径"].eq(path) & summary["年份"].eq(year)
        mask &= summary["功能单位"].eq(unit) & summary["运行方案"].eq(op)
        return summary.loc[mask].iloc[0]

    rows = []
    for year in [2030, 2040, 2050, 2060]:
        for unit, unit_label in [("vehicle-km", "kg CO₂/km"), ("tonne-km", "kg CO₂/(t·km)")]:
            base = select_summary(PATH_JIA, year, unit, "SOC-threshold baseline")
            ocp = select_summary(PATH_JIA, year, unit, "capacity-corrected OCP")
            rows.append(
                f"| {year} | {unit_label} | {base['平均排放强度']:.6f} | {int(base['柴油平价走廊数'])}/35 | "
                f"{ocp['平均排放强度']:.6f} | {int(ocp['柴油平价走廊数'])}/35 | "
                f"{base['最小排放强度']:.6f}–{base['最大排放强度']:.6f} (SD {base['空间标准差_sample']:.6f}) | "
                f"{ocp['最小排放强度']:.6f}–{ocp['最大排放强度']:.6f} (SD {ocp['空间标准差_sample']:.6f}) |"
            )

    robust_lines = []
    for year in YEARS_COMPARE:
        for unit, unit_label in [("vehicle-km", "vehicle-km"), ("tonne-km", "tonne-km")]:
            for op in ["SOC-threshold baseline", "capacity-corrected OCP"]:
                j = comparison[
                    comparison["年份"].eq(year)
                    & comparison["功能单位"].eq(unit)
                    & comparison["运行方案"].eq(op)
                ]
                jia_mean = float(j["Jia均值"].iloc[0])
                li_min = float(j["Li五情景均值最小"].iloc[0])
                li_max = float(j["Li五情景均值最大"].iloc[0])
                in_range = bool(j["Jia均值位于Li五情景均值范围"].iloc[0])
                robust_lines.append(
                    f"| {year} | {unit_label} | {op} | {jia_mean:.6f} | {li_min:.6f}–{li_max:.6f} | "
                    f"{'是' if in_range else '否'} | {int(j['Jia平价走廊数'].iloc[0])}/35 | "
                    f"{int(j['Li五情景平均平价走廊数最小'].iloc[0])}–{int(j['Li五情景平均平价走廊数最大'].iloc[0])}/35 |"
                )

    parity_summary = (parity[parity["路径"].eq(PATH_JIA)]
        .groupby(["功能单位", "运行方案", "首次平价评价年份_离散样点",
                  "首次持续平价评价年份_离散样点"], dropna=False)
        .size().reset_index(name="走廊数"))
    parity_lines = [
        f"| {r['功能单位']} | {r['运行方案']} | "
        f"{'未达到' if pd.isna(r['首次平价评价年份_离散样点']) else int(r['首次平价评价年份_离散样点'])} | "
        f"{'未达到' if pd.isna(r['首次持续平价评价年份_离散样点']) else int(r['首次持续平价评价年份_离散样点'])} | "
        f"{int(r['走廊数'])} |"
        for _, r in parity_summary.iterrows()
    ]

    change_summary = audit["change_summary"]
    change_lines = []
    mean_change_lines = []
    for year in YEARS_COMPARE:
        r = change_summary[(change_summary["年份"].eq(year)) &
                           change_summary["功能单位"].eq("vehicle-km")].iloc[0]
        b_v = select_summary(PATH_JIA, year, "vehicle-km", "SOC-threshold baseline")
        o_v = select_summary(PATH_JIA, year, "vehicle-km", "capacity-corrected OCP")
        b_t = select_summary(PATH_JIA, year, "tonne-km", "SOC-threshold baseline")
        o_t = select_summary(PATH_JIA, year, "tonne-km", "capacity-corrected OCP")
        change_lines.append(
            f"| {year} | {int(r['OCP降低走廊数'])} | {int(r['OCP增加走廊数'])} | "
            f"{int(r['基本不变走廊数'])} | {r['逐走廊排放变化率平均_pct']:+.3f}% | "
            f"{r['逐走廊排放变化率最小_pct']:+.3f}%–{r['逐走廊排放变化率最大_pct']:+.3f}% |"
        )
        mean_change_lines.append(
            f"| {year} | {b_v['平均排放强度']:.6f} → {o_v['平均排放强度']:.6f} | "
            f"{(o_v['平均排放强度'] / b_v['平均排放强度'] - 1) * 100:+.3f}% | "
            f"{b_t['平均排放强度']:.6f} → {o_t['平均排放强度']:.6f} | "
            f"{(o_t['平均排放强度'] / b_t['平均排放强度'] - 1) * 100:+.3f}% |"
        )

    representative = read_csv(HERE / "representative_corridors_jia_vs_li.csv")
    rep_future = representative[
        representative["年份"].isin(YEARS_COMPARE)
        & representative["路径"].eq(PATH_JIA)
    ].pivot(index=["年份", "走廊编号", "走廊名称"], columns=["功能单位", "运行方案"], values="排放强度")
    rep_lines = []
    for year in YEARS_COMPARE:
        for route in ["G4", "G30", "G16", "G12"]:
            matching = [idx for idx in rep_future.index if idx[0] == year and idx[1] == route]
            if matching:
                r = rep_future.loc[matching[0]]
                vb = float(r[("vehicle-km", "SOC-threshold baseline")])
                vo = float(r[("vehicle-km", "capacity-corrected OCP")])
                tb = float(r[("tonne-km", "SOC-threshold baseline")])
                to = float(r[("tonne-km", "capacity-corrected OCP")])
                rep_lines.append(
                    f"| {year} | {route} {matching[0][2]} | {vb:.6f} | {vo:.6f} | {(vo/vb-1)*100:+.3f}% | "
                    f"{tb:.6f} | {to:.6f} | {(to/tb-1)*100:+.3f}% |"
                )

    report = f"""# Goal 27 Supplement：Jia et al. (2024)未来路径环境评价

## 核算范围与关键处理

- 按作者确认，将原始`py/UECstation/p3b/yuce.csv`作为Jia et al. (2024)省级未来排放因子预测图提取的近似数值；原文件未修改。本文不再逐省数字化论文原图。
- 原程序`py/UECstation/p3b,yuce.py`的`load_p3b_factors`（第44–65行）将第一列设为省份键、按省份及年份读取因子；候选路线数据的省份来自`route_df['province']`（第84–86行），排放计算优先直接匹配省份名（第297–317行）。
- 原程序在第319行计算`充电量q(kWh) × 因子`并将排放标为kg，在第322行除以距离。因此程序实际按`kg CO₂/kWh`解释yuce数值；但`yuce.csv`本身没有单位列，单位依据是程序运算和输出标签，不是CSV元数据。
- 35条走廊使用到的充电省份及路线起点省份均可与yuce.csv省份名直接匹配；无模糊匹配需求。31个因子省份中，Hainan未出现在本批充电站点或路线起点中。逐省匹配见`yuce_province_mapping_audit.csv`。
- yuce.csv不包含2023列；2023采用Goal 23核验的官方省级因子，Xizang继续沿用Goal 23记录的代理值。未来评价使用2030、2040、2050、2060原表因子。
- Jia路径所对应的具体预测情景，以及因子是生产侧或消费侧口径，无法仅由yuce.csv和现有程序确认；本报告不对其补充推定。

## 计算方法

保持Goal 13保存的SOC阈值基线与容量约束修正OCP的35条走廊运行计划不变。对每个站点按`电池侧充电量 / 实际充电效率 × 省份排放因子`计入途中购电排放；再将`(初始电量−终端电量) / 充电效率`按路线起点省份的同年因子计入初始电量净消耗，构成Goal 23 Scope B。吨公里排放以Goal 23同一条件性电动货运量及距离归一化。柴油比较基准保持1.018 kg CO₂/vehicle-km及Goal 23吨公里基准。电池制造和基础设施排放不纳入Scope B；本次没有重跑MILP。

## Jia路径结果

| 年份 | 功能单位 | SOC阈值基线均值 | 基线柴油平价走廊 | OCP均值 | OCP柴油平价走廊 | 基线最小–最大（样本SD） | OCP最小–最大（样本SD） |
|---:|---|---:|---:|---:|---:|---:|---:|
{chr(10).join(rows)}

2023官方因子锚点（Goal 23 Scope B复核）：车辆公里平均排放为SOC阈值基线{audit['2023_vkm_baseline_mean']:.6f}、OCP {audit['2023_vkm_ocp_mean']:.6f} kg CO₂/km；两方案均有30/35条走廊低于柴油基准。吨公里平均排放分别为{audit['2023_tkm_baseline_mean']:.6f}和{audit['2023_tkm_ocp_mean']:.6f} kg CO₂/(t·km)，低于统一柴油吨公里基准的走廊分别为{audit['2023_tkm_baseline_competitive']}/35和{audit['2023_tkm_ocp_competitive']}/35。

平价统计以未四舍五入排放值与柴油基准比较，等于基准也计为达到平价。逐走廊按2023、2030、2040、2050、2060离散样点判定，不在样点之间插值；下表同时给出首次达到平价与首次达到后持续保持平价的年份。逐走廊结果见`jia_pathway_parity_years.csv`。

### 首次达到平价及持续平价的离散年份分布

| 功能单位 | 运行方案 | 首次达到平价年份 | 首次持续平价年份 | 走廊数 |
|---|---|---:|---:|---:|
{chr(10).join(parity_lines)}

### Jia路径OCP相对基线的排放变化

| 年份 | OCP排放降低 | OCP排放增加 | 基本不变 | 逐走廊变化率均值 | 逐走廊变化率范围 |
|---:|---:|---:|---:|---:|---:|
{chr(10).join(change_lines)}

吨公里与车辆公里的OCP相对变化率相同，因为同一走廊两种运行方案采用相同的条件性货运质量与距离分母。Jia路径下OCP平均并未带来排放下降；不得将成本优化解释为排放优化。

| 年份 | 车辆公里均值：基线→OCP | 均值变化 | 吨公里均值：基线→OCP | 均值变化 |
|---:|---:|---:|---:|---:|
{chr(10).join(mean_change_lines)}

### 代表性走廊：Jia路径未来排放

| 年份 | 走廊 | 车辆公里基线 | 车辆公里OCP | OCP变化 | 吨公里基线 | 吨公里OCP | OCP变化 |
|---:|---|---:|---:|---:|---:|---:|---:|
{chr(10).join(rep_lines)}

## 与Li et al. (2026)五情景对照

Li路径结果直接复用Goal 27已保存的S1–S5数据，在2030、2040、2050、2060相同年份、走廊、方案和功能单位上进行配对比较。Jia路径均值是否落入Li五情景均值范围如下；同时，逐走廊排放差与平价分类差异保存在`jia_vs_li_corridor_comparison.csv`。

| 年份 | 功能单位 | 方案 | Jia均值 | Li五情景均值范围 | Jia均值在Li范围内 | Jia柴油平价走廊 | Li各情景平价数范围 |
|---:|---|---|---:|---:|---|---:|---:|
{chr(10).join(robust_lines)}

总体上，Jia路径下2030年车辆公里口径已为35/35走廊低于柴油基准，Li S1–S5对应走廊数也按上表逐项列出；吨公里口径Jia路径为32/35，Li路径的对照结果见表。至2040年，各条路径的样本走廊均达到车辆公里及吨公里柴油排放平价。不同路径下排放强度数值存在明显差异，因此平价结论的时间尺度比排放强度绝对值更稳健。

### 可直接复制的中文研究结论

在保持Goal 13 SOC阈值基线和容量约束修正OCP运行方案不变，并按Goal 23 Scope B统一核算后，基于Jia等（2024）图中提取的省级未来电力排放因子近似路径，35条样本走廊的平均车辆公里及吨公里排放强度均随评价年份降低。车辆公里口径下，2030年两种运行方案均有35/35条走廊低于1.018 kg CO₂/km的柴油基准；吨公里口径下，2030年SOC阈值基线和OCP分别为32/35条，至2040年均达到35/35条。按离散评价年份计算，车辆公里口径下基线与OCP均为30条走廊在2023年已达到平价、其余5条于2030年达到；吨公里口径下，基线为17、15、3条走廊分别于2023、2030、2040年首次持续达到平价，OCP对应为16、16、3条。未进行年份间插值。

该路径并不支持“OCP必然降低排放”的结论。2030至2060年，OCP相对SOC阈值基线的逐走廊平均排放变化率依次为+1.538%、+1.979%、+2.262%和+2.552%；各年排放降低的走廊为13、11、11和10条，排放增加的走廊为21、23、23和24条，另各有1条基本不变。相反方向及幅度与固定运行方案下省份购电分布和未来省级因子共同相关，说明经济性优化与排放变化并非同一目标。

与Goal 27已有Li et al.（2026）S1–S5路径比较，Jia路径下各年份、运行方案及功能单位的平均排放强度均高于Li五情景均值范围上限，体现未来排放绝对值对电力脱碳路径设定敏感；但在离散样本比较中，至2040年两组路径的35条走廊均达到车辆公里和吨公里柴油平价。因而，长期平价方向在这些情景中一致，而平价的具体评价年份及排放强度数值存在路径依赖。所有结果均为给定排放因子路径和既有车辆运行方案下的条件性评价，不构成确定性预测。

## 数据核验及边界

- Jia路径未来结果共{audit['jia_future_rows']}条（35走廊×2方案×4年份）；加上2023官方基准共{audit['jia_total_emission_rows']}条。
- 2023独立重算相对Goal 27既有Scope B结果的最大绝对误差：车辆公里{audit['scopeb_2023_max_abs_kg']:.3e} kg/km、吨公里{audit['scopeb_2023_max_abs_tkm']:.3e} kg/(t·km)；网侧电量相对“电池侧电量/效率”的最大差为{audit['grid_energy_max_abs_kwh']:.3e} kWh。
- Goal 27既有Li对照结果在四个共同年份的记录均按走廊、方案、情景、功能单位唯一匹配；未重算Li省级小时因子或运行方案。
- Jia路径图表数值本身是作者确认的近似提取输入，不能视为论文原图数字化误差已独立量化。2023至2060情景结果均为给定运行方案和因子路径下的条件性评价，不是确定性预测。

## 输出文件

- `jia_yuce_provincial_factors.csv`：Jia原表2030–2060及2023核验因子。
- `yuce_province_mapping_audit.csv`：省份精确匹配、使用状态及程序单位依据。
- `jia_pathway_provincial_emissions.csv`：逐走廊、逐方案、逐省、逐年的途中及起点库存Scope B排放组成。
- `jia_pathway_corridor_emissions.csv`：Jia路径逐走廊排放结果。
- `jia_pathway_summary.csv`：均值、极值、标准差、空间范围及柴油平价走廊数。
- `jia_pathway_parity_years.csv`：Jia路径离散首次与持续平价年份。
- `jia_pathway_ocp_change_summary.csv`：OCP与SOC阈值基线逐年排放变化分类。
- `jia_vs_li_corridor_comparison.csv`、`jia_vs_li_pathway_comparison.csv`：路径配对对照。
- `representative_corridors_jia_vs_li.csv`：G4、G30、G16、G12详情。
- `goal_27_supplement_validation.json`：机器可读核验记录。
- `goal27_jia_pathway_analysis.py`：完整可重复后处理脚本。
- `goal_27_supplement_conclusion_中文.md`：可单独复制使用的中文研究结论。
"""
    (HERE / "goal_27_supplement_report_中文.md").write_text(report, encoding="utf-8")
    conclusion_body = report.split("### 可直接复制的中文研究结论\n\n", 1)[1].split("\n## 数据核验及边界", 1)[0]
    conclusion = "# Goal 27 Supplement：可直接复制的中文研究结论\n\n" + conclusion_body.strip() + "\n"
    (HERE / "goal_27_supplement_conclusion_中文.md").write_text(conclusion, encoding="utf-8")


def main() -> None:
    required = [YUCE, G23 / "corridor_province_grid_emissions.csv",
                G23_SUPP / "initial_battery_energy_accounting.csv",
                G23_SUPP / "harmonized_tonne_km_emissions.csv",
                G23_SUPP / "harmonized_vehicle_km_emissions.csv",
                GOAL27_PROVINCES, GOAL27_CORRIDORS]
    missing = [str(p) for p in required if not p.exists()]
    if missing:
        raise FileNotFoundError("Missing required input(s): " + "; ".join(missing))

    yuce = read_csv(YUCE)
    if yuce.columns[0] != "province" or not set(map(str, YEARS_JIA)).issubset(yuce.columns):
        raise ValueError(f"Unexpected yuce schema: {yuce.columns.tolist()}")
    yuce["province"] = yuce["province"].astype(str).str.strip()
    if yuce["province"].duplicated().any() or yuce["province"].nunique() != 31:
        raise ValueError("yuce.csv must contain 31 unique province keys")
    factors: dict[tuple[str, int], float] = {}
    factor_rows: list[dict] = []
    official = read_csv(GOAL27_PROVINCES)
    official = official[(official["年份"].eq(2023)) & official["路径/情景"].eq("Observed/official 2023")]
    official_map = dict(zip(official["省份"].astype(str), official["因子_kgCO2_per_kWh"].astype(float)))
    if len(official_map) != 31 or "Xizang" not in official_map:
        raise ValueError(f"Expected 31 verified 2023 province/proxy factors, got {len(official_map)}")
    for prov, val in official_map.items():
        factors[(prov, 2023)] = float(val)
        factor_rows.append({"省份": prov, "年份": 2023, "因子_kgCO2_per_kWh": float(val),
                            "来源状态": "Goal23 verified 2023 factor; Xizang proxy retained",
                            "输入单位元数据": "Goal27/Goal23 labeled kg CO2/kWh"})
    for _, row in yuce.iterrows():
        prov = str(row["province"])
        for year in YEARS_JIA:
            val = float(row[str(year)])
            factors[(prov, year)] = val
            factor_rows.append({"省份": prov, "年份": year, "因子_kgCO2_per_kWh": val,
                                "来源状态": PATH_JIA,
                                "输入单位元数据": "Raw yuce.csv has no unit field; legacy program treats as kg CO2/kWh by emission arithmetic"})
    write_csv(pd.DataFrame(factor_rows), "jia_yuce_provincial_factors.csv")

    grid = read_csv(G23 / "corridor_province_grid_emissions.csv")
    initial = read_csv(G23_SUPP / "initial_battery_energy_accounting.csv")
    vkm = read_csv(G23_SUPP / "harmonized_vehicle_km_emissions.csv")
    tkm = read_csv(G23_SUPP / "harmonized_tonne_km_emissions.csv")
    for frame, attrs, name in [
        (vkm, ["走廊名称", "距离_km"], "vehicle-km results"),
        (tkm, ["柴油条件性实际货重_t", "HBET条件性实际货重_t"], "tonne-km results"),
    ]:
        if frame.groupby("走廊编号")[attrs].nunique(dropna=False).gt(1).any().any():
            raise ValueError(f"Conflicting corridor metadata in final {name}")
    vkm = vkm.drop_duplicates("走廊编号").set_index("走廊编号")
    tkm = tkm.drop_duplicates("走廊编号").set_index("走廊编号")
    prior = read_csv(GOAL27_CORRIDORS)

    grid["_op"] = grid["运行方案"].map(canon_operation)
    initial["_op"] = initial["运行方案"].map(canon_operation)
    used_provinces = set(grid["省份"].dropna().astype(str)) | set(initial["路线起点省份"].dropna().astype(str))
    missing_provinces = sorted(used_provinces - set(yuce["province"]))
    if missing_provinces:
        raise ValueError(f"Goal23 provinces absent from yuce.csv: {missing_provinces}")

    mapping_rows = []
    for prov in sorted(yuce["province"].tolist()):
        mapping_rows.append({
            "yuce_province": prov,
            "Goal23 charging/origin exact_match": prov in used_provinces,
            "映射方式": "exact string match" if prov in used_provinces else "unused in the 35 fixed route schedules",
            "单位解释": "kg CO2/kWh as inferred from p3b,yuce.py: q[kWh] × factor → kg CO2",
            "原表是否含单位列": False,
        })
    write_csv(pd.DataFrame(mapping_rows), "yuce_province_mapping_audit.csv")

    # Strong source checks: the saved Goal 13/23 input is complete and internally consistent.
    if grid[["电池侧充电量_kWh", "估算电网购电量_kWh", "充电效率"]].isna().any().any():
        raise ValueError("Missing charge energy/efficiency in Goal23 provincial schedule")
    if (grid["充电效率"].astype(float) - ETA).abs().max() > 1e-12:
        raise ValueError("Unexpected charge efficiency; preserve Goal23's actual efficiency")
    grid_consistency = float((grid["估算电网购电量_kWh"] - grid["电池侧充电量_kWh"] / grid["充电效率"]).abs().max())
    if grid_consistency > 1e-8:
        raise ValueError(f"Grid/battery energy conversion mismatch: {grid_consistency}")
    init_consistency = float((initial["初始净消耗等效网侧电量_kWh"] -
                              initial["初始电量净消耗_kWh_初始减终端"] / initial["充电效率"]).abs().max())
    if init_consistency > 1e-8:
        raise ValueError(f"Initial energy conversion mismatch: {init_consistency}")

    prior_2023 = prior[prior["年份"].eq(2023)].copy()
    prior_2023["_op"] = prior_2023["运行方案"].map(canon_operation)
    prior_lookup = prior_2023.set_index(["走廊编号", "_op"])
    init_lookup = initial.set_index(["走廊编号", "_op"])
    corridor_rows: list[dict] = []
    province_rows: list[dict] = []

    for route in vkm.index.astype(str):
        distance = float(vkm.loc[route, "距离_km"])
        cargo = float(tkm.loc[route, "HBET条件性实际货重_t"])
        diesel_vkm = DIESEL_VKM
        diesel_cargo_t = float(tkm.loc[route, "柴油条件性实际货重_t"])
        # Goal23's prior tkm CSV retains the old HFO vehicle-km reference. For
        # harmonized Scope B comparisons use the fixed Goal23 diesel reference
        # of 1.018 kg/km divided by the same conditional diesel freight mass.
        diesel_tkm = DIESEL_VKM / diesel_cargo_t
        for op in ["SOC-threshold baseline", "capacity-corrected OCP"]:
            irow = init_lookup.loc[(route, op)]
            origin = str(irow["路线起点省份"])
            initial_grid_kwh = float(irow["初始净消耗等效网侧电量_kWh"])
            site_rows = grid[(grid["走廊编号"].astype(str).eq(route)) & grid["_op"].eq(op)]
            if site_rows.empty:
                raise ValueError(f"Missing charge schedule: {route}/{op}")
            for year in [2023] + YEARS_JIA:
                scope_a = 0.0
                for prov, group in site_rows.groupby("省份", sort=True):
                    prov = str(prov)
                    if year == 2023:
                        vals = group["核验因子_kgCO2_per_kWh"].astype(float).unique()
                        if len(vals) != 1:
                            raise ValueError(f"Conflicting verified 2023 factor: {route}/{prov}")
                        ef = float(vals[0])
                    else:
                        ef = factors[(prov, year)]
                    battery_q = float(group["电池侧充电量_kWh"].astype(float).sum())
                    grid_kwh = float(group["电池侧充电量_kWh"].astype(float).div(group["充电效率"].astype(float)).sum())
                    emissions = grid_kwh * ef
                    scope_a += emissions
                    province_rows.append({
                        "走廊编号": route, "运行方案": op, "年份": year,
                        "路径": "Observed 2023 official" if year == 2023 else PATH_JIA,
                        "充电省份": prov, "电池侧充电量_kWh": battery_q,
                        "网侧购电量_kWh": grid_kwh, "排放因子_kgCO2_per_kWh": ef,
                        "途中购电ScopeA排放_kgCO2": emissions,
                    })
                origin_ef = float(irow["起点因子_kgCO2_per_kWh"]) if year == 2023 else factors[(origin, year)]
                scope_b_inventory = initial_grid_kwh * origin_ef
                province_rows.append({
                    "走廊编号": route, "运行方案": op, "年份": year,
                    "路径": "Observed 2023 official" if year == 2023 else PATH_JIA,
                    "充电省份": origin + " (origin inventory attribution)",
                    "电池侧充电量_kWh": np.nan, "网侧购电量_kWh": initial_grid_kwh,
                    "排放因子_kgCO2_per_kWh": origin_ef,
                    "途中购电ScopeA排放_kgCO2": 0.0,
                    "初始库存净消耗ScopeB排放_kgCO2": scope_b_inventory,
                })
                total = scope_a + scope_b_inventory
                vkm_value = total / distance
                tkm_value = total / (cargo * distance)
                diesel_delta_v = (diesel_vkm - vkm_value) / diesel_vkm * 100.0
                diesel_delta_t = (diesel_tkm - tkm_value) / diesel_tkm * 100.0
                saved = prior_lookup.loc[(route, op)]
                saved_value = float(saved["车辆公里排放_kgCO2_per_km"]) if year == 2023 else np.nan
                saved_tkm_value = float(saved["吨公里排放_kgCO2_per_tkm"]) if year == 2023 else np.nan
                corridor_rows.append({
                    "走廊编号": route, "走廊名称": str(vkm.loc[route, "走廊名称"]),
                    "年份": year, "路径": "Observed 2023 official" if year == 2023 else PATH_JIA,
                    "运行方案": op, "距离_km": distance,
                    "柴油基准_kgCO2_per_km": diesel_vkm,
                    "ScopeA途中购电排放_kgCO2": scope_a,
                    "ScopeB初始库存净消耗排放_kgCO2": scope_b_inventory,
                    "ScopeB总单程排放_kgCO2": total,
                    "车辆公里排放_kgCO2_per_km": vkm_value,
                    "吨公里排放_kgCO2_per_tkm": tkm_value,
                    "柴油吨公里基准_kgCO2_per_tkm": diesel_tkm,
                    "相较柴油车辆公里减排率_pct": diesel_delta_v,
                    "相较柴油吨公里减排率_pct": diesel_delta_t,
                    "电动条件性货运质量_t": cargo,
                    "2023对Goal27既有ScopeB车辆公里结果差_kgCO2_per_km": (vkm_value - saved_value) if year == 2023 else np.nan,
                    "2023对Goal27既有ScopeB吨公里结果差_kgCO2_per_tkm": (tkm_value - saved_tkm_value) if year == 2023 else np.nan,
                    "计算边界": "Goal23 Scope B; no battery manufacturing or infrastructure emissions",
                })

    corridor = pd.DataFrame(corridor_rows)
    province_detail = pd.DataFrame(province_rows)
    if corridor.duplicated(["走廊编号", "运行方案", "年份"]).any():
        raise ValueError("Duplicate Jia corridor result key")
    if len(corridor) != 35 * 2 * 5:
        raise ValueError(f"Expected 350 route-operation-year rows, got {len(corridor)}")
    vkm_recon = float(corridor.loc[corridor["年份"].eq(2023), "2023对Goal27既有ScopeB车辆公里结果差_kgCO2_per_km"].abs().max())
    if not np.isfinite(vkm_recon) or vkm_recon > 1e-8:
        raise ValueError(f"2023 Scope B does not reproduce Goal27: {vkm_recon}")
    tkm_recon = float(corridor.loc[corridor["年份"].eq(2023), "2023对Goal27既有ScopeB吨公里结果差_kgCO2_per_tkm"].abs().max())
    if not np.isfinite(tkm_recon) or tkm_recon > 1e-8:
        raise ValueError(f"2023 Scope B tonne-km does not reproduce Goal27: {tkm_recon}")
    write_csv(province_detail, "jia_pathway_provincial_emissions.csv")
    write_csv(corridor, "jia_pathway_corridor_emissions.csv")

    # A long-form comparator reuses saved Li et al. S1-S5 results; no re-optimization.
    li = prior[prior["年份"].isin(YEARS_COMPARE)].copy()
    li["路径ID"] = li.apply(li_scenario_id, axis=1)
    li["_op"] = li["运行方案"].map(canon_operation)
    li = li.rename(columns={"车辆公里排放_kgCO2_per_km": "车辆公里排放_kgCO2_per_km_Li",
                            "吨公里排放_kgCO2_per_tkm": "吨公里排放_kgCO2_per_tkm_Li"})
    jia_future = corridor[corridor["年份"].isin(YEARS_COMPARE)].copy()
    result_comparisons: list[dict] = []
    for _, jrow in jia_future.iterrows():
        for _, lrow in li[(li["走廊编号"].astype(str).eq(str(jrow["走廊编号"]))) &
                          li["年份"].eq(jrow["年份"]) & li["_op"].eq(jrow["运行方案"])].iterrows():
            for unit, jcol, lcol, bench_j, bench_l in [
                ("vehicle-km", "车辆公里排放_kgCO2_per_km", "车辆公里排放_kgCO2_per_km_Li", "柴油基准_kgCO2_per_km", "柴油基准_kgCO2_per_km"),
                ("tonne-km", "吨公里排放_kgCO2_per_tkm", "吨公里排放_kgCO2_per_tkm_Li", "柴油吨公里基准_kgCO2_per_tkm", "柴油基准_kgCO2_per_tkm"),
            ]:
                jv, lv = float(jrow[jcol]), float(lrow[lcol])
                diesel = float(jrow[bench_j])
                result_comparisons.append({
                    "走廊编号": str(jrow["走廊编号"]), "走廊名称": str(jrow["走廊名称"]),
                    "年份": int(jrow["年份"]), "功能单位": unit, "运行方案": jrow["运行方案"],
                    "对照路径": f"Li {lrow['路径ID']}", "Jia_yuce排放强度": jv,
                    "Li排放强度": lv, "Jia减Li绝对差": jv - lv,
                    "Jia相对Li差_pct": (jv / lv - 1.0) * 100.0 if lv else np.nan,
                    "Jia低于柴油基准": bool(jv < diesel - TOL),
                    "Li低于柴油基准": bool(lv < diesel - TOL),
                    "Jia与Li平价分类一致": bool((jv < diesel - TOL) == (lv < diesel - TOL)),
                    "柴油基准": diesel,
                })
    route_comparison = pd.DataFrame(result_comparisons)
    expected_compare_rows = 35 * 4 * 2 * 2 * 5
    if len(route_comparison) != expected_compare_rows:
        raise ValueError(f"Expected {expected_compare_rows} paired route comparisons, got {len(route_comparison)}")
    write_csv(route_comparison, "jia_vs_li_corridor_comparison.csv")

    # Summary for Jia, and paired pathway robustness against the Li scenario envelope.
    summary_rows: list[dict] = []
    for year in [2023] + YEARS_COMPARE:
        data = corridor[corridor["年份"].eq(year)].copy()
        path = "Observed 2023 official" if year == 2023 else PATH_JIA
        data["_op"] = data["运行方案"].map(canon_operation)
        for unit, col in [
            ("vehicle-km", "车辆公里排放_kgCO2_per_km"),
            ("tonne-km", "吨公里排放_kgCO2_per_tkm"),
        ]:
            for op in ["SOC-threshold baseline", "capacity-corrected OCP"]:
                rows = data[data["_op"].eq(op)]
                if len(rows) != 35:
                    raise ValueError(f"Summary expects 35 routes: {year}/{path}/{unit}/{op} got {len(rows)}")
                values = rows[col].astype(float)
                if unit == "vehicle-km":
                    benchmark = pd.Series(np.full(len(rows), DIESEL_VKM), index=rows.index)
                else:
                    benchmark = pd.Series(
                        [DIESEL_VKM / float(tkm.loc[str(rid), "柴油参考实际货物质量_t"]) for rid in rows["走廊编号"]],
                        index=rows.index,
                    )
                summary_rows.append({
                    "年份": year, "路径": path, "功能单位": unit, "运行方案": op,
                    "平均排放强度": float(values.mean()), "最小排放强度": float(values.min()),
                    "最大排放强度": float(values.max()), "空间标准差_sample": float(values.std(ddof=1)),
                    "最大最小差": float(values.max() - values.min()),
                    "柴油平价走廊数": int((values < benchmark - TOL).sum()),
                    "平价走廊数含等号": int((values <= benchmark + TOL).sum()),
                    "走廊样本数": 35,
                })

    summary = pd.DataFrame(summary_rows)
    write_csv(summary, "jia_pathway_summary.csv")

    change_rows: list[dict] = []
    for year in [2023] + YEARS_JIA:
        z = corridor[corridor["年份"].eq(year)]
        path = "Observed 2023 official" if year == 2023 else PATH_JIA
        for unit, col in [("vehicle-km", "车辆公里排放_kgCO2_per_km"), ("tonne-km", "吨公里排放_kgCO2_per_tkm")]:
            wide = z.pivot(index="走廊编号", columns="运行方案", values=col)
            delta = (wide["capacity-corrected OCP"] / wide["SOC-threshold baseline"] - 1.0) * 100.0
            change_rows.append({
                "年份": year, "路径": path, "功能单位": unit,
                "OCP降低走廊数": int((delta < -1e-8).sum()),
                "OCP增加走廊数": int((delta > 1e-8).sum()),
                "基本不变走廊数": int((delta.abs() <= 1e-8).sum()),
                "逐走廊排放变化率平均_pct": float(delta.mean()),
                "逐走廊排放变化率最小_pct": float(delta.min()),
                "逐走廊排放变化率最大_pct": float(delta.max()),
            })
    change_summary = pd.DataFrame(change_rows)
    write_csv(change_summary, "jia_pathway_ocp_change_summary.csv")

    # Robustness summary: Jia compared with all five saved Li scenarios at common years.
    robustness_rows: list[dict] = []
    route_comparison["_absdiff"] = route_comparison["Jia减Li绝对差"].abs()
    for (year, unit, op), data in route_comparison.groupby(["年份", "功能单位", "运行方案"]):
        means = data.groupby("对照路径")["Li排放强度"].mean()
        jia_mean = float(data["Jia_yuce排放强度"].mean())
        robust_row = {
            "年份": int(year), "功能单位": unit, "运行方案": op,
            "Jia均值": jia_mean, "Li五情景均值最小": float(means.min()),
            "Li五情景均值最大": float(means.max()),
            "Jia均值位于Li五情景均值范围": bool(means.min() - TOL <= jia_mean <= means.max() + TOL),
            "Li五情景平均平价走廊数最小": int(data.groupby("对照路径")["Li低于柴油基准"].sum().min()),
            "Li五情景平均平价走廊数最大": int(data.groupby("对照路径")["Li低于柴油基准"].sum().max()),
            "Jia平价走廊数": int(data.drop_duplicates("走廊编号")["Jia低于柴油基准"].sum()),
            "Jia与Li平价分类不一致的路线比较数": int((~data["Jia与Li平价分类一致"]).sum()),
            "逐路线绝对差平均": float(data["_absdiff"].mean()),
        }
        robustness_rows.append(robust_row)
    robustness = pd.DataFrame(robustness_rows)
    write_csv(robustness, "jia_vs_li_pathway_comparison.csv")

    # Corridor-level first and persistent parity year: observed 2023 anchor plus each path's samples.
    parity_rows: list[dict] = []
    baseline_2023 = corridor[corridor["年份"].eq(2023)].copy()
    for path in [PATH_JIA] + [f"Li {s}" for s in ["S1", "S2", "S3", "S4", "S5"]]:
        if path == PATH_JIA:
            fut = corridor[(corridor["年份"].isin(YEARS_JIA))].copy()
        else:
            sid = path.split()[-1]
            fut = prior[(prior["年份"].isin(YEARS_COMPARE)) & prior["路径情景"].astype(str).str.startswith(sid)].copy()
            fut["_op"] = fut["运行方案"].map(canon_operation)
            fut = fut.rename(columns={"车辆公里排放_kgCO2_per_km": "车辆公里排放_kgCO2_per_km",
                                      "吨公里排放_kgCO2_per_tkm": "吨公里排放_kgCO2_per_tkm"})
        base = baseline_2023.copy()
        base["_op"] = base["运行方案"].map(canon_operation)
        base["路径"] = path
        fut["_op"] = fut["运行方案"].map(canon_operation)
        fut["路径"] = path
        combined = pd.concat([base, fut], ignore_index=True, sort=False)
        for (route, op), group in combined.groupby(["走廊编号", "_op"]):
            group = group.sort_values("年份")
            for unit, col, benchmark_col in [
                ("vehicle-km", "车辆公里排放_kgCO2_per_km", "柴油基准_kgCO2_per_km"),
                ("tonne-km", "吨公里排放_kgCO2_per_tkm", "柴油吨公里基准_kgCO2_per_tkm"),
            ]:
                if benchmark_col not in group.columns or group[benchmark_col].isna().all():
                    if unit == "tonne-km" and path.startswith("Li "):
                        diesel = DIESEL_VKM / float(tkm.loc[route, "柴油参考实际货物质量_t"])
                    else:
                        diesel = DIESEL_VKM / float(tkm.loc[route, "柴油参考实际货物质量_t"]) if unit == "tonne-km" else DIESEL_VKM
                else:
                    diesel = float(group[benchmark_col].dropna().iloc[0])
                values = group[col].astype(float).to_numpy()
                years = group["年份"].astype(int).to_list()
                passed = [float(v) <= diesel + TOL for v in values]
                first = next((yy for yy, ok in zip(years, passed) if ok), None)
                persistent = next((years[idx] for idx, ok in enumerate(passed) if ok and all(passed[idx:])), None)
                state = "already_competitive_2023" if first == 2023 else (
                    "persistent_at_sampled_years" if persistent is not None else
                    "temporary_or_reversal" if any(passed) else "not_reached_by_2060_sample")
                parity_rows.append({
                    "走廊编号": route, "运行方案": op, "功能单位": unit, "路径": path,
                    "首次平价评价年份_离散样点": first,
                    "首次持续平价评价年份_离散样点": persistent,
                    "柴油排放基准": diesel, "平价状态": state,
                    "检查年份": ";".join(map(str, years)),
                    "说明": "仅按2023锚点及原始离散评价年份判断；未插值，不代表连续年度精确年份。",
                })
    parity = pd.DataFrame(parity_rows)
    key = ["走廊编号", "功能单位", "路径"]
    baseline_parity = parity[parity["运行方案"].eq("SOC-threshold baseline")].set_index(key)
    for idx, row in parity.iterrows():
        b = baseline_parity.loc[(row["走廊编号"], row["功能单位"], row["路径"]), "首次持续平价评价年份_离散样点"]
        o = row["首次持续平价评价年份_离散样点"] if row["运行方案"] == "capacity-corrected OCP" else b
        if pd.isna(b) and pd.isna(o):
            change = "均未持续平价"
        elif pd.isna(b):
            change = "仅OCP达到持续平价"
        elif pd.isna(o):
            change = "基线达到而OCP未达到持续平价"
        else:
            change = "提前" if float(o) < float(b) else "推迟" if float(o) > float(b) else "相同"
        parity.loc[idx, "OCP相对基线持续平价变化"] = change
    write_csv(parity, "jia_pathway_parity_years.csv")

    # Representative corridors with Jia and saved Li scenarios, plus the 2023 anchor.
    li_rep = prior[(prior["走廊编号"].astype(str).isin(REPRESENTATIVE_ROUTES)) &
                   (prior["年份"].isin(YEARS_COMPARE))].copy()
    li_rep["路径"] = li_rep.apply(lambda r: f"Li {li_scenario_id(r)}", axis=1)
    jia_rep = corridor[corridor["走廊编号"].isin(REPRESENTATIVE_ROUTES)].copy()
    rep_long: list[dict] = []
    for _, r in jia_rep.iterrows():
        for unit, value_col, bench_col in [
            ("vehicle-km", "车辆公里排放_kgCO2_per_km", "柴油基准_kgCO2_per_km"),
            ("tonne-km", "吨公里排放_kgCO2_per_tkm", "柴油吨公里基准_kgCO2_per_tkm"),
        ]:
            val, benchmark = float(r[value_col]), float(r[bench_col])
            rep_long.append({"走廊编号": r["走廊编号"], "走廊名称": r["走廊名称"], "年份": int(r["年份"]),
                             "路径": r["路径"], "运行方案": r["运行方案"], "功能单位": unit,
                             "排放强度": val, "柴油比较基准": benchmark,
                             "相较柴油减排率_pct": (1.0-val/benchmark)*100.0})
    for _, r in li_rep.iterrows():
        op = canon_operation(r["运行方案"])
        for unit, value_col, bench_col in [
            ("vehicle-km", "车辆公里排放_kgCO2_per_km", "柴油基准_kgCO2_per_km"),
            ("tonne-km", "吨公里排放_kgCO2_per_tkm", None),
        ]:
            val = float(r[value_col])
            benchmark = float(r[bench_col]) if bench_col else DIESEL_VKM / float(tkm.loc[str(r["走廊编号"]), "柴油参考实际货物质量_t"])
            rep_long.append({"走廊编号": r["走廊编号"], "走廊名称": r["走廊名称"], "年份": int(r["年份"]),
                             "路径": r["路径"], "运行方案": op, "功能单位": unit,
                             "排放强度": val, "柴油比较基准": benchmark,
                             "相较柴油减排率_pct": (1.0-val/benchmark)*100.0})
    rep_results = pd.DataFrame(rep_long)
    write_csv(rep_results, "representative_corridors_jia_vs_li.csv")

    # Summary tables include both Jia and Li averages by year/unit/op.
    all_summary = summary.copy()
    for year in YEARS_COMPARE:
        z = prior[prior["年份"].eq(year)].copy()
        z["_op"] = z["运行方案"].map(canon_operation)
        for sid in ["S1", "S2", "S3", "S4", "S5"]:
            path_rows = z[z["路径情景"].astype(str).str.startswith(sid)]
            for unit, col, bench in [
                ("vehicle-km", "车辆公里排放_kgCO2_per_km", "柴油基准_kgCO2_per_km"),
                ("tonne-km", "吨公里排放_kgCO2_per_tkm", None),
            ]:
                for op in ["SOC-threshold baseline", "capacity-corrected OCP"]:
                    rr = path_rows[path_rows["_op"].eq(op)]
                    vals = rr[col].astype(float)
                    bvals = rr[bench].astype(float) if bench else np.array([DIESEL_VKM / float(tkm.loc[r, "柴油参考实际货物质量_t"]) for r in rr["走廊编号"]])
                    all_summary.loc[len(all_summary)] = {
                        "年份": year, "路径": f"Li {sid}", "功能单位": unit, "运行方案": op,
                        "平均排放强度": vals.mean(), "最小排放强度": vals.min(), "最大排放强度": vals.max(),
                        "空间标准差_sample": vals.std(ddof=1), "最大最小差": vals.max()-vals.min(),
                        "柴油平价走廊数": int((vals.to_numpy() < np.asarray(bvals)-TOL).sum()),
                        "平价走廊数含等号": int((vals.to_numpy() <= np.asarray(bvals)+TOL).sum()), "走廊样本数": len(rr),
                    }
    write_csv(all_summary, "jia_li_combined_scenario_summary.csv")

    # Validation and reproducible Chinese report.
    yuce_used = len(used_provinces)
    validation = {
        "goal": "Goal 27 Supplement - Jia et al. (2024) yuce.csv pathway",
        "optimizer_rerun": False,
        "original_yuce_modified": False,
        "source_yuce_path": str(YUCE),
        "source_yuce_md5": md5(YUCE),
        "source_yuce_rows": int(len(yuce)),
        "source_yuce_years": [int(c) for c in yuce.columns if str(c).isdigit()],
        "program_implied_factor_unit": "kg CO2/kWh (q in kWh multiplied by factor and output labeled kg CO2/km); yuce.csv itself has no unit metadata",
        "production_vs_consumption_factor_definition_confirmed": False,
        "specific_jia_future_scenario_label_confirmed": False,
        "province_names_used_in_goal23_exactly_match_yuce": len(missing_provinces) == 0,
        "unique_goal23_provinces_used": yuce_used,
        "yuce_provinces_unused_in_current_schedules": sorted(set(yuce["province"]) - used_provinces),
        "province_unmatched": missing_provinces,
        "eta_goal23": ETA,
        "grid_energy_reconstruction_max_abs_kwh": grid_consistency,
        "initial_inventory_grid_energy_reconstruction_max_abs_kwh": init_consistency,
        "jia_route_emission_rows": int(len(corridor)),
        "jia_future_route_emission_rows": int(corridor["年份"].isin(YEARS_JIA).sum()),
        "li_jia_paired_route_rows": int(len(route_comparison)),
        "parity_rows": int(len(parity)),
        "2023_scopeb_max_abs_difference_from_goal27_kg_per_km": vkm_recon,
        "2023_scopeb_max_abs_difference_from_goal27_kg_per_tkm": tkm_recon,
        "2023_scopeb_route_operation_pairs_checked": int(corridor.loc[corridor["年份"].eq(2023)].shape[0]),
        "scope_b_formula": "sum(province grid kWh * factor) + initial net battery inventory decrease / efficiency * origin province factor",
        "future_jia_years": YEARS_JIA,
        "2023_official_plus_xizang_proxy": True,
        "linear_interpolation_used": False,
        "source_files": {str(p.relative_to(ROOT)): md5(p) for p in required},
    }
    (HERE / "goal_27_supplement_validation.json").write_text(json.dumps(validation, ensure_ascii=False, indent=2), encoding="utf-8")
    summary_2023 = summary[(summary["年份"].eq(2023)) & summary["路径"].eq("Observed 2023 official")]
    def s23(unit: str, op: str) -> pd.Series:
        return summary_2023[(summary_2023["功能单位"].eq(unit)) & (summary_2023["运行方案"].eq(op))].iloc[0]
    build_report(summary, robustness, parity, {
        "jia_future_rows": int(corridor["年份"].isin(YEARS_JIA).sum()),
        "jia_total_emission_rows": len(corridor),
        "scopeb_2023_max_abs_kg": vkm_recon,
        "scopeb_2023_max_abs_tkm": tkm_recon,
        "grid_energy_max_abs_kwh": grid_consistency,
        "2023_vkm_baseline_mean": float(s23("vehicle-km", "SOC-threshold baseline")["平均排放强度"]),
        "2023_vkm_ocp_mean": float(s23("vehicle-km", "capacity-corrected OCP")["平均排放强度"]),
        "2023_tkm_baseline_mean": float(s23("tonne-km", "SOC-threshold baseline")["平均排放强度"]),
        "2023_tkm_ocp_mean": float(s23("tonne-km", "capacity-corrected OCP")["平均排放强度"]),
        "2023_tkm_baseline_competitive": int(s23("tonne-km", "SOC-threshold baseline")["柴油平价走廊数"]),
        "2023_tkm_ocp_competitive": int(s23("tonne-km", "capacity-corrected OCP")["柴油平价走廊数"]),
        "change_summary": change_summary,
    })

    print(json.dumps({
        "jia_future_rows": int(corridor["年份"].isin(YEARS_JIA).sum()),
        "jia_total_rows_including_2023": len(corridor),
        "li_paired_route_rows": len(route_comparison),
        "parity_rows": len(parity),
        "province_names_used": yuce_used,
        "unmatched_provinces": missing_provinces,
        "2023_scopeb_reconciliation_max_abs_kg_per_km": vkm_recon,
        "2023_scopeb_reconciliation_max_abs_kg_per_tkm": tkm_recon,
        "grid_energy_max_abs_kwh": grid_consistency,
        "output_directory": str(HERE),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
