# Data sources, units, processing, and access

## Data access and licensing

The package combines project inputs, saved analysis results, published scenario values, and derived corridor tables. The released `data/local/` directory supplies the 35 study route-node files, the provincial tariff table, verified 2023 electricity factors, and the source and derived inputs used for the future electricity pathways. `run_layout.json` records their repository-relative destinations and SHA-256 checksums. Third-party source materials and derived tables are identified by source and use context below; the applicable source terms remain relevant to reuse.

Selected saved outputs depend on corridor routes, tariffs, provincial electricity factors, or published pathways. Their source and processing notes appear below. Processed files preserve the study's recorded values and units.

## Inputs and parameter tables

| File | Contents and units | Use and evidence |
|---|---|---|
| `data/corridors/traffic_params.csv` | Corridor traffic, truck share, penetration, capture, and infrastructure multipliers | Project corridor scenarios. Check the source note and unit metadata associated with the traffic input before reuse. |
| `data/parameters/truck.json` | Battery-electric truck technology and economic inputs, including kWh, km, kW, and CNY terms | Vehicle model and cost calculations; values are preserved from the study configuration. |
| `data/parameters/diesel_comparison.csv` | Diesel benchmark and corridor comparison records | `results/economic/comparison.csv` is the corrected reporting table for the saved comparison. |
| `data/parameters/delivery_window_parameters.csv`, `delivery_cases.json` | Delivery modes, deadlines, and 264 case definitions | Delivery-window scenarios. |
| `data/parameters/goal19_run_config.json` | Battery-capacity run configuration | Discrete and minimum-capacity analyses. |
| `data/parameters/hydrogen.csv`, `truck_h2_both.json` | Hydrogen vehicle and supply scenarios | Historical scenario values; their evidence and accounting boundaries are summarized below. |
| `examples/G2/inputs.csv` | G2 case inputs and provenance notes | Inspect alongside the saved schedule and solver records. Exact route and tariff source files are obtained separately. |
| `data_sources/goal30_parameters.csv` | Goal 30 screening parameters and source-status records | The 120 kg CO2e/kWh factor is a literature-supported independent screening scenario. The historical configuration's source status is recorded separately. |
| `data_sources/hydrogen_trace.csv`, `hydrogen_boundary.csv`, `hydrogen_price_boundary.csv` | Candidate literature matches and supply/cost boundary evidence | Separates direct, converted, and contextual evidence from unresolved historical citation links. |

## External model inputs

### Corridor route nodes

The model uses 35 processed route-node CSVs supplied in `data/local/routes/`. The core route schema uses `route`, `km_marker`, and `province`; `km_marker` is numeric and ordered along the route. Additional workflows may use further columns from the original files. The route data were processed from KML; the source provider and reuse terms accompany the acquisition record.

- g10绥满高速.csv
- g11鹤大高速.csv
- g12珲乌高速.csv
- g15沈海高速.csv
- g16丹锡高速.csv
- g18荣乌高速.csv
- g1京哈高速.csv
- g20青银高速.csv
- g22青兰高速.csv
- g25长深高速.csv
- g2京沪高速.csv
- g30连霍高速.csv
- g35济广高速.csv
- g36宁洛高速.csv
- g3京台高速.csv
- g40沪陕高速.csv
- g42沪蓉高速.csv
- g45大广高速.csv
- g4京港澳高速.csv
- g50沪渝高速.csv
- g55二广高速.csv
- g56杭瑞高速.csv
- g59呼北高速.csv
- g5京昆高速.csv
- g60沪昆高速.csv
- g65包茂高速.csv
- g6京藏高速.csv
- g70福银高速.csv
- g72泉南高速.csv
- g75兰海高速.csv
- g76厦蓉高速.csv
- g78汕昆高速.csv
- g7京新高速.csv
- g80广昆高速.csv
- g85银昆高速.csv

### Provincial time-of-use tariffs

The exact study table is supplied at `data/local/prices.csv`. The model reads province, hour, and a numeric price column whose name contains `price` (case-insensitive); prices are in CNY/kWh. The combined G2 route-and-tariff worksheet is also included as a reference; the separate route and tariff files are the model inputs.

### 2023 provincial electricity CO2 factors

The harmonized Scope B workflow uses `data/local/supplement/verified_emission_factors_2023.csv` and `province_factor_reconciliation_2023.csv`, with a project proxy of 0.2472 kg CO2/kWh for Xizang. The earlier `data/local/grid_emissions_2023.csv` is retained for legacy comparison workflows; the final harmonized assessment uses the verified factor table.

Official source: [MEE/NBS provincial electricity CO2 factors](https://www.mee.gov.cn/xxgk2018/xxgk/xxgk01/202512/t20251231_1139517.html). Method notes: [MEE](https://www.mee.gov.cn/ywdt/zbft/202601/t20260105_1139911.shtml). The study reconciliation records province mapping and the Scope B comparison basis.

### Future electricity pathways

- **Jia reference pathway:** [Jia et al.](https://doi.org/10.1016/j.apenergy.2024.123838). Provincial values were digitized approximately from the published figure and are labeled at figure-reading precision. The extracted `yuce.csv`, provincial mapping, and derived pathway and corridor tables are supplied under `data/local/supplement/` with their provenance notes.
- **Li S1-S5 pathways:** [Figshare dataset, version 3](https://doi.org/10.6084/m9.figshare.28953545.v3), associated with [Scientific Data](https://doi.org/10.1038/s41597-026-07272-6). The five S1-S5 workbooks, parameter workbook, annotation, and metadata are supplied under `data/local/li/` and `data/local/supplement/`. The analysis reads yearly Excel sheets for 2025-2060 at five-year samples and averages available hourly factors. Units of t CO2/MWh are numerically equal to kg CO2/kWh; missing hours remain unfilled. Raw and derived provincial/corridor data follow the source's redistribution terms.
- Figure 7 regeneration also uses the study's 200-row `p3d_plot_data.csv` and pathway tables, supplied under `data/local/supplement/`.

`run_layout.json` records expected local filenames and SHA-256 digests for external inputs. It supports reproducibility alongside the source terms and acquisition records.

## Hydrogen vehicle, price, and supply scenarios

The study records hydrogen prices of 51 and 77 CNY/kg. The available 51 CNY/kg match is a published 20-province average hydrogen station price. The 77 CNY/kg scenario is close to a modeled unsubsidized 76.8 CNY/kg Shanghai station price for 2020, rounded to an integer. These values represent different regions, years, and price contexts rather than a matched grey/green production-cost schedule. The historical parameter-entry citation chain remains unresolved. Context: [Hu et al.](https://doi.org/10.3390/en17163936) and [Mao et al.](https://theicct.org/sites/default/files/publications/ze-hdvs-china-tco-EN-nov21.pdf).

[Xu et al.](https://doi.org/10.1016/j.energy.2025.134379) report a 0.065 kg/km hydrogen-use example and supply-path estimates of 31.2 kg CO2e/kg H2 for coal gasification and 7.1 kg CO2e/kg H2 for hydropower electrolysis, with upstream stages described in the paper. These are candidate numerical matches to the project scenarios; the original project citation chain remains unverified. Consult the evidence tables for the reported gas coverage, GWP horizon, and supply boundary. The historical vehicle-cost calculation prices en-route refueling; purchase cost for the approximately 33.8 kg net starting hydrogen inventory sits outside that historical UEC. The 1.4 CNY/km depreciation reconstruction and vehicle-specific tank/cargo assumptions have separate evidence notes.

## Goal 30 manufacturing screen

The 120 kg CO2e/kWh pack-production value is a literature-supported independent screen. Context: [Aichberger and Jungmeier](https://doi.org/10.3390/en13236345). Battery-life ranges are discussed by [Smit et al.](https://doi.org/10.3390/su16020762).

The Siemens SICHARGE D environmental product declaration reports 5,672 kg CO2e for manufacture of a 300 kW charger ([EPD](https://support.industry.siemens.com/cs/attachments/109972549/SICHARGE_D_-_ENVIRONMENTAL_PRODUCT_DECLARATION.pdf)). Linear power scaling and ten-year life are screening assumptions. The 61.9 kg CO2e/kWh LFP cell proxy is associated with [Carvalho et al.](https://doi.org/10.3390/en14082047); the 15-year storage life is an exploratory assumption. The 273 corridor-specific infrastructure configurations are summed without cross-corridor deduplication. Construction and grid-connection materials are outside this screen's quantified scope. This is a manufacturing screen; a full infrastructure life-cycle inventory requires those additional components.

## Emissions accounting boundaries

Operational vehicle emissions are reported as CO2 under the study's Scope B boundary. The calculation includes en-route electricity and the net initial battery energy assigned to the origin grid at 95% charging efficiency. This is an operational-use boundary. Goal 30 manufacturing screening uses CO2e and is presented separately. The available electricity sources use different upstream-generation and transmission-loss treatments; see the pathway and factor evidence tables.
