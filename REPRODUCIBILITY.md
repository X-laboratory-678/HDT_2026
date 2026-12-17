# Reproducibility guide

## Verified runtime and workflows

The documented runtime is Python 3.11.7, Pyomo 6.11.0, and HiGHS 1.16.0 through highspy, with the scientific packages listed in [requirements.txt](requirements.txt). Environment checks verified package imports and a Pyomo-to-HiGHS linear solver smoke test. The run-preparation workflow restored 299 route-plan CSVs (6,488 rows) with their original columns and values intact.

Saved-result rendering was tested for Figs. 2b, 4, 5, 8, 9, and D1. These figure workflows use their corresponding saved analysis tables. The solver smoke test validates the solver interface; the G2 commands below describe the representative model run and its saved reference outputs.

## Figures and tables

| Paper item | Program and principal inputs | Repository output or resource |
|---|---|---|
| Fig. 1 | Processed corridor route nodes and province assignments are in [data/local/routes/](data/local/routes/). | The final Fig. 1 PDF and GIS project/map layers are not part of this repository; the processed route-node tables are available for corridor analysis. |
| Fig. 2a | [figures/plot_fig2a.py](figures/plot_fig2a.py); [results/infrastructure/planning_years.csv](results/infrastructure/planning_years.csv) | Infrastructure planning data and plotting program; the generated figure is written in the prepared run tree. |
| Fig. 2b | [figures/plot_fig2b.py](figures/plot_fig2b.py); [results/economic/comparison.csv](results/economic/comparison.csv); [data/parameters/diesel_benchmark.csv](data/parameters/diesel_benchmark.csv) | [figures/fig2b.pdf](figures/fig2b.pdf); final baseline, OCP, and diesel UEC comparison. |
| Fig. 3 | [figures/plot_fig3.py](figures/plot_fig3.py); [results/economic_sensitivity/cases.csv](results/economic_sensitivity/cases.csv); [results/economic_sensitivity/summary.csv](results/economic_sensitivity/summary.csv); [results/economic_sensitivity/corridor_robustness_classification.csv](results/economic_sensitivity/corridor_robustness_classification.csv); [results/economic_sensitivity/vehicle_corridor_sensitivity_deepdive.csv](results/economic_sensitivity/vehicle_corridor_sensitivity_deepdive.csv); [results/economic_sensitivity/vehicle_strict_tolerance_near_parity_checks.csv](results/economic_sensitivity/vehicle_strict_tolerance_near_parity_checks.csv); [results/infrastructure/sensitivity.csv](results/infrastructure/sensitivity.csv) | [figures/fig3.pdf](figures/fig3.pdf); vehicle-cost, corridor-robustness, and infrastructure-sensitivity panels. |
| Fig. 4; Table 1 | [figures/plot_battery_capacity.py](figures/plot_battery_capacity.py); [results/battery_capacity/](results/battery_capacity/) | [figures/fig4.pdf](figures/fig4.pdf); minimum-capacity and battery-pack comparison results. |
| Fig. 5 | [figures/plot_fig5.py](figures/plot_fig5.py); [results/environmental/panels/](results/environmental/panels/) | [figures/fig5.pdf](figures/fig5.pdf); operational-emissions and cost-emissions panels. |
| Fig. 6a | [figures/plot_fig5.py](figures/plot_fig5.py); [results/environmental/panels/panel_a_vehicle_km_data.csv](results/environmental/panels/panel_a_vehicle_km_data.csv) | [figures/fig6a.pdf](figures/fig6a.pdf); corridor vehicle-km emissions. |
| Fig. 6b–c | [figures/plot_fig6.py](figures/plot_fig6.py); [results/future/jia_corridors.csv](results/future/jia_corridors.csv); [results/future/jia_pathway_summary.csv](results/future/jia_pathway_summary.csv); [data/local/pathways/corridor_future_emissions.csv](data/local/pathways/corridor_future_emissions.csv); [data/local/pathways/jia_li_combined_scenario_summary.csv](data/local/pathways/jia_li_combined_scenario_summary.csv); [results/environmental/harmonized_tonne_km_emissions.csv](results/environmental/harmonized_tonne_km_emissions.csv); [data/local/supplement/p3c.csv](data/local/supplement/p3c.csv) | [figures/fig6b.pdf](figures/fig6b.pdf) and [figures/fig6c.pdf](figures/fig6c.pdf); selected-corridor and pathway comparisons. |
| Fig. 7 | [figures/plot_fig7.py](figures/plot_fig7.py); [data/local/pathways/p3d_plot_data.csv](data/local/pathways/p3d_plot_data.csv), the saved 200-row plotting table | [figures/decarbonization_sensitivity_final.pdf](figures/decarbonization_sensitivity_final.pdf); reference and S1–S5 pathway sensitivity and competitiveness. |
| Fig. 8 | [figures/plot_fig8.py](figures/plot_fig8.py); [results/delivery_window/fig8_data.csv](results/delivery_window/fig8_data.csv); [results/delivery_window/all_results.csv](results/delivery_window/all_results.csv); [results/delivery_window/thresholds.csv](results/delivery_window/thresholds.csv); [results/delivery_window/cost_advantage.csv](results/delivery_window/cost_advantage.csv) | [figures/fig8.pdf](figures/fig8.pdf); delivery-window and charging-technology comparison. |
| Fig. 9 | [figures/plot_fig9.py](figures/plot_fig9.py); [results/economic/comparison.csv](results/economic/comparison.csv); [results/hydrogen/uec_final_result.csv](results/hydrogen/uec_final_result.csv) | [figures/fig9.pdf](figures/fig9.pdf); five-scenario corridor cost comparison. |
| Fig. D1 | [figures/plot_figD1.py](figures/plot_figD1.py); [results/environmental_sensitivity/corridors.csv](results/environmental_sensitivity/corridors.csv); [results/environmental_sensitivity/summary.csv](results/environmental_sensitivity/summary.csv); [results/environmental_sensitivity/baseline_verification.csv](results/environmental_sensitivity/baseline_verification.csv) | [figures/figD1.pdf](figures/figD1.pdf); 840 fixed-allocation environmental sensitivity evaluations. |
| Table A1 | [data/parameters/truck.json](data/parameters/truck.json), [data/corridors/traffic_params.csv](data/corridors/traffic_params.csv), and [models/infrastructure/](models/infrastructure/) | Vehicle and infrastructure parameters are compiled from the model settings and manuscript assumptions. |
| Table 2 | [results/environmental/G22/](results/environmental/G22/) and [results/environmental/corridor_province_grid_emissions.csv](results/environmental/corridor_province_grid_emissions.csv) | G22 fixed-network and flexible-siting schedules and provincial emissions underpin the manually assembled comparison. |
| Tables C1–C2 | [examples/G2/inputs.csv](examples/G2/inputs.csv); [examples/G2/schedule.csv](examples/G2/schedule.csv); [examples/G2/cost_solver.csv](examples/G2/cost_solver.csv); [examples/G2/facility.csv](examples/G2/facility.csv); [G2 runner](examples/G2/run_g2_full_schedule_reproduction.py) and [deliverable builder](examples/G2/build_g2_deliverables.py) | [examples/G2/](examples/G2/) provides the representative vehicle schedule, cost, and infrastructure inputs and outputs. |
| Table A2 | HDDT corridor UEC benchmark: [data/parameters/diesel_benchmark.csv](data/parameters/diesel_benchmark.csv). Battery-electric UEC and components: [results/economic/comparison.csv](results/economic/comparison.csv), [results/baseline/results.csv](results/baseline/results.csv), and [results/ocp/uec_final_result.csv](results/ocp/uec_final_result.csv). Hydrogen UEC and components: [results/hydrogen/uec_final_result.csv](results/hydrogen/uec_final_result.csv), [data/parameters/truck_h2_both.json](data/parameters/truck_h2_both.json), and [analysis/hydrogen_comparison/h2.py](analysis/hydrogen_comparison/h2.py). | The manuscript table is manually compiled from the saved model inputs and outputs; the repository has no separate Table A2 generator. The diesel benchmark file supplies corridor UEC values; the manuscript table reports its fuel-price and consumption assumptions. Mean UEC values are 2.615 CNY/km for HDDT, 2.648 for HBET OCP, 4.316 for grey-hydrogen HFCT, and 5.497 for green-hydrogen HFCT. |
| Table D1 | [analysis/embodied_emissions/screening.py](analysis/embodied_emissions/screening.py); [results/embodied/table_D1.csv](results/embodied/table_D1.csv); [results/embodied/embodied_emission_parameters.csv](results/embodied/embodied_emission_parameters.csv); [results/embodied/infrastructure_corridor_emissions.csv](results/embodied/infrastructure_corridor_emissions.csv) | Manufacturing-screen factors, allocation inputs, and summary results. |

The Fig. 6 and Fig. 7 scripts read the prepared run-tree destinations recorded in [run_layout.json](run_layout.json). The Fig. 7 runner reads the 200-row p3d_plot_data.csv table after staging. The principal processed tables are [results/future/jia_corridors.csv](results/future/jia_corridors.csv), [data/local/pathways/corridor_future_emissions.csv](data/local/pathways/corridor_future_emissions.csv), [results/environmental/harmonized_tonne_km_emissions.csv](results/environmental/harmonized_tonne_km_emissions.csv), and [data/local/supplement/p3c.csv](data/local/supplement/p3c.csv); the staging map also includes [results/future/jia_pathway_summary.csv](results/future/jia_pathway_summary.csv) and [data/local/pathways/jia_li_combined_scenario_summary.csv](data/local/pathways/jia_li_combined_scenario_summary.csv).

## G2 representative case

The G2 Beijing–Shanghai reference case records 1,188.401691 km, five charging events, UEC of 2.525095615 CNY/km, a 3.964081711 CNY/km optimization objective including time and stop terms, 65.52 MW of rated charging power, and 26.21 MWh of station-side storage for the reference planning year. The objective value and UEC are distinct quantities. Route nodes and province-hour tariffs are supplied in [data/local/routes/g2京沪高速.csv](data/local/routes/g2%E4%BA%AC%E6%B2%AA%E9%AB%98%E9%80%9F.csv) and [data/local/prices.csv](data/local/prices.csv).

From the repository root:

~~~sh
python prepare_run.py g2 --profile g2
python runs/g2/examples/G2/run_g2_full_schedule_reproduction.py
python runs/g2/examples/G2/build_g2_deliverables.py
python runs/g2/examples/G2/build_supplement.py
~~~

The commands use the included G2 inputs and the OCP post-charge capacity bound SOC[i] + q[i] <= Cap. The saved schedule and facility outputs provide reference values for the case.

## Saved-result figures

Prepare a saved-result figure run tree from the repository root:

~~~sh
python prepare_run.py plotcheck --profile saved
~~~

For Fig. 7, the staged runner is: `python runs/plotcheck/revision/goal_28/decarbonization_sensitivity_final.py`. The mapping from repository sources to staged paths is recorded in run_layout.json.

The verified saved-result figure programs include Figs. 2b, 4, 5, 8, 9, and D1. Their staged inputs are listed in [run_layout.json](run_layout.json); generated files are written to the isolated run tree.

## Main optimization workflow

Prepare the 35-corridor route, tariff, model, and result layout:

~~~sh
python prepare_run.py main35 --profile ocp
~~~

Then run runs/main35/py/UECstation/reviewer3_comment1_full35_capacity/run_corrected_ocp.py. The OCP applies the final post-charge capacity bound by default. The SOC-threshold baseline and demand-driven infrastructure sizing are separate modules; the latter uses saved vehicle schedules and corridor service demand.

## Result definitions

The delivery-window analysis covers 264 cases: 203 optimal, 51 infeasible, and 10 time-limited feasible. Of 240 adjacent grace-period transitions, 178 have optimal solutions at both endpoints; UEC is non-increasing across those 178 comparisons. Environmental sensitivity comprises 840 corridor-scenario evaluations and applies fixed spatial charging allocation to saved vehicle outputs.

Vehicle-use and diesel-combustion emissions are reported as operational CO₂. Hydrogen supply and manufacturing emissions use CO₂e. Functional units, source definitions, and boundaries are documented in [DATA_SOURCES.md](DATA_SOURCES.md) and the corresponding result tables.
