#!/usr/bin/env python3
"""Goal 30: screening estimates of truck-battery and charging-infrastructure embodied GHG.

This is deterministic post-processing only. It does not invoke MILP/solvers or edit
any source experiment. Intermediate CSV/JSON files are atomically checkpointed.
"""
from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[2] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
import json
import math
import os
import hashlib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REV = ROOT / "revision"
OUT = HERE
PROGRESS = OUT / "goal_30_progress.json"

SCOPE_VKM = REV / "goal_23/supplement/harmonized_vehicle_km_emissions.csv"
SCOPE_TKM = REV / "goal_23/supplement/harmonized_tonne_km_emissions.csv"
SCOPE_DETAIL = REV / "goal_23/supplement/province_energy_emission_cost_detail.csv"
INITIAL = REV / "goal_23/supplement/initial_battery_energy_accounting.csv"
INFRA_ROUTE = REV / "goal_15/infrastructure_sensitivity_results.csv"
INFRA_SITE = REV / "goal_15/infrastructure_station_level_details.csv"
GOAL7_RUN = REV / "goal_07/run_goal_07.py"
GOAL7_SENS = REV / "goal_07/emissions_factorial_35corridors.csv"
TRUCK_JSON = ROOT / "py/UECstation/truck.json"

HDDT_VKM = 1.018
Q_D_T = 30.0
LOAD_FACTOR = 0.88
BATTERY_KWH = 750.0
BATTERY_EF_PROJECT = 120.0  # kg CO2e/kWh_battery-pack; external literature median, also in project JSON
BATTERY_LIVES_KM = [400_000.0, 600_000.0, 800_000.0, 1_000_000.0, 1_200_000.0]
BATTERY_EF_SCENARIOS = [70.0, 120.0, 175.0]  # Aichberger & Jungmeier 25th/median/75th percentile

# Charger EPD: manufacturing stage of one 300-kW SICHARGE D = 5,672 kg CO2e.
CHARGER_EPD_KG_PER_300KW = 5672.0
CHARGER_EPD_RATED_KW = 300.0
CHARGER_EF_KG_PER_KW = CHARGER_EPD_KG_PER_300KW / CHARGER_EPD_RATED_KW
CHARGER_LIFE_YEARS = [7.0, 10.0, 15.0]  # 10y EPD reference; 7/15y are explicit screening bounds
# ESS manufacturing factors; the source technology and system boundary vary.
ESS_EF_SCENARIOS = [16.0, 61.9, 157.0]  # low literature value / primary LFP cell result / high literature value
ESS_LIFE_YEARS = [10.0, 15.0, 20.0]  # analyst screening values; project has no ESS-life parameter
CAPTURE_RATES = [0.1, 0.2, 0.4]
BASE_CAPTURE = 0.2
BASE_GRID_MULT = 1.0
INFRA_CHARGER_LIFE_BASE = 10.0
INFRA_ESS_LIFE_BASE = 15.0
INFRA_ESS_EF_BASE = 61.9

SOURCES = {
    "battery_120": "https://doi.org/10.3390/en13236345",
    "battery_lifetime": "https://www.mdpi.com/2071-1050/16/2/762",
    "battery_cell_crosscheck": "https://doi.org/10.1111/jiec.13594",
    "charger_epd": "https://support.industry.siemens.com/cs/attachments/109972549/SICHARGE_D_-_ENVIRONMENTAL_PRODUCT_DECLARATION.pdf",
    "ess_lca": "https://doi.org/10.3390/en14082047",
}


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def atomic_json(path: Path, obj: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def atomic_csv(path: Path, frame: pd.DataFrame) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    frame.to_csv(tmp, index=False, encoding="utf-8-sig")
    os.replace(tmp, path)


def checkpoint(stage: str, completed: list[str], pending: list[str], **extra) -> None:
    atomic_json(PROGRESS, {
        "goal": "Goal 30", "status": "in_progress", "checkpoint": stage,
        "completed": completed, "pending": pending, "updated": now(), **extra,
    })


def read_csv(path: Path) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(path)
    return pd.read_csv(path, encoding="utf-8-sig")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def make_parameters() -> pd.DataFrame:
    rows = [
        ["vehicle_battery_capacity", BATTERY_KWH, "kWh", "py/UECstation/truck.json:Cap_kWh; Goal13/23", "Model input", "Direct project value", "Common 750 kWh reference configuration"],
        ["battery_manufacturing_factor_project", 120, "kg CO2e/kWh_battery capacity", "py/UECstation/truck.json:battery_mfg_emission; revision/goal_07/run_goal_07.py", "Project factor; Goal7 used kgCO2/km", "Source independently supports 120 as 2020 review median for LIB battery-pack production; exact chemistry/China/vehicle applicability not specified", "Aichberger & Jungmeier 2020, 50-study review, 70–175 IQR, median 120; DOI 10.3390/en13236345"],
        ["battery_manufacturing_factor_low", 70, "kg CO2e/kWh_battery capacity", "Aichberger & Jungmeier 2020, battery-pack production IQR", "External literature screening", "Supported literature percentile", "25th percentile from review"],
        ["battery_manufacturing_factor_high", 175, "kg CO2e/kWh_battery capacity", "Aichberger & Jungmeier 2020, battery-pack production IQR", "External literature screening", "Supported literature percentile", "75th percentile from review"],
        ["battery_cell_crosscheck_literature", "58–92", "kg CO2e/kWh_cell", "Degen et al. 2025, cell-level cradle-to-gate LCA", "External literature cross-check", "Not used in pack calculation", "Cell functional unit differs from battery-pack capacity; kept separate"],
        ["battery_life_current_low", 400000, "km/battery", "Smit et al. 2024, Section 2.4", "External truck-life assumption", "Literature scenario, not fleet observation", "Current heavy-truck range lower end; life usually defined at 70–80% remaining capacity"],
        ["battery_life_current_upper", 600000, "km/battery", "Smit et al. 2024, Section 2.4", "External truck-life assumption", "Literature scenario, not fleet observation", "Current heavy-truck range upper end"],
        ["battery_life_project_legacy", 1000000, "km/battery", "py/UECstation/truck.json:lifetime_km; Goal7 scenarios", "Historical project assumption", "Not confirmed physical life", "Included to reproduce Goal7/legacy screen"],
        ["battery_life_improved_low", 800000, "km/battery", "Smit et al. 2024, Section 2.4", "External improved-durability scenario", "Literature scenario", "Paper assumes improvement may double mileage"],
        ["battery_life_improved_high", 1200000, "km/battery", "Smit et al. 2024, Section 2.4", "External improved-durability scenario", "Literature scenario", "Paper's improved-durability range upper end"],
        ["charger_manufacturing_factor", CHARGER_EF_KG_PER_KW, "kg CO2e/kW rated", "Siemens SICHARGE D EPD: 5,672 kg manufacturing / 300 kW", "External product EPD capacity-scaled proxy", "Product-specific; not Chinese network inventory", "Manufacturing phase includes resource extraction, raw materials, manufacture, packaging and transport; site construction not covered"],
        ["charger_lifetime_reference", 10, "years", "Siemens SICHARGE D EPD functional unit", "Product reference life", "Product-specific reference scenario", "EPD functional unit: 300 kW, 12h/day, 40% average load over 10y"],
        ["ESS_manufacturing_factor_low", 16, "kg CO2e/kWh storage capacity", "Temporelli et al. 2021 review of stationary Li-ion studies", "Literature low-end screen", "Different chemistries/studies and system boundaries", "Broad literature range low endpoint"],
        ["ESS_manufacturing_factor_reference", 61.9, "kg CO2e/kWh cell capacity", "Temporelli et al. 2021, RSE primary data, LFP", "Cell-level proxy for station storage", "Cell capacity, not complete pack/system; chemistry unknown", "LFP value. Use as screening proxy only"],
        ["ESS_manufacturing_factor_high", 157, "kg CO2e/kWh storage capacity", "Temporelli et al. 2021 review of stationary Li-ion studies", "Literature high-end screen", "Different chemistries/studies and system boundaries", "Broad literature range high endpoint"],
        ["charger_service_life_sensitivity", "7;10;15", "years", "10-year Siemens EPD reference; 7/15 are analyst ranges", "Exploratory sensitivity", "7 and 15 are not project observations or confirmed infrastructure life", "Annual allocation = embodied emissions / selected life"],
        ["ESS_service_life_sensitivity", "10;15;20", "years", "No project-specific ESS service-life parameter located", "Exploratory sensitivity", "All are analyst scenarios", "Annual allocation = embodied emissions / selected life"],
        ["capture_rate_scenarios", "0.1;0.2;0.4", "fraction", "Goal15 Goal13 OCP station-sizing sensitivity; traffic_params.csv", "Existing infrastructure-capacity scenarios", "Capture rate is served-flow fraction, not measured utilization", "Use existing capacities; no MILP"],
        ["infrastructure_scope_missing", "civil works; grid connection materials; transformers; MV/HV lines", "not available", "Goal15 infrastructure_missing_inputs.json; station-sizing outputs", "Not estimated", "No material inventory / compatible emission factor", "CAPEX is not converted to GHG"],
    ]
    cols = ["parameter", "value", "unit", "source_or_file", "parameter_type", "verification_status", "boundary_or_note"]
    df=pd.DataFrame(rows, columns=cols)
    df["source_url"] = df["parameter"].map({
        "battery_manufacturing_factor_project":"https://doi.org/10.3390/en13236345",
        "battery_manufacturing_factor_low":"https://doi.org/10.3390/en13236345",
        "battery_manufacturing_factor_high":"https://doi.org/10.3390/en13236345",
        "battery_cell_crosscheck_literature":"https://doi.org/10.1111/jiec.13594",
        "battery_life_current_low":"https://www.mdpi.com/2071-1050/16/2/762",
        "battery_life_current_upper":"https://www.mdpi.com/2071-1050/16/2/762",
        "battery_life_improved_low":"https://www.mdpi.com/2071-1050/16/2/762",
        "battery_life_improved_high":"https://www.mdpi.com/2071-1050/16/2/762",
        "charger_manufacturing_factor":"https://support.industry.siemens.com/cs/attachments/109972549/SICHARGE_D_-_ENVIRONMENTAL_PRODUCT_DECLARATION.pdf",
        "charger_lifetime_reference":"https://support.industry.siemens.com/cs/attachments/109972549/SICHARGE_D_-_ENVIRONMENTAL_PRODUCT_DECLARATION.pdf",
        "ESS_manufacturing_factor_low":"https://doi.org/10.3390/en14082047",
        "ESS_manufacturing_factor_reference":"https://doi.org/10.3390/en14082047",
        "ESS_manufacturing_factor_high":"https://doi.org/10.3390/en14082047",
    }).fillna("")
    df["evidence_location"] = df["parameter"].map({
        "battery_manufacturing_factor_project":"Aichberger & Jungmeier, abstract and production results; median 120 and IQR 70–175 kg CO2e/kWh battery pack",
        "battery_manufacturing_factor_low":"Aichberger & Jungmeier, production battery-pack IQR 25th percentile",
        "battery_manufacturing_factor_high":"Aichberger & Jungmeier, production battery-pack IQR 75th percentile",
        "battery_cell_crosscheck_literature":"Degen et al., abstract: cell-level cradle-to-gate LIB 58–92 kg CO2e/kWh_cell",
        "battery_life_current_low":"Smit et al., Section 2.4: current truck battery life assumption 400,000–600,000 km",
        "battery_life_current_upper":"Smit et al., Section 2.4: current truck battery life assumption 400,000–600,000 km",
        "battery_life_improved_low":"Smit et al., Section 2.4: improved durability scenario 800,000–1,200,000 km",
        "battery_life_improved_high":"Smit et al., Section 2.4: improved durability scenario 800,000–1,200,000 km",
        "charger_manufacturing_factor":"Siemens EPD p.2: 300 kW functional unit; p.3 GWP chart manufacturing stage 5,672 kg CO2e",
        "charger_lifetime_reference":"Siemens EPD p.2: reference lifetime 10 years, 12h/day, 40% load, 5,020 MWh battery charging",
        "ESS_manufacturing_factor_low":"Temporelli et al., Introduction review range for Li-ion stationary battery capacity, 16–157 kg CO2e/kWh",
        "ESS_manufacturing_factor_reference":"Temporelli et al., Table 2: RSE primary LFP cell result 61.9 kg CO2e/kWh_cell",
        "ESS_manufacturing_factor_high":"Temporelli et al., Introduction review range for Li-ion stationary battery capacity, 16–157 kg CO2e/kWh",
    }).fillna("")
    return df


def load_baseline():
    vkm = read_csv(SCOPE_VKM)
    tkm = read_csv(SCOPE_TKM)
    # Project's primary HDDT benchmark in Goal23 is ICCT 2024 46–49 t.
    vkm = vkm[vkm["柴油基准ID"] == "ICCT_2024_46_49t"].copy()
    tkm = tkm[tkm["柴油基准ID"] == "ICCT_2024_46_49t"].copy()
    if len(vkm) != 35 or len(tkm) != 35 or vkm["走廊编号"].nunique() != 35 or tkm["走廊编号"].nunique() != 35:
        raise ValueError(f"Scope B input should contain exactly 35 corridors: {len(vkm)}, {len(tkm)}")
    v = vkm[["走廊编号", "走廊名称", "距离_km", "柴油HDDT车辆公里CO2_kg_per_km", "SOC阈值HBET_scopeB_kgCO2_per_km", "OCP_HBET_scopeB_kgCO2_per_km"]]
    t = tkm[["走廊编号", "HBET条件性实际货重_t", "SOC阈值HBET_scopeB_tkm_kgCO2_per_tkm", "OCP_HBET_scopeB_tkm_kgCO2_per_tkm"]]
    b = v.merge(t, on="走廊编号", validate="one_to_one")
    b = b.rename(columns={
        "走廊编号":"corridor_id", "走廊名称":"corridor_name", "距离_km":"distance_km",
        "柴油HDDT车辆公里CO2_kg_per_km":"diesel_scopeB_reference_kgCO2_per_vkm",
        "SOC阈值HBET_scopeB_kgCO2_per_km":"baseline_scopeB_kgCO2_per_vkm",
        "OCP_HBET_scopeB_kgCO2_per_km":"ocp_scopeB_kgCO2_per_vkm",
        "HBET条件性实际货重_t":"hbet_freight_t_conditional",
        "SOC阈值HBET_scopeB_tkm_kgCO2_per_tkm":"baseline_scopeB_kgCO2_per_tkm",
        "OCP_HBET_scopeB_tkm_kgCO2_per_tkm":"ocp_scopeB_kgCO2_per_tkm",
    })
    b["diesel_scopeB_kgCO2_per_tkm"] = b["diesel_scopeB_reference_kgCO2_per_vkm"] / (Q_D_T * LOAD_FACTOR)
    b["baseline_tkm_recomputed"] = b["baseline_scopeB_kgCO2_per_vkm"] / b["hbet_freight_t_conditional"]
    b["ocp_tkm_recomputed"] = b["ocp_scopeB_kgCO2_per_vkm"] / b["hbet_freight_t_conditional"]
    return b


def load_infrastructure():
    route = read_csv(INFRA_ROUTE)
    site = read_csv(INFRA_SITE)
    route = route[(route["Capture_Rate情景值"].astype(float).sub(BASE_CAPTURE).abs() < 1e-9) & (route["电网接入建设成本乘数"].astype(float).sub(BASE_GRID_MULT).abs() < 1e-9)].copy()
    if len(route) != 35 or route["走廊编号"].nunique() != 35:
        raise ValueError(f"Goal15 route base scenario must have 35 rows, got {len(route)}")
    site = site[site["电网接入建设成本乘数"].astype(float).sub(BASE_GRID_MULT).abs() < 1e-9].copy()
    if set(site["Capture_Rate情景值"].astype(float).round(6).unique()) != set(CAPTURE_RATES):
        raise ValueError("Unexpected capture-rate scenarios in Goal15 station rows")
    route = route.rename(columns={
        "走廊编号":"corridor_id", "路线名称":"corridor_name_infra", "路线里程_km":"infra_distance_km",
        "日均服务电动重卡数量_辆每日每站":"daily_service_trucks_project_input",
        "模型定容站点数":"sized_station_count", "总装机充电功率_MW":"installed_power_MW",
        "总储能容量_MWh":"storage_capacity_MWh", "年度服务车辆公里_假设每车每日一趟":"annual_service_vkm_assuming_one_trip_per_day",
        "Capture_Rate情景值":"capture_rate", "Capture_Rate基准":"capture_rate_base",
        "Capture_Rate乘数":"capture_rate_multiplier", "基础设施总CAPEX_CNY":"capex_CNY",
    })
    route["corridor_id"] = route["corridor_id"].astype(str).str.upper()
    site = site.rename(columns={
        "走廊编号":"corridor_id", "路线名称":"corridor_name_infra", "收费站位置_km":"station_km",
        "省份":"province", "单车充电量_电池侧kWh":"vehicle_charge_battery_kWh",
        "额定功率_MW":"station_power_MW", "储能容量_MWh":"station_storage_MWh",
        "Capture_Rate情景值":"capture_rate", "日均服务电动重卡数量_辆每日":"daily_service_trucks_project_input",
        "来源站点计划":"source_vehicle_plan",
    })
    site["corridor_id"] = site["corridor_id"].astype(str).str.upper()
    return route, site


def calc_battery(baseline: pd.DataFrame) -> pd.DataFrame:
    factors = [
        ("Aichberger_Jungmeier_2020_Q25", 70.0, "kg CO2e/kWh_battery capacity; pack-production literature review percentile", "External literature"),
        ("project_and_review_median", 120.0, "kg CO2e/kWh_battery capacity; project truck.json value matches review median", "Conditional central screen"),
        ("Aichberger_Jungmeier_2020_Q75", 175.0, "kg CO2e/kWh_battery capacity; pack-production literature review percentile", "External literature"),
    ]
    rows = []
    for _, r in baseline.iterrows():
        for scheme, vkmcol, tkmcol in [
            ("SOC_threshold_baseline", "baseline_scopeB_kgCO2_per_vkm", "baseline_scopeB_kgCO2_per_tkm"),
            ("OCP", "ocp_scopeB_kgCO2_per_vkm", "ocp_scopeB_kgCO2_per_tkm"),
        ]:
            for fid, ef, ef_note, status in factors:
                for life in BATTERY_LIVES_KM:
                    pack = BATTERY_KWH * ef
                    add_vkm = pack / life
                    add_tkm_g = add_vkm / r["hbet_freight_t_conditional"] * 1000
                    rows.append({
                        "corridor_id":r.corridor_id,"corridor_name":r.corridor_name,"scheme":scheme,
                        "battery_capacity_kWh":BATTERY_KWH,"battery_EF_scenario_id":fid,"battery_EF_kgCO2e_per_kWh":ef,
                        "battery_EF_boundary_note":ef_note,"battery_life_km":life,"pack_manufacturing_kgCO2e":pack,
                        "battery_embodied_kgCO2e_per_vehicle_km":add_vkm,"battery_embodied_gCO2e_per_tonne_km":add_tkm_g,
                        "scopeB_operational_kgCO2_per_vehicle_km":r[vkmcol],"scopeB_operational_kgCO2_per_tonne_km":r[tkmcol],
                        "battery_increment_pct_of_scopeB_vehicle_km":add_vkm/r[vkmcol]*100,
                        "battery_plus_scopeB_screen_kgCO2e_per_vehicle_km_if_GWP1":r[vkmcol]+add_vkm,
                        "battery_plus_scopeB_screen_gCO2e_per_tonne_km_if_GWP1":r[tkmcol]*1000+add_tkm_g,
                        "comparison_status":"screening only; Scope B operational CO2 is assigned GWP=1; not matched full LCA",
                        "source_status":status,
                    })
    return pd.DataFrame(rows)


def calc_infra(route: pd.DataFrame, site: pd.DataFrame, baseline: pd.DataFrame):
    # Station-level central estimate across the three already-evaluated service-flow cases.
    site_out = site.copy()
    site_out["charger_equivalent_300kW_units_not_actual_count"] = site_out["station_power_MW"] * 1000 / CHARGER_EPD_RATED_KW
    site_out["charger_manufacturing_kgCO2e"] = site_out["station_power_MW"] * 1000 * CHARGER_EF_KG_PER_KW
    site_out["ess_manufacturing_kgCO2e"] = site_out["station_storage_MWh"] * 1000 * INFRA_ESS_EF_BASE
    site_out["charger_lifetime_reference_years"] = INFRA_CHARGER_LIFE_BASE
    site_out["ess_lifetime_sensitivity_reference_years"] = INFRA_ESS_LIFE_BASE
    site_out["ess_EF_reference_kgCO2e_per_kWh"] = INFRA_ESS_EF_BASE
    site_out["station_capital_emissions_scope_note"] = "Charger product manufacturing proxy + ESS cell-capacity proxy; excludes building/civil/grid and is not complete station LCA"
    # preserve station rows as a checkpoint deliverable
    atomic_csv(OUT / "infrastructure_embodied_emissions_checkpoint.csv", site_out)

    # Route/capture infrastructure screening table, based on existing Goal15 recalculated configurations.
    merged = route.merge(baseline[["corridor_id","corridor_name","distance_km","hbet_freight_t_conditional","ocp_scopeB_kgCO2_per_vkm","ocp_scopeB_kgCO2_per_tkm"]], on="corridor_id", validate="one_to_one")
    # Site quantities for all capture scenarios: site count/location remains the Goal13 OCP positive-q set;
    # demand-dependent power and storage were already recalculated by Goal15.
    site_by = site.groupby(["corridor_id","capture_rate"], as_index=False).agg(
        station_rows=("station_km","size"), sum_site_power_MW=("station_power_MW","sum"),
        sum_site_storage_MWh=("station_storage_MWh","sum"),
        source_daily_service_count_max=("daily_service_trucks_project_input","max"),
    )
    rows = []
    for _, route_row in merged.iterrows():
        for cap in CAPTURE_RATES:
            sf = site_by[(site_by.corridor_id==route_row.corridor_id) & (site_by.capture_rate.astype(float).sub(cap).abs()<1e-9)]
            if len(sf) != 1:
                raise ValueError(f"Expected one station aggregate for {route_row.corridor_id}, capture {cap}")
            s=sf.iloc[0]
            daily=float(s.source_daily_service_count_max)
            # Goal15 explicitly uses this flow once for a route; do not multiply by site count or direction.
            annual_vkm=daily*365.0*float(route_row["distance_km"])
            power_kw=float(s.sum_site_power_MW)*1000
            storage_kwh=float(s.sum_site_storage_MWh)*1000
            charger_kg=power_kw*CHARGER_EF_KG_PER_KW
            ess_kg=storage_kwh*INFRA_ESS_EF_BASE
            charger_year=charger_kg/INFRA_CHARGER_LIFE_BASE
            ess_year=ess_kg/INFRA_ESS_LIFE_BASE
            rows.append({
                "corridor_id":route_row.corridor_id,"corridor_name":route_row.corridor_name,
                "capture_rate":cap,"grid_capex_multiplier":BASE_GRID_MULT,
                "daily_service_flow_as_Goal15_parameter":daily,"sized_station_count":int(s.station_rows),
                "installed_power_MW":float(s.sum_site_power_MW),"storage_capacity_MWh":float(s.sum_site_storage_MWh),
                "annual_service_vkm_assuming_one_full_route_per_day":annual_vkm,
                "charger_one_time_manufacturing_kgCO2e":charger_kg,"ess_one_time_manufacturing_kgCO2e":ess_kg,
                "charger_annualized_kgCO2e_per_year_reference10y":charger_year,
                "ess_annualized_kgCO2e_per_year_reference15y":ess_year,
                "infra_annualized_kgCO2e_per_year":charger_year+ess_year,
                "infra_kgCO2e_per_vehicle_km":(charger_year+ess_year)/annual_vkm if annual_vkm else np.nan,
                "infra_gCO2e_per_tonne_km":(charger_year+ess_year)/annual_vkm/route_row.hbet_freight_t_conditional*1000 if annual_vkm else np.nan,
                "infra_share_of_ocp_scopeB_vkm_pct":((charger_year+ess_year)/annual_vkm)/route_row.ocp_scopeB_kgCO2_per_vkm*100 if annual_vkm else np.nan,
                "charger_EF_kgCO2e_per_kW":CHARGER_EF_KG_PER_KW,"ESS_EF_kgCO2e_per_kWh":INFRA_ESS_EF_BASE,
                "charger_life_years":INFRA_CHARGER_LIFE_BASE,"ESS_life_years_analyst_case":INFRA_ESS_LIFE_BASE,
                "flow_and_network_note":"daily route service count follows Goal15 Total_Traffic×Truck_Ratio×Penet_2025×Capture_Rate; original Total_Traffic unit is undocumented; not multiplied by station count or 2",
                "station_identity_note":"corridor-site rows are not geographically deduplicated across corridors; shared physical station inventory is unknown",
                "screening_boundary_note":"Includes scaled Siemens charger product manufacturing proxy and ESS cell-capacity proxy only; excludes site/civil/grid works",
            })
    route_out=pd.DataFrame(rows)
    atomic_csv(OUT / "infrastructure_embodied_emissions_checkpoint.csv", site_out)
    return site_out, route_out


def make_sensitivity(baseline: pd.DataFrame, battery: pd.DataFrame, route: pd.DataFrame, site: pd.DataFrame) -> pd.DataFrame:
    rows=[]
    # Battery EF x mileage single-factor/joint screening matrix; no route model is rerun.
    for _, r in baseline.iterrows():
        for scheme, vkmcol, tkmcol in [("SOC_threshold_baseline","baseline_scopeB_kgCO2_per_vkm","baseline_scopeB_kgCO2_per_tkm"),("OCP","ocp_scopeB_kgCO2_per_vkm","ocp_scopeB_kgCO2_per_tkm")]:
            for ef in BATTERY_EF_SCENARIOS:
                for life in BATTERY_LIVES_KM:
                    inc=BATTERY_KWH*ef/life
                    rows.append({"sensitivity_type":"battery_EF_x_lifetime","corridor_id":r.corridor_id,"scheme":scheme,
                        "battery_EF_kgCO2e_per_kWh":ef,"battery_life_km":life,"capture_rate":np.nan,
                        "charger_life_years":np.nan,"ESS_life_years":np.nan,"ESS_EF_kgCO2e_per_kWh":np.nan,
                        "increment_kgCO2e_per_vkm":inc,"increment_gCO2e_per_tkm":inc/r.hbet_freight_t_conditional*1000,
                        "screened_total_kgCO2e_per_vkm_GWP1":r[vkmcol]+inc,
                        "screened_total_gCO2e_per_tkm_GWP1":r[tkmcol]*1000+inc/r.hbet_freight_t_conditional*1000,
                        "boundary_flag":"Battery factor scenarios are pack-level literature values; operational Scope B CO2+manufacture CO2e remains screening, not harmonized LCA"})
    # Infrastructure sensitivities use the existing 0.1/0.2/0.4 Goal15 demand-driven size cases.
    route_idx=route.set_index("corridor_id")
    grouped=site.groupby(["corridor_id","capture_rate"])
    for cid, base in route_idx.iterrows():
        br=baseline.loc[baseline.corridor_id==cid].iloc[0]
        cargo=float(br.hbet_freight_t_conditional)
        for cap in CAPTURE_RATES:
            g=grouped.get_group((cid,cap))
            power_kw=float(g["station_power_MW"].astype(float).sum())*1000
            storage_kwh=float(g["station_storage_MWh"].astype(float).sum())*1000
            daily=float(g["daily_service_trucks_project_input"].astype(float).max())
            annual_vkm=daily*365.0*float(base["infra_distance_km"])
            for chlife in CHARGER_LIFE_YEARS:
                for eflife in ESS_LIFE_YEARS:
                    for ef in ESS_EF_SCENARIOS:
                        ch_one=power_kw*CHARGER_EF_KG_PER_KW
                        ess_one=storage_kwh*ef
                        annual=(ch_one/chlife)+(ess_one/eflife)
                        per_vkm=annual/annual_vkm
                        rows.append({"sensitivity_type":"infrastructure_service_scale_lifetime_EF","corridor_id":cid,"scheme":"OCP_only",
                            "battery_EF_kgCO2e_per_kWh":np.nan,"battery_life_km":np.nan,"capture_rate":cap,
                            "charger_life_years":chlife,"ESS_life_years":eflife,"ESS_EF_kgCO2e_per_kWh":ef,
                            "increment_kgCO2e_per_vkm":per_vkm,"increment_gCO2e_per_tkm":per_vkm/cargo*1000,
                            "screened_total_kgCO2e_per_vkm_GWP1":float(br.ocp_scopeB_kgCO2_per_vkm)+per_vkm,
                            "screened_total_gCO2e_per_tkm_GWP1":float(br.ocp_scopeB_kgCO2_per_tkm)*1000+per_vkm/cargo*1000,
                            "annual_service_vkm_assuming_one_full_route_per_day":annual_vkm,
                            "boundary_flag":"Existing Goal15 capacity scenarios; unit of original traffic input unconfirmed; charger EF scaled by power and ESS EF by energy capacity"})
    return pd.DataFrame(rows)


def make_extended(b: pd.DataFrame, infra: pd.DataFrame) -> pd.DataFrame:
    central=infra[infra.capture_rate.astype(float).sub(BASE_CAPTURE).abs()<1e-9].set_index("corridor_id")
    rows=[]
    for _,r in b.iterrows():
        batt=BATTERY_KWH*BATTERY_EF_PROJECT/1_000_000
        batt_tkm=batt/float(r.hbet_freight_t_conditional)*1000
        for scheme, opv, opt in [("SOC_threshold_baseline",r.baseline_scopeB_kgCO2_per_vkm,r.baseline_scopeB_kgCO2_per_tkm),("OCP",r.ocp_scopeB_kgCO2_per_vkm,r.ocp_scopeB_kgCO2_per_tkm)]:
            entries=[("A_ScopeB_operational_only",0.0,0.0,"Original Goal23 Scope B CO2; main result"),
                     ("B_add_battery_project_EF_120kg_1Mkm",batt,batt_tkm,"Conditional 120 kg CO2e/kWh pack factor and 1M km battery life" )]
            if scheme=="OCP":
                x=central.loc[r.corridor_id]
                iv=float(x.infra_kgCO2e_per_vehicle_km); it=float(x.infra_gCO2e_per_tonne_km)
                entries += [("C_add_OCP_infrastructure_only",iv,it,"Adds Goal15 OCP configuration only; no infrastructure assigned to SOC-rule plan"),
                            ("D_add_battery_and_OCP_infrastructure",batt+iv,batt_tkm+it,"Combined screening: Scope B CO2 assigned GWP=1 plus battery/infra CO2e")]
            for scenario,incv,inct,note in entries:
                rows.append({"corridor_id":r.corridor_id,"corridor_name":r.corridor_name,"scheme":scheme,
                    "screening_scenario":scenario,"ScopeB_operational_kgCO2_per_vkm":opv,"ScopeB_operational_gCO2_per_tkm":opt*1000,
                    "battery_increment_kgCO2e_per_vkm":batt if "battery" in scenario or scenario.startswith("D_") else (batt if scenario=="B_add_battery_project_EF_120kg_1Mkm" else 0.0),
                    "infrastructure_increment_kgCO2e_per_vkm":incv if scenario.startswith("C_") or scenario.startswith("D_") else 0.0,
                    "added_increment_kgCO2e_per_vkm":incv,"added_increment_gCO2e_per_tkm":inct,
                    "screening_total_kgCO2e_per_vkm_GWP1":opv+incv,
                    "screening_total_gCO2e_per_tkm_GWP1":opt*1000+inct,
                    "diesel_operational_reference_kgCO2_per_vkm":HDDT_VKM,
                    "below_diesel_operational_reference_after_screening":(opv+incv)<HDDT_VKM,
                    "diesel_operational_reference_gCO2_per_tonne_km":HDDT_VKM/(Q_D_T*LOAD_FACTOR)*1000,
                    "below_diesel_operational_reference_tkm_after_screening":(opt*1000+inct)<(HDDT_VKM/(Q_D_T*LOAD_FACTOR)*1000),
                    "Scope_note":note+"; not a boundary-matched LCA comparison"})
    return pd.DataFrame(rows)


def make_summary(b: pd.DataFrame, battery: pd.DataFrame, infra: pd.DataFrame, extended: pd.DataFrame, sens: pd.DataFrame) -> pd.DataFrame:
    rows=[]
    for scheme, vcol, tcol in [("SOC_threshold_baseline","baseline_scopeB_kgCO2_per_vkm","baseline_scopeB_kgCO2_per_tkm"),("OCP","ocp_scopeB_kgCO2_per_vkm","ocp_scopeB_kgCO2_per_tkm")]:
        vals=b[vcol].astype(float); tv=b[tcol].astype(float)*1000
        rows.append({"analysis":"ScopeB_baseline","scenario":scheme,"mean_vkm":vals.mean(),"min_vkm":vals.min(),"max_vkm":vals.max(),"mean_tkm_g":tv.mean(),"min_tkm_g":tv.min(),"max_tkm_g":tv.max(),"corridors_below_diesel_vkm":int((vals<HDDT_VKM).sum()),"corridors_below_diesel_tkm":int((tv<(HDDT_VKM/(Q_D_T*LOAD_FACTOR)*1000)).sum()),"sample_corridors":len(b),"note":"Goal23 Scope B baseline; operating CO2 only"})
    for life in BATTERY_LIVES_KM:
        inc=BATTERY_KWH*BATTERY_EF_PROJECT/life
        rows.append({"analysis":"battery_lifetime_sensitivity_project_EF120","scenario":f"{life:.0f}_km","mean_vkm":inc,"min_vkm":inc,"max_vkm":inc,"mean_tkm_g":float(np.mean(inc/b.hbet_freight_t_conditional*1000)),"min_tkm_g":float(np.min(inc/b.hbet_freight_t_conditional*1000)),"max_tkm_g":float(np.max(inc/b.hbet_freight_t_conditional*1000)),"corridors_below_diesel_vkm":np.nan,"corridors_below_diesel_tkm":np.nan,"sample_corridors":35,"note":"Battery-only manufacturing increment; project 120 kgCO2e/kWh factor conditional"})
    base=infra[infra.capture_rate.astype(float).sub(BASE_CAPTURE).abs()<1e-9]
    total_one=float((base.charger_one_time_manufacturing_kgCO2e+base.ess_one_time_manufacturing_kgCO2e).sum())
    total_ann=float(base.infra_annualized_kgCO2e_per_year.sum())
    allvkm=float(base.annual_service_vkm_assuming_one_full_route_per_day.sum())
    base_with_load=base.merge(b[["corridor_id","hbet_freight_t_conditional"]],on="corridor_id",validate="one_to_one")
    total_tkm=float((base_with_load.annual_service_vkm_assuming_one_full_route_per_day*base_with_load.hbet_freight_t_conditional).sum())
    infra_tkm_g=total_ann/total_tkm*1000 if total_tkm else np.nan
    rows.append({"analysis":"infrastructure_reference_capture_0.2","scenario":"charger10y_ESS15y_LFP61.9","mean_vkm":float((base.infra_annualized_kgCO2e_per_year.sum()/base.annual_service_vkm_assuming_one_full_route_per_day.sum())),"min_vkm":float(base.infra_kgCO2e_per_vehicle_km.min()),"max_vkm":float(base.infra_kgCO2e_per_vehicle_km.max()),"mean_tkm_g":infra_tkm_g,"min_tkm_g":float(base.infra_gCO2e_per_tonne_km.min()),"max_tkm_g":float(base.infra_gCO2e_per_tonne_km.max()),"corridors_below_diesel_vkm":np.nan,"corridors_below_diesel_tkm":np.nan,"sample_corridors":35,"note":f"One-time capex occurrence emissions={total_one:.1f} kgCO2e; annualized={total_ann:.1f} kg/y; annual service VKT={allvkm:.3g}; no station de-duplication"})
    for scenario,scheme in [("A_ScopeB_operational_only","SOC_threshold_baseline"),("B_add_battery_project_EF_120kg_1Mkm","SOC_threshold_baseline"),("A_ScopeB_operational_only","OCP"),("B_add_battery_project_EF_120kg_1Mkm","OCP"),("C_add_OCP_infrastructure_only","OCP"),("D_add_battery_and_OCP_infrastructure","OCP")]:
        g=extended[(extended.scheme==scheme)&(extended.screening_scenario==scenario)]
        if g.empty: continue
        rows.append({"analysis":"extended_emission_screening_vs_operational_diesel","scenario":f"{scheme}_{scenario}",
            "mean_vkm":g.screening_total_kgCO2e_per_vkm_GWP1.mean(),"min_vkm":g.screening_total_kgCO2e_per_vkm_GWP1.min(),"max_vkm":g.screening_total_kgCO2e_per_vkm_GWP1.max(),
            "mean_tkm_g":g.screening_total_gCO2e_per_tkm_GWP1.mean(),"min_tkm_g":g.screening_total_gCO2e_per_tkm_GWP1.min(),"max_tkm_g":g.screening_total_gCO2e_per_tkm_GWP1.max(),
            "corridors_below_diesel_vkm":int(g.below_diesel_operational_reference_after_screening.sum()),
            "corridors_below_diesel_tkm":int(g.below_diesel_operational_reference_tkm_after_screening.sum()),"sample_corridors":len(g),
            "note":"Indicative only; combines Scope B operational CO2 (GWP=1) and embodied CO2e; diesel comparison excludes diesel manufacture/upstream/infrastructure"})
    return pd.DataFrame(rows)


def write_audit(baseline: pd.DataFrame, route: pd.DataFrame, site: pd.DataFrame, validation: dict) -> None:
    text=f'''# Goal 30：既有实验与数据来源核查\n\n## 可直接复用的主结果\n\n- Goal 23 Supplement 的 `harmonized_vehicle_km_emissions.csv` 与 `harmonized_tonne_km_emissions.csv` 提供35条走廊Scope B逐走廊运行CO2；本次按 `ICCT_2024_46_49t` 唯一柴油基准筛选。车辆公里与吨公里记录各35条，未重新运行MILP。\n- 复现均值：SOC阈值基线 {baseline.baseline_scopeB_kgCO2_per_vkm.mean():.6f} kg CO2/km、{(baseline.baseline_scopeB_kgCO2_per_tkm.mean()*1000):.3f} g CO2/(t·km)；OCP {baseline.ocp_scopeB_kgCO2_per_vkm.mean():.6f} kg CO2/km、{(baseline.ocp_scopeB_kgCO2_per_tkm.mean()*1000):.3f} g CO2/(t·km)。柴油比较基准为1.018 kg CO2/km，等效货运参考最大载荷30 t、共同装载率0.88；实际货运量逐走廊读取Goal23吨公里文件。\n\n## Goal 7电池排放敏感性\n\n`revision/goal_07/run_goal_07.py` 的 `BATTERY_LIVES_KM=(500000, 1000000, 1500000)`；脚本以电池容量750 kWh、项目因子120 kg/kWh及寿命里程计算制造排放分摊。Goal7的历史输出基准为120×750/1,000,000=0.09 kg/km；寿命情景下分别为0.18、0.09、0.06 kg/km。该Goal的车辆运行排放数据和成本比较口径较旧，本次仅复用参数来源及公式，不复用其总排放结论。Goal7 `emissions_factorial_35corridors.csv` 有11,340条(35×324)旧口径情景，不属于Goal23 Scope B更新主结果。\n\n`truck.json` 中 `battery_mfg_emission=120.0`、`lifetime_km=1000000.0`，未标注排放单位、化学体系或引用。外部文献核查后，Aichberger & Jungmeier (2020) 对50篇锂离子电池LCA进行综述，报告电池包生产排放中位数120 kg CO2e/kWh_bc、四分位范围70–175；项目参数恰与该文献中位数一致，但没有历史证据证明该文献就是作者最初来源。该综述是乘用车/通用锂离子电池包文献汇总，并非750 kWh中国重卡的专属实测值。\n\nGoal7的寿命0.5/1.0/1.5百万km在其程序中属于分析情景；本次对照Smit et al. (2024) 重卡LCA情景：当前重卡电池寿命假设40万–60万km，改进技术80万–120万km，寿命通常以初始容量保有70%–80%界定。它是研究情景而非车辆队列实测。`truck.json` 的100万km历史项目值也不是已验证的物理电池寿命。\n\n## 设施容量及排放数据\n\nGoal15 `infrastructure_station_level_details.csv` 和 `infrastructure_sensitivity_results.csv` 基于Goal13容量修正OCP的正充电节点，提供站点位置、省份、额定功率、站侧储能、流量、捕获率和容量投资。基准情景按Capture_Rate=0.2、Grid_Factor乘数=1筛选，得到35个走廊汇总行、{len(site[site.capture_rate.astype(float).sub(BASE_CAPTURE).abs()<1e-9])}个走廊-站点记录。站点组网按走廊逐条配置；跨走廊站点未按坐标去重，可能重复计入共享位置。\n\n每日服务流量按Goal15程序 `Total_Traffic × Truck_Ratio × Penet_2025 × Capture_Rate`；Goal15明确原 `Total_Traffic` 单位未记录。年服务车辆公里按 `日均服务车数×365×路线里程`，沿用其“每辆被服务车辆每日完成一程”的假设，不额外乘2或乘站点数。Capture_Rate代表捕获服务流量，不是设施实测利用率。\n\nGoal15只提供功率和MWh容量以及CAPEX，没有充电设备数量、设施/储能物料清单、设施寿命、土建或电网接入材料；CAPEX未转成排放。充电设备采用Siemens SICHARGE D 300 kW产品EPD制造阶段5,672 kg CO2e/台，并线性按额定kW折算为等效设备容量；该产品是欧洲产品，不代表本项目实际设备，未包含项目站点安装土建。站侧储能采用Temporelli et al. (2021) LFP 61.9 kg CO2e/kWh cell capacity作为中值代理，低/高取文献综述范围16/157 kg CO2e/kWh；Goal15并未指定储能化学体系，且cell capacity与完整储能系统容量不是严格等价。\n\n## 可用边界\n\n本次基础设施结果是“充电设备产品制造+储能电池容量制造”的部分筛查。站房/土建、道路工程、变压器与电网接入材料、设备替换维修、回收收益及上游/使用阶段均未充分覆盖。设施寿命：充电器10年取自Siemens产品EPD的参考服务寿命；7/15年为扩展敏感性假设。站侧储能寿命Goal15无参数，因此10/15/20年均为探索性摊销假设。跨走廊站点重复和交通量单位不确定性会影响总量及单位服务结果。\n\n详细字段与参数分类见 `embodied_emission_parameters.csv`，逐走廊结果见其他CSV。\n'''
    (OUT/"existing_experiment_audit.md").write_text(text,encoding="utf-8")


def write_report(b:pd.DataFrame, bat:pd.DataFrame, infra:pd.DataFrame, ext:pd.DataFrame, sens:pd.DataFrame, validation:dict):
    mean_base=float(b.baseline_scopeB_kgCO2_per_vkm.mean()); mean_ocp=float(b.ocp_scopeB_kgCO2_per_vkm.mean())
    mean_bt=float(b.baseline_scopeB_kgCO2_per_tkm.mean()*1000); mean_ot=float(b.ocp_scopeB_kgCO2_per_tkm.mean()*1000)
    pack=BATTERY_KWH*BATTERY_EF_PROJECT
    base_bat=pack/1_000_000
    infra02=infra[infra.capture_rate.astype(float).sub(BASE_CAPTURE).abs()<1e-9]
    infra_vkm=float(infra02.infra_annualized_kgCO2e_per_year.sum()/infra02.annual_service_vkm_assuming_one_full_route_per_day.sum())
    infra_tons=float((infra02.charger_one_time_manufacturing_kgCO2e+infra02.ess_one_time_manufacturing_kgCO2e).sum())/1000
    ext_soc=ext[(ext.scheme=="SOC_threshold_baseline")&(ext.screening_scenario=="B_add_battery_project_EF_120kg_1Mkm")]
    ext_ocp=ext[(ext.scheme=="OCP")&(ext.screening_scenario=="D_add_battery_and_OCP_infrastructure")]
    txt=f'''# Goal 30：电池与充电基础设施隐含排放筛查报告\n\n## 研究结果\n\n### 1. Scope B基准复现\n\n从Goal23 Scope B逐走廊文件按唯一走廊编号筛选ICCT 2024柴油基准并重新计算35条样本均值。SOC阈值方案为 **{mean_base:.6f} kg CO2/km、{mean_bt:.3f} g CO2/(t·km)**；OCP为 **{mean_ocp:.6f} kg CO2/km、{mean_ot:.3f} g CO2/(t·km)**。低于运行柴油参考1.018 kg CO2/km的走廊为 SOC {int((b.baseline_scopeB_kgCO2_per_vkm<HDDT_VKM).sum())}/35、OCP {int((b.ocp_scopeB_kgCO2_per_vkm<HDDT_VKM).sum())}/35。吨公里竞争力按Goal23逐走廊货运量与柴油30t×0.88计算，逐走廊主值完整保存在 `extended_emission_screening.csv`。以上仅代表35条样本。\n\n### 2. 车载电池制造筛查\n\n项目历史参数 `battery_mfg_emission=120` 在 truck.json 中未标注单位；本筛查在将其按 Aichberger & Jungmeier (2020) 通用电池包LCA中位数解释为120 kg CO2e/kWh的条件下，750 kWh单套制造排放为 **{pack/1000:.1f} t CO2e**。该映射是条件性参数化，不证明原始程序的单位定义。在100万km寿命下，分摊值为 **0.090 kg CO2e/km**，相当于Scope B平均运行排放基线的 **{base_bat/mean_base*100:.2f}%**、OCP的 **{base_bat/mean_ocp*100:.2f}%**。这个120值与Aichberger & Jungmeier (2020)综述的电池包生产排放中位数相同，且其70–175 kg CO2e/kWh四分位范围用于本次EF敏感性；但该文献不是750 kWh重卡专属值，且无法证明作者当年引用来源就是该文献。\n\n按该项目中值因子，寿命40万、60万、80万、100万、120万km时，单位车辆公里电池制造分摊分别为 **{BATTERY_KWH*120/400000:.3f}、{BATTERY_KWH*120/600000:.3f}、{BATTERY_KWH*120/800000:.4f}、{BATTERY_KWH*120/1000000:.3f}、{BATTERY_KWH*120/1200000:.4f} kg CO2e/km**。电池制造因子70–175、寿命100万km时为0.0525–0.1313 kg CO2e/km。Smit et al. (2024)将当前重卡电池寿命假设为40万–60万km、改进情景80万–120万km，寿命以容量降至初始70%–80%为通常定义。项目100万km寿命是历史情景值，不是已验证的电池实测寿命。\n\n### 3. 充电设施及储能部分筛查\n\nGoal15基准2025设施方案（Capture_Rate=0.2）包含 **{int(infra02.sized_station_count.sum())}个走廊-站点记录**，合计额定功率 **{infra02.installed_power_MW.sum():,.2f} MW**、站侧储能 **{infra02.storage_capacity_MWh.sum():,.2f} MWh**。记录没有跨走廊物理站点标识，站点总数和总量采用“走廊配置出现次数”口径，未做地理去重。\n\n以Siemens 300 kW充电器EPD制造阶段5,672 kg CO2e线性换算功率，参考电池储能因子61.9 kg CO2e/kWh，推得设备+储能单次建设的样本走廊配置排放约 **{infra_tons:,.1f} t CO2e**。按充电设备10年EPD参考寿命、储能15年探索性寿命，以及Goal15日服务流量和一车每日一趟的服务车辆公里公式年化，样本加权基础设施制造分摊约 **{infra_vkm:.6f} kg CO2e/车辆公里**（{infra_vkm/mean_ocp*100:.2f}% of OCP Scope B mean）。该值只覆盖充电设备产品和储能电池容量代理，排除了站房土建、变压器/输配电线路材料等，不能称为完整充电基础设施隐含排放。\n\n### 4. 扩展筛查对环境竞争力的潜在影响\n\n在项目因子120 kg CO2e/kWh、100万km寿命下，对两种车辆运行方案均加同一电池制造分摊；仅OCP加Goal15 OCP设施分摊。SOC阈值方案平均筛查值为 **{ext_soc.screening_total_kgCO2e_per_vkm_GWP1.mean():.6f} kg CO2e/km**，低于柴油运行CO2参考的样本路线为 **{int(ext_soc.below_diesel_operational_reference_after_screening.sum())}/35**；OCP加电池及当前部分设施项平均为 **{ext_ocp.screening_total_kgCO2e_per_vkm_GWP1.mean():.6f} kg CO2e/km**，低于柴油运行参考的样本路线为 **{int(ext_ocp.below_diesel_operational_reference_after_screening.sum())}/35**。这些只是“Scope B运行CO2（按GWP=1）+生产CO2e”的混合边界筛查；柴油侧仍只含运行CO2，因此差值不能视为全生命周期平价，也不可用来替换Goal23主结果。逐走廊比较及跨越名单均在 `extended_emission_screening.csv`。\n\n共同电池制造项会使与柴油运行基准距离较近的走廊最先改变分类；OCP另外分摊的设施项较电池项小，但会进一步影响贴近基准的路线。所有变更仅表示筛查假设下的比较结果。\n\n## 参数和证据等级\n\n- **电池制造因子**：项目`truck.json`为120；Aichberger & Jungmeier (2020)回顾50项锂电池LCA，报告pack生产中位数120、IQR 70–175 kg CO2e/kWh。支持其作为通用筛查值，但不构成重卡电池的直接实测。\n- **电池寿命**：Smit et al. (2024)的40万–60万km当前、80万–120万km改进寿命是模型假设范围，不是统计置信区间；Goal7的50万/100万/150万km为项目敏感性设定。\n- **充电器**：Siemens SICHARGE D 300 kW EPD按ISO 14040/44、EN 50693报告，制造阶段GWP 5,672 kg CO2e，产品参考寿命10年。按kW线性缩放至项目设施属于本次screening proxy。\n- **站侧储能**：Temporelli et al. (2021)给出LFP cell制造61.9、NMC532 78.4、NMC622 80.4 kg CO2e/kWh；其文献综述中的Li-ion储能范围为16–157。Goal15未指定电池化学体系及系统级材料清单，故容量因子是代理值。\n- **寿命敏感性**：充电器7/10/15年，其中10年来自EPD，其余为探索性范围；站侧储能10/15/20年均为分析者情景，项目无实物寿命。\n\n## 结论适用边界与缺失项\n\n本分析足以提供电池生产及部分充电设备/储能制造排放的量级筛查，也展示了电池寿命对单位里程分摊的反比例影响，并显示额外制造排放会影响接近柴油运行基准的路线。Goal7的电池因子和寿命计算可复用，但Goal7总排放不能直接迁移至Goal23 Scope B。\n\n目前仍缺：实际牵引电池化学体系/ pack BOM与制造地；Goal15站点实际充电机组数及设备BOM；站房、道路工程、变压器、接入线及电网升级材料清单和相应排放因子；各类设施经验证的物理寿命；跨走廊共用站点的物理ID；原交通流量`Total_Traffic`单位。基础设施CAPEX不是排放量，本次未将其转换成CO2e。\n\n本次结果可用于说明排除的制造阶段可能带来的数量级和路线敏感性，可回应R2补充意见2的筛查估算要求，并提供R2补充意见1提出的电池寿命敏感性；但需要在论文中标明筛查性质与不完整系统边界。要获得可用于完整生命周期比较的绝对总量，下一步需要实际车型/设备清单及中国项目相符的生产排放因子、基础设施寿命和物理站点去重资料。\n\n## 可直接复制给下一步分析\n\n> Goal30以Goal23 Scope B逐走廊结果为运行基准，35条均值复现为SOC阈值基线 {mean_base:.6f} kg CO2/km、{mean_bt:.3f} g CO2/(t·km)，OCP {mean_ocp:.6f} kg CO2/km、{mean_ot:.3f} g CO2/(t·km)。车辆生产筛查使用750 kWh×120 kg CO2e/kWh=90 t CO2e/套；100万km寿命分摊0.090 kg CO2e/km，约为Scope B平均值的{base_bat/mean_base*100:.2f}%（基线）和{base_bat/mean_ocp*100:.2f}%（OCP）。120 kg/kWh与Aichberger & Jungmeier (2020)电池包生产中位数一致，该综述IQR为70–175 kg CO2e/kWh；项目历史记录未证明最初引用来源。电池寿命情景引用Smit et al. (2024)：当前假设400–600千km，改进情景800–1,200千km；对应120因子分摊0.225–0.075 kg CO2e/km。Goal15在0.2捕获率下为35条走廊配置设施，容量合计{infra02.installed_power_MW.sum():.2f} MW充电功率和{infra02.storage_capacity_MWh.sum():.2f} MWh储能。用Siemens 300kW充电器EPD制造阶段与LFP储能文献因子筛查，部分设施一次性排放约{infra_tons:,.0f} t CO2e，按10年充电器及15年探索性储能寿命、Goal15服务量年化为{infra_vkm:.6f} kg CO2e/车辆公里。该设施估算为容量缩放代理，未含土建、电网材料及站点去重。扩展筛查将Scope B运行CO2按GWP=1加电池和OCP设施制造CO2e，柴油仍为运行CO2基准，故仅用于评估可能的分类影响，不构成边界一致LCA，也不替代Goal23结果。\n'''
    (OUT/"final_report.md").write_text(txt,encoding="utf-8")


def append_final_evidence(b:pd.DataFrame, infra:pd.DataFrame, ext:pd.DataFrame, sens:pd.DataFrame) -> None:
    # Final evidence tables are derived from the same completed output records.
    def row(scheme, scenario):
        return ext[(ext.scheme==scheme)&(ext.screening_scenario==scenario)].set_index("corridor_id")
    baseline_a=row("SOC_threshold_baseline","A_ScopeB_operational_only")
    baseline_b=row("SOC_threshold_baseline","B_add_battery_project_EF_120kg_1Mkm")
    ocp_a=row("OCP","A_ScopeB_operational_only")
    ocp_b=row("OCP","B_add_battery_project_EF_120kg_1Mkm")
    ocp_c=row("OCP","C_add_OCP_infrastructure_only")
    ocp_d=row("OCP","D_add_battery_and_OCP_infrastructure")
    def lost(a,z,col): return sorted(a.index[a[col] & ~z[col]].tolist())
    cap=infra.groupby("capture_rate",as_index=False).agg(
        power_MW=("installed_power_MW","sum"), storage_MWh=("storage_capacity_MWh","sum"),
        annual_embodied_kgCO2e=("infra_annualized_kgCO2e_per_year","sum"),
        annual_vkm=("annual_service_vkm_assuming_one_full_route_per_day","sum"),
        one_time_charger_kgCO2e=("charger_one_time_manufacturing_kgCO2e","sum"),
        one_time_ess_kgCO2e=("ess_one_time_manufacturing_kgCO2e","sum"))
    cap["annualized_kgCO2e_per_vkm"] = cap.annual_embodied_kgCO2e/cap.annual_vkm
    cap["annualized_gCO2e_per_tonne_km"] = [
        float((infra[infra.capture_rate==c].infra_gCO2e_per_tonne_km*infra[infra.capture_rate==c].annual_service_vkm_assuming_one_full_route_per_day).sum()/infra[infra.capture_rate==c].annual_service_vkm_assuming_one_full_route_per_day.sum()) for c in cap.capture_rate]
    table="\n| Capture rate | Installed power (MW) | ESS (MWh) | One-time equipment+ESS (kt CO2e) | Annualized infrastructure (kg CO2e/VKT) |\n|---:|---:|---:|---:|---:|\n"
    for _,r in cap.iterrows():
        table+=f"| {r.capture_rate:.1f} | {r.power_MW:,.1f} | {r.storage_MWh:,.1f} | {(r.one_time_charger_kgCO2e+r.one_time_ess_kgCO2e)/1e6:.2f} | {r.annualized_kgCO2e_per_vkm:.6f} |\n"
    infsens=sens[sens.sensitivity_type=="infrastructure_service_scale_lifetime_EF"].copy()
    infsens["annualized_total_kgCO2e"] = infsens.increment_kgCO2e_per_vkm*infsens.annual_service_vkm_assuming_one_full_route_per_day
    sens_network=infsens.groupby(["capture_rate","charger_life_years","ESS_life_years","ESS_EF_kgCO2e_per_kWh"],as_index=False).agg(
        emissions=("annualized_total_kgCO2e","sum"),vkm=("annual_service_vkm_assuming_one_full_route_per_day","sum"))
    sens_network["kgCO2e_per_vkm"] = sens_network.emissions/sens_network.vkm
    life_ref=sens_network[(sens_network.capture_rate==BASE_CAPTURE)&(sens_network.ESS_EF_kgCO2e_per_kWh.sub(INFRA_ESS_EF_BASE).abs()<1e-9)]
    ef_ref=sens_network[(sens_network.capture_rate==BASE_CAPTURE)&(sens_network.charger_life_years==INFRA_CHARGER_LIFE_BASE)&(sens_network.ESS_life_years==INFRA_ESS_LIFE_BASE)]
    full_min=float(sens_network.kgCO2e_per_vkm.min()); full_max=float(sens_network.kgCO2e_per_vkm.max())
    life_min=float(life_ref.kgCO2e_per_vkm.min()); life_max=float(life_ref.kgCO2e_per_vkm.max())
    ef_min=float(ef_ref.kgCO2e_per_vkm.min()); ef_max=float(ef_ref.kgCO2e_per_vkm.max())
    battery_factors=[]
    for ef in BATTERY_EF_SCENARIOS:
        inc=BATTERY_KWH*ef/1_000_000
        baseline_total=b.baseline_scopeB_kgCO2_per_vkm+inc
        ocp_total=b.ocp_scopeB_kgCO2_per_vkm+inc
        baseline_tkm=(b.baseline_scopeB_kgCO2_per_tkm*1000)+(inc/b.hbet_freight_t_conditional*1000)
        ocp_tkm=(b.ocp_scopeB_kgCO2_per_tkm*1000)+(inc/b.hbet_freight_t_conditional*1000)
        battery_factors.append((ef, float(baseline_total.mean()), int((baseline_total<HDDT_VKM).sum()), int((baseline_tkm<(HDDT_VKM/(Q_D_T*LOAD_FACTOR)*1000)).sum()), float(ocp_total.mean()), int((ocp_total<HDDT_VKM).sum()), int((ocp_tkm<(HDDT_VKM/(Q_D_T*LOAD_FACTOR)*1000)).sum())))
    factor_table="\n| Battery EF (kg CO2e/kWh) | Baseline mean (kg/km) | Baseline vkm below diesel | Baseline tkm below diesel | OCP mean (kg/km) | OCP vkm below diesel | OCP tkm below diesel |\n|---:|---:|---:|---:|---:|---:|---:|\n"
    for x in battery_factors: factor_table+=f"| {x[0]:.0f} | {x[1]:.6f} | {x[2]}/35 | {x[3]}/35 | {x[4]:.6f} | {x[5]}/35 | {x[6]}/35 |\n"
    vkm_base_lost=lost(baseline_a,baseline_b,"below_diesel_operational_reference_after_screening")
    tkm_base_lost=lost(baseline_a,baseline_b,"below_diesel_operational_reference_tkm_after_screening")
    vkm_ocp_lost=lost(ocp_a,ocp_b,"below_diesel_operational_reference_after_screening")
    tkm_ocp_lost=lost(ocp_a,ocp_b,"below_diesel_operational_reference_tkm_after_screening")
    infra_vkm_ocp_lost=lost(ocp_a,ocp_c,"below_diesel_operational_reference_after_screening")
    infra_tkm_ocp_lost=lost(ocp_a,ocp_c,"below_diesel_operational_reference_tkm_after_screening")
    addendum=f'''\n\n## 5. 分类变化与设施规模敏感性\n\n按项目中值电池因子120 kg CO2e/kWh和1,000,000 km寿命，Scope B加电池制造筛查后，SOC阈值基线车辆公里低于柴油运行基准的走廊由30/35变为{int(baseline_b.below_diesel_operational_reference_after_screening.sum())}/35，吨公里由17/35变为{int(baseline_b.below_diesel_operational_reference_tkm_after_screening.sum())}/35。失去优势的样本走廊分别为车辆公里 `{', '.join(vkm_base_lost)}`、吨公里 `{', '.join(tkm_base_lost)}`。OCP车辆公里由30/35变为{int(ocp_b.below_diesel_operational_reference_after_screening.sum())}/35，吨公里由16/35变为{int(ocp_b.below_diesel_operational_reference_tkm_after_screening.sum())}/35；失去优势的走廊分别为 `{', '.join(vkm_ocp_lost)}` 和 `{', '.join(tkm_ocp_lost)}`。\n\nOCP单独加入当前部分设施项后，车辆公里/吨公里优势数量仍分别为{int(ocp_c.below_diesel_operational_reference_after_screening.sum())}/35和{int(ocp_c.below_diesel_operational_reference_tkm_after_screening.sum())}/35；在该筛查假设下，基础设施项未使任何走廊跨越柴油基准。加入电池及设施项后，OCP仍为{int(ocp_d.below_diesel_operational_reference_after_screening.sum())}/35和{int(ocp_d.below_diesel_operational_reference_tkm_after_screening.sum())}/35。所有“优势”比较仍是与仅含运行CO2的柴油基准对照，不是生命周期一致比较。\n\n电池寿命固定为100万km时，制造因子敏感性如下。\n{factor_table}\n设施捕获率情景直接复用Goal15定容结果；表中容量和排放在走廊站点配置层面求和，未进行共用物理站点去重。\n{table}\n低服务规模下固定最低功率会改变容量/服务比；高捕获率则同时扩大装机与储能，单位里程分摊需按对应服务量计算。捕获率本身是流量份额，不可解释为实际设备利用率。

在Capture_Rate=0.2下，充电器寿命7–15年、储能寿命10–20年的组合变化使服务量加权的设施制造分摊为 **{life_min:.6f}–{life_max:.6f} kg CO2e/VKT**（ESS因子固定61.9）；固定10年充电器与15年储能寿命时，ESS因子16–157使其为 **{ef_min:.6f}–{ef_max:.6f} kg CO2e/VKT**。全套捕获率、寿命和ESS因子情景的加权范围为 **{full_min:.6f}–{full_max:.6f} kg CO2e/VKT**。这些寿命与因子组合是筛查假设，详见逐走廊敏感性CSV。\n\n## 6. 引用及复现口径\n\n- 电池包生产排放因子：Aichberger, C. & Jungmeier, G. (2020), “Environmental Life Cycle Impacts of Automotive Batteries Based on a Literature Review,” *Energies* 13, 6345. 50篇研究汇总，电池包生产因子中位数120、四分位范围70–175 kg CO2e/kWh。 [DOI](https://doi.org/10.3390/en13236345)\n- 重卡电池寿命情景：Smit et al. (2024), “Greenhouse Gas Emissions Performance of Electric, Hydrogen and Fossil-Fuelled Freight Trucks with Uncertainty Estimates Using a Probabilistic Life-Cycle Assessment (pLCA),” *Sustainability* 16(2), 762, Section 2.4. [论文](https://www.mdpi.com/2071-1050/16/2/762)\n- 电池电芯交叉参考：Degen, F., Mitterfellner, M. & Kampker, A. (2025), “Comparative life cycle assessment of lithium-ion, sodium-ion, and solid-state battery cells for electric vehicles,” *Journal of Industrial Ecology* 29, 113–128；58–92 kg CO2e/kWh_cell为电芯 cradle-to-gate 数值，本次没有将其换算成完整电池包因子。 [DOI](https://doi.org/10.1111/jiec.13594)\n- 充电设备：Siemens, SICHARGE D 300 kW Environmental Product Declaration, p.2 functional unit/service life and p.3 GWP chart; manufacturing 5,672 kg CO2e per reference 300 kW product. [EPD](https://support.industry.siemens.com/cs/attachments/109972549/SICHARGE_D_-_ENVIRONMENTAL_PRODUCT_DECLARATION.pdf)\n- 站侧储能：Temporelli, A., Carvalho, M. L. & Girardi, P. (2021), “Life Cycle Assessment of Stationary Storage Systems within the Italian Electric Network,” *Energies* 14(8), 2047; Table 2 reports primary LFP cell 61.9 kg CO2e/kWh_cell; the introduction reviews 16–157 kg CO2e/kWh across literature. [DOI](https://doi.org/10.3390/en14082047)\n\n## 7. 对research documentation的覆盖判断\n\n本次可为research documentation补充意见2提供电池包及充电设备/站侧储能制造排放的**数量级筛查**，并量化电池寿命对单位里程分摊的影响，回应意见1关于电池寿命的相关部分。制造因子有通用电池包LCA综述支持，重卡寿命情景有文献支持；基础设施部分依赖产品EPD与储能电芯因子的容量缩放。由于设备BOM、土建/电网材料、物理寿命、跨走廊共站ID尚缺，当前结果不构成完整设施LCA或完整电动/柴油生命周期比较。\n'''
    path=OUT/"final_report.md"
    with path.open("a",encoding="utf-8") as f: f.write(addendum)
    audit=OUT/"existing_experiment_audit.md"
    with audit.open("a",encoding="utf-8") as f:
        f.write("\n\n## 其他相关Goal核查\n\n- **Goal 19**：包含35走廊最低可行电池容量、G2/G30及商业电池容量可行性研究；没有电池制造排放清单或设施制造排放。\n- **Goal 23**：Scope B是本次运行排放主基准，含途中购电及初始电量净消耗归属；明确未含电池制造、充电设施、储能和电网建设排放。\n- **Goal 15**：已根据最新容量修正OCP站点进行Capture_Rate=0.1/0.2/0.4定容及CAPEX敏感性，但未把CAPEX转为排放。\n- **Goal 27/28**：电网脱碳路径及未来Scope B评价属于运行电力排放路径敏感性，不是制造阶段排放。\n- **Goal 29**：完成车辆能耗、载荷、充电效率和省级电力排放因子等Scope B运行敏感性；没有新增电池或基础设施制造清单。\n")


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    completed=[]
    pending=["source audit","baseline extraction","battery screening","infrastructure screening","sensitivity","validation/report"]
    checkpoint("start",completed,pending)
    params=make_parameters(); atomic_csv(OUT/"embodied_emission_parameters.csv",params)
    completed.append("parameter inventory"); pending[0]="baseline and historical audit"
    b=load_baseline(); atomic_csv(OUT/"baseline_checkpoint.csv",b)
    checkpoint("baseline_read_and_saved",completed,pending,baseline_corridors=len(b))
    route,site=load_infrastructure()
    # Check latest infrastructure distances are on the same corridor map as ScopeB.
    mapdf=b[["corridor_id","distance_km"]].merge(route[["corridor_id","infra_distance_km"]],on="corridor_id",validate="one_to_one")
    max_dist_diff=float((mapdf.distance_km-mapdf.infra_distance_km).abs().max())
    battery=calc_battery(b); atomic_csv(OUT/"battery_embodied_emissions.csv",battery)
    checkpoint("battery_screening_saved",completed+["baseline extraction"],pending,battery_rows=len(battery),max_route_distance_diff_km=max_dist_diff)
    siteout,infra=calc_infra(route,site,b)
    atomic_csv(OUT/"infrastructure_embodied_emissions.csv",siteout)
    atomic_csv(OUT/"infrastructure_corridor_emissions.csv",infra)
    extended=make_extended(b,infra); atomic_csv(OUT/"extended_emission_screening.csv",extended)
    sens=make_sensitivity(b,battery,route,site); atomic_csv(OUT/"embodied_emission_sensitivity.csv",sens)
    summary=make_summary(b,battery,infra,extended,sens); atomic_csv(OUT/"screening_summary.csv",summary)
    completed=["source audit","baseline extraction","battery screening","infrastructure screening","sensitivity"]
    pending=["validation/report"]
    checkpoint("all_tables_saved",completed,pending,infra_station_rows=len(siteout),infra_corridor_scenario_rows=len(infra),sensitivity_rows=len(sens))
    write_audit(b,route,siteout,{})
    validations={
        "goal":"Goal 30", "created_local":now(),"status":"pass",
        "method":"Post-processing only; no MILP/solver; source experiments are read-only",
        "scopeB_source":str(SCOPE_VKM),"scopeB_tkm_source":str(SCOPE_TKM),
        "baseline_corridors":int(len(b)),"unique_corridor_ids":int(b.corridor_id.nunique()),
        "mean_scopeB_vehicle_km_baseline":float(b.baseline_scopeB_kgCO2_per_vkm.mean()),
        "mean_scopeB_vehicle_km_ocp":float(b.ocp_scopeB_kgCO2_per_vkm.mean()),
        "mean_scopeB_tonne_km_baseline_g":float(b.baseline_scopeB_kgCO2_per_tkm.mean()*1000),
        "mean_scopeB_tonne_km_ocp_g":float(b.ocp_scopeB_kgCO2_per_tkm.mean()*1000),
        "baseline_below_diesel_vkm_count":int((b.baseline_scopeB_kgCO2_per_vkm<HDDT_VKM).sum()),
        "ocp_below_diesel_vkm_count":int((b.ocp_scopeB_kgCO2_per_vkm<HDDT_VKM).sum()),
        "baseline_below_diesel_tkm_count":int((b.baseline_scopeB_kgCO2_per_tkm<b.diesel_scopeB_kgCO2_per_tkm).sum()),
        "ocp_below_diesel_tkm_count":int((b.ocp_scopeB_kgCO2_per_tkm<b.diesel_scopeB_kgCO2_per_tkm).sum()),
        "diesel_reference_kgCO2_per_vkm":HDDT_VKM,"diesel_QD_t":Q_D_T,"common_load_factor":LOAD_FACTOR,
        "battery_capacity_kWh":BATTERY_KWH,"project_battery_factor_kgCO2e_per_kWh":BATTERY_EF_PROJECT,
        "single_battery_pack_manufacture_tCO2e":BATTERY_KWH*BATTERY_EF_PROJECT/1000,
        "battery_increment_kgCO2e_per_vkm_project_factor_1Mkm":BATTERY_KWH*BATTERY_EF_PROJECT/1_000_000,
        "charger_manufacturing_kgCO2e_per_kW":CHARGER_EF_KG_PER_KW,
        "charger_source_300kW_unit_manufacturing_kgCO2e":CHARGER_EPD_KG_PER_300KW,
        "ess_reference_factor_kgCO2e_per_kWh":INFRA_ESS_EF_BASE,
        "Goal15_base_capture_rate":BASE_CAPTURE,"Goal15_base_grid_multiplier":BASE_GRID_MULT,
        "base_station_occurrence_rows":int(len(siteout[siteout.capture_rate.astype(float).sub(BASE_CAPTURE).abs()<1e-9])),
        "base_sized_station_count_occurrences":int(infra[infra.capture_rate.astype(float).sub(BASE_CAPTURE).abs()<1e-9].sized_station_count.sum()),
        "base_installed_power_MW_un_deduplicated":float(infra[infra.capture_rate.astype(float).sub(BASE_CAPTURE).abs()<1e-9].installed_power_MW.sum()),
        "base_storage_MWh_un_deduplicated":float(infra[infra.capture_rate.astype(float).sub(BASE_CAPTURE).abs()<1e-9].storage_capacity_MWh.sum()),
        "max_goal23_vs_goal15_distance_difference_km":max_dist_diff,
        "battery_rows":int(len(battery)),"infrastructure_station_rows":int(len(siteout)),"infrastructure_corridor_scenario_rows":int(len(infra)),
        "extended_rows":int(len(extended)),"sensitivity_rows":int(len(sens)),
        "energy_balance_source":"Goal23 Scope B pre-validated; this analysis uses saved emissions and does not rebuild vehicle energy balance",
        "boundary_caveats":["Scope B is operational CO2; added manufacture is CO2e.","Extended CO2e screening treats operational CO2 as GWP=1 and is not a boundary-matched LCA.","Goal15 site totals are not deduplicated across corridors.","Goal15 Total_Traffic unit is undocumented; annual service VKT follows existing one-full-route-per-day assumption.","Charger EF is a capacity-scaled EU product EPD proxy, not actual project equipment inventory.","ESS factor is cell/capacity-level proxy; chemistry and complete system BOM unknown.","Civil works/grid connection embodied emissions excluded for lack of BOM and compatible factors."],
        "input_sha256":{str(p.relative_to(ROOT)):sha256(p) for p in [SCOPE_VKM,SCOPE_TKM,INFRA_ROUTE,INFRA_SITE,TRUCK_JSON]},
        "output_paths":{p.name:str(p) for p in [OUT/"existing_experiment_audit.md",OUT/"embodied_emission_parameters.csv",OUT/"battery_embodied_emissions.csv",OUT/"infrastructure_embodied_emissions.csv",OUT/"infrastructure_corridor_emissions.csv",OUT/"embodied_emission_sensitivity.csv",OUT/"extended_emission_screening.csv",OUT/"screening_summary.csv"]},
        "validation_checks":{
            "35_corridor_one_to_one_merge":len(b)==35 and b.corridor_id.nunique()==35,
            "baseline_vkm_mean_matches_goal23":abs(float(b.baseline_scopeB_kgCO2_per_vkm.mean())-0.868472777)<1e-6,
            "ocp_vkm_mean_matches_goal23":abs(float(b.ocp_scopeB_kgCO2_per_vkm.mean())-0.885108195)<1e-6,
            "baseline_tkm_mean_matches_goal23":abs(float(b.baseline_scopeB_kgCO2_per_tkm.mean()*1000)-38.055345)<0.001,
            "ocp_tkm_mean_matches_goal23":abs(float(b.ocp_scopeB_kgCO2_per_tkm.mean()*1000)-38.773576)<0.001,
            "scopeB_competitiveness_counts_match_goal23":int((b.baseline_scopeB_kgCO2_per_vkm<HDDT_VKM).sum())==30 and int((b.ocp_scopeB_kgCO2_per_vkm<HDDT_VKM).sum())==30 and int((b.baseline_scopeB_kgCO2_per_tkm<b.diesel_scopeB_kgCO2_per_tkm).sum())==17 and int((b.ocp_scopeB_kgCO2_per_tkm<b.diesel_scopeB_kgCO2_per_tkm).sum())==16,
            "infra_35_base_corridors":len(route)==35 and route.corridor_id.nunique()==35,
            "goal23_goal15_distances_match":max_dist_diff<1e-6,
            "capture_scenarios_complete":set(round(x,6) for x in site.capture_rate.astype(float).unique())==set(CAPTURE_RATES),
            "sensitivity_finite":bool(np.isfinite(sens["increment_kgCO2e_per_vkm"].astype(float)).all()),
            "extended_scope_preserved":bool((extended["ScopeB_operational_kgCO2_per_vkm"]>=0).all()),
        }
    }
    if not all(validations["validation_checks"].values()):
        validations["status"]="needs_review"
    atomic_json(OUT/"goal_30_validation.json",validations)
    write_report(b,battery,infra,extended,sens,validations)
    append_final_evidence(b,infra,extended,sens)
    checkpoint("complete",["source audit","baseline extraction","battery screening","infrastructure screening","sensitivity","validation/report"],[],status="complete",validation_status=validations["status"])
    print(json.dumps({"status":validations["status"],"mean_scopeB_baseline":validations["mean_scopeB_vehicle_km_baseline"],"mean_scopeB_ocp":validations["mean_scopeB_vehicle_km_ocp"],"battery_tCO2e":validations["single_battery_pack_manufacture_tCO2e"],"base_infra_power_MW":validations["base_installed_power_MW_un_deduplicated"],"base_infra_storage_MWh":validations["base_storage_MWh_un_deduplicated"],"output":str(OUT)},ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
