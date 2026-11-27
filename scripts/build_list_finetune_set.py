"""Build the weak-class (`list`) fine-tuning parquet from PubLayNet *train* shards.

Keeps every page that contains a `list` instance, plus a random sample of ordinary pages (`--other-ratio` per
list page) so the other four classes are not forgotten. The output is one parquet file in the PubLayNet export
format, ready for `python -m inference.app.dataset.prepare_publaynet ... --oversample list=3`.

    python scripts/build_list_finetune_set.py data/raw/publaynet/train-0000{1,2,3}.parquet \
        --out data/raw/publaynet/finetune_list.parquet

Validation shards are refused: shard 1 is the calibration set and shard 0 the reported test set.
"""

from __future__ import annotations

import argparse
import random
from pathlib import Path

LIST_CATEGORY = 3  # PubLayNet category ids: 1 text, 2 title, 3 list, 4 table, 5 figure


def main() -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("shards", nargs="+", type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--other-ratio", type=float, default=1.0, help="ordinary pages kept per list page")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    rng = random.Random(args.seed)  # nosec B311 - reproducible sampling, not security
    list_tables, other_tables = [], []
    for shard in args.shards:
        if "validation" in shard.name:
            raise SystemExit(f"{shard}: validation shards must not be used for training")
        table = pq.read_table(shard)
        anns = table.column("annotations").to_pylist()
        has_list = [any(a.get("category_id") == LIST_CATEGORY for a in (row or [])) for row in anns]
        list_idx = [i for i, h in enumerate(has_list) if h]
        other_idx = [i for i, h in enumerate(has_list) if not h]
        list_tables.append(table.take(list_idx))
        other_tables.append(table.take(other_idx))
        print(f"{shard.name}: {len(list_idx)} list pages, {len(other_idx)} other pages")

    lists = pa.concat_tables(list_tables)
    others = pa.concat_tables(other_tables)
    n_other = min(len(others), round(len(lists) * args.other_ratio))
    keep = sorted(rng.sample(range(len(others)), n_other))
    out = pa.concat_tables([lists, others.take(keep)])
    order = list(range(len(out)))
    rng.shuffle(order)
    out = out.take(order)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(out, args.out)
    print(f"wrote {args.out}: {len(lists)} list pages + {n_other} other pages = {len(out)} pages")


if __name__ == "__main__":
    main()
