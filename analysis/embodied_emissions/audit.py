from __future__ import annotations

from pathlib import Path as _RunPath
if not (_RunPath(__file__).resolve().parents[3] / ".hdt_run").is_file():
    raise RuntimeError("Prepare a working directory with prepare_run.py first.")
from pathlib import Path
import pandas as pd


ROOT = Path(__file__).resolve().parents[3]
GOAL = ROOT / "revision" / "goal_30"
OUT = GOAL / "supplement"
OUT.mkdir(parents=True, exist_ok=True)

infra = pd.read_csv(GOAL / "infrastructure_corridor_emissions.csv", encoding="utf-8-sig")
baseline = pd.read_csv(GOAL / "baseline_checkpoint.csv", encoding="utf-8-sig")
scope = infra.loc[(infra["capture_rate"].astype(float) - 0.2).abs() < 1e-9]
scope = scope.loc[(scope["grid_capex_multiplier"].astype(float) - 1.0).abs() < 1e-9].copy()
scope = scope.merge(
    baseline[["corridor_id", "distance_km", "hbet_freight_t_conditional",
              "baseline_scopeB_kgCO2_per_vkm", "ocp_scopeB_kgCO2_per_vkm",
              "baseline_scopeB_kgCO2_per_tkm", "ocp_scopeB_kgCO2_per_tkm"]],
    on="corridor_id", how="left", validate="one_to_one")
if len(scope) != 35 or scope["corridor_id"].nunique() != 35:
    raise ValueError(f"Expected 35 route rows for capture_rate=0.2; found {len(scope)}")

vkm = scope["annual_service_vkm_assuming_one_full_route_per_day"].astype(float)
tkm = vkm * scope["hbet_freight_t_conditional"].astype(float)
total_vkm = float(vkm.sum())
total_tkm = float(tkm.sum())
charger_one = float(scope["charger_one_time_manufacturing_kgCO2e"].sum())
ess_one = float(scope["ess_one_time_manufacturing_kgCO2e"].sum())
charger_year = float(scope["charger_annualized_kgCO2e_per_year_reference10y"].sum())
ess_year = float(scope["ess_annualized_kgCO2e_per_year_reference15y"].sum())
total_year = charger_year + ess_year
mean_equal_route = float(scope["infra_kgCO2e_per_vehicle_km"].mean())
mean_daily_truck_weight = float((scope["infra_kgCO2e_per_vehicle_km"] * scope["daily_service_flow_as_Goal15_parameter"]).sum() / scope["daily_service_flow_as_Goal15_parameter"].sum())
infra_vkm = total_year / total_vkm
infra_tkm_g = total_year / total_tkm * 1000.0
scopeb_vkm_base = float((scope["baseline_scopeB_kgCO2_per_vkm"] * vkm).sum() / total_vkm)
scopeb_vkm_ocp = float((scope["ocp_scopeB_kgCO2_per_vkm"] * vkm).sum() / total_vkm)
scopeb_tkm_base_g = float((scope["baseline_scopeB_kgCO2_per_tkm"] * tkm).sum() / total_tkm * 1000.0)
scopeb_tkm_ocp_g = float((scope["ocp_scopeB_kgCO2_per_tkm"] * tkm).sum() / total_tkm * 1000.0)
share_vkm_pct = infra_vkm / scopeb_vkm_ocp * 100.0
share_tkm_pct = infra_tkm_g / scopeb_tkm_ocp_g * 100.0
daily_flow_sum = float(scope["daily_service_flow_as_Goal15_parameter"].sum())
power_mw = float(scope["installed_power_MW"].sum())
storage_mwh = float(scope["storage_capacity_MWh"].sum())
station_occurrences = int(scope["sized_station_count"].sum())

def row(section, parameter, value, unit, source, location, status, applicability, caveat=""):
    return {
        "table_section": section, "parameter": parameter, "value": value, "unit": unit,
        "source_or_calculation": source, "source_location": location,
        "evidence_status": status, "applicability": applicability, "caveat": caveat,
    }


refs = [
    {
        "parameter": "Battery pack manufacturing EF (project value; source not historically verified)",
        "value": "120 (conditional mapping)", "unit": "kg CO2e/kWh_battery capacity",
        "full_title": "Environmental Life Cycle Impacts of Automotive Batteries Based on a Literature Review",
        "authors_year": "Christian Aichberger; Gerfried Jungmeier (2020)",
        "journal_or_issuer": "Energies 13(23), 6345",
        "doi_or_official_url": "https://doi.org/10.3390/en13236345",
        "local_pdf_path": "Not found in project tree; publisher full text used",
        "pdf_or_printed_page": "Abstract p.1; Figure 6, printed p.11 (11 of 27)",
        "section_table_figure": "Abstract; Section 3.4.4; Figure 6",
        "original_data_and_unit": "Pack production median 120 kg CO2-eq/kWh_bc; 25th–75th percentile 70–175 kg CO2-eq/kWh_bc, from 50 LCA publications (2005–2020). Figure 6 total combines material production and cell+pack manufacturing.",
        "technology_and_boundary": "General automotive Li-ion battery literature, not a China heavy-duty-truck pack. Production-stage cradle-to-gate proxy; not use or recycling.",
        "match_class": "C (numerical match, but project unit/history unverified)",
        "historical_project_source_confirmed": "No; truck.json recorded 120 without unit or citation",
    },
    {
        "parameter": "Battery lifetime current technology range",
        "value": "400000–600000", "unit": "km/battery",
        "full_title": "Greenhouse Gas Emissions Performance of Electric, Hydrogen and Fossil-Fuelled Freight Trucks with Uncertainty Estimates Using a Probabilistic Life-Cycle Assessment (pLCA)",
        "authors_year": "Robin Smit; Eckard Helmers; Michael Schwingshackl; Martin Opetnik; Daniel Kennedy (2024)",
        "journal_or_issuer": "Sustainability 16(2), 762",
        "doi_or_official_url": "https://doi.org/10.3390/su16020762",
        "local_pdf_path": "Not found in project tree; publisher full text used",
        "pdf_or_printed_page": "Section 3.1, printed pp.9–10 (9 of 38 for range)",
        "section_table_figure": "Section 3.1, Lifetime Mileage and System Durability",
        "original_data_and_unit": "Truck battery durability assumed 400,000–600,000 km for current technology; not a measured Chinese fleet lifetime.",
        "technology_and_boundary": "Australian probabilistic LCA truck classes; model scenario for BEV batteries.",
        "match_class": "C (contextual scenario range)",
        "historical_project_source_confirmed": "No; independent literature context",
    },
    {
        "parameter": "Battery lifetime improved technology range",
        "value": "800000–1200000", "unit": "km/battery",
        "full_title": "Greenhouse Gas Emissions Performance of Electric, Hydrogen and Fossil-Fuelled Freight Trucks with Uncertainty Estimates Using a Probabilistic Life-Cycle Assessment (pLCA)",
        "authors_year": "Robin Smit; Eckard Helmers; Michael Schwingshackl; Martin Opetnik; Daniel Kennedy (2024)",
        "journal_or_issuer": "Sustainability 16(2), 762",
        "doi_or_official_url": "https://doi.org/10.3390/su16020762",
        "local_pdf_path": "Not found in project tree; publisher full text used",
        "pdf_or_printed_page": "Section 3.1, printed p.9 (9 of 38)",
        "section_table_figure": "Section 3.1, Lifetime Mileage and System Durability",
        "original_data_and_unit": "Improved durability assumed to double battery lifetime mileage to 800,000–1,200,000 km.",
        "technology_and_boundary": "Australian probabilistic LCA truck classes; model scenario for BEV batteries.",
        "match_class": "C (contextual scenario range)",
        "historical_project_source_confirmed": "No; independent literature context",
    },
    {
        "parameter": "Charger product manufacturing EF and reference life",
        "value": "5672 per 300 kW; 10-year reference lifetime", "unit": "kg CO2e/product; kW-rated; years",
        "full_title": "SICHARGE D – Environmental Product Declaration (EPD)",
        "authors_year": "Siemens AG (2021)",
        "journal_or_issuer": "Siemens AG, Smart Infrastructure; EPD under ISO 14040/44 and EN 50693 PCR",
        "doi_or_official_url": "https://support.industry.siemens.com/cs/attachments/109972549/SICHARGE_D_-_ENVIRONMENTAL_PRODUCT_DECLARATION.pdf",
        "local_pdf_path": "Not found in project tree; Siemens official PDF used",
        "pdf_or_printed_page": "PDF pp.2–4; manufacturing GWP chart on PDF p.4",
        "section_table_figure": "General information/Functional Unit; Life cycle stages; Global warming potential chart",
        "original_data_and_unit": "SICHARGE D represents 300 kW. Functional unit: 12 h/day, 40% average load, 95.5% efficiency, 10 years, 5,020 MWh charging. Manufacturing GWP = 5,672 kg CO2 eq per product.",
        "technology_and_boundary": "Specific European-market DC fast charger; manufacturing covers resource extraction, raw materials, manufacture, packaging and transport. EPD also reports operation and EoL separately; only manufacturing stage used here.",
        "match_class": "B (unit-scaled product-specific proxy)",
        "historical_project_source_confirmed": "No; used in Goal30 supplementary screening only",
    },
    {
        "parameter": "Stationary ESS cell manufacturing EF (reference LFP)",
        "value": "61.9", "unit": "kg CO2e/kWh_cell",
        "full_title": "Life Cycle Assessment of Stationary Storage Systems within the Italian Electric Network",
        "authors_year": "Maria Leonor Carvalho; Andrea Temporelli; Pierpaolo Girardi (2021)",
        "journal_or_issuer": "Energies 14(8), 2047",
        "doi_or_official_url": "https://doi.org/10.3390/en14082047",
        "local_pdf_path": "Not found in project tree; publisher/open full text used",
        "pdf_or_printed_page": "Table 2, printed p.8; Table 3, printed p.10",
        "section_table_figure": "Section 3.1, Cell Production and Assembly; Table 2 (also Table 3)",
        "original_data_and_unit": "LFP cell climate-change impact = 61.9 kg CO2 eq per kWh cell capacity; NMC532=78.4 and NMC622=80.4. Table 2 covers cell lifecycle; Goal30 uses the production/cell value as capacity proxy.",
        "technology_and_boundary": "Primary data for LFP/NMC cells from an Italian stationary-storage producer; cell-level, not a complete container/BOP/station pack. It is not the project's identified chemistry.",
        "match_class": "C (capacity-based proxy; chemistry/system mismatch unresolved)",
        "historical_project_source_confirmed": "No; applied as Goal30 screening proxy",
    },
    {
        "parameter": "Stationary Li-ion literature range (low/high sensitivity endpoints)",
        "value": "16–157", "unit": "kg CO2e/kWh_capacity",
        "full_title": "Life Cycle Assessment of Stationary Storage Systems within the Italian Electric Network",
        "authors_year": "Maria Leonor Carvalho; Andrea Temporelli; Pierpaolo Girardi (2021)",
        "journal_or_issuer": "Energies 14(8), 2047",
        "doi_or_official_url": "https://doi.org/10.3390/en14082047",
        "local_pdf_path": "Not found in project tree; publisher/open full text used",
        "pdf_or_printed_page": "Introduction, printed p.3",
        "section_table_figure": "Section 1, Introduction",
        "original_data_and_unit": "Review narrative reports literature range 16–157 kg CO2 eq/kWh of stationary Li-ion battery capacity, spanning different chemistries, studies and boundaries.",
        "technology_and_boundary": "Heterogeneous secondary literature; not a harmonized statistical interval and not a project-specific pack factor.",
        "match_class": "C (screening endpoints only)",
        "historical_project_source_confirmed": "No; Goal30 sensitivity only",
    },
    {
        "parameter": "Legacy battery lifetime used in project",
        "value": "1000000", "unit": "km/battery",
        "full_title": "Project historical configuration: py/UECstation/truck.json (not a literature source)",
        "authors_year": "Project input; year/citation not recorded in field",
        "journal_or_issuer": "Truck project configuration",
        "doi_or_official_url": "",
        "local_pdf_path": "py\\UECstation\\truck.json",
        "pdf_or_printed_page": "Not applicable",
        "section_table_figure": "JSON key lifetime_km",
        "original_data_and_unit": "1000000 km; project Goal30/Goal7 scenario",
        "technology_and_boundary": "Model assumption; not corroborated as physical battery service life in the cited papers.",
        "match_class": "D (literature basis for this exact value not found)",
        "historical_project_source_confirmed": "Value confirmed; original citation/measurement not confirmed",
    },
    {
        "parameter": "Charger useful/service life alternatives 7 and 15 years",
        "value": "7; 15", "unit": "years",
        "full_title": "No primary project-specific asset-life source identified",
        "authors_year": "Analyst scenarios in Goal30",
        "journal_or_issuer": "Goal30 sensitivity configuration",
        "doi_or_official_url": "",
        "local_pdf_path": "revision\\goal_30\\goal_30_screening.py",
        "pdf_or_printed_page": "Not applicable",
        "section_table_figure": "CHARGER_LIFE_YEARS sensitivity values",
        "original_data_and_unit": "7 and 15 years are sensitivity bounds; only 10 years is Siemens EPD reference-service scenario.",
        "technology_and_boundary": "Exploratory depreciation/allocation scenarios, not observed replacement lifetime.",
        "match_class": "D (analyst scenario)",
        "historical_project_source_confirmed": "No",
    },
    {
        "parameter": "ESS useful/service life alternatives 10, 15, 20 years",
        "value": "10; 15; 20", "unit": "years",
        "full_title": "No primary project-specific ESS asset-life source identified",
        "authors_year": "Analyst scenarios in Goal30",
        "journal_or_issuer": "Goal30 sensitivity configuration",
        "doi_or_official_url": "",
        "local_pdf_path": "revision\\goal_30\\goal_30_screening.py",
        "pdf_or_printed_page": "Not applicable",
        "section_table_figure": "ESS_LIFE_YEARS sensitivity values",
        "original_data_and_unit": "All three are analyst-selected amortization scenarios; none is a measured project ESS lifetime.",
        "technology_and_boundary": "Exploratory allocation lifetime, not evidence for specific storage chemistry/system.",
        "match_class": "D (analyst scenario)",
        "historical_project_source_confirmed": "No",
    },
]
pd.DataFrame(refs).to_csv(OUT / "publication_parameter_table.csv", index=False, encoding="utf-8-sig")

d1 = [
    row("Scope B operational reference", "SOC-threshold baseline, equal-corridor mean", float(baseline["baseline_scopeB_kgCO2_per_vkm"].mean()), "kg CO2/vehicle-km", "Goal30 baseline_checkpoint.csv; Goal23 saved Scope B", "35 corridors; arithmetic mean", "Existing result", "Operational CO2 only", "Paper's historical equal-route aggregation; not a lifecycle total"),
    row("Scope B operational reference", "OCP, equal-corridor mean", float(baseline["ocp_scopeB_kgCO2_per_vkm"].mean()), "kg CO2/vehicle-km", "Goal30 baseline_checkpoint.csv; Goal23 saved Scope B", "35 corridors; arithmetic mean", "Existing result", "Operational CO2 only", "Do not compare directly with VKT-weighted infrastructure intensity"),
    row("Scope B service-weighted comparison", "SOC-threshold baseline, annual-service-VKT weighted", scopeb_vkm_base, "kg CO2/vehicle-km", "Goal30 baseline_checkpoint.csv + infrastructure_corridor_emissions.csv", "sum(route ScopeB kg/km × annual route VKT) / sum(annual route VKT)", "Recalculated from saved data", "Matches infrastructure VKT weighting", "Weighted result differs from equal-corridor mean"),
    row("Scope B service-weighted comparison", "OCP, annual-service-VKT weighted", scopeb_vkm_ocp, "kg CO2/vehicle-km", "Goal30 baseline_checkpoint.csv + infrastructure_corridor_emissions.csv", "sum(route ScopeB kg/km × annual route VKT) / sum(annual route VKT)", "Recalculated from saved data", "Matches infrastructure VKT weighting", "Use this denominator for the 0.001332 kg CO2e/km comparison"),
    row("Scope B service-weighted comparison", "SOC-threshold baseline, annual-service-tonne-km weighted", scopeb_tkm_base_g, "g CO2/(t·km)", "Goal30 baseline_checkpoint.csv; route cargo tonnes × annual service VKT", "sum(route ScopeB kg/tkm × annual route tkm) / sum(annual route tkm) × 1000", "Recalculated from saved data", "Matches infrastructure tonne-km weighting", "Payload uses Goal23 conditional cargo mass"),
    row("Scope B service-weighted comparison", "OCP, annual-service-tonne-km weighted", scopeb_tkm_ocp_g, "g CO2/(t·km)", "Goal30 baseline_checkpoint.csv; route cargo tonnes × annual service VKT", "sum(route ScopeB kg/tkm × annual route tkm) / sum(annual route tkm) × 1000", "Recalculated from saved data", "Matches infrastructure tonne-km weighting", "Use this denominator for the 0.059099 g CO2e/(t·km) comparison"),
    row("Battery screening", "Battery pack production EF, independent literature screening value", 120, "kg CO2e/kWh_battery capacity", "Aichberger & Jungmeier (2020), DOI 10.3390/en13236345", "Abstract p.1; Section 3.4.4/Figure 6, printed p.11", "Published literature value; project historical provenance unconfirmed", "General automotive Li-ion pack production median", "IQR 70–175; not HD-truck-specific"),
    row("Battery screening", "Single 750 kWh pack at EF=120", 750*120, "kg CO2e/pack", "750 kWh Goal23 vehicle input × 120 kg CO2e/kWh", "Goal30 battery screening formula", "Conditional scenario", "Production-stage only", "This conversion does not establish the unit intended by legacy truck.json"),
    row("Battery screening", "Pack allocation at project legacy 1,000,000 km life", 750*120/1_000_000, "kg CO2e/vehicle-km", "Conditional pack production / legacy lifetime", "Goal30 battery screening formula", "Conditional scenario", "Production-stage only", "1,000,000 km is project assumption; citation not found"),
    row("Battery lifetime", "Current battery lifetime range", "400000–600000", "km/battery", "Smit et al. (2024), DOI 10.3390/su16020762", "Section 3.1, printed pp.9–10", "Published model scenario", "Australian HD truck pLCA", "Not a measured fleet lifetime; usual end-of-life definition 70–80% capacity"),
    row("Battery lifetime", "Improved battery lifetime range", "800000–1200000", "km/battery", "Smit et al. (2024), DOI 10.3390/su16020762", "Section 3.1, printed p.9", "Published model scenario", "Australian HD truck pLCA", "Not a China-specific project estimate"),
    row("Battery lifetime", "Project historical lifetime parameter", 1_000_000, "km/battery", "py/UECstation/truck.json, lifetime_km", "Project JSON config", "Historical project assumption; literature source unknown", "Goal7/Goal30 allocation scenario", "Do not describe as validated lifetime"),
    row("Charger manufacturing", "Siemens EPD manufacturing GWP per 300 kW product", 5672, "kg CO2e/product", "Siemens SICHARGE D EPD (2021)", "PDF p.4 GWP chart; pp.2–3 functional unit/stages", "Published product-specific EPD", "300 kW DC charger", "Manufacturing stage only; operation 95,405 kg and EoL 467 kg are separate chart values"),
    row("Charger manufacturing", "Power-scaled charger EF", 5672/300, "kg CO2e/kW rated", "Siemens EPD 5,672 kg / 300 kW", "Goal30 capacity scaling", "B-class unit conversion with linear-scaling assumption", "Rated-power proxy", "Not an actual charger count or Chinese-network inventory"),
    row("Charger service life", "EPD reference life", 10, "years", "Siemens SICHARGE D EPD (2021)", "PDF p.2 functional unit", "Published reference-use scenario", "12 h/day; 40% load; 95.5%; 5,020 MWh over 10 years", "Not a project-observed physical life"),
    row("Charger service life", "7 and 15 year alternatives", "7; 15", "years", "Goal30 sensitivity configuration", "goal_30_screening.py", "Analyst scenarios", "Infrastructure annual allocation", "No external asset-life evidence found"),
    row("ESS manufacturing", "LFP cell production GWP factor", 61.9, "kg CO2e/kWh_cell", "Carvalho, Temporelli & Girardi (2021), DOI 10.3390/en14082047", "Table 2, printed p.8; Table 3, p.10", "Published primary-data cell result", "Italian stationary storage LFP cell", "Capacity scaling to Goal15 MWh is a cell-to-system proxy"),
    row("ESS manufacturing", "Literature sensitivity range", "16–157", "kg CO2e/kWh_capacity", "Carvalho et al. (2021)", "Introduction, printed p.3", "Heterogeneous literature range", "Stationary Li-ion capacity literature", "Not a harmonized interval; chemistry and boundaries vary"),
    row("ESS service life", "10, 15, 20 year alternatives", "10; 15; 20", "years", "Goal30 sensitivity configuration", "goal_30_screening.py", "Analyst scenarios", "Infrastructure annual allocation", "No project-specific battery/system lifetime source found"),
    row("Infrastructure service scale", "Capture_Rate 0.2 corridor-site configuration occurrences", station_occurrences, "corridor-site occurrences", "Goal30 infrastructure_corridor_emissions.csv", "35 route rows; un-deduplicated sum of sized_station_count", "Reproduced existing configuration", "35 sampled corridors", "Not a count of unique physical sites; shared sites lack deduplication IDs"),
    row("Infrastructure service scale", "Installed rated charging power", power_mw, "MW", "Goal30 infrastructure_corridor_emissions.csv", "Capture_Rate=0.2; grid multiplier=1", "Reproduced existing configuration", "Un-deduplicated corridor configurations", "Actual charger unit count/BOM unavailable"),
    row("Infrastructure service scale", "Station-side storage capacity", storage_mwh, "MWh", "Goal30 infrastructure_corridor_emissions.csv", "Capture_Rate=0.2; grid multiplier=1", "Reproduced existing configuration", "Un-deduplicated corridor configurations", "ESS chemistry/system BOM unspecified"),
    row("Infrastructure service scale", "Sum daily service flow parameter", daily_flow_sum, "project flow-index vehicles/day", "Goal15 input copied in Goal30 corridor CSV", "Total_Traffic × Truck_Ratio × Penet_2025 × Capture_Rate", "Project-derived assumption", "Annual one-route-per-day service denominator", "Total_Traffic base unit undocumented; fractional flow index, not observed count"),
    row("Infrastructure service scale", "Annual service vehicle-km denominator", total_vkm, "vehicle-km/year", "sum(daily service flow × 365 × route distance)", "35 Goal15 corridor service rows", "Reproduced calculation", "One full route per served vehicle per day", "No extra factor of station count or 2; conditional on Goal15 traffic unit"),
    row("Infrastructure service scale", "Annual service tonne-km denominator", total_tkm, "tonne-km/year", "sum(annual service VKT × Goal23 conditional freight tonnes)", "35 corridors; route-specific cargo tonnes", "Reproduced calculation", "Matches tonne-km infrastructure and Scope B weighting", "Conditional cargo mass and flow denominator"),
    row("Charger allocation", "Cumulative charger product manufacturing emissions", charger_one, "kg CO2e", "sum of 35 corridor rows at capture 0.2", "Goal30 infrastructure_corridor_emissions.csv", "Calculated under product scaling proxy", "Before cross-corridor de-duplication", "One-time product manufacturing, not complete site emissions"),
    row("Charger allocation", "Charger product annual allocation (10-year EPD life)", charger_year, "kg CO2e/year", "cumulative charger emissions / 10", "Goal30 infrastructure_corridor_emissions.csv", "Calculated under stated EPD reference scenario", "Annualized product manufacture", "Use-life energy operation is excluded from this embodied component"),
    row("Charger allocation", "Charger per-service VKT allocation", charger_year/total_vkm, "kg CO2e/vehicle-km", "annual charger allocation / annual service VKT", "Service-volume weighted pooled ratio", "Calculated; conditional denominator", "35 corridor configurations", "Same weighting basis as Scope B service-weighted value"),
    row("Charger allocation", "Charger per-service tonne-km allocation", charger_year/total_tkm*1000, "g CO2e/(t·km)", "annual charger allocation / annual service tonne-km × 1000", "Service-volume weighted pooled ratio", "Calculated; conditional denominator", "35 corridor configurations", "Same weighting basis as Scope B service-weighted value"),
    row("ESS allocation", "Cumulative ESS cell-capacity proxy emissions", ess_one, "kg CO2e", "station capacity × 1,000 kWh/MWh × 61.9", "Goal30 infrastructure_corridor_emissions.csv", "Calculated under LFP cell-capacity proxy", "Before cross-corridor de-duplication", "Not a full ESS pack/system manufacturing inventory"),
    row("ESS allocation", "ESS annual allocation (15-year analyst life)", ess_year, "kg CO2e/year", "cumulative ESS proxy / 15", "Goal30 infrastructure_corridor_emissions.csv", "Analyst allocation scenario", "Annualized ESS manufacturing proxy", "15 years not externally validated"),
    row("ESS allocation", "ESS per-service VKT allocation", ess_year/total_vkm, "kg CO2e/vehicle-km", "annual ESS allocation / annual service VKT", "Service-volume weighted pooled ratio", "Calculated; conditional denominator", "35 corridor configurations", "Same weighting basis as Scope B service-weighted value"),
    row("ESS allocation", "ESS per-service tonne-km allocation", ess_year/total_tkm*1000, "g CO2e/(t·km)", "annual ESS allocation / annual service tonne-km × 1000", "Service-volume weighted pooled ratio", "Calculated; conditional denominator", "35 corridor configurations", "Same weighting basis as Scope B service-weighted value"),
    row("Infrastructure total", "Cumulative charger + ESS proxy emissions (not cross-corridor de-duplicated)", charger_one+ess_one, "kg CO2e", "charger product manufacturing + ESS capacity proxy", "Capture_Rate=0.2; 35 corridors", "Calculated screening total", "Partial equipment/configuration inventory", "163,127.9 t is not the unique network physical-site total"),
    row("Infrastructure total", "Annualized charger + ESS proxy emissions", total_year, "kg CO2e/year", "charger annual allocation + ESS annual allocation", "10-year charger; 15-year ESS analyst case", "Calculated screening allocation", "35 corridor configurations", "Not full infrastructure GHG"),
    row("Infrastructure total", "Annualized infrastructure proxy per service VKT", infra_vkm, "kg CO2e/vehicle-km", "sum annualized route emissions / sum annual service VKT", "35 route weights; pooled ratio", "Exact reproduction from source CSV", "VKT weighted", "Not arithmetic average of 35 route intensities or truck-count-only weighted"),
    row("Infrastructure total", "Annualized infrastructure proxy per service tonne-km", infra_tkm_g, "g CO2e/(t·km)", "sum annualized emissions / sum annual service tonne-km × 1000", "35 route weights; pooled ratio", "Exact reproduction from source CSV", "Tonne-km weighted", "Uses Goal23 conditional route freight tonnes"),
    row("Weight-matched comparison", "Infrastructure / OCP Scope B share, VKT basis", share_vkm_pct, "%", "0.001331768 / OCP Scope B VKT-weighted mean", "Both weighted with annual service VKT", "Recalculated from saved data", "Compatible denominator weighting", "Mixes embodied CO2e numerator with operational CO2 denominator as a screening ratio"),
    row("Weight-matched comparison", "Infrastructure / OCP Scope B share, tonne-km basis", share_tkm_pct, "%", "0.0590991 / OCP Scope B tonne-km-weighted mean", "Both weighted with annual service tonne-km", "Recalculated from saved data", "Compatible denominator weighting", "Mixes embodied CO2e numerator with operational CO2 denominator as a screening ratio"),
]
pd.DataFrame(d1).to_csv(OUT / "table_D1_data.csv", index=False, encoding="utf-8-sig")

param_md = f"""# Goal30 文献参数依据核查

**核查日期：2026-12-09。** 本核查只读取 Goal30 已有 CSV、代码、报告和配置，并查验引用文献；未重跑 MILP、未重算主结果。文献PDF没有找到可确认的本地副本，路径字段已逐条标明；页码为官方/作者版本PDF印刷页码或PDF页码，线上文章以章节、表图补充定位。

## 文献参数依据与可适用程度

| 参数 | 文献数值/单位 | 依据位置 | 可用判断 |
|---|---|---|---|
| 车载电池生产因子 | 中位数120，四分位70–175 kg CO2e/kWh_battery capacity | Aichberger & Jungmeier (2020), 摘要；Section 3.4.4/Fig. 6（印刷p.11）；DOI [10.3390/en13236345](https://doi.org/10.3390/en13236345) | 支持将120作为通用汽车锂电池包生产的独立筛查情景。该综述汇总50篇2005–2020 LCA；并非750 kWh中国重卡电池的实测值。Fig.6的“Total”综合材料生产与cell/pack制造，不包括使用阶段与回收抵扣。项目 `truck.json` 的120没有单位和引用链，不能说原历史配置已经确认来自此文。项目内未找到论文PDF。 |
| 电池寿命当前/改进 | 当前400–600千km；改进800–1,200千km；通常以容量降至初始70%–80%定义 | Smit et al. (2024), Section 3.1, 印刷pp.9–10；DOI [10.3390/su16020762](https://doi.org/10.3390/su16020762) | 是澳大利亚重卡pLCA输入情景，不是中国重卡实测寿命或置信区间。可作为敏感性范围的文献依据，须保留情景属性。项目内未找到论文PDF。 |
| 100万km历史电池寿命 | `truck.json:lifetime_km=1000000` km | 项目配置 `py/UECstation/truck.json` | 数值和历史输入可确认，文献依据、测量或电池寿命定义没有记录；仅可称项目历史情景值。 |
| 充电设备EF/功率/寿命 | 制造阶段5,672 kg CO2e / 300 kW产品；10年参考使用寿命 | Siemens SICHARGE D EPD (Siemens AG, 2021), PDF pp.2–4；正式来源：<https://support.industry.siemens.com/cs/attachments/109972549/SICHARGE_D_-_ENVIRONMENTAL_PRODUCT_DECLARATION.pdf> | 功能单位为12 h/day、40%平均负荷、95.5%效率、10年、5,020 MWh电池充电。制造阶段含资源开采、原材料、制造、包装和运输；运营和EoL单列。18.9067 kg CO2e/kW额定功率是5,672/300的线性容量缩放代理，不是项目实物清单或中国供应链实测。设备数量未知。 |
| 站侧储能EF | LFP cell 61.9；NMC532 78.4；NMC622 80.4 kg CO2e/kWh_cell | Carvalho, Temporelli & Girardi (2021), Table 2（印刷p.8），Table 3（p.10）；DOI [10.3390/en14082047](https://doi.org/10.3390/en14082047) | 61.9是意大利固定式储能生产线的LFP电芯级结果，单位是cell capacity。Goal15没有给出储能化学体系或pack/BOP物料清单；直接按MWh容量放大属于代理筛查。项目内未找到论文PDF。 |
| 储能文献低/高端 | 16–157 kg CO2e/kWh stationary battery capacity | Carvalho et al. (2021), Introduction（印刷p.3） | 汇总不同技术、研究和边界的文献范围，不能解释为同质、统计置信区间或项目专属范围；仅作为筛查端点。 |
| 设施使用寿命 | 充电机10年EPD参考；7/15年敏感性；储能10/15/20年敏感性 | Siemens EPD；Goal30 `goal_30_screening.py` | 7/15年和储能全部寿命均为分析者分摊情景。项目没有充电站实测寿命、储能寿命或替换记录。 |

## 参数与单位核算

- 条件性电池生产筛查：`750 kWh × 120 kg CO2e/kWh = 90,000 kg = 90 t CO2e/pack`；除以项目历史1,000,000 km为0.090 kg CO2e/vehicle-km。120作为文献独立筛查值不等于历史引用链已经找回。
- Siemens设备功率缩放：`5,672 kg CO2e / 300 kW = 18.9066667 kg CO2e/kW_rated`。此缩放只按装机额定功率线性映射；原Goal15不含实装机数量或设备BOM。
- 储能：`61.9 kg CO2e/kWh_cell` 不等价于完整储能系统kg/kWh。Goal30将该值乘以Goal15 MWh容量是有文献依据但技术边界不完全匹配的筛查代理。

## Table D1候选真实数据

`table_D1_data.csv` 已逐行列出推荐表格数据、数值、单位、文献定位/项目公式、证据状态、适用范围和限制。可以纳入D1的引用事实包括：Aichberger & Jungmeier电池包中位数与IQR、Smit当前与改进寿命情景、Siemens 300 kW EPD制造GWP和10年参考场景、Carvalho等电芯级LFP/NMC因子与异质文献范围。项目100万km、充电机7/15年和储能10/15/20年应标为项目假设/探索性情景，不能伪装成独立文献数据。

完整文献信息、项目内本地PDF检索状态、准确页码和参数逐条记录于 `publication_parameter_table.csv`。没有项目本地PDF的文献均给出DOI/官方发布URL；本次没有另行下载或改动源文献。
"""
(OUT / "parameter_reference_verification.md").write_text(param_md, encoding="utf-8")

weight_md = f"""# Goal30 充电基础设施隐含排放汇总权重审计

## 复核对象与口径

读取 `infrastructure_corridor_emissions.csv` 与 `baseline_checkpoint.csv`，筛选 `capture_rate=0.2`、`grid_capex_multiplier=1.0`，核对35条唯一走廊。所有计算均复用已保存定容结果，没有新增优化或修改原始结果。

| 指标 | Capture=0.2数值 | 复核公式/口径 |
|---|---:|---|
| 样本走廊 | 35 | corridor_id 唯一 |
| 走廊-站点配置出现数 | {station_occurrences:,} | sized_station_count按35条走廊求和；没有跨走廊物理站点ID，不可称为去重后的实体站数 |
| 装机功率 | {power_mw:,.6f} MW | 走廊设施配置功率求和，未跨走廊去重 |
| 站侧储能 | {storage_mwh:,.6f} MWh | 走廊设施配置储能求和，未跨走廊去重 |
| 项目日服务流量索引合计 | {daily_flow_sum:,.1f} vehicles/day | Goal15参数 `Total_Traffic × Truck_Ratio × Penet_2025 × Capture_Rate`；Total_Traffic原单位未记录，故该量不是观察到的整数车队 |
| 年服务车辆公里 | {total_vkm:,.3f} vehicle-km/year | `Σ(daily flow_i × 365 × route distance_i)`；按每个服务车辆每天完成一条完整路线的Goal15假设，不乘站点数或2 |
| 年服务吨公里 | {total_tkm:,.3f} tonne-km/year | `Σ(annual service VKT_i × Goal23 conditional freight tonnes_i)` |

## 一次性制造排放、寿命与年化

| 组件 | 累计筛查制造排放 | 使用寿命 | 年度分摊 | kg CO2e/vehicle-km | g CO2e/(t·km) |
|---|---:|---:|---:|---:|---:|
| Siemens 300 kW充电设备产品，按功率线性缩放 | {charger_one:,.3f} kg ({charger_one/1000:,.3f} t) | 10年EPD参考 | {charger_year:,.3f} kg/年 | {charger_year/total_vkm:.12f} | {charger_year/total_tkm*1000:.12f} |
| 站侧储能LFP cell-capacity代理 | {ess_one:,.3f} kg ({ess_one/1000:,.3f} t) | 15年分析者情景 | {ess_year:,.3f} kg/年 | {ess_year/total_vkm:.12f} | {ess_year/total_tkm*1000:.12f} |
| 合计 | {charger_one+ess_one:,.3f} kg ({(charger_one+ess_one)/1000:,.3f} t) | 组件分别年化 | {total_year:,.3f} kg/年 | {infra_vkm:.12f} | {infra_tkm_g:.12f} |

163,127.898 t CO2e是35条样本走廊的**部分设施配置累计排放总和**，未跨走廊去重；不代表唯一实体站网排放，也不覆盖土建、站房、变压器和电网接入材料。充电机值来自特定Siemens 300 kW产品制造阶段，储能值来自LFP电芯容量代理，不能将缺失项解释为零。

## 0.001332 kg CO2e/km的权重判定

底层数据精确给出：

`13,245,975.016 kg CO2e/year ÷ 9,946,160,541.293 vehicle-km/year = {infra_vkm:.15f} kg CO2e/vehicle-km`。

因此0.001332是按**年度服务车辆公里加权的网络汇总比值**（每条走廊的年化设施排放加总，除以年服务VKT加总）。它不是35条走廊强度的简单算术平均（{mean_equal_route:.12f}），也不是仅按每日服务车辆数加权（{mean_daily_truck_weight:.12f}）；路线长度也参与VKT权重。吨公里数值同理按年度服务tonne-km pooled denominator计算为{infra_tkm_g:.12f} g CO2e/(t·km)，不等于35条路线强度等权平均。

## 与Scope B使用相同权重后的比较

历史Scope B等走廊平均为SOC阈值 {baseline['baseline_scopeB_kgCO2_per_vkm'].mean():.6f}、OCP {baseline['ocp_scopeB_kgCO2_per_vkm'].mean():.6f} kg CO2/km；这些数值不能直接与VKT加权设施强度比较。按完全相同的Goal15年服务VKT权重，Scope B为SOC阈值 **{scopeb_vkm_base:.9f}**、OCP **{scopeb_vkm_ocp:.9f} kg CO2/vehicle-km**。因此设施合计与OCP Scope B可比权重值之比为 **{share_vkm_pct:.6f}%**。

按年度服务吨公里权重，Scope B为SOC阈值 **{scopeb_tkm_base_g:.9f}**、OCP **{scopeb_tkm_ocp_g:.9f} g CO2/(t·km)**；设施分摊为 **{infra_tkm_g:.9f} g CO2e/(t·km)**，比值同为 **{share_tkm_pct:.6f}%**。这只是分母和汇总权重一致的**Scope B运行CO2 vs 部分制造CO2e筛查比例**，不是GHG气体边界相同或完整生命周期比较。

## 可复现的数据检查

- 年化公式：充电设备制造累计量/10年EPD参考寿命；储能容量代理制造累计量/15年分析者寿命；合计两项年化排放。
- 车辆公里权重：35条走廊的`annual_service_vkm_assuming_one_full_route_per_day`；吨公里权重再乘Goal23保存的`hbet_freight_t_conditional`。
- 交通流量单位仍未记录；一车/日一完整路线只是既有Goal15换算假设。Capture_Rate是服务流量捕获比例，不是设备实测利用率。
- 原始Goal30主CSV和报告保持未修改。本审计输出将0.001332解释为VKT权重，且单独提供与Scope B相同权重的均值。
"""
(OUT / "infrastructure_weighting_audit.md").write_text(weight_md, encoding="utf-8")

final = f"""# Goal30剩余排放参数与基础设施权重核查报告

## 工作范围



## 结论摘要

1. 原配置 `battery_mfg_emission=120` 及 `lifetime_km=1,000,000` 在 `py/UECstation/truck.json` 可确认，但原EF单位、原始文献、车型/电池实测依据没有历史记录。Aichberger & Jungmeier (2020)确有120 kg CO2e/kWh_battery capacity的通用电池包生产中位数（IQR 70–175），因此可用作**独立筛查情景**，不可宣称找回了项目原始引用链。750 kWh×120=90 t CO2e/pack；按1,000,000 km分摊0.09 kg CO2e/km仅为条件结果。
2. Smit et al. (2024) Section 3.1给出当前400–600千km、改进800–1,200千km的重卡电池寿命模型情景，且通常按初始容量剩70%–80%定义寿命。该文献不是中国车辆实测；项目的1,000,000 km仍然是未被文献证实的历史场景值。
3. Siemens SICHARGE D EPD支持具体300 kW产品的制造阶段5,672 kg CO2e、10年参考使用情景；Goal30转换为18.906667 kg CO2e/kW rated是线性功率缩放代理。EPD分生命周期列示制造、运行和报废；本设施制造筛查只取制造项，不应把运行GWP或产品EPD外推成项目全站LCA。
4. Carvalho et al. (2021)支持LFP电芯生产61.9 kg CO2e/kWh_cell以及异质固定式锂电文献16–157范围。Goal15未给站侧储能化学体系、pack/BOP物料清单或寿命，故61.9按MWh套用是电芯到系统的容量代理；15年不是文献或现场寿命，10/15/20年全为分析者分摊情景。
5. Capture_Rate=0.2现有35条走廊配置合计功率 {power_mw:,.3f} MW、储能 {storage_mwh:,.3f} MWh、273个走廊配置出现。充电器累计{charger_one/1000:,.3f} t、储能代理累计{ess_one/1000:,.3f} t，合计 **{(charger_one+ess_one)/1000:,.3f} t CO2e**；后者明确是未跨走廊物理站点去重的部分设备/储能配置总量。
6. 单位服务分摊：充电器累计/年化{charger_one/1000:,.3f} t / {charger_year/1000:,.3f} t·y⁻¹，{charger_year/total_vkm:.9f} kg CO2e/VKT，{charger_year/total_tkm*1000:.9f} g CO2e/tkm；储能代理{ess_one/1000:,.3f} t / {ess_year/1000:,.3f} t·y⁻¹，{ess_year/total_vkm:.9f} kg CO2e/VKT，{ess_year/total_tkm*1000:.9f} g CO2e/tkm。
7. 合计0.001331768 kg CO2e/VKT并非35条路线强度简单平均，也不是仅按日服务车数加权，而是年化设施排放合计除以年服务车辆公里合计，即VKT加权pooled ratio。简单均值为{mean_equal_route:.9f}，仅按日服务车数加权为{mean_daily_truck_weight:.9f}。年服务VKT为{total_vkm:,.3f}，年服务吨公里为{total_tkm:,.3f}；这些依赖Goal15的每辆车每日一完整路线假设，且Total_Traffic单位未记录。
8. 按设施服务VKT同权重重算的OCP Scope B均值为{scopeb_vkm_ocp:.9f} kg CO2/km，而等走廊OCP主报告均值为0.885108 kg CO2/km。按吨公里同权重，OCP Scope B为{scopeb_tkm_ocp_g:.9f} g CO2/(t·km)。对应部分设施分摊约为其 **{share_vkm_pct:.6f}%**。比较只对齐统计权重，Scope B运行CO2与设施生产CO2e仍是混合边界筛查；不可称为完整生命周期比较。
9. 可信文献依据可进入Table D1；项目历史单位/原引文、项目电池寿命、储能化学体系与系统EF、储能寿命、实际充电器数量/BOM、实体站点去重及土建/电网接入材料仍缺证据。缺项不得填0。

## 参数文献和数据表

- `parameter_reference_verification.md`：逐参数文献信息、单位、边界、匹配分类和可以/不可以作出的历史来源判断。
- `publication_parameter_table.csv`：含完整题名、作者年份、机构/期刊、DOI/官方URL、本地PDF检索状态、页码/章节/表图、原始数值、技术适用性及边界。
- `infrastructure_weighting_audit.md`：基础设施组件分解、实际加权公式、去重及同权重Scope B比较。
- `table_D1_data.csv`：建议用于Table D1的实际数值与项目条件值，逐行带单位、来源、证据状态和限制。

## 可直接用于补充表的警示

`battery_mfg_emission=120`可以作为文献中位数支持的独立筛查值，但项目原始引用尚未证实；`lifetime_km=1,000,000`是未找到来源的项目假设。0.001332 kg CO2e/VKT是VKT加权且依赖Goal15流量假设的部分制造排放比值。163,127.898 t CO2e为未跨走廊去重的配置累计值。表中应将充电设备EPD、LFP电芯代理、寿命与交通服务假设分别标注，不应把它们合并描述为具有同等文献实证强度的单一参数组。

## 验证

- 35个走廊唯一匹配；设施Capture_Rate=0.2、Grid multiplier=1筛选值来自原CSV。
- 0.0013317676666504564 kg CO2e/VKT复算匹配`screening_summary.csv`的0.001332四舍五入值。
- 充电器、储能累计和年度分摊按原CSV字段求和；Scope B匹配权重用同一35条路线的年服务VKT/年服务吨公里权重。
- 没有执行MILP。
"""
(OUT / "final_report.md").write_text(final, encoding="utf-8")

print({
    "output": str(OUT), "routes": len(scope), "station_occurrences": station_occurrences,
    "infra_kgCO2e_per_VKT_vkt_weighted": infra_vkm,
    "scopeB_ocp_vkt_weighted": scopeb_vkm_ocp,
    "infra_tCO2e_un_deduplicated": (charger_one + ess_one) / 1000.0,
})
