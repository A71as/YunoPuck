# YunoPuck metrics

Generated 2026-12-03T22:49:10+00:00 by `python -m yunopuck.metrics` from the warehouse, data-quality results,
model artifacts and the test run. Nothing here is estimated; missing numbers say so.

## Data

- Games in the warehouse: 24,880 across 21 seasons
- Unblocked shot attempts (xG features): 1,696,129

| Season | Games | Shot attempts |
|---|---|---|
| 20052006 | 1230 | 52 |
| 20062007 | 1230 | 46 |
| 20072008 | 1230 | 65 |
| 20082009 | 1230 | 56 |
| 20092010 | 1230 | 102851 |
| 20102011 | 1230 | 103672 |
| 20112012 | 1230 | 101662 |
| 20122013 | 720 | 58420 |
| 20132014 | 1230 | 102759 |
| 20142015 | 1230 | 102154 |
| 20152016 | 1230 | 101684 |
| 20162017 | 1230 | 103370 |
| 20172018 | 1271 | 112283 |
| 20182019 | 1271 | 110227 |
| 20192020 | 1082 | 93140 |
| 20212022 | 1312 | 113290 |
| 20222023 | 1312 | 114088 |
| 20232024 | 1312 | 114839 |
| 20242025 | 1312 | 112237 |
| 20252026 | 1312 | 112091 |
| 20262027 | 446 | 37143 |

## Data quality (latest run)

| Check | Status | Observed | Threshold |
|---|---|---|---|
| duplicate_games | pass | 0.0 | 0 |
| games_without_plays | pass | 0.0 | 0 |
| raw_freshness | pass | 0.0 | warn>36h fail>96h |
| schema_new_keys | pass | 0.0 | 0 |
| schema_required_keys | pass | 0.0 | 0 |
| shot_missing_coordinates | pass | 0.0001 | warn>2% fail>10% |

## Models (held-out season)

### winprob: train 20092010, 20102011, 20112012, 20122013, 20132014, 20142015, 20152016, 20162017, 20172018, 20182019, 20192020, 20212022, 20222023, 20232024, 20242025 → test 20252026
- model_type: logistic
- selected_by: season-forward validation log loss (3 folds)
- n_train: 18,202
- n_test: 1,312
- log_loss: 0.688
- baseline_home_log_loss: 0.693
- baseline_heuristic_log_loss: 0.699
- brier: 0.247
- auc: 0.564
- accuracy: 0.538
- baseline_heuristic_accuracy: 0.529

### xg: train 20222023, 20232024, 20242025 → test 20252026
- model_type: xgb_d3_lr0.05_n600
- train_window: 3
- selected_by: season-forward validation log loss (3 folds)
- n_train: 338,714
- n_test: 111,099
- log_loss: 0.218
- baseline_log_loss: 0.249
- brier: 0.059
- auc: 0.766
- goals_total: 7,578
- xg_total: 7,903.611

## Tests

- Passing tests: 529 (plus 1 skipped), `pytest` on 2026-12-04
