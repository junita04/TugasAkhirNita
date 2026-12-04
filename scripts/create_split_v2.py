"""
Tahap 2 - Pembagian ulang data pelatihan/inferensi (v2).

Sumber kebenaran : Data/khs_join_full(1).xlsx
Tabel output     : hive_iceberg.feature_store.training_v2
                   hive_iceberg.feature_store.inference_v2

Aturan final (disepakati):
  * training_v2  = status AKTIF/LULUS, label tidak kosong, fitur lengkap.
  * inference_v2 = angkatan 2022-2024, label kosong, fitur lengkap.
  * 4.430 baris non-AKTIF/non-LULUS tanpa KHS dikeluarkan (fitur kosong).
  * Deduplikasi kunci id_mahasiswa (tidak ada duplikat pada sumber).

Tidak menimpa tabel lama. Script akan berhenti bila tabel v2 sudah ada.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
from pyspark.sql import SparkSession, Window
from pyspark.sql import functions as F
from pyspark.sql.types import (
    DoubleType,
    IntegerType,
    StringType,
    StructField,
    StructType,
)

# ---------------------------------------------------------------------------
# Konfigurasi
# ---------------------------------------------------------------------------

EXCEL_PATH = os.getenv(
    "SPLIT_V2_EXCEL",
    "/opt/airflow/data/khs_join_full(1).xlsx",
)
OUTPUT_DIR = Path(os.getenv("SPLIT_V2_OUTPUT_DIR", "/opt/airflow/results/split_v2"))

CATALOG = "hive_iceberg"
SCHEMA = "feature_store"
TRAINING_TABLE = f"{CATALOG}.{SCHEMA}.training_v2"
INFERENCE_TABLE = f"{CATALOG}.{SCHEMA}.inference_v2"

FEATURE_COLUMNS = [
    "jk_enc",
    "angkatan",
    "ip",
    "ipk",
    "total_sks",
    "jumlah_mk",
    "sks_seharusnya",
    "selisih_sks",
    "kecepatan_sks_per_semester",
    "ipk_kategori",
]

TRAINING_SCHEMA = StructType(
    [
        StructField("id_mahasiswa", StringType(), False),
        StructField("jk_enc", IntegerType(), True),
        StructField("angkatan", IntegerType(), True),
        StructField("ip", DoubleType(), True),
        StructField("ipk", DoubleType(), True),
        StructField("total_sks", IntegerType(), True),
        StructField("jumlah_mk", IntegerType(), True),
        StructField("sks_seharusnya", IntegerType(), True),
        StructField("selisih_sks", IntegerType(), True),
        StructField("kecepatan_sks_per_semester", DoubleType(), True),
        StructField("ipk_kategori", IntegerType(), True),
        StructField("label", IntegerType(), True),
    ]
)

INFERENCE_SCHEMA = StructType(
    [f for f in TRAINING_SCHEMA.fields if f.name != "label"]
)


# ---------------------------------------------------------------------------
# Spark
# ---------------------------------------------------------------------------


def build_spark() -> SparkSession:
    jars_dir = "/opt/airflow/jars"
    jars = ",".join(
        os.path.join(jars_dir, f)
        for f in sorted(os.listdir(jars_dir))
        if f.endswith(".jar")
    )
    builder = (
        SparkSession.builder.appName("TugasAkhirNita - Split V2")
        .master(os.getenv("SPLIT_V2_SPARK_MASTER", "local[2]"))
        .config("spark.driver.memory", "1g")
        .config("spark.ui.enabled", "false")
        .config("spark.executor.memory", "512m")
        .config("spark.executor.cores", "1")
        .config("spark.executor.instances", "2")
        .config("spark.sql.shuffle.partitions", "8")
        .config(
            "spark.sql.extensions",
            "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions",
        )
        .config("spark.driver.extraClassPath", f"{jars_dir}/*")
        .config("spark.executor.extraClassPath", f"{jars_dir}/*")
        .config(
            "spark.sql.catalog.hive_iceberg",
            "org.apache.iceberg.spark.SparkCatalog",
        )
        .config("spark.sql.catalog.hive_iceberg.type", "hive")
        .config(
            "spark.sql.catalog.hive_iceberg.uri",
            os.getenv("HIVE_METASTORE_URI", "thrift://hive-metastore:9083"),
        )
        .config(
            "spark.sql.catalog.hive_iceberg.warehouse",
            os.getenv("SPLIT_V2_WAREHOUSE", "s3://warehouse/iceberg"),
        )
        .config("spark.sql.catalog.hive_iceberg.cache-enabled", "false")
        .config("spark.hadoop.fs.s3.impl", "org.apache.hadoop.fs.s3a.S3AFileSystem")
        .config("spark.hadoop.fs.s3a.endpoint", os.getenv("S3_ENDPOINT", "http://minio:9000"))
        .config("spark.hadoop.fs.s3a.access.key", os.getenv("S3_ACCESS_KEY", "minioadmin"))
        .config(
            "spark.hadoop.fs.s3a.secret.key",
            os.getenv("S3_SECRET_KEY", "minioadmin-password"),
        )
        .config("spark.hadoop.fs.s3a.path.style.access", "true")
        .config(
            "spark.hadoop.fs.s3a.impl",
            "org.apache.hadoop.fs.s3a.S3AFileSystem",
        )
        .config("spark.hadoop.fs.s3a.fast.upload", "true")
    )
    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel("WARN")
    return spark


# ---------------------------------------------------------------------------
# Baca & normalisasi Excel
# ---------------------------------------------------------------------------


def read_source() -> pd.DataFrame:
    df = pd.read_excel(EXCEL_PATH, sheet_name=0)
    for col in ["id_mahasiswa", "jenis_kelamin", "status_mahasiswa", "status_kelulusan"]:
        df[col] = df[col].astype("string").str.strip()
    for col in [
        "angkatan",
        "semester",
        "sks_seharusnya",
        "selisih_sks",
        "label",
        "jumlah_data_khs",
        "total_sks",
        "jumlah_mk",
        "sks",
        "SKS",
        "ip",
        "ipk",
        "lama_studi",
    ]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    # Hindari konflik nama kolom case-insensitive di Spark: sks vs SKS.
    df = df.rename(columns={"SKS": "sks_filled"})
    df = df.astype(object).where(pd.notnull(df), None)
    return df


def to_spark(spark: SparkSession, pdf: pd.DataFrame):
    return spark.createDataFrame(pdf)


def derive_features(df):
    status_u = F.upper(F.trim(F.col("status_mahasiswa")))
    jk_u = F.upper(F.trim(F.col("jenis_kelamin")))

    df = df.withColumn(
        "jk_enc",
        F.when(jk_u.isin("P", "PEREMPUAN"), F.lit(0))
        .when(jk_u.isin("L", "LAKI-LAKI", "LAKI LAKI", "LAKI"), F.lit(1))
        .cast(IntegerType()),
    )
    df = df.withColumn(
        "kecepatan_sks_per_semester",
        F.when(
            (F.col("semester").isNull()) | (F.col("semester") == 0),
            F.lit(None).cast(DoubleType()),
        ).otherwise(F.round(F.col("total_sks") / F.col("semester"), 2)),
    )
    df = df.withColumn(
        "ipk_kategori",
        F.when(F.col("ipk").isNull(), F.lit(None).cast(IntegerType()))
        .when(F.col("ipk") < 3.00, F.lit(0))
        .when(F.col("ipk") <= 3.50, F.lit(1))
        .otherwise(F.lit(2))
        .cast(IntegerType()),
    )
    return df.withColumn("status_u", status_u)


def cast_features(df):
    return (
        df.withColumn("id_mahasiswa", F.col("id_mahasiswa").cast(StringType()))
        .withColumn("jk_enc", F.col("jk_enc").cast(IntegerType()))
        .withColumn("angkatan", F.col("angkatan").cast(IntegerType()))
        .withColumn("ip", F.col("ip").cast(DoubleType()))
        .withColumn("ipk", F.col("ipk").cast(DoubleType()))
        .withColumn("total_sks", F.col("total_sks").cast(IntegerType()))
        .withColumn("jumlah_mk", F.col("jumlah_mk").cast(IntegerType()))
        .withColumn("sks_seharusnya", F.col("sks_seharusnya").cast(IntegerType()))
        .withColumn("selisih_sks", F.col("selisih_sks").cast(IntegerType()))
        .withColumn(
            "kecepatan_sks_per_semester",
            F.col("kecepatan_sks_per_semester").cast(DoubleType()),
        )
        .withColumn("ipk_kategori", F.col("ipk_kategori").cast(IntegerType()))
        .withColumn("label", F.col("label").cast(IntegerType()))
    )


def dedupe(df, label: str):
    before = df.count()
    w = Window.partitionBy("id_mahasiswa").orderBy(
        F.col("id_mahasiswa").asc(),
        F.col("tanggal_masuk").desc_nulls_last(),
        F.col("label").desc_nulls_last(),
    )
    df = df.withColumn("_rn", F.row_number().over(w)).filter(F.col("_rn") == 1).drop("_rn")
    after = df.count()
    return df, {"sebelum": before, "sesudah": after, "dibuang": before - after}


# ---------------------------------------------------------------------------
# Validasi & laporan
# ---------------------------------------------------------------------------


def id_set(df):
    return {row["id_mahasiswa"] for row in df.select("id_mahasiswa").collect()}


def write_csv(df, name: str):
    path = OUTPUT_DIR / name
    pdf = df.toPandas()
    pdf.to_csv(path, index=False)
    return str(path)


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    spark = build_spark()

    print("=" * 70)
    print("SPLIT V2 - MEMBACA SUMBER EXCEL")
    print("=" * 70)
    pdf = read_source()
    raw = to_spark(spark, pdf)
    print(f"Excel rows          : {len(pdf)}")
    print(f"Excel unique NIM    : {pdf['id_mahasiswa'].nunique()}")
    print(f"Excel duplicate NIM : {len(pdf) - pdf['id_mahasiswa'].nunique()}")

    # Cek tabel output belum ada (jangan menimpa)
    for tbl in (TRAINING_TABLE, INFERENCE_TABLE):
        if spark.catalog.tableExists(tbl):
            raise RuntimeError(
                f"Tabel {tbl} sudah ada. Script dihentikan agar tidak menimpa tabel lama."
            )

    raw = cast_features(derive_features(raw))
    raw.cache()

    # ------------------------------------------------------------------
    # Aturan final
    # ------------------------------------------------------------------
    train = raw.filter(
        F.col("status_u").isin("AKTIF", "LULUS")
        & F.col("label").isNotNull()
        & F.lit(True)
    )
    for c in FEATURE_COLUMNS:
        train = train.filter(F.col(c).isNotNull())

    infer = raw.filter(
        F.col("angkatan").between(2022, 2024)
        & F.col("label").isNull()
    )
    for c in FEATURE_COLUMNS:
        infer = infer.filter(F.col(c).isNotNull())

    train, train_dedup = dedupe(train, "training")
    infer, infer_dedup = dedupe(infer, "inference")

    train_out = train.select("id_mahasiswa", *FEATURE_COLUMNS, "label")
    infer_out = infer.select("id_mahasiswa", *FEATURE_COLUMNS)

    # Validasi skema
    for name, df, expected in [
        ("training_v2", train_out, TRAINING_SCHEMA),
        ("inference_v2", infer_out, INFERENCE_SCHEMA),
    ]:
        got = {f.name: f.dataType.simpleString() for f in df.schema.fields}
        exp = {f.name: f.dataType.simpleString() for f in expected.fields}
        if got != exp:
            raise RuntimeError(f"Skema {name} tidak sesuai. got={got} expected={exp}")

    # ------------------------------------------------------------------
    # Validasi overlap & kelengkapan
    # ------------------------------------------------------------------
    train_ids = id_set(train_out)
    infer_ids = id_set(infer_out)
    overlap = train_ids & infer_ids

    train_label_null = train_out.filter(F.col("label").isNull()).count()
    train_status = {
        r["status_u"]: r["count"]
        for r in train.select("status_u").groupBy("status_u").count().collect()
    }
    infer_angkatan = {
        int(r["angkatan"]): r["count"]
        for r in infer_out.groupBy("angkatan").count().orderBy("angkatan").collect()
    }
    infer_status = {
        r["status_u"]: r["count"]
        for r in infer.select("status_u").groupBy("status_u").count().collect()
    }
    infer_label_nonnull = infer.filter(F.col("label").isNotNull()).count()
    infer_angkatan_valid = infer.filter(~F.col("angkatan").between(2022, 2024)).count()

    if overlap:
        raise RuntimeError(f"Overlap NIM training/inference: {len(overlap)}")
    if train_label_null:
        raise RuntimeError(f"Training memiliki label NULL: {train_label_null}")
    if infer_label_nonnull:
        raise RuntimeError(f"Inference memiliki label tidak NULL: {infer_label_nonnull}")
    if infer_angkatan_valid:
        raise RuntimeError(f"Inference memiliki angkatan di luar 2022-2024: {infer_angkatan_valid}")

    # ------------------------------------------------------------------
    # Rekonsiliasi 32.703 baris sumber
    # ------------------------------------------------------------------
    all_ids = id_set(raw)
    excluded_ids = all_ids - train_ids - infer_ids
    excluded = raw.filter(F.col("id_mahasiswa").isin(list(excluded_ids)))

    excluded_by_status = {
        r["status_u"]: r["count"]
        for r in excluded.groupBy("status_u").count().orderBy("status_u").collect()
    }
    excluded_by_angkatan_group = {
        r["grp"]: r["count"]
        for r in excluded.groupBy(
            F.when(F.col("angkatan") <= 2021, F.lit("2012-2021")).otherwise(F.lit("2022-2024")).alias("grp")
        ).count().collect()
    }
    excluded_2022_2024 = excluded.filter(F.col("angkatan").between(2022, 2024)).count()
    excluded_ip_null = excluded.filter(F.col("ip").isNull()).count()

    reconciliation_ok = (
        len(train_ids) + len(infer_ids) + len(excluded_ids) == len(all_ids)
        and len(excluded_ids) == excluded.count()
    )
    if not reconciliation_ok:
        raise RuntimeError("Rekonsiliasi gagal: total tidak cocok.")

    # ------------------------------------------------------------------
    # Perbandingan dengan tabel lama
    # ------------------------------------------------------------------
    old_train = spark.table(f"{CATALOG}.{SCHEMA}.training_dataset")
    old_infer = spark.table(f"{CATALOG}.{SCHEMA}.inference_dataset")
    old_train_ids = id_set(old_train)
    old_infer_ids = id_set(old_infer)

    new_train_only_old = train_ids - old_train_ids
    old_train_only_new = old_train_ids - train_ids
    new_infer_only_old = infer_ids - old_infer_ids
    old_infer_only_new = old_infer_ids - infer_ids
    old_infer_in_new_train = old_infer_ids & train_ids

    # Kategorisasi 267 baris baru di training
    train_new_rows = raw.filter(F.col("id_mahasiswa").isin(list(new_train_only_old)))
    train_new_2022 = train_new_rows.filter(F.col("angkatan") == 2022).count()
    train_new_non2022 = train_new_rows.filter(F.col("angkatan") != 2022).count()
    train_new_gold_missing = train_new_rows.filter(F.col("sks").isNull()).count()

    # Kategorisasi 257 baris baru di inference
    infer_new_rows = raw.filter(F.col("id_mahasiswa").isin(list(new_infer_only_old)))
    infer_new_gold_missing = infer_new_rows.filter(F.col("sks").isNull()).count()

    # ------------------------------------------------------------------
    # Distribusi label
    # ------------------------------------------------------------------
    label_dist = {
        str(r["label"]): r["count"]
        for r in train_out.groupBy("label").count().orderBy("label").collect()
    }

    # ------------------------------------------------------------------
    # Tulis tabel Iceberg (create, bukan replace)
    # ------------------------------------------------------------------
    print("=" * 70)
    print("MENULIS TABEL ICEBERG V2")
    print("=" * 70)
    (
        train_out.writeTo(TRAINING_TABLE)
        .using("iceberg")
        .create()
    )
    (
        infer_out.writeTo(INFERENCE_TABLE)
        .using("iceberg")
        .create()
    )
    print(f"OK: {TRAINING_TABLE}")
    print(f"OK: {INFERENCE_TABLE}")

    # ------------------------------------------------------------------
    # Laporan
    # ------------------------------------------------------------------
    report = {
        "sumber": {
            "file": EXCEL_PATH,
            "rows": len(pdf),
            "unique_nim": int(pdf["id_mahasiswa"].nunique()),
            "duplicate_nim": int(len(pdf) - pdf["id_mahasiswa"].nunique()),
        },
        "training_v2": {
            "table": TRAINING_TABLE,
            "rows": train_out.count(),
            "unique_nim": len(train_ids),
            "duplicate_nim": train_out.count() - len(train_ids),
            "label_null": train_label_null,
            "status": train_status,
            "label_distribution": label_dist,
            "dedupe": train_dedup,
            "schema": {f.name: f.dataType.simpleString() for f in train_out.schema.fields},
        },
        "inference_v2": {
            "table": INFERENCE_TABLE,
            "rows": infer_out.count(),
            "unique_nim": len(infer_ids),
            "duplicate_nim": infer_out.count() - len(infer_ids),
            "angkatan": infer_angkatan,
            "status": infer_status,
            "label_nonnull": infer_label_nonnull,
            "dedupe": infer_dedup,
            "schema": {f.name: f.dataType.simpleString() for f in infer_out.schema.fields},
        },
        "validasi": {
            "overlap_nim": len(overlap),
            "training_label_null": train_label_null,
            "inference_label_nonnull": infer_label_nonnull,
            "inference_angkatan_di_luar_2022_2024": infer_angkatan_valid,
        },
        "rekonsiliasi": {
            "total_sumber": len(all_ids),
            "training": len(train_ids),
            "inference": len(infer_ids),
            "dikecualikan": len(excluded_ids),
            "cek_jumlah": len(train_ids) + len(infer_ids) + len(excluded_ids),
            "dikecualikan_per_status": excluded_by_status,
            "dikecualikan_per_kelompok_angkatan": excluded_by_angkatan_group,
            "dikecualikan_2022_2024": excluded_2022_2024,
            "dikecualikan_ip_null": excluded_ip_null,
        },
        "perbandingan_lama": {
            "lama_training": old_train.count(),
            "lama_inference": old_infer.count(),
            "baru_training": train_out.count(),
            "baru_inference": infer_out.count(),
            "selisih_training": train_out.count() - old_train.count(),
            "selisih_inference": infer_out.count() - old_infer.count(),
            "baru_training_only": len(new_train_only_old),
            "lama_training_only": len(old_train_only_new),
            "baru_inference_only": len(new_infer_only_old),
            "lama_inference_only": len(old_infer_only_new),
            "lama_inference_dan_baru_training": len(old_infer_in_new_train),
            "baru_training_angkatan_2022": train_new_2022,
            "baru_training_bukan_2022": train_new_non2022,
            "baru_training_tanpa_khs_gold": train_new_gold_missing,
            "baru_inference_tanpa_khs_gold": infer_new_gold_missing,
        },
    }

    report_path = OUTPUT_DIR / "split_v2_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    # Bukti contoh NIM (maks. 10 per kategori)
    def sample_ids(ids, n=10):
        return sorted(ids)[:n]

    evidence = {
        "training_only_vs_lama": sample_ids(new_train_only_old),
        "training_only_2022": sample_ids(
            set(
                r["id_mahasiswa"]
                for r in raw.filter(
                    F.col("id_mahasiswa").isin(list(new_train_only_old))
                    & (F.col("angkatan") == 2022)
                )
                .select("id_mahasiswa")
                .collect()
            )
        ),
        "training_only_bukan_2022": sample_ids(
            set(
                r["id_mahasiswa"]
                for r in raw.filter(
                    F.col("id_mahasiswa").isin(list(new_train_only_old))
                    & (F.col("angkatan") != 2022)
                )
                .select("id_mahasiswa")
                .collect()
            )
        ),
        "inference_only_vs_lama": sample_ids(new_infer_only_old),
        "lama_inference_only": sample_ids(old_infer_only_new),
        "dikecualikan": sample_ids(excluded_ids),
    }
    (OUTPUT_DIR / "split_v2_evidence.json").write_text(
        json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # CSV ringkas untuk audit
    write_csv(
        raw.filter(F.col("id_mahasiswa").isin(list(new_train_only_old))).select(
            "id_mahasiswa", "status_mahasiswa", "angkatan", "ip", "ipk",
            "total_sks", "sks", "sks_filled", "label", "sks_seharusnya", "selisih_sks",
        ),
        "baru_di_training_vs_lama.csv",
    )
    write_csv(
        raw.filter(F.col("id_mahasiswa").isin(list(new_infer_only_old))).select(
            "id_mahasiswa", "status_mahasiswa", "angkatan", "ip", "ipk",
            "total_sks", "sks", "sks_filled", "label", "sks_seharusnya", "selisih_sks",
        ),
        "baru_di_inference_vs_lama.csv",
    )
    write_csv(
        raw.filter(F.col("id_mahasiswa").isin(list(old_infer_only_new))).select(
            "id_mahasiswa", "status_mahasiswa", "angkatan", "ip", "ipk",
            "total_sks", "sks", "sks_filled", "label", "sks_seharusnya", "selisih_sks",
        ),
        "lama_di_inference_tidak_di_v2.csv",
    )
    write_csv(
        excluded.select(
            "id_mahasiswa", "status_mahasiswa", "angkatan", "ip", "ipk",
            "total_sks", "sks", "sks_filled", "label", "sks_seharusnya", "selisih_sks",
        ),
        "dikecualikan.csv",
    )

    print("=" * 70)
    print("HASIL SPLIT V2")
    print("=" * 70)
    print(f"training_v2  : {report['training_v2']['rows']} baris, "
          f"{report['training_v2']['unique_nim']} NIM unik, label {label_dist}")
    print(f"inference_v2 : {report['inference_v2']['rows']} baris, "
          f"{report['inference_v2']['unique_nim']} NIM unik, angkatan {infer_angkatan}")
    print(f"overlap NIM  : {len(overlap)}")
    print(f"rekonsiliasi : {report['rekonsiliasi']}")
    print(f"laporan      : {report_path}")
    print("=" * 70)

    spark.stop()


if __name__ == "__main__":
    main()
