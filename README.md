# Hourly Bike Sharing Demand Prediction

This EPITA Data Science in Production project predicts hourly bike-rental
demand and demonstrates a complete Defense 1 data pipeline and serving
workflow.

## Defense 1 Components

- HistGradientBoosting regression model loaded from a local file
- FastAPI service for single and batch predictions
- PostgreSQL storage for predictions and ingestion statistics
- Streamlit multipage application for predictions and prediction history
- Great Expectations validation, Checkpoint, and Data Docs
- Airflow 3 ingestion DAG scheduled every minute
- Airflow 3 prediction DAG scheduled every two minutes
- Teams notifications for medium- and high-criticality data problems
- Docker Compose orchestration
- GitHub Actions with separate Flake8 and pytest steps

## Dataset and Model

The project uses the
[UCI Bike Sharing Dataset](https://archive.ics.uci.edu/dataset/275/bike+sharing+dataset)
and its `hour.csv` file. The target is `cnt`, the hourly number of bike
rentals. The model uses a chronological 80/20 train/test split to avoid
evaluating earlier observations with knowledge of later observations.

## Architecture

The Streamlit application and scheduled prediction DAG send feature data to
FastAPI. FastAPI loads the model once at startup, makes predictions, and saves
the predictions and their features through SQLAlchemy. The ingestion DAG reads
one file from `data/raw_data`, validates it with Great Expectations, saves
summary statistics with Airflow's PostgresHook, sends alerts when required,
and routes rows to `good_data` or `bad_data`. The prediction DAG sends all new
good rows to FastAPI in one batch request.

## Prerequisites

- Git
- Docker Desktop with Docker Compose v2
- Python 3.12 for dataset and test scripts
- A Microsoft Teams workflow webhook for alert delivery

Confirm the required versions:

```bash
docker --version
docker compose version
python3.12 --version
```

## Clone and Configure

```bash
git clone https://github.com/CestAshish/bike-sharing-mlops.git
cd bike-sharing-mlops
cp .env.docker.example .env
```

The final defense must run from the default `main` branch. Team members testing
work before the final release should explicitly switch to `develop`.

Edit `.env` and replace both `change-me` values with local passwords. Keep the
password in `DATABASE_URL` identical to `POSTGRES_PASSWORD`. Add the Teams
workflow URL locally:

```env
POSTGRES_PASSWORD=your-local-postgres-password
DATABASE_URL=postgresql://dsp:your-local-postgres-password@postgres:5432/dsp
AIRFLOW_API_SECRET_KEY=your-long-random-airflow-api-secret
AIRFLOW_JWT_SECRET=your-long-random-airflow-jwt-secret
GRAFANA_ADMIN_PASSWORD=your-local-grafana-password
TEAMS_WEBHOOK_URL=https://your-private-teams-workflow-url
```

The two Airflow secrets must be shared by every Airflow container. Without
them, Airflow 3 rejects task-execution tokens and DAG tasks fail before their
Python functions start.

Never commit `.env` or the real webhook URL.

## Start the Complete Application

Make sure Docker Desktop is running, then execute:

```bash
docker compose up -d --build
docker compose ps
```

Wait until PostgreSQL, FastAPI, Streamlit, and the Airflow API server report
healthy. The first build can take several minutes.

## Service URLs

| Service | URL | Login |
| --- | --- | --- |
| Streamlit | http://127.0.0.1:8501 | None |
| FastAPI docs | http://127.0.0.1:8000/docs | None |
| Airflow 3 | http://127.0.0.1:8080 | User: `admin` |
| Data Docs | http://127.0.0.1:8081 | None |
| Grafana | http://127.0.0.1:3000 | Values from `.env` |

Airflow's Simple Auth Manager generates the administrator password at startup.
Read it with:

```bash
docker compose exec airflow-api-server \
  cat /opt/airflow/simple_auth_manager_passwords.json.generated
```

MLflow is containerized for the complete project architecture but is not used
for Defense 1 model serving and is not exposed on a host port.

On completely new Docker volumes, Data Docs can return HTTP 403 until the
first ingestion run generates a Great Expectations report. Open it after that
run; the report directory is intentionally empty before validation.

## Local Python Environment

The Docker application does not require a host Python environment. Create one
when running dataset scripts or tests locally:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

On Windows PowerShell, activate it with:

```powershell
.venv\Scripts\Activate.ps1
```

## Dataset Scripts

Download and extract the UCI dataset:

```bash
python -m scripts.download_dataset
```

Split the dataset once, chronologically, into `data/training/base.csv`
(Jan 2011 to mid-Feb 2012, trains the first model), `incoming_pool.csv`
(mid-Feb to early Aug 2012, the only source for ingestion files) and
`test.csv` (early Aug to Dec 2012, the frozen evaluation set):

```bash
python -m scripts.prepare_training_demo
```

Create 30 labelled ingestion files with exactly 10 rows each. Files keep
`cnt` so validated rows can be used for retraining; the prediction DAG sends
only the feature columns to the API. Rows in `data/training/test.csv` are
always excluded (`--holdout` changes the path):

```bash
python -m scripts.split_dataset data/training/incoming_pool.csv data/raw_data 30
```

Create a reproducible corrupted file:

```bash
python -m scripts.generate_data_errors \
  data/raw_data/batch_001.csv \
  data/raw_data/corrupted_batch.csv \
  --null-probability 0.2 \
  --range-probability 0.2 \
  --category-probability 0.2 \
  --type-probability 0.2 \
  --duplicate-probability 0.2 \
  --inconsistency-probability 0.2 \
  --outlier-probability 0.2 \
  --schema-probability 0 \
  --seed 42
```

Use `--drop-column` to force a high-criticality missing-column scenario.

## Defense Demo Files

Five prepared files are stored in `demo_data/defense1`. Every CSV contains
exactly 10 rows. Regenerate them from `data/training/incoming_pool.csv`
with:

```bash
python -m scripts.prepare_defense_demo
```

Keep the files outside `data/raw_data` until their demo step. Copy only one
file at a time:

```bash
cp demo_data/defense1/01_all_invalid.csv data/raw_data/
```

The expected outcomes are recorded in
`demo_data/defense1/manifest.json`:

- `01_all_invalid.csv`: high criticality, 10 bad rows, Teams alert
- `02_clean.csv`: 10 good rows, no alert
- `03_clean.csv`: 10 good rows, no alert
- `04_clean.csv`: 10 good rows, no alert
- `05_mixed.csv`: medium criticality, 7 good and 3 bad rows, Teams alert

## Airflow DAGs

The DAGs are paused after a fresh installation. Unpause them in the Airflow UI
or run:

```bash
docker compose exec airflow-scheduler \
  airflow dags unpause bike_data_ingestion
docker compose exec airflow-scheduler \
  airflow dags unpause bike_demand_prediction
```

The ingestion DAG runs every minute and contains:

1. `read_data`
2. `validate_data`
3. `save_statistics`
4. `send_alerts`
5. `split_and_save_data`

The last three tasks run in parallel after validation. Teams notifications are
sent only for medium or high criticality.

The prediction DAG runs every two minutes and contains:

1. `check_for_new_data`
2. `make_predictions`

It combines all new good-data rows into one FastAPI batch request. It does not
move or delete files from `good_data`.

Prediction state tracks each file path and its SHA-256 content hash. Reusing a
filename with different content therefore creates new prediction work; unchanged
files are not repeated. Legacy path-only state is migrated on first use by
snapshotting the files currently present. Changes made before that first snapshot
cannot be distinguished from previously processed content.

When there is no new data, both prediction tasks are skipped. Airflow 3 reports
the overall DAG run as successful: its native DAG-run states do not include
`skipped`. Task-level skipping is the supported no-work behavior.

Validation requires a successful Great Expectations checkpoint execution and a
generated Data Docs report. Infrastructure/report-generation errors fail
`validate_data` visibly; they are not silently treated as successful validation.
After fixing the underlying problem, clear/retry `validate_data` and its
downstream tasks while preserving `read_data` and its original CSV XCom payload.
Invalid dataset values are normal validation results and are still routed to
`bad_data`; they do not represent an infrastructure failure.

## Defense 1 Demonstration Order

1. Show all Docker containers running with `docker compose ps`.
2. Make a single prediction in Streamlit.
3. Upload a feature-only CSV for a batch prediction.
4. Show both records on the Past Predictions page.
5. Copy `01_all_invalid.csv` into `raw_data` and trigger ingestion.
6. Show high criticality, the Teams alert, database statistics, rendered Data
   Docs, and all rows in `bad_data`.
7. Copy `05_mixed.csv` and show the seven/three good/bad split.
8. Copy the three clean files and run ingestion for each one.
9. Trigger the prediction DAG and show scheduled predictions in Streamlit.
10. Trigger it again without new files and show that no data is reprocessed.

Data Docs are generated by Great Expectations, not handwritten HTML. Open the
report through http://127.0.0.1:8081 after an ingestion run.

## Tests and Continuous Integration

Run the same checks used by GitHub Actions:

```bash
python -m flake8 .
python -m pytest -q
docker compose config --quiet
```

GitHub Actions runs linting and tests as separate steps for pull requests into
`develop`.

## Git Workflow

- `main`: stable defense releases only
- `develop`: integrated and tested development code
- `feature/*`: one feature created from the latest `develop`

Do not commit directly to `main` or `develop`. Open a pull request into
`develop`, wait for CI, squash-merge, and delete the completed feature branch.
Create the `develop` to `main` pull request only after the final defense
rehearsal.

## Stop or Reset

Stop containers while preserving database and service volumes:

```bash
docker compose down
```

Completely reset all containers and named volumes:

```bash
docker compose down -v --remove-orphans
```

The reset command deletes PostgreSQL, Airflow, Grafana, and MLflow state. Use it
only when a clean environment is intended. If PostgreSQL credentials change,
perform a volume reset before restarting.

## Troubleshooting

Check service status and logs:

```bash
docker compose ps
docker compose logs --tail=100 api
docker compose logs --tail=100 airflow-api-server
docker compose logs --tail=100 airflow-scheduler
```

Confirm FastAPI readiness:

```bash
curl http://127.0.0.1:8000/health
```

List loaded DAGs:

```bash
docker compose exec airflow-scheduler airflow dags list
```

If a port is already occupied, stop the application using that port before
starting this Compose project. If a container was built before a code change,
run `docker compose up -d --build` again.

## Defense 2 Setup

Use this after all reviewed D2 PRs are integrated. Prerequisites: Git,
Python 3.12, Docker Desktop using Linux containers (Windows: WSL 2 backend).
This Mac rehearsal uses about 8 GB allocated to Docker. Allow adequate memory
and run one full stack at a time; Airflow parallelism is capped at four.
Run commands from the repository root. Preserve an existing .env/data volumes.

```sh
# Mac Terminal: create environment, install, download original data
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m scripts.download_dataset
cp -n .env.example .env
```

```powershell
# Windows PowerShell: activation/policy changes are not required
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m scripts.download_dataset
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Edit .env: database/Grafana passwords and long random Airflow secrets.
Alphanumeric or hex passwords avoid URL-encoding mistakes in the database DSN.
Compose derives DATABASE_URL; do not add a conflicting stale value to .env.
When reusing Postgres volumes, retain the existing credentials: changing .env
does not update stored database passwords. Never reset volumes without approval.
Use .env.example for D2, not the older .env.docker.example template.

```sh
docker compose config --quiet
docker compose up -d --build
docker compose ps
docker compose exec -T airflow-scheduler python -m scripts.prepare_training_demo
```

Wait for API schema initialization. /health checks the process; /model-status
checks whether a model is loaded. On a FRESH registry only, bootstrap once:

```sh
docker compose exec -T airflow-scheduler python -c "from app.training.lifecycle import run_training; print(run_training(bootstrap=True))"
```

Training uses real cnt labels and a fixed chronological held-out test set.
Candidate RMSE must match/beat champion on those SAME rows and inference must
be below MAX_INFERENCE_MS (up-to-256-row batch). Pending attempts can recover;
completed rejections do not retrain endlessly without new rows. Rejected files
remain available. After promotion, reload and archival run in parallel.

Grafana needs TWO distinct alert destinations before provisioning:
- Real mode: Teams Workflows URLs in TEAMS_WEBHOOK_URL (Data Quality Alerts)
  and ML_ALERT_WEBHOOK_URL (ML Alerts). Verify payload compatibility AND actual
  channel messages. Do not assume HTTP success proves Teams delivery.
- Local rehearsal only: set the two values to
  http://alert-sink:8090/data-quality and http://alert-sink:8090/ml, then run
  docker compose --profile local-alert-test up -d --build
  This captures HTTP payloads locally; it does NOT send Microsoft Teams messages.
  Captured records: http://127.0.0.1:18090/alerts. Never claim this as real Teams.

Provision the intended local Grafana (requires the selected URLs in .env):

```sh
# Mac
docker compose run --rm --no-deps -v "$PWD:/work" -w /work api python -m scripts.provision_monitoring
```

```powershell
# Windows PowerShell
docker compose run --rm --no-deps -v "${PWD}:/work" -w /work api python -m scripts.provision_monitoring
```

Turn on ingestion, prediction and training DAGs in Airflow. To stage NEW
labelled files on a FRESH training pool:

```sh
docker compose exec -T airflow-scheduler python -m scripts.prepare_training_demo --stage 5 --offset 0
```

Use unused offsets subsequently. Ingestion validates raw_data; training checks
for enough new labelled good_data. Feature-only files remain inference inputs.
During a controlled demo, wait for ingestion AND one prediction cycle before
triggering retraining, since successful training can archive the good CSVs.

Default browser addresses (optional *_PORT variables can override host ports):
Streamlit http://127.0.0.1:8501; API http://127.0.0.1:8000/docs;
model status http://127.0.0.1:8000/model-status; Airflow http://127.0.0.1:8080;
MLflow http://127.0.0.1:15000; Grafana http://127.0.0.1:3000;
Data Docs http://127.0.0.1:8081. Docker uses internal service names/ports.
Update DATA_DOCS_PUBLIC_URL if DOCS_PORT changes. Grafana credentials are in
.env; Airflow uses admin and data/airflow_admin_passwords.json (ignored by Git).

Use virtual-environment Python to run flake8 and pytest separately. Unit tests
are isolated from live demo data. Also verify real Docker DAG/network behavior.
The semantic-version helper is dry-run only; release.yml performs real CD on
an approved develop -> main merge. Rehearse that in an approved test repo first.
Before defense: retain D1, collect genuine monitoring history, prepare five
ingestion demos outside raw_data, clean good_data/bad_data for the demo without
deleting database history, and prepare two computers plus the two-slide PDF.
Stop safely with docker compose stop; do not delete persistent volumes.
