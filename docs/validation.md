# Release validation

Checked locally on an Apple silicon Mac. These are regression checks for the included software and archives. Physical accuracy requires independent validation.

| Check | Observed result |
| --- | --- |
| Open-21 archive | 21 models, 63 layouts, 3,598 traces. Maximum absolute difference between spline predictions and archived values was 5.0 × 10⁻⁸ in the corresponding channel units. |
| Open-21 static forward models | 252 combinations of 21 models, six diagnostics and two profile modes produced finite arrays. |
| T1 virtual devices | 2,796 archived traces, 930 generated traces, layout replay, sensor edits, bounds and 60 static combinations passed. |
| Unified Bayesian inversion (6.0) | `InversionRegression`: 21 Open-21 models 6-diagnostic joint inversion with 2 nuisance calibration parameters (`min infoGain = 58.5 bits`, `max |z| = 2.07`, with smooth-diagnostic warmup fallback against ECE X-mode cutoff ridges); T1P_037 & T1P_081 joint inversion; `invertMagGP` on 6 devices; `invertTomo` `Ip` recovery within 5% on all tested devices; `invertOptimal` diminishing marginal information gain across 8 greedy sites. |
| Node.js diagnostic suite | All 10 scripts (`ece`, `neutron`, `radiative`, `spectra`, `inference`, `integration`, `experiments`, `replay`, `report`, `scan`) passed. |
| Bayesian toolkit | 86 tests passed. |
| D6 joint experiment | Three tests passed, checking operators, conditional inference and holdout accounting. |

Run the commands in the [project README](../README.md) to repeat these checks. The following dependency-free Node.js checks run from the repository root.

```sh
cd fusion-diagnostics
for test in ece neutron radiative spectra inference integration experiments replay report scan
do
  node "tests/$test.cjs" || exit 1
done
```

## Interpreting the D6 comparison

The [summary](../experiments/Greatsage-D6-joint/results/summary.csv) compares prediction from one sensor type to prediction using both types. With equal weight per directed layout pair, mean absolute error fell by 37.7% for flux loops and rose by 17.5% for magnetic probes. Giving each held-out channel instance equal weight instead yields reductions of 37.6% and 10.9%. One comparison on T1P_081 has only one eligible probe. Inspect the [per-channel results](../experiments/Greatsage-D6-joint/results/channels.csv) before using the aggregate metrics.

The earlier T1 data export contains finite-iteration and fallback frames. Read [the archive notes](../data/t1/README.md) before using these data as reference values. The separate static equilibria do not certify convergence of every frame.
