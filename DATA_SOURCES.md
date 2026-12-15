# Data sources, units, processing, and boundaries

## Corridor and model inputs

| Repository path | Contents and use |
|---|---|
| `data/corridors/traffic_params.csv` | Traffic, truck-share, penetration, service-capture, and infrastructure scenario inputs for the 35 corridors. |
| `data/local/routes/` | Processed route-node CSVs for the 35 study corridors; columns include route identifier, kilometre marker, and province. |
| `data/local/prices.csv` | Province-hour time-of-use tariffs in CNY/kWh used by the charging models. |
| `data/parameters/truck.json` | Battery-electric truck, charging, cost, and operational parameters. |
| `data/parameters/diesel_benchmark.csv` | Diesel-truck UEC benchmark by corridor, with corridor distance and traffic fields required by the baseline and figure workflows. It contains no historical electric-truck UEC fields. |
| `data/parameters/delivery_window_parameters.csv`, `delivery_cases.json` | Delivery modes, grace-period settings, and the 264 delivery-window cases. |
| `data/parameters/battery_capacity_run_config.json` | Discrete and minimum battery-capacity evaluation settings. |

## Electricity emission factors and future pathways

### 2023 provincial electricity factors

The verified 2023 provincial electricity CO₂ factors are in `data/local/supplement/verified_emission_factors_2023.csv`; province mapping is documented in `province_factor_reconciliation_2023.csv`. The study uses a 0.2472 kg CO₂/kWh regional proxy for Xizang, identified as a project proxy. The official provincial-factor publication is available from [MEE/NBS](https://www.mee.gov.cn/xxgk2018/xxgk/xxgk01/202512/t20251231_1139517.html); its calculation note is available from [MEE](https://www.mee.gov.cn/ywdt/zbft/202601/t20260105_1139911.shtml).

### Future electricity pathways

- **Reference pathway:** Jia et al., [Applied Energy](https://doi.org/10.1016/j.apenergy.2024.123838). Provincial values were digitized from the published pathway figure and aggregated for the study corridors. The source and processed inputs are under `data/local/supplement/`.
- **Alternative pathways S1–S5:** the source workbooks and metadata are under `data/local/li/`; processed provincial and corridor factors are under `data/local/pathways/`. The source dataset is [Figshare version 3](https://doi.org/10.6084/m9.figshare.28953545.v3), associated with [Scientific Data](https://doi.org/10.1038/s41597-026-07272-6). The annual analysis samples five-year intervals from 2025 to 2060; the common 2023 baseline is shared across pathways.
- `run_layout.json` records repository-relative staging destinations and SHA-256 checksums. Figure 7 uses the Jia and Li corridor-pathway tables, the saved tonne-km reference, and the route order table documented in `REPRODUCIBILITY.md`.

## Economic and vehicle parameters

The final corridor comparison is in `results/economic/comparison.csv`. Its UEC fields represent the SOC-threshold baseline, capacity-corrected OCP, and HDDT diesel benchmark. Supporting model inputs and infrastructure cost settings are in `data/parameters/` and `data/infrastructure/`.

The route-level economic comparison uses the diesel benchmark values in `data/parameters/diesel_benchmark.csv`. The saved average UEC values are 2.930435 CNY/km for the baseline and 2.648143 CNY/km for OCP; these are distinct from the hydrogen-truck cost scenarios.

## Hydrogen vehicle and supply scenarios

`data/parameters/truck_h2_both.json` contains the grey- and green-hydrogen scenarios. Hydrogen use is 0.065 kg H₂/km; scenario prices are 51 and 77 CNY/kg H₂. The scenario factors are 31.2 and 7.1 kg CO₂e/kg H₂. The released project records do not establish their original citation, production technology, or full supply-chain boundary, so the labels identify model scenarios rather than verified coal-reforming or renewable-electrolysis pathways. The prices are scenario inputs; their original citation and price boundary are not recorded in the project files. The saved route results are in `results/hydrogen/uec_final_result.csv`; hydrogen supply emissions use CO₂e notation.

Hydrogen UEC results follow the saved model's route-level fuel-purchase calculation and vehicle-cost terms. The scenario prices are treated as model inputs; they should be interpreted within their stated scenario context when comparing with station or production costs. Emission and cost scenario definitions accompany the supplementary parameter tables.

## Battery and infrastructure manufacturing screen

The manufacturing screen is reported in CO₂e. `results/embodied/embodied_emission_parameters.csv` and `data_sources/manufacturing_parameters.csv` distinguish literature-supported screening values from project settings. The 120 kg CO₂e/kWh battery-pack factor is an independent literature-based screening scenario. The charging-equipment screen uses the Siemens SICHARGE D environmental product declaration (5,672 kg CO₂e per 300 kW charger); storage uses an LFP cell-production proxy. Facility and storage service-life values are analysis assumptions recorded with the result tables.

The 273 corridor-specific facility configurations are aggregated without cross-corridor site deduplication. The reported infrastructure screen covers charging-equipment and storage-cell manufacturing; civil works, grid-connection materials, and other unquantified infrastructure components are outside that inventory.

## Emissions terminology and accounting boundaries

Operational vehicle emissions are reported as CO₂. En-route charging emissions use electricity consumed at charging stops. Total operational emissions additionally allocate the net initial battery-energy consumption to the route origin at the model's 95% charging efficiency. These are operational-use emissions; they do not represent a complete well-to-wheel or vehicle life-cycle inventory.

Hydrogen supply and battery/infrastructure manufacturing emissions are reported as CO₂e. The hydrogen scenario factor is expressed per kilogram of hydrogen supplied. The future electricity pathways and the 2023 provincial factors follow their published definitions; their upstream generation and transmission treatments are documented with the source tables.
