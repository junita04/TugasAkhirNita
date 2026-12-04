from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.spark.session import get_spark

SOURCE = Path("/opt/airflow/data/data fix/Training_Dataset_Full(1).xlsx")
CATALOGS = ["iceberg", "hive_iceberg"]
NAMESPACE = "gold"
TABLE = "training_dataset_full_v5"
TMP = Path("/opt/airflow/data/_tmp_training_full_v5")


def main() -> None:
    TMP.mkdir(parents=True, exist_ok=True)
    pdf = pd.read_excel(SOURCE)
    src_rows = int(len(pdf))
    src_cols = list(pdf.columns)
    src_nulls = int(pdf.isna().sum().sum())
    label_dist = {str(k): int(v) for k, v in pdf["label"].astype(int).value_counts().sort_index().items()}

    tmp_path = TMP / "training_full_v5"
    pdf.to_parquet(tmp_path, index=False, engine="pyarrow")

    spark = get_spark("Ingest Training_Dataset_Full(1) _v5")
    sdf = spark.read.parquet(str(tmp_path))
    for catalog in CATALOGS:
        full = f"{catalog}.{NAMESPACE}.{TABLE}"
        if spark.catalog.tableExists(full):
            print("STOP tabel sudah ada, tidak menimpa:", full)
            continue
        sdf.writeTo(full).using("iceberg").create()
        ice = spark.table(full)
        ice_rows = int(ice.count())
        ice_cols = [f.name for f in ice.schema.fields]
        dist = {str(r[0]): int(r[1]) for r in ice.groupBy("label").count().collect()}
        print("CREATED", full, "rows", ice_rows, "src", src_rows, "schema_match", ice_cols == src_cols, "rows_match", ice_rows == src_rows, "nulls_src", src_nulls, "label", dist)
    spark.stop()

    print("src_label", label_dist)


if __name__ == "__main__":
    main()
