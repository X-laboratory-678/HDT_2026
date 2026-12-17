# Data sources, parameter definitions, and accounting boundaries

## Corridor, vehicle, and infrastructure inputs

| Dataset or parameter | Repository location | Use and processing |
|---|---|---|
| Corridor traffic and service demand | [data/corridors/traffic_params.csv](data/corridors/traffic_params.csv) | Traffic, truck share, market penetration, service capture, and infrastructure-planning inputs for 35 corridors. |
| Route nodes and province assignment | [data/local/routes/](data/local/routes/) | Processed route-node tables identify corridor distance markers and province assignments along each route. |
| Province-hour electricity tariffs | [data/local/prices.csv](data/local/prices.csv) | Time-of-use prices in CNY/kWh used by the charging models and cost assessment. |
| Battery-electric truck parameters | [data/parameters/truck.json](data/parameters/truck.json) | Battery, charging, operating, and cost parameters for the corridor analyses. |
| Diesel benchmark | [data/parameters/diesel_benchmark.csv](data/parameters/diesel_benchmark.csv) | Corridor-level HDDT UEC benchmark and route fields used in economic comparisons. |
| Infrastructure and delivery scenarios | [data/corridors/traffic_params.csv](data/corridors/traffic_params.csv), [data/parameters/delivery_window_parameters.csv](data/parameters/delivery_window_parameters.csv), and [models/infrastructure/](models/infrastructure/) | Charger, storage, grid-connection, planning, and delivery-window inputs. |

The manuscript describes the 35-corridor traffic volumes and truck shares as compiled from publicly available online information. Its references include the national highway network plan (NDRC and Ministry of Transport, 2022), the Ministry of Transport highway traffic survey reporting system (2017), and Sinoiov's 2020 highway freight report (2021). These provide network and traffic context. Observation years and directional coverage are not consistently documented for individual corridor inputs. Route-node tables contain distance markers, coordinates, and province assignments used in the model.

The provincial time-of-use tariff table supplies hourly prices in CNY/kWh. The manuscript cites Song et al. (2024) for the tariff-based charging formulation. A uniform observation year and source for each provincial tariff are not documented in the supplied table. The diesel comparison uses corridor UEC values from the benchmark table. Table A2 specifies 7.60 CNY/L and 29.15 L/100 km as reference fuel assumptions. Vehicle, freight, and infrastructure settings are recorded in the parameter files. The manuscript describes the distance-dependent payload-loss scenarios and the 95% charging efficiency in Appendix A.

## 2023 electricity factors and future pathways

The verified 2023 provincial electricity CO₂ factors are supplied in [data/local/supplement/verified_emission_factors_2023.csv](data/local/supplement/verified_emission_factors_2023.csv). Province matching and the project proxy for Xizang (0.2472 kg CO₂/kWh) are recorded in [province_factor_reconciliation_2023.csv](data/local/supplement/province_factor_reconciliation_2023.csv). The official factor publication and calculation note are available from [MEE/NBS](https://www.mee.gov.cn/xxgk2018/xxgk/xxgk01/202512/t20251231_1139517.html) and [MEE](https://www.mee.gov.cn/ywdt/zbft/202601/t20260105_1139911.shtml).

- Reference pathway: Jia et al., Applied Energy (2024), [DOI 10.1016/j.apenergy.2024.123838](https://doi.org/10.1016/j.apenergy.2024.123838). Provincial values digitized from the published pathway figure are processed for the study corridors. Evaluation years are 2023, 2030, 2040, 2050, and 2060.
- Alternative pathways S1–S5: source workbooks and metadata are under [data/local/li/](data/local/li/); processed provincial and corridor factors are under [data/local/pathways/](data/local/pathways/). The source dataset is [Figshare version 3](https://doi.org/10.6084/m9.figshare.28953545.v3), associated with [Scientific Data](https://doi.org/10.1038/s41597-026-07272-6). The analysis uses five-year intervals from 2025 to 2060 and a common 2023 baseline.

[run_layout.json](run_layout.json) records repository-relative staging destinations and SHA-256 checksums for staged local inputs.

## Hydrogen vehicle and supply scenarios

The model uses 0.065 kg H₂/km, consistent with the integrated fuel-economy value for a 25 t heavy-duty truck in Xu et al. (2025, Table 1). The model scenarios use 51 and 77 CNY/kg H₂ and supply-chain factors of 31.2 and 7.1 kg CO₂e/kg H₂. The parameter values, source locations, conversions, and status are listed in [data_sources/hydrogen_trace.csv](data_sources/hydrogen_trace.csv).

### Supply-chain emission factors

Xu, H., Chen, F., Cheng, J., Bai, Y., Zhao, S., Wu, Y., and Lu, Y. “Hydrogen powered heavy-duty trucks may contribute CO₂ emission increase instead of reduction under current hydrogen production structure in China.” Energy 315, 134379 (2025). [https://doi.org/10.1016/j.energy.2025.134379](https://doi.org/10.1016/j.energy.2025.134379)

The study models coal gasification and water electrolysis powered by hydropower. Figure 4 reports pathway reductions relative to a grid-electrolysis reference of 365.5 g CO₂e/MJ H₂: 28.8% for the coal pathway and 83.9% for the hydropower-electrolysis pathway. Section 3.1.1 sets hydrogen lower heating value to 120 MJ/kg. Converting the rounded source values gives:

- Coal gasification: 365.5 × (1 − 0.288) × 120 / 1,000 = 31.22832 kg CO₂e/kg H₂, reported as 31.2.
- Hydropower-powered electrolysis: 365.5 × (1 − 0.839) × 120 / 1,000 = 7.06146 kg CO₂e/kg H₂, reported as 7.1.

Xu et al. call the upstream fuel stage well-to-pump (WTP). The hydrogen supply-chain boundary used here includes feedstock production and transport, hydrogen production, transport-related compression, road delivery, and a 2% hydrogen-leakage assumption. The default delivery case uses compressed gaseous hydrogen at 20 MPa and a 50 km production-to-refueling-station distance. The study describes separation with an 89% recovery rate. It aggregates CO₂, CH₄, and N₂O as CO₂e using IPCC AR6 global-warming potentials; the reviewed source text does not specify the GWP time horizon. Station-side storage, precooling, and dispensing are not separately quantified in the factor used here.

The source conclusion also reports 58.7 g CO₂e/MJ H₂ for the hydropower pathway, which converts to 7.044 kg CO₂e/kg H₂. This small difference from 7.061 follows from rounding the pathway reduction and intensity separately in the source. The manuscript factor of 7.1 follows conversion of the rounded 83.9% reduction reported by Xu et al.

### Hydrogen price scenarios

The economic analysis uses representative prices of 51 and 77 CNY/kg H₂ in corridor refueling-cost calculations. The grey scenario pairs 51 CNY/kg with 31.2 kg CO₂e/kg H₂ for coal gasification. The green scenario pairs 77 CNY/kg with 7.1 kg CO₂e/kg H₂ for hydropower electrolysis. These are representative study scenarios. The price references provide context across different geographies, years, and price boundaries:

- Hu et al. (2024), “Competitive Analysis of Heavy Trucks with Five Types of Fuels under Different Scenarios—A Case Study of China,” Energies 17(16), 3936, [DOI 10.3390/en17163936](https://doi.org/10.3390/en17163936), reports a 51 CNY/kg average across surveyed hydrogen stations in 20 provinces, with Fig. 7 data dated 31 May 2024. The survey does not distinguish hydrogen production pathways.
- Mao et al. (2021), Total cost of ownership for heavy trucks in China: Battery-electric, fuel cell electric, and diesel trucks, ICCT, Table 22, gives a modeled Shanghai 2020 green-hydrogen at-the-pump cost of 76.8 CNY/kg without financial support, rounded to 77. The model includes production, transmission, and refueling costs and excludes tax and profit. Xu et al. cite this estimate while describing approximately 77 CNY/kg as a production price.

The price references do not establish pathway-specific observed prices for the two scenario combinations. In the saved UEC calculation, the fuel-cost term uses en-route refueling mass multiplied by the scenario price; initial onboard hydrogen consumption is not charged as a separate purchase item.

## Operational and supply-chain emissions

Vehicle-use and diesel-combustion emissions are reported as operational CO₂. The operational assessment accounts for en-route charging electricity and allocates the net initial battery-energy consumption to the route origin at the model’s 95% charging efficiency. The two measures are en-route charging emissions and total operational emissions, with the latter including net initial battery-energy use.

Hydrogen supply, battery manufacturing, charger manufacturing, and storage-cell manufacturing are reported as CO₂e under their respective boundaries. These results describe distinct parts of the energy and equipment systems and are not combined as a single full life-cycle comparison.

## Battery and infrastructure embodied-emissions inputs

Appendix D uses 120 kg CO₂e/kWh of battery capacity as an independent manufacturing-screening scenario. Aichberger and Jungmeier (2020), “Environmental Life Cycle Impacts of Automotive Batteries Based on a Literature Review,” Energies 13(23), 6345, [DOI 10.3390/en13236345](https://doi.org/10.3390/en13236345), report a median pack-production value of 120 kg CO₂e/kWh of battery capacity (IQR 70–175) across 50 LCA studies. This general automotive value is not specific to a Chinese heavy-duty truck pack. The study adopts the literature median as an independent manufacturing screen.

For a 750 kWh reference pack, 120 kg CO₂e/kWh gives 90 t CO₂e of pack-production emissions. A 1,000,000 km reference distance allocates this to 0.090 kg CO₂e/vehicle-km. The million-kilometre value is a project reference assumption. Battery-life scenarios informed by Smit et al. (2024), Sustainability 16(2), 762, [DOI 10.3390/su16020762](https://doi.org/10.3390/su16020762), are 400,000–600,000 km for current technology and 800,000–1,200,000 km for improved durability; these are modeled literature scenarios, not measured fleet lifetimes.

Charging-equipment manufacturing uses the Siemens SICHARGE D Environmental Product Declaration (EPD): 5,672 kg CO₂e per 300 kW product, equivalent to 18.9067 kg CO₂e/kW rated under linear capacity scaling. The EPD reference-use scenario is ten years at 12 h/day and 40% average load, with 5,020 MWh delivered. The screen allocates the manufacturing-stage value; EPD operation and end-of-life stages are separate.

Stationary-storage manufacturing uses 61.9 kg CO₂e/kWh_cell for LFP cell production from Carvalho et al. (2021), Energies 14(8), 2047, [DOI 10.3390/en14082047](https://doi.org/10.3390/en14082047). This is a cell-level proxy, not a complete storage system or an identified project chemistry. Carvalho et al. also summarize a heterogeneous literature range of 16–157 kg CO₂e/kWh across studies and technologies. Charger-life alternatives of 7 and 15 years and storage-life alternatives of 10, 15, and 20 years are allocation scenarios; ten years is the charger EPD reference-use period.

The infrastructure screen covers charging-equipment and storage-cell manufacturing for 273 corridor-specific facility configurations, without cross-corridor site deduplication. Civil works, grid-connection materials, and other unquantified facility components are outside this inventory. Their emissions are unquantified in this screen.

For the reference infrastructure scenario, the saved result reports 163,127.9 t CO₂e of one-time manufacturing emissions across the 273 configurations. The allocated intensity is 0.001332 kg CO₂e/vehicle-km, weighted by annual service vehicle-kilometres; this is the matching aggregation basis for comparison with operational vehicle-km emissions. These figures describe the specified charger and storage-cell inventory.

## Parameter tables

[data_sources/hydrogen_trace.csv](data_sources/hydrogen_trace.csv) records hydrogen vehicle, price, and supply-factor parameters and evidence status. [data_sources/hydrogen_boundary.csv](data_sources/hydrogen_boundary.csv) summarizes the supply-factor boundary. [data_sources/hydrogen_price_boundary.csv](data_sources/hydrogen_price_boundary.csv) distinguishes price settings and price components. [data_sources/manufacturing_parameters.csv](data_sources/manufacturing_parameters.csv) records manufacturing factors, service-life scenarios, and source scope.
