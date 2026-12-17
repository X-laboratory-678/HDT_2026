# Heterogeneous corridor conditions shape the viability of long-haul heavy-duty electric trucks

Research code, input data, saved results, and figure-generation programs for the iScience manuscript. The study evaluates battery-electric heavy-duty truck operations across 35 heterogeneous freight corridors.

## Research framework

The framework integrates vehicle-level charging optimization with demand-driven infrastructure planning to assess the economic and environmental performance of long-haul heavy-duty battery electric trucks across heterogeneous freight corridors. Vehicle operation and infrastructure sizing are implemented as sequential modules: optimized schedules and corridor service demand inform charger power, station-side storage, grid connection, and investment estimates.

The repository also includes battery-capacity assessment, economic and operational-emissions analysis, delivery-window and charging-technology comparisons, electricity-decarbonization pathways, environmental sensitivity analysis, hydrogen fuel-cell truck scenarios, and embodied-emissions screening.

## Repository structure

- [data/](data/): corridor, vehicle, infrastructure, energy-price, emission-factor, and scenario inputs.
- [models/](models/): baseline, OCP, infrastructure, battery-capacity, and delivery-window models.
- [analysis/](analysis/): economic, environmental, future-pathway, hydrogen, and manufacturing analyses.
- [results/](results/): corridor-level results and scenario tables.
- [figures/](figures/): manuscript figure-generation programs and manuscript figures.
- [examples/G2/](examples/G2/): representative Beijing–Shanghai case inputs and saved outputs.
- [prepare_run.py](prepare_run.py) and [run_layout.json](run_layout.json): isolated run-tree preparation and input checksums.

## Environment and quick start

The documented environment is Python 3.11.7, Pyomo 6.11.0, and HiGHS 1.16.0 through highspy. Install the packages with the following command:

~~~sh
python -m pip install -r requirements.txt
~~~

A Pyomo-to-HiGHS solver smoke test was completed in the documented environment.

Prepare and run the G2 representative case from the repository root:

~~~sh
python prepare_run.py g2 --profile g2
python runs/g2/examples/G2/run_g2_full_schedule_reproduction.py
python runs/g2/examples/G2/build_g2_deliverables.py
python runs/g2/examples/G2/build_supplement.py
~~~

The G2 reference outputs record a route length of 1,188.401691 km, five charging events, UEC of 2.525095615 CNY/km, 65.52 MW total rated charging power, and 26.21 MWh of station-side storage. The included route nodes and province-hour tariffs support the case workflow.

For the 35-corridor OCP:

~~~sh
python prepare_run.py main35 --profile ocp
python runs/main35/py/UECstation/reviewer3_comment1_full35_capacity/run_corrected_ocp.py
~~~

The post-charge capacity bound SOC[i] + q[i] <= Cap is active by default. The SOC-threshold baseline and demand-driven infrastructure sizing are separate modules.

## Main results

| Result | Data | Manuscript finding |
|---|---|---|
| Corridor UEC comparison | [results/economic/comparison.csv](results/economic/comparison.csv) | Mean UEC is 2.930 CNY/km for the SOC-threshold baseline and 2.648 CNY/km for OCP; the mean decrease is 9.63%. Cost-competitive corridors increase from 1 to 18 of 35. |
| Economic sensitivity | [results/economic_sensitivity/cases.csv](results/economic_sensitivity/cases.csv) and [results/economic_sensitivity/summary.csv](results/economic_sensitivity/summary.csv) | 315 corridor-scenario evaluations; 33 of 35 corridors are cost-competitive in the favorable scenario. |
| Battery capacity | [results/battery_capacity/minimum.csv](results/battery_capacity/minimum.csv) | With a 750 kWh reference battery, minimum capacities are 655.9–729.0 kWh (mean 710.7 kWh). Under fixed optimized charging networks without explicit delivery deadlines, the mean capacity reduction is 5.24% and the maximum is 12.55%. |
| Operational emissions | [results/environmental/harmonized_vehicle_km_emissions.csv](results/environmental/harmonized_vehicle_km_emissions.csv) and [results/environmental/harmonized_tonne_km_emissions.csv](results/environmental/harmonized_tonne_km_emissions.csv) | Mean vehicle-km emissions are 0.868473 kg CO₂/km for the baseline and 0.885108 kg CO₂/km for OCP. Both are below the diesel benchmark on 30/35 corridors; tonne-km counts are 17/35 and 16/35. |
| Electricity pathways | [results/future/](results/future/) and [data/local/pathways/](data/local/pathways/) | One reference and five alternative pathways (S1–S5). In 2030, the reference pathway reaches 32/35 tonne-km competitive corridors and each alternative reaches 35/35; by 2040 all 35 corridors reach parity under both functional units. |
| Delivery-window scenarios | [results/delivery_window/all_results.csv](results/delivery_window/all_results.csv) and [results/delivery_window/monotonicity.csv](results/delivery_window/monotonicity.csv) | 264 scenarios: 203 optimal, 51 infeasible, and 10 time-limited feasible. Among the 178 adjacent comparisons with optimal solutions at both endpoints, UEC is non-increasing. |
| Environmental sensitivity | [results/environmental_sensitivity/corridors.csv](results/environmental_sensitivity/corridors.csv) and [results/environmental_sensitivity/summary.csv](results/environmental_sensitivity/summary.csv) | 840 corridor-scenario evaluations use saved vehicle outputs and fixed spatial charging allocation. |
| Hydrogen scenarios | [results/hydrogen/uec_final_result.csv](results/hydrogen/uec_final_result.csv) and [results/hydrogen/emissions.csv](results/hydrogen/emissions.csv) | Mean UEC is approximately 4.316 CNY/km for the grey hydrogen scenario and 5.497 CNY/km for the green hydrogen scenario. The scenario prices are 51 and 77 CNY/kg, paired with coal-gasification and hydropower-electrolysis supply factors of 31.2 and 7.1 kg CO₂e/kg H₂, respectively. Supply-chain emissions use kg CO₂e/kg H₂. |
| Embodied emissions | [results/embodied/](results/embodied/) | Battery, charging-equipment, and storage-cell manufacturing are evaluated under the stated factors, lifetimes, and allocation assumptions. |

## Figures and saved-result workflows

Program-to-data mappings are listed in [REPRODUCIBILITY.md](REPRODUCIBILITY.md). Saved-result figure generation has been tested for Figs. 2b, 4, 5, 8, 9, and D1. To generate Fig. 9 from the saved economic and hydrogen results, prepare a saved-result run tree and execute:

~~~sh
python prepare_run.py plotcheck --profile saved
python runs/plotcheck/figures/plot_fig9.py
~~~

## Data and reuse

Study input tables are organized under [data/](data/). [DATA_SOURCES.md](DATA_SOURCES.md) documents data sources, units, processing, and accounting boundaries. Vehicle-use and diesel-combustion emissions are reported as operational CO₂. Hydrogen supply and battery and infrastructure manufacturing emissions are reported as CO₂e under their respective boundaries.

The repository includes the laboratory MIT license for research code. Third-party datasets remain subject to their respective source terms. Source references and processing methods are documented in [DATA_SOURCES.md](DATA_SOURCES.md).

## Citation

Please cite the manuscript using its final journal citation when available:

> Heterogeneous corridor conditions shape the viability of long-haul heavy-duty electric trucks. iScience.
