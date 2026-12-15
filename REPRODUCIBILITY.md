# Reproducibility guide

## Environment

The documented runtime is Python 3.11.7, Pyomo 6.11.0, and HiGHS 1.16.0 through `highspy`, with the scientific packages listed in `requirements.txt`. The isolated package check confirmed imports and a Pyomo-to-HiGHS linear smoke solve. The saved-run preparation restored 299 route-plan CSVs (6,488 rows) with archived columns and values intact.

## Main figures and tables

| Paper item | Program and direct saved inputs | Output or result record |
|---|---|---|
| Fig. 1 | GIS project and map layers | Map figure and GIS project materials. |
| Fig. 2a | `figures/plot_fig2a.py`; `results/infrastructure/planning_years.csv` | Infrastructure planning figure. |
| Fig. 2b | `figures/plot_fig2b.py`; `results/economic/comparison.csv`; `data/parameters/diesel_benchmark.csv` | Final baseline, OCP, and diesel UEC comparison. |
| Fig. 3 | `figures/plot_fig3.py`; 315-case and corridor sensitivity tables, including the six-row near-parity check, and infrastructure sensitivity tables | Vehicle-cost, corridor robustness, and infrastructure sensitivity panels. |
| Fig. 4; Table 1 | `figures/plot_battery_capacity.py`; `results/battery_capacity/` | Final minimum-capacity and pack comparison results. |
| Fig. 5 | `figures/plot_fig5.py`; `results/environmental/panels/` | Saved operational-emissions panels. |
| Fig. 6a | `figures/plot_fig5.py`; `results/environmental/panels/panel_a_vehicle_km_data.csv` | Final corridor vehicle-km emissions. |
| Fig. 6b–c | `figures/plot_fig6.py`; `results/future/jia_corridors.csv`, `results/environmental/harmonized_tonne_km_emissions.csv`, and route-order input | Selected corridor emissions and pathway comparison. |
| Fig. 7 | `figures/plot_fig7.py`; Jia pathway corridor table, `data/local/pathways/corridor_future_emissions.csv`, `results/environmental/harmonized_tonne_km_emissions.csv`, and `data/local/supplement/p3c.csv` | Six-pathway sensitivity and competitiveness figure. `p3d_plot_data.csv` is a saved derived table, not the script's sole source input. |
| Fig. 8 | `figures/plot_fig8.py`; `results/delivery_window/` | All 264 final delivery-window cases. |
| Fig. 9 | `figures/plot_fig9.py`; `results/economic/comparison.csv` and `results/hydrogen/uec_final_result.csv` | Five-scenario corridor cost comparison. |
| Fig. D1 | `figures/plot_figD1.py`; `results/environmental_sensitivity/corridors.csv`, `summary.csv`, and baseline verification | 840 fixed-allocation environmental sensitivity records. |
| Tables C1–C2 | `examples/G2/`, the G2 runner, and infrastructure deliverable builders | Archived G2 schedule and infrastructure case. |
| Table A2 | `results/hydrogen/` and `data/parameters/truck_h2_both.json` | Hydrogen scenario costs and CO₂e supply emissions. |
| Table D1 | `analysis/embodied_emissions/screening.py`; `results/embodied/` | Manufacturing-screen results and allocation inputs. |

The direct inputs used for pathway figures are staged by `prepare_run.py` according to `run_layout.json`; the file records the mapping and integrity hashes.

## G2 representative case

The archived case records 1,188.401691 km, five charging events, UEC of 2.525095615 CNY/km, a 3.964081711 CNY/km optimization objective including time and stop terms, 65.52 MW of rated charging power, and 26.21 MWh of storage. Route nodes and provincial tariffs are supplied in `data/local/routes/g2京沪高速.csv` and `data/local/prices.csv`.

From the repository root:

```sh
python prepare_run.py g2 --profile g2
python runs/g2/examples/G2/run_g2_full_schedule_reproduction.py
python runs/g2/examples/G2/build_g2_deliverables.py
python runs/g2/examples/G2/build_supplement.py
```

The archived result files provide the reference for comparing a fresh run. The vehicle OCP applies `SOC[i] + q[i] <= Cap` by default.

## Saved-result figures

Create an isolated figure run tree with:

```sh
python prepare_run.py plotcheck --profile saved
```

The saved-result scripts for Figs. 2b, 4, 5, 8, and D1 read staged copies of the final result files and write outputs inside the run tree. The figure programs do not invoke the vehicle MILP when run in this profile.

## Main optimization workflow

Prepare the 35-corridor route, tariff, model, and saved-result layout with:

```sh
python prepare_run.py main35 --profile ocp
```

Then run `runs/main35/py/UECstation/reviewer3_comment1_full35_capacity/run_corrected_ocp.py`. The OCP uses the final post-charge capacity bound by default. The SOC-threshold baseline and infrastructure sizing workflows are separate modules; infrastructure configuration uses saved vehicle schedules and corridor service demand.

## Result completeness and interpretation

The delivery-window table contains 264 records: 203 optimal, 51 infeasible, and 10 time-limited feasible. Of 240 adjacent transitions, 178 have certified optimal solutions at both endpoints; those 178 comparisons have non-increasing UEC. The environmental sensitivity table contains all 840 corridor-scenario records and evaluates saved vehicle outputs using fixed spatial charging allocation.

Operational emissions are reported as CO₂. En-route charging emissions use route charging electricity; total operational emissions also account for net initial battery energy at the origin grid. Hydrogen supply and manufacturing screens use CO₂e. Their functional units and boundary descriptions are in `DATA_SOURCES.md` and the associated result tables.
