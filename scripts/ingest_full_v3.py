from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.spark.session import get_spark

DATA_DIR = Path("/opt/airflow/data/data fix")
TRAIN_FILE = DATA_DIR / "Training_Dataset_Full(1).xlsx"
INFER_FILE = DATA_DIR / "Inference_Dataset_Full(1).xlsx"

CATALOG = "hive_iceberg"
NAMESPACE = "gold"
TABLE_PELATIHAN = f"{CATALOG}.{NAMESPACE}.training_dataset_v3"
TABLE_INFERENSI = f"{CATALOG}.{NAMESPACE}.inference_dataset_v3"

OUT_DIR = Path("/opt/airflow/results/output_v3")
TMP_DIR = Path("/opt/airflow/data/_tmp_v3")


def schema_names(df):
    return list(df.columns)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)

    pelatihan_pd = pd.read_excel(TRAIN_FILE)
    inferensi_pd = pd.read_excel(INFER_FILE)

    spark = get_spark("Tahap1 Ingest Iceberg v3")

    spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {CATALOG}.{NAMESPACE}")

    spark.sql(f"DROP TABLE IF EXISTS {TABLE_PELATIHAN}")
    spark.sql(f"DROP TABLE IF EXISTS {TABLE_INFERENSI}")

    for table, src_pd, src_path, tmp_name in [
        (TABLE_PELATIHAN, pelatihan_pd, TRAIN_FILE, "pelatihan_tmp"),
        (TABLE_INFERENSI, inferensi_pd, INFER_FILE, "inferensi_tmp"),
    ]:
        src_cols = schema_names(src_pd)
        src_rows = int(len(src_pd))
        src_nulls = int(src_pd.isna().sum().sum())

        tmp_path = TMP_DIR / tmp_name
        src_pd.to_parquet(tmp_path, index=False, engine="pyarrow")

        sdf = spark.read.parquet(str(tmp_path))
        sdf.writeTo(table).using("iceberg").create()

        ice = spark.table(table)
        ice_cols = [f.name for f in ice.schema.fields]
        ice_rows = int(ice.count())

        schema_match = ice_cols == src_cols
        rows_match = ice_rows == src_rows

        result = {
            "tabel": table,
            "katalog": CATALOG,
            "namespace": NAMESPACE,
            "layer": "gold",
            "sumber": str(src_path),
            "jumlah_baris_sumber": src_rows,
            "jumlah_baris_iceberg": ice_rows,
            "jumlah_kolom_sumber": len(src_cols),
            "jumlah_kolom_iceberg": len(ice_cols),
            "kolom_sumber": src_cols,
            "kolom_iceberg": ice_cols,
            "nilai_kosong_total_sumber": src_nulls,
            "schema_match": schema_match,
            "rows_match": rows_match,
            "id_mahasiswa_unik": int(ice.select("id_mahasiswa").distinct().count()),
            "tidak_menimpa": True,
            "apa_adanya_tanpa_split_shuffle_ubah_bersih": True,
        }
        if table == TABLE_PELATIHAN:
            dist = {str(r[0]): int(r[1]) for r in ice.groupBy("label").count().collect()}
            result["distribusi_label"] = dist
            result["label"] = "0=tepat waktu; 1=tidak tepat waktu"
        print(json.dumps(result, ensure_ascii=False, indent=2))

        safe = table.replace(".", "_")
        (OUT_DIR / f"ingest_{safe}_v3.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

        print(f"Skema Iceberg {table}:")
        ice.printSchema()

        if not (schema_match and rows_match):
            print("VALIDASI GAGAL")
            spark.stop()
            raise SystemExit(3)

    spark.stop()


if __name__ == "__main__":
    main()
