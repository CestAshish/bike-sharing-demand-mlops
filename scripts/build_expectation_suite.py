"""Write the Great Expectations suite artifact used by ingestion.

Run after changing the validation rules, review the JSON diff, and commit it:

    python -m scripts.build_expectation_suite
"""
from __future__ import annotations

import json

from app.validation.bike_data import SUITE_PATH, build_expectation_suite


def suite_document() -> dict:
    data = build_expectation_suite().to_json_dict()
    # The id is assigned by a GX context and changes on every save.
    data.pop("id", None)
    return data


def main() -> None:
    SUITE_PATH.parent.mkdir(parents=True, exist_ok=True)
    SUITE_PATH.write_text(
        json.dumps(suite_document(), indent=2) + "\n",
        encoding="utf-8", newline="\n",
    )
    print(f"Wrote {SUITE_PATH}")


if __name__ == "__main__":
    main()
