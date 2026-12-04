from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.spark.session import get_spark

TMP = Path("/opt/airflow/data/_tmp_dist_status_kelulusan_v5")
CATALOGS = ["iceberg", "hive_iceberg"]
NAMESPACE = "gold"
TABLE = "distribusi_status_kelulusan_v5"


def main() -> None:
    TMP.mkdir(parents=True, exist_ok=True)
    spark = get_spark("Distribusi Status Kelulusan _v5")

    pdf_tpat = spark.sql("SELECT 'Tepat Waktu' AS status_kelulusan, COUNT(*) AS jumlah FROM hive_iceberg.gold.training_dataset_full_v5 WHERE label = 0").toPandas()
    pdf_terl = spark.sql("SELECT 'Terlambat' AS status_kelulusan, COUNT(*) AS jumlah FROM hive_iceberg.gold.training_dataset_full_v5 WHERE label = 1").toPandas()
    pdf_belum = spark.sql("SELECT 'Belum Lulus' AS status_kelulusan, COUNT(*) AS jumlah FROM hive_iceberg.feature_store.inference_v3").toPandas()

    import pandas as pd

    pdf = pd.concat([pdf_tpat, pdf_terl, pdf_belum], ignore_index=True)
    pdf["jumlah"] = pdf["jumlah"].astype("int64")
    print(pdf.to_string(index=False))

    tmp = TMP / "dist"
    pdf.to_parquet(tmp, index=False, engine="pyarrow")
    sdf = spark.read.parquet(str(tmp))

    for catalog in CATALOGS:
        full = f"{catalog}.{NAMESPACE}.{TABLE}"
        spark.sql(f"DROP TABLE IF EXISTS {full}")
        sdf.writeTo(full).using("iceberg").create()
        print("CREATED", full, spark.table(full).count())

    spark.stop()


if __name__ == "__main__":
    main()
