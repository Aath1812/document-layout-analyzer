# data/

Runtime data (git-ignored): local SQLite database, local object storage, converted datasets.

* `data/dla.sqlite3`, `data/storage/` — development database and storage when not using PostgreSQL/MinIO
* `data/synth/` — synthetic layout dataset for smoke-test weights (`scripts/synth_layout_dataset.py`)
* PubLayNet conversion output (`python -m inference.app.dataset.prepare_publaynet --out ...`)
