# G2 Beijing-Shanghai corridor

## Archived case

The saved Appendix C case files include `inputs.csv`, `schedule.csv`, `cost_solver.csv`, `facility.csv`, the runtime record, and the HiGHS option snapshot. Reference outputs are 1,188.401691 km, five charging events, UEC of 2.525095615 CNY/km, an optimization objective of 3.964081711 CNY/km including time and stop terms, 65.52 MW total rated charging power, and 26.21 MWh total storage capacity for 2025. Facility CAPEX is calculated separately from vehicle UEC.

## Fresh case run

The runner is the instrumented single-route version of the capacity-corrected OCP. The isolated dependency environment and runner command-line interface have been checked. The exact study route and tariff inputs are included at:

- `data/local/routes/g2京沪高速.csv`
- `data/local/prices.csv`

The combined G2 tariff worksheet is included for reference. The runtime reads the saved 35-route reference and traffic table for downstream deliverables. The facility investment calculator evaluates all 35 routes; select G2 with capture multiplier 1 and grid multiplier 1 when inspecting the matching investment record. The archived outputs are documented reference values; the release check did not run a fresh G2 MILP.

Run from the repository root:

```sh
python prepare_run.py g2 --profile g2
python runs/g2/revision/goal_13/run_g2_full_schedule_reproduction.py --capacity-constraint
python runs/g2/revision/goal_13/build_goal13_deliverables.py
python runs/g2/revision/goal_13/supplement_01/build_supplement.py
```

Check for an optimal model status and the generated `all_nodes_g2京沪高速.csv` and `uec_final_result.csv` in `runs/g2/revision/goal_13/results/g2_reproduction/`. The exporter writes C1 schedule and cost tables to the run's `revision/goal_13/results/`. The final command sizes C2 facilities from that schedule and writes to `supplement_01/`.
