# Reproducibility guide

## Environment and package verification

The isolated environment used Python 3.11.7, Pyomo 6.11.0, highspy/HiGHS 1.16.0, NumPy 2.4.6, pandas 3.1.1, Matplotlib 3.11.2, PyMuPDF 2.2, Pillow 13.0.0, and openpyxl 3.1.5. A Pyomo linear smoke model returned an optimal solution through HiGHS. All 39 Python files passed static syntax checks.

The saved-run preparation workflow restored 299 route plans (6,488 rows). Every restored CSV matched its archived source columns and values. The five figure programs below ran from saved results. Outputs were written in the isolated `runs/<run-name>/` tree during the package checks.

## Figure and table reproduction map

| Paper item | Program and principal inputs | Verification status |
|---|---|---|
| Fig. 1 | GIS project and map layers | Separate GIS project and map-layer materials are required for regeneration. |
| Fig. 2a | `figures/plot_fig2a.py`; `results/infrastructure/planning_years.csv` | Inputs and program are included; GIS rendering is a separate workflow. |
| Fig. 2b | `figures/plot_fig2b.py`; diesel benchmark and `results/economic/comparison.csv` | Reproduced from saved results. Mean UEC and corridor counts match the saved table. |
| Fig. 3 | `figures/plot_fig3.py`; economic-sensitivity and infrastructure tables | The 315-case results are included; the program passed static syntax validation, and the package runtime examples focus on the five figures listed below. |
| Fig. 4 | `figures/plot_battery_capacity.py`; battery-capacity results | Reproduced from saved tables; saved-result validation passed. |
| Fig. 5 | `figures/plot_fig5.py`; saved environmental panels | Reproduced from saved data; the PDF is vector and the PNG is 600 dpi. Arial semibold rendered at weight 700 in the test environment. |
| Fig. 6a | `create_vehicle_km_figure` in `figures/plot_fig5.py` | Function and saved inputs are included; the package runtime test covered Fig. 5. |
| Fig. 6b-c | `figures/plot_fig6.py`; Jia pathway results, p3b/p3c tables, and tonne-km data | Source and mapping inputs are supplied as documented in `DATA_SOURCES.md`; regeneration uses the saved pathway tables. |
| Fig. 7 | `figures/plot_fig7.py`; `p3d_plot_data.csv` and pathway results | The study's 200-row plot table and pathway source and mapping inputs are supplied under `data/local/`; the archived PDF is included as a reference. |
| Fig. 8 | `figures/plot_fig8.py`; delivery results and validation data | Reproduced from saved results. All 264 case states are retained; plotted UEC matches saved solver values. |
| Fig. 9 | `figures/plot_fig9.py`; hydrogen and economic results | The program and saved scenario data are included; the package runtime subset covered other figures. Parameter evidence and boundaries are documented in `DATA_SOURCES.md`. |
| Fig. D1 | `figures/plot_figD1.py`; 840-row sensitivity table, summaries, and baseline | Reproduced from saved results; no optimization was needed for this post-processing figure. |
| Table C1-C2 | `examples/G2/` plus the G2 model and facility calculation | Archived case files and run instructions are included; a fresh solution uses the external inputs described below. |
| Table D1 | Goal 30 screening program and `results/embodied/` tables | Saved screening outputs and parameter boundary notes accompany the analysis. |

## Saved-result figure commands

Create an isolated run directory and restore schedule files:

```sh
python prepare_run.py plotcheck --profile saved
```

Run the tested plots from the repository root:

```sh
python runs/plotcheck/py/UECstation/p2b/p2b_compact.py
python runs/plotcheck/revision/goal_20/plot_battery_capacity.py
python runs/plotcheck/revision/goal_24/plot_environmental_performance_analysis_v2.py
python runs/plotcheck/revision/goal_22/plot_delivery_window_analysis.py
python runs/plotcheck/revision/goal_29/figures/plot_environmental_sensitivity_v3.py
```

These programs read saved tables and write figures to the isolated run tree. Fig. 4 validation covers 35 corridors; Fig. 8 retains all 264 delivery cases; Fig. D1 processes 840 corridor-scenario records. Fig. 2b, 4, 5, 8, and D1 were the tested subset in the package verification record.

## G2 representative case

The archived G2 case records 1,188.401691 km, five charging events, UEC of 2.525095615 CNY/km, a solver objective of 3.964081711 CNY/km including time and stop terms, 65.52 MW of charging power, and 26.21 MWh of storage for 2025. The exact route-node and province-hour tariff inputs are supplied at `data/local/routes/g2京沪高速.csv` and `data/local/prices.csv`. The runner's command-line interface was checked; these release checks did not run a fresh G2 MILP. Use the capacity-corrected OCP runner with `--capacity-constraint`. Full instructions are in `examples/G2/README.md`.

## Full 35-corridor optimization

The source module is `models/ocp/run_corrected_ocp.py`. The exact 35 route-node files and provincial tariff table described in `DATA_SOURCES.md` are supplied. Prepare its isolated run tree with the `ocp` profile:

```sh
python prepare_run.py main35 --profile ocp
```

The prepared tree contains the capacity-corrected OCP runner. Launch `run_corrected_ocp.py` there with `--capacity-constraint`; the terminal-matched baseline and downstream infrastructure sizing use their corresponding prepared modules. This workflow depends on the complete authorized route and tariff inputs.

## Saved results and accounting scope

The final delivery-window dataset contains 264 outcomes: 203 optimal, 51 infeasible, and 10 time-limited feasible cases. Goal 29 contains 840 sensitivity scenarios, 24 summaries, and 70 baseline-verification records. Its energy and load scenarios are post-processing evaluations based on saved vehicle results and fixed spatial charging allocation. Package runtime verification exercised saved-result figure generation. Research optimization workflows use the exact inputs described above and are listed separately.

Operational emissions use Scope B CO2, including en-route electricity and the net initial battery energy assigned to the origin grid. Goal 30 reports a manufacturing-emissions screen in CO2e. Goal 31 preserves the recorded hydrogen comparison scenarios and their documented evidence and fuel-cost boundaries. These accounting scopes are described in `DATA_SOURCES.md`.
