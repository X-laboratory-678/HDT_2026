# Heterogeneous corridor conditions shape the viability of long-haul heavy-duty electric trucks

Research code, input data, saved results, and figure-generation programs for the iScience manuscript. The repository supports corridor-level analysis of battery-electric heavy-duty truck operations, demand-based charging infrastructure planning, operating costs, operational CO₂ emissions, future electricity pathways, and complementary technology and manufacturing screens.

## Research framework

The vehicle module evaluates a SOC-threshold charging strategy and an optimized charging plan under route, battery, charging-power, tariff, and travel-time constraints. The OCP includes the post-charge capacity bound `SOC[i] + q[i] <= Cap`. Infrastructure sizing then uses saved vehicle schedules and corridor service demand to estimate charger power, station-side storage, grid connection, and investment. Additional analyses use saved schedules and results for capacity, cost, emissions, future pathways, delivery windows, hydrogen scenarios, and manufacturing screens.

## Repository structure

- `data/`: corridor, vehicle, infrastructure, energy-price, emission-factor, and scenario inputs.
- `models/`: baseline, OCP, infrastructure, battery-capacity, and delivery-window models.
- `analysis/`: economic, environmental, future-pathway, hydrogen, and manufacturing analyses.
- `results/`: final corridor results and complete saved scenario tables.
- `figures/`: paper figure-generation programs and publication figures.
- `examples/G2/`: representative Beijing–Shanghai case inputs and saved outputs.
- `prepare_run.py`, `run_layout.json`: isolated run-tree preparation and input checksums.

## Environment and quick start

The documented environment is Python 3.11.7, Pyomo 6.11.0, and HiGHS 1.16.0 (`highspy`). Install the Python packages listed in `requirements.txt`; a compatible HiGHS executable or Python interface is required for optimization runs.

Prepare an isolated G2 run tree from the repository root:

```sh
python prepare_run.py g2 --profile g2
python runs/g2/examples/G2/run_g2_full_schedule_reproduction.py
python runs/g2/examples/G2/build_g2_deliverables.py
python runs/g2/examples/G2/build_supplement.py
```

The archived G2 reference case has a route length of 1,188.401691 km, five charging events, UEC of 2.525095615 CNY/km, 65.52 MW total rated charging power, and 26.21 MWh total station-side storage. A fresh G2 solution can be compared with these saved outputs.

For the 35-corridor OCP, prepare an isolated run tree with `python prepare_run.py main35 --profile ocp`, then run `runs/main35/py/UECstation/reviewer3_comment1_full35_capacity/run_corrected_ocp.py`. The post-charge capacity bound is active by default. The SOC-threshold baseline and demand-based infrastructure calculations are available in their corresponding model and analysis modules.

## Main results

| Result | Final data | Manuscript finding |
|---|---|---|
| Corridor UEC comparison | `results/economic/comparison.csv` | Mean UEC is 2.930435 CNY/km for the SOC-threshold baseline and 2.648143 CNY/km for OCP; the mean decrease is 9.63%. Cost-competitive corridors increase from 1 to 18 of 35. |
| Economic sensitivities | `results/economic_sensitivity/cases.csv`, `summary.csv` | 315 corridor-scenario evaluations; 33 of 35 corridors are cost-competitive in the favorable scenario. |
| Minimum battery capacity | `results/battery_capacity/minimum.csv` | 35 corridor minima span 655.9–729.0 kWh, with a 710.7 kWh mean. |
| Operational emissions | `results/environmental/harmonized_vehicle_km_emissions.csv`, `harmonized_tonne_km_emissions.csv` | Mean vehicle-km emissions are 0.868473 kg CO₂/km for the baseline and 0.885108 kg CO₂/km for OCP. Both are below the diesel reference on 30/35 corridors; tonne-km counts are 17/35 and 16/35. |
| Future electricity pathways | `results/future/jia_corridors.csv`, `jia_parity.csv`, plus the Li pathway input described in `DATA_SOURCES.md` | The reference pathway reaches 32/35 tonne-km competitive corridors in 2030; each S1–S5 pathway reaches 35/35. All six pathways reach 35/35 for both functional units by 2040. |
| Delivery-window cases | `results/delivery_window/all_results.csv`, `monotonicity.csv` | All 264 cases are retained: 203 optimal, 51 infeasible, and 10 time-limited feasible. The 178 adjacent comparisons with optimal solutions at both endpoints have non-increasing UEC. |
| Environmental sensitivities | `results/environmental_sensitivity/corridors.csv`, `summary.csv` | All 840 corridor-scenario records are retained; the analysis uses fixed spatial charging allocation for post-processing. |
| Hydrogen scenarios | `results/hydrogen/uec_final_result.csv`, `emissions.csv` | Saved mean UEC is approximately 4.316 CNY/km for the grey-hydrogen scenario and 5.497 CNY/km for the green-hydrogen scenario. Supply-path emissions use kg CO₂e/kg H₂. |
| Manufacturing screen | `results/embodied/` | Battery and charging-infrastructure manufacturing are reported as a partial CO₂e screen with the stated service-life and allocation assumptions. |

## Figures and saved-result workflows

Figure programs and their direct data dependencies are listed in `REPRODUCIBILITY.md`. Figures 2b, 4, 5, 8, and D1 use saved result tables and do not invoke an optimizer. To render the final five-series truck-cost comparison from the final economic and hydrogen tables, prepare the `plotcheck` tree and run the staged `revision/goal_17/plot_hydrogen_comparison.py` program. The figure scripts use only repository data when their required inputs are present.

## Data and reuse

All study input tables used by the released workflows are in `data/`. `DATA_SOURCES.md` records sources, units, processing, and the relevant accounting boundaries. The 2023 electricity factors support operational CO₂ calculations; hydrogen supply and manufacturing screens use CO₂e. The infrastructure results are based on demand-driven site sizing from saved vehicle schedules.

The repository includes the laboratory MIT license for research code. Reuse of third-party data remains subject to the source-specific terms documented in `DATA_SOURCES.md`.

## Citation

Please cite the manuscript using its final journal citation when available:

> Heterogeneous corridor conditions shape the viability of long-haul heavy-duty electric trucks. iScience.
