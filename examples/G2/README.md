# G2 Beijing–Shanghai representative case

## Reference results

The Appendix C G2 case records a route length of 1,188.401691 km, five charging events, UEC of 2.525095615 CNY/km, a 3.964081711 CNY/km optimization objective including time and stop terms, 65.52 MW of total rated charging power, and 26.21 MWh of station-side storage for the reference planning year. Facility investment is evaluated separately from vehicle UEC.

## Run the case

The route-node file and province-hour tariffs are included at:

- [data/local/routes/g2京沪高速.csv](../../data/local/routes/g2%E4%BA%AC%E6%B2%AA%E9%AB%98%E9%80%9F.csv)
- [data/local/prices.csv](../../data/local/prices.csv)

Prepare an isolated run directory and execute the vehicle and facility workflow from the repository root:

~~~sh
python prepare_run.py g2 --profile g2
python runs/g2/examples/G2/run_g2_full_schedule_reproduction.py
python runs/g2/examples/G2/build_g2_deliverables.py
python runs/g2/examples/G2/build_supplement.py
~~~

The OCP runner applies the post-charge capacity bound SOC[i] + q[i] <= Cap. Capacity, station-power, and storage calculations use the resulting vehicle schedule as input, keeping vehicle operation and infrastructure sizing as sequential stages. The saved schedule and facility outputs provide reference values for comparison with a fresh run.
