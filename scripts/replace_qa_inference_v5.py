from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.spark.session import get_spark

SOURCE_TABLE = "hive_iceberg.gold.hasil_inferensi_model_a_utama_v5"
TARGET_NS = "qa_gold"
TARGET_TABLE = "inference_result_model_a_utama"
TMP = Path("/opt/airflow/data/_tmp_replace_qa_inference")

REQUIRED = ["id_mahasiswa", "ipk_kategori", "selisih_sks", "jk_enc", "kecepatan_sks_per_semester", "prob_tepat_waktu", "prob_terlambat", "prediksi"]


def main() -> None:
    TMP.mkdir(parents=True, exist_ok=True)
    spark = get_spark("Replace iceberg.qa_gold.inference_result_model_a_utama with _v5 12600")

    src = spark.table(SOURCE_TABLE)
    src_rows = int(src.count())

    pdf = src.toPandas()
    pdf = pdf.rename(columns={"prob_tepat_waktu_model_a": "prob_tepat_waktu", "prob_tidak_tepat_waktu_model_a": "prob_terlambat", "prediksi_model_a": "prediksi"})
    pdf["ipk_kategori"] = pdf["ipk_kategori"].astype("int64")
    pdf["selisih_sks"] = pdf["selisih_sks"].astype("int64")
    pdf["jk_enc"] = pdf["jk_enc"].astype("int64")
    pdf["prediksi"] = pdf["prediksi"].astype("int64")
    pdf["kecepatan_sks_per_semester"] = pdf["kecepatan_sks_per_semester"].astype("float64")
    pdf["prob_tepat_waktu"] = pdf["prob_tepat_waktu"].astype("float64")
    pdf["prob_terlambat"] = pdf["prob_terlambat"].astype("float64")
    pdf = pdf[REQUIRED]

    tmp = TMP / "inference_result_v5"
    pdf.to_parquet(tmp, index=False, engine="pyarrow")

    sdf = spark.read.parquet(str(tmp))

    spark.sql(f"CREATE NAMESPACE IF NOT EXISTS hive_iceberg.{TARGET_NS}")

    targets = [f"hive_iceberg.{TARGET_NS}.{TARGET_TABLE}", f"iceberg.{TARGET_NS}.{TARGET_TABLE}"]
    for full in targets:
        spark.sql(f"DROP TABLE IF EXISTS {full}")
        sdf.writeTo(full).using("iceberg").create()
        n = int(spark.table(full).count())
        print("REPLACED", full, "src", src_rows, "->", n, "cols", [f.name for f in spark.table(full).schema.fields])
        print("pred dist", {str(r[0]): int(r[1]) for r in spark.table(full).groupBy("prediksi").count().collect()})

    spark.stop()


if __name__ == "__main__":
    main()
