# Heterogeneous corridor conditions shape the viability of long-haul heavy-duty electric trucks

This repository accompanies a study of battery-electric heavy-duty trucks on 35 Chinese highway corridors. It brings together vehicle-operation optimization, demand-based charging-infrastructure sizing, saved study results, supplementary analyses, and figure-generation programs.

## Research workflow

A SOC-threshold charging policy provides the baseline. The OCP module optimizes vehicle charging locations, energy, time, and cost subject to the model's operating constraints. Demand-based infrastructure analysis then sizes charging and storage facilities from vehicle schedules and traffic inputs. Economic, battery-capacity, operational-emissions, future-electricity, delivery-window, manufacturing-screening, and hydrogen-comparison modules use the model outputs or saved study results.

Vehicle-operation optimization and infrastructure sizing are consecutive analysis modules, with vehicle schedules passed to the demand-based facility calculations.

## Repository map

- `data/`: corridor, vehicle, tariff, and scenario inputs
- `data_sources/`: source records, parameter evidence, and accounting-boundary tables
- `models/`: baseline, OCP, infrastructure, battery-capacity, and delivery-window programs
- `analysis/`: economic, environmental, future-pathway, embodied-emissions, and hydrogen analyses
- `results/`: saved corridor results and scenario tables
- `figures/`: paper figure programs and available figure files
- `examples/G2/`: saved single-corridor case and reproduction instructions

## Software and validation

The recorded study environment is Python 3.11.7, Pyomo 6.11.0, and highspy/HiGHS 1.16.0. An isolated Python 3.11.7 environment installed the listed requirements. A separate Pyomo/HiGHS smoke model confirmed solver connectivity.

All 39 Python files passed static syntax checks. The saved-run preparation workflow restored 299 route plans (6,488 data rows), with every restored CSV matching its source columns and values. Five figure programs were run from saved results: Fig. 2b, Fig. 4, Fig. 5, Fig. 8, and Fig. D1. Their outputs and validation records are described in `REPRODUCIBILITY.md`. The G2 runner interface and its route-node and tariff inputs are included; the archived G2 outputs remain the reference results, and a fresh G2 MILP run is not part of this release check.

## Installation and saved-result figures

From the repository root:

```sh
python -m venv .venv
# Activate the environment for your platform.
python -m pip install -r requirements.txt
python prepare_run.py plotcheck --profile saved
```

The preparation command builds an isolated `runs/plotcheck/` tree and restores the archived schedule files. Reproduce the five tested saved-result figures with:

```sh
python runs/plotcheck/py/UECstation/p2b/p2b_compact.py
python runs/plotcheck/revision/goal_20/plot_battery_capacity.py
python runs/plotcheck/revision/goal_24/plot_environmental_performance_analysis_v2.py
python runs/plotcheck/revision/goal_22/plot_delivery_window_analysis.py
python runs/plotcheck/revision/goal_29/figures/plot_environmental_sensitivity_v3.py
```

The figure-to-data map and tested status are in `REPRODUCIBILITY.md`. Saved-result post-processing and figure rendering use the supplied study tables; optimization workflows use the exact route and tariff inputs included in `data/local/`.

## G2 representative case

The archived Appendix C case records a distance of 1,188.401691 km, five charging events, UEC of 2.525095615 CNY/km, 65.52 MW of rated charging power, and 26.21 MWh of storage capacity. These are saved reference outputs. The exact G2 route file and provincial tariff table are supplied at `data/local/routes/g2京沪高速.csv` and `data/local/prices.csv`. The model command uses `--capacity-constraint`; see `examples/G2/README.md` for the run instructions and input provenance.

## Results and interpretation

The saved corridor comparison reports mean UEC of 2.930435 CNY/km for the baseline and 2.648143 CNY/km with OCP; corridors below the HDDT cost benchmark increase from 1 to 18. The delivery-window dataset retains all 264 cases (203 optimal, 51 infeasible, and 10 time-limited feasible). Goal 29 contains 840 corridor-scenario records.

Operational vehicle emissions are reported as CO2 using the study's Scope B accounting boundary. Goal 30 reports a partial manufacturing screen in CO2e. Goal 31 presents historical hydrogen scenarios; its parameter evidence and fuel-cost accounting boundary are documented in `DATA_SOURCES.md`.

## Data access, license, and citation

`DATA_SOURCES.md` describes units, source publications, processing, and access requirements. The release includes the study route-node files, provincial tariffs, verified 2023 electricity factors, and the source and derived inputs used for future electricity pathways. The existing MIT license applies to the released research code; third-party data are identified with their source and applicable terms in `DATA_SOURCES.md`.

Cite the full paper title above. Add the final author list, journal citation, and DOI when available.
