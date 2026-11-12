"""Register the first @champion on a fresh stack. Safe to run repeatedly.

Downloads and splits the dataset if needed, then trains on base.csv only if
no model version has the @champion alias yet, promotes it, and asks the API
to reload. Runs automatically as the ``model-bootstrap`` compose service.

    python -m scripts.bootstrap_champion
"""
from __future__ import annotations

import json
import time

from app.model_registry import MODEL_NAME, configure_tracking
from app.model_registry import get_champion_version
from scripts import download_dataset
from scripts.prepare_training_data import SOURCE, prepare


def wait_for_registry(attempts: int = 30, delay: float = 2.0):
    for attempt in range(attempts):
        try:
            client = configure_tracking()
            return client, get_champion_version(client)
        except Exception as exc:  # MLflow still starting
            if attempt == attempts - 1:
                raise
            print(f"Waiting for MLflow: {exc}")
            time.sleep(delay)


def main() -> None:
    if not SOURCE.exists():
        download_dataset.main()
    print("Training slices:", prepare())
    _, champion = wait_for_registry()
    if champion is not None:
        print(f"{MODEL_NAME}@champion is already v{champion.version}")
        return
    # Imported late: it reflects the training_stats table at call time.
    from app.training.lifecycle import run_training

    result = run_training(bootstrap=True)
    print(json.dumps(
        {key: result.get(key) for key in
         ("version", "accepted", "reason", "metrics", "reload")},
        indent=2, default=str,
    ))
    if not result.get("promoted"):
        raise SystemExit("Bootstrap candidate was not promoted")


if __name__ == "__main__":
    main()
