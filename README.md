# Hourly Bike Sharing Demand Prediction

An end-to-end ML system for the EPITA Data Science in Production project. It
predicts hourly bike-rental demand, validates every incoming data file,
retrains itself when enough new labelled data arrives, promotes a new model
only when it is better, and monitors data quality and drift in Grafana.

## What is in the box

| Area | Components |
| --- | --- |
| Serving | FastAPI (`/predict`, `/past-predictions`, `/model-status`, `/reload-model`), React web app (Vite, served by nginx) |
| Data pipeline | Airflow 3 ingestion DAG (every minute) with Great Expectations validation and Data Docs served by nginx; prediction DAG (every 2 minutes) |
| ML lifecycle | MLflow tracking server and model registry (`models:/BikeDemand@champion`); training DAG (every 10 minutes): load, train, save stats, evaluate, promote, reload API, archive |
| Storage | PostgreSQL 17 with Alembic migrations: `predictions` (with `model_version`), `ingestion_stats`, `training_stats`, and monitoring views |
| Monitoring | Two provisioned Grafana dashboards and five alert rules routed to two Teams channels |
| Delivery | GitHub Actions CI (lint, tests, compose validation, generated files check) and CD (a GitHub Release on every merge to `main`) |

## Architecture

```mermaid
flowchart LR
  RAW[data/raw_data] -->|every 1 min| ING[ingestion DAG<br/>GX validation]
  ING --> GOOD[good_data] & BAD[bad_data]
  ING -->|stats| PG[(PostgreSQL)]
  ING -->|reports| DOCS[nginx Data Docs]
  ING -->|medium/high| TQ[Teams: Data Quality Alerts]
  GOOD -->|every 2 min| PRED[prediction DAG] -->|one batch| API
  GOOD -->|every 10 min| TRAIN[training DAG]
  TRAIN -->|runs, versions, @champion| MLF[MLflow]
  TRAIN -->|training_stats| PG
  TRAIN -->|POST /reload-model| API
  TRAIN -->|rejected| TM[Teams: ML Alerts]
  TRAIN --> ARCH[archived_data/vN]
  WEB[React web app] --> API[FastAPI] -->|predictions + model_version| PG
  API -->|load @champion| MLF
  PG -->|read-only views| GRAF[Grafana] --> TQ & TM
```

### Data lifecycle

`hour.csv` is split once, in time order (`scripts/prepare_training_data.py`):

| Slice | Rows | Period | Use |
| --- | --- | --- | --- |
| `data/training/base.csv` | 9,732 | Jan 2011 - mid-Feb 2012 | trains the first champion |
| `data/training/incoming_pool.csv` | 4,171 | mid-Feb - early Aug 2012 | the only source of files staged into `raw_data` |
| `data/training/test.csv` | 3,476 | early Aug - Dec 2012 | frozen test set, never ingested |

Ingested files keep their real `cnt` label, so validated rows can be used for
retraining. The prediction DAG sends only the 12 feature columns to the API.
The candidate and the champion are always scored on the same `test.csv`
rows, which makes the comparison fair. Because v1 never saw spring and summer
2012, streaming the pool produces genuine drift (warmer temperatures, higher
demand), and retraining on it genuinely lowers test RMSE.

### Training and promotion

The `bike_model_training` DAG:

```
load_data → train_model → save_training_stats → evaluate_candidate → promote_to_champion ─┬→ notify_api_reload
                                                                                           └→ archive_data
```

- **load_data** skips the run unless `good_data` holds at least
  `MIN_NEW_TRAINING_ROWS` labelled rows not used by an earlier finished run.
  With `RETRAIN_REQUIRE_DRIFT=true` (bonus) it also requires the temp PSI over
  the last hour to reach `DRIFT_PSI_THRESHOLD`. Training data = base +
  archived + new good data; overlap with the test set is an error.
- **train_model** fits the same HistGradientBoosting pipeline as v1 and logs
  parameters, the model, its signature and an input example to MLflow,
  registering a new version of `BikeDemand`.
- **save_training_stats** stores feature and target statistics (temp, hum,
  windspeed histograms on fixed bins; weathersit and season shares; cnt mean,
  std and percentiles) as a `pending` row. Only a promoted row becomes a
  drift baseline.
- **evaluate_candidate** compares test RMSE with the champion's (candidate
  must be equal or better) and checks that the median inference time for 256
  rows is below `MAX_INFERENCE_MS`. With no champion (first run) only the
  latency check applies. Results go to MLflow metrics and tags. A rejection
  sends an Adaptive Card to the ML Alerts channel and marks the run
  `rejected`, which also skips promotion, reload and archiving.
- **promote_to_champion** moves `@champion` and flips `is_champion` in one
  database transaction; if the database update fails, the alias is rolled
  back.
- **notify_api_reload** calls `/reload-model` and checks that the API now
  serves the promoted version. The API loads the new model first and then
  swaps it under a lock, so there is no downtime; if loading fails, the old
  model keeps serving.
- **archive_data** moves the hash-checked training files to
  `data/archived_data/vN/`.

On a fresh stack the one-shot `model-bootstrap` service trains v1 on
`base.csv` and makes it the champion. Until then the API starts, `/health`
is healthy and `/predict` answers 503.

### Monitoring

Grafana reads PostgreSQL as `grafana_reader`, a role that can only `SELECT`
from the `v_*` views created by migration `0004_monitoring_views`. Everything
is provisioned from files in `monitoring/grafana` (generated by
`scripts/build_grafana.py`), refreshes every 30 seconds and shows the last
3 hours by default.

**Ingested data quality** (data operations team): invalid rows per file with
the criticality cut-offs as thresholds; errors per category (completeness,
validity, consistency, schema, type) in 5-minute buckets; files per
criticality in 15-minute buckets; invalid share of rows per 10 minutes;
a schema-break timeline; and the latest problem files with a link to their
Data Docs report.

**Data drift and predictions** (ML engineers): each prediction is compared
with the training statistics of the model version that made it. Panels show
the temp mean against the training mean and band, its shift in standard
deviations, its PSI (0.1 / 0.25 thresholds), the weathersit mix and its
largest share difference, the shift of mean predicted demand against the
training target mean, prediction spread, the share of implausible
predictions, and a table of training runs. Promotions appear as annotations.

| Alert | Rule | Channel |
| --- | --- | --- |
| High criticality ingestion | a `high` file in the last 5 min | Data Quality Alerts |
| Ingested data quality degrading | more than 30% invalid rows over 15 min | Data Quality Alerts |
| Significant temp drift | PSI above 0.25 in the last two 10-min windows | ML Alerts |
| Model predictions nearly constant | prediction std below 5 over 30 min (20+ predictions) | ML Alerts |
| Predicted demand far from training | mean shift beyond 60% in the latest window | ML Alerts |

## Run it

Prerequisites: Git, Docker Desktop (Compose v2, Linux containers; about 8 GB
of memory for Docker), and Python 3.12 for tests and scripts.

```bash
git clone https://github.com/CestAshish/bike-sharing-mlops.git
cd bike-sharing-mlops
cp .env.example .env
```

Edit `.env`: replace every `replace-...` value (letters and digits avoid URL
encoding problems), and set the two Teams Workflows webhook URLs
(`TEAMS_WEBHOOK_URL` for Data Quality Alerts, `ML_ALERT_WEBHOOK_URL` for ML
Alerts). In Teams, create each one with the workflow "Post to a channel when
a webhook request is received". Never commit `.env`.

Without webhook URLs, DAG alerts are skipped and Grafana posts to the local
`alert-sink` service instead. It records payloads at
http://127.0.0.1:18090/alerts and never sends anything to Teams. To test the
DAG alerts locally too, set the two URLs to
`http://alert-sink:8090/data-quality` and `http://alert-sink:8090/ml`.

```bash
docker compose up -d --build
docker compose ps
```

The first start downloads the dataset, migrates the database, trains v1 and
promotes it (`docker compose logs model-bootstrap`). Then unpause the DAGs:

```bash
docker compose exec airflow-scheduler airflow dags unpause bike_data_ingestion
docker compose exec airflow-scheduler airflow dags unpause bike_demand_prediction
docker compose exec airflow-scheduler airflow dags unpause bike_model_training
```

| Service | URL | Login |
| --- | --- | --- |
| Web app (React) | http://127.0.0.1:8501 | none |
| FastAPI docs | http://127.0.0.1:8000/docs | none |
| Model status | http://127.0.0.1:8000/model-status | none |
| Airflow | http://127.0.0.1:8080 | `admin`, password in `data/airflow_admin_passwords.json` |
| MLflow | http://127.0.0.1:15000 | none |
| Grafana | http://127.0.0.1:3000 | `GRAFANA_ADMIN_*` from `.env` |
| Data Docs | http://127.0.0.1:8081 | none (403 until the first ingestion) |
| Local alert capture | http://127.0.0.1:18090/alerts | none |

Stop with `docker compose stop` or `docker compose down`. Keep the volumes:
`docker compose down -v` deletes the database, the MLflow registry and all
monitoring history.

## Generate data and monitoring history

Dashboards need real history produced by the pipeline. Stage files from the
incoming pool, one per minute, with a share of them corrupted:

```bash
python -m scripts.stage_raw_data --files 120 --every 60 --error-rate 0.3
```

Each file has 10 labelled rows. Ingestion validates it, the prediction DAG
scores the good rows, and once `MIN_NEW_TRAINING_ROWS` new rows are in
`good_data` the training DAG retrains. For a drift episode, stage only
summer 2012:

```bash
python -m scripts.stage_raw_data --files 30 --every 60 --months 6,7,8
```

Other scripts:

| Command | Purpose |
| --- | --- |
| `python -m scripts.download_dataset` | download the UCI dataset to `data/raw` |
| `python -m scripts.prepare_training_data` | create the three fixed slices |
| `python -m scripts.bootstrap_champion` | train and promote v1 if there is no champion |
| `python -m scripts.split_dataset data/training/incoming_pool.csv data/raw_data 30` | 30 clean 10-row files (test rows always excluded). It can use rows reserved for the demo, so use `stage_raw_data` for history |
| `python -m scripts.generate_data_errors IN OUT ...` | inject chosen error types into a file |
| `python -m scripts.prepare_defense_demo` | write a new set of the five demo files in `demo_data/defense1`, using fresh reserved rows |
| `python -m scripts.build_expectation_suite` | regenerate the committed GX suite after changing the rules |
| `python -m scripts.build_grafana` | regenerate dashboards and alert rules |

The Great Expectations suite is a reviewed artifact,
`app/validation/expectations/bike_sharing_ingestion_suite.json`; ingestion
loads it at runtime rather than building expectations in code.

## Demo files

`demo_data/defense1` holds five 10-row files from the incoming pool, with
expected results in `manifest.json`: `01_all_invalid.csv` (high, 10 bad rows,
alert), three clean files (10 good rows each), and `05_mixed.csv` (medium,
7 good and 3 bad, alert). Copy one at a time into `data/raw_data`.

Their rows are kept out of `stage_raw_data`, together with a reserve of 300
more pool rows (`data/stage_state/demo_reserve.json`), so generating history
does not use them up. A rehearsal does: rows used for training no longer count
as new, and the prediction DAG skips files it has already scored. After each
rehearsal, run `python -m scripts.prepare_defense_demo` for a new set. The
reserve holds six sets.

The Defense 2 walkthrough is in [docs/DEFENSE2.md](docs/DEFENSE2.md).

## Database migrations

The schema is owned by Alembic (`app/database/migrations`). The `db-migrate`
service runs `alembic upgrade head` and then syncs the Grafana role before
the API, Airflow and Grafana start. The baseline migration is idempotent, so
an older database converges with a fresh one. To add a change, write a new
revision in `app/database/migrations/versions`.

## Development

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt   # Windows: .venv\Scripts\python.exe
python -m flake8 .
python -m pytest -q
docker compose config --quiet
```

Tests run without Docker: the API uses a temporary SQLite database, and the
training tests use a temporary MLflow file store.

### Web app (React)

The web app lives in `frontend/` (React 18, Vite, TypeScript, Recharts). In
Docker, nginx serves the built files on port 8501 and forwards `/api/*` to
FastAPI, so the browser only ever talks to the API. To work on it with hot
reload while the API runs (Docker or local):

```bash
cd frontend
npm install
npm run dev      # http://localhost:5173, proxies /api to http://127.0.0.1:8000
npm test         # unit tests for the feature conversions and CSV checks
npm run build    # type-check and production build
```

Pages: **Predict** (single prediction with scenario presets, derived season
and working day, a whole-day profile, and batch CSV upload with validation,
summary, chart, error vs `cnt` when present and CSV export) and **Past
predictions** (period, `webapp`/`scheduled`/`all` source and model-version
filters, KPIs, charts, sortable table, CSV export). The header shows the
`@champion` model the API is serving and refreshes it every 20 seconds.

## Git workflow and releases

- `main`: released versions only; every merge creates a GitHub Release
- `develop`: integration branch
- `feature/*`: one change, opened as a pull request into `develop`

The release workflow bumps the minor version by default. Label the
`develop` to `main` pull request `major` or `patch` to change the bump.
`v1.0.0` is the Defense 1 baseline.

## Troubleshooting

```bash
docker compose ps
docker compose logs --tail=100 db-migrate model-bootstrap api
docker compose logs --tail=100 airflow-scheduler
curl http://127.0.0.1:8000/model-status
```

If `/predict` answers 503, check `model-bootstrap` and run
`docker compose run --rm model-bootstrap` once MLflow is healthy. If a
container was built before a code change, run `docker compose up -d --build`.
