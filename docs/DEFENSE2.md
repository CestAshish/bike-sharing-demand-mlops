# Defense 2 walkthrough

A 10-minute demo of the ML lifecycle and monitoring, plus the preparation
it needs. Defense 1 features (Streamlit, API, ingestion, prediction DAG,
Data Docs, Teams alerts) must keep working throughout.

## Before the day

1. **Teams.** In each channel (`Data Quality Alerts`, `ML Alerts`) create the
   workflow "Post to a channel when a webhook request is received" and put
   the URLs in `.env` as `TEAMS_WEBHOOK_URL` and `ML_ALERT_WEBHOOK_URL`.
   Send one test card to each channel and check that it arrives.
2. **History.** Dashboards with too little data count as not done. Run the
   stack for several multi-hour sessions on different days in the weeks
   before the defense and let the real pipeline produce the history:

   ```bash
   python -m scripts.stage_raw_data --files 120 --every 60 --error-rate 0.3
   ```

   Include at least one drift episode (summer rows only), so that PSI goes
   red, the drift alert fires and a retrained model is promoted:

   ```bash
   python -m scripts.stage_raw_data --files 40 --every 60 --months 6,7,8
   ```

   Keep the Docker volumes (`postgres_data`, `mlflow_data`, `grafana_data`).
   Never run `docker compose down -v` on the demo laptop.
3. **Release.** Merge `develop` into `main` through a pull request; the
   release workflow publishes `v1.1.0`. `v1.0.0` marks Defense 1.
4. **Two laptops.** Both with the stack built, the same `.env` and some
   history.
5. **After every rehearsal.** Run `python -m scripts.prepare_defense_demo` to
   get a new set of demo files. A rehearsed set no longer works: its rows are
   not new for training, and the prediction DAG skips its files. The reserve
   holds six sets, and history staging never touches them.
6. **Just before the demo.** Empty `data/good_data` and `data/bad_data` (the
   database history stays), keep the five files in `demo_data/defense1`
   outside `data/raw_data`, and set `MIN_NEW_TRAINING_ROWS=20` in `.env` so
   training triggers after two clean files (`docker compose up -d` to apply).
7. **Slides.** Slide 1: anything not working. Slide 2: who did what for
   Defense 2.

## Demo script (about 10 minutes)

| Step | Do | Show |
| --- | --- | --- |
| 1 | `docker compose ps` | every service up; `db-migrate` and `model-bootstrap` exited 0 |
| 2 | Copy `01_all_invalid.csv` to `data/raw_data` | Teams Data Quality card with the "Open Data Docs report" button; the report on nginx (port 8081); the file in `bad_data` |
| 3 | Copy `05_mixed.csv` | 7 good / 3 bad split; a medium criticality card |
| 4 | Copy the three clean files; wait for the prediction DAG | Streamlit Past Predictions with the `model_version` column |
| 5 | Trigger `bike_model_training` in Airflow | the MLflow run with metrics and the `promotion_decision` tag; `@champion` moved in the registry; http://127.0.0.1:8000/model-status shows the new version; files in `data/archived_data/vN` |
| 6 | Grafana, both dashboards | trends over the last hours, threshold colours, the promotion annotation, one fired alert in each Teams channel |
| 7 | GitHub, Releases | `v1.1.0` created by the release workflow |

If the candidate is rejected in step 5, that is a demo too: show the ML
Alerts card with the reason and the rejected row in the "Training runs"
table.

## Questions to be ready for

- **Where does the test set come from?** A fixed chronological slice
  (Aug-Dec 2012) that is never ingested. The candidate and the champion are
  scored on the same rows, so the comparison is fair.
- **What is the drift baseline?** The `training_stats` row of the model
  version that made each prediction; only promoted rows count. Rejected or
  pending candidates never become a baseline.
- **Why PSI?** It is the usual score for a shift in a distribution: below
  0.1 stable, 0.1-0.25 moderate, above 0.25 significant. Bins are fixed
  (10 on 0-1), so serving and training use the same buckets.
- **What happens if MLflow is down during a reload?** The API loads the new
  model before swapping, so the old one keeps serving and `/reload-model`
  answers 503. The DAG task fails visibly and can be retried.
- **What if promotion succeeds in MLflow but the database update fails?**
  The alias is moved back, so MLflow and the baseline always agree.
- **Why not retrain on every run?** `load_data` needs
  `MIN_NEW_TRAINING_ROWS` new labelled rows, and rows used by a rejected run
  do not count again, so a bad batch does not trigger endless retraining.
- **Bonus.** With `RETRAIN_REQUIRE_DRIFT=true`, training also requires the
  temp PSI over the last hour to be at least `DRIFT_PSI_THRESHOLD`: drift and
  enough data, both required.
- **How does the schema evolve?** Alembic revisions in
  `app/database/migrations/versions`, applied by the `db-migrate` service
  before anything else starts.
- **Why can Grafana not change data?** It logs in as `grafana_reader`, which
  can only `SELECT` from the `v_*` views.
