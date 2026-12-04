"""
Tahap 3 - Split final:
  * training_v3  = label non-kosong, fitur lengkap, angkatan <= 2021.
  * inference_v3 = angkatan 2022-2024, fitur lengkap, termasuk 99 Lulus 2022.

Perbedaan utama dari v2:
  * 99 Lulus angkatan 2022 dipindahkan dari training_v2 ke inference_v3.
  * Training v3 tidak lagi memuat angkatan 2022.

Tidak menimpa tabel/file v2 atau tabel lama.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
from openpyxl.styles import Font
from pyspark.sql import functions as F

from create_split_v2 import (
    CATALOG,
    FEATURE_COLUMNS,
    INFERENCE_SCHEMA,
    SCHEMA,
    TRAINING_SCHEMA,
    build_spark,
    cast_features,
    dedupe,
    derive_features,
    id_set,
    read_source,
    to_spark,
)

TRAINING_TABLE = f"{CATALOG}.{SCHEMA}.training_v3"
INFERENCE_TABLE = f"{CATALOG}.{SCHEMA}.inference_v3"
V2_TRAINING_TABLE = f"{CATALOG}.{SCHEMA}.training_v2"
V2_INFERENCE_TABLE = f"{CATALOG}.{SCHEMA}.inference_v2"
OLD_TRAINING_TABLE = f"{CATALOG}.{SCHEMA}.training_dataset"
OLD_INFERENCE_TABLE = f"{CATALOG}.{SCHEMA}.inference_dataset"

OUTPUT_DIR = Path(os.getenv("SPLIT_V3_OUTPUT_DIR", "/opt/airflow/results/split_v3"))
EXCEL_DIR = Path(os.getenv("SPLIT_V3_EXCEL_DIR", "/opt/airflow/data/data fix"))

EXPECTED_TRAIN = 15673
EXPECTED_INFER = 12600
EXPECTED_EXCLUDED = 4430
EXPECTED_TOTAL = 32703
EXPECTED_MOVED = 99


def null_feature_count(df) -> int:
    expr = None
    for col in FEATURE_COLUMNS:
        cond = F.col(col).isNull()
        expr = cond if expr is None else expr | cond
    return df.filter(expr).count()


def write_excel(df, path: Path, sheet: str):
    if path.exists():
        raise RuntimeError(f"File sudah ada, tidak ditimpa: {path}")
    pdf = df.orderBy("id_mahasiswa").toPandas()
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pdf.to_excel(writer, index=False, sheet_name=sheet)
        ws = writer.sheets[sheet]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for column_cells in ws.columns:
            width = max(len(str(c.value)) for c in column_cells)
            ws.column_dimensions[column_cells[0].column_letter].width = min(width + 2, 40)
    check = pd.read_excel(path)
    if len(check) != len(pdf) or list(check.columns) != list(pdf.columns):
        raise RuntimeError(f"Validasi baca ulang Excel gagal: {path}")
    return pdf


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    spark = build_spark()

    for tbl in (TRAINING_TABLE, INFERENCE_TABLE):
        if spark.catalog.tableExists(tbl):
            raise RuntimeError(f"Tabel {tbl} sudah ada. Script dihentikan.")

    print("=" * 70)
    print("SPLIT V3 - MEMBACA SUMBER EXCEL")
    print("=" * 70)
    pdf = read_source()
    raw = cast_features(derive_features(to_spark(spark, pdf)))
    raw.cache()
    print(f"Excel rows          : {len(pdf)}")
    print(f"Excel unique NIM    : {pdf['id_mahasiswa'].nunique()}")
    print(f"Excel duplicate NIM : {len(pdf) - pdf['id_mahasiswa'].nunique()}")

    # Training: hanya angkatan <= 2021, sehingga 99 Lulus 2022 tidak masuk.
    train = raw.filter(
        F.col("status_u").isin("AKTIF", "LULUS")
        & F.col("label").isNotNull()
        & (F.col("angkatan") <= 2021)
    )
    for col in FEATURE_COLUMNS:
        train = train.filter(F.col(col).isNotNull())

    # Inference: semua angkatan 2022-2024 dengan fitur lengkap,
    # termasuk 99 Lulus 2022 yang sudah berlabel.
    infer = raw.filter(F.col("angkatan").between(2022, 2024))
    for col in FEATURE_COLUMNS:
        infer = infer.filter(F.col(col).isNotNull())

    train, train_dedup = dedupe(train, "training")
    infer, infer_dedup = dedupe(infer, "inference")

    train_out = train.select("id_mahasiswa", *FEATURE_COLUMNS, "label")
    infer_out = infer.select("id_mahasiswa", *FEATURE_COLUMNS)

    for name, df, expected in [
        ("training_v3", train_out, TRAINING_SCHEMA),
        ("inference_v3", infer_out, INFERENCE_SCHEMA),
    ]:
        got = {f.name: f.dataType.simpleString() for f in df.schema.fields}
        exp = {f.name: f.dataType.simpleString() for f in expected.fields}
        if got != exp:
            raise RuntimeError(f"Skema {name} tidak sesuai. got={got} expected={exp}")

    train_ids = id_set(train_out)
    infer_ids = id_set(infer_out)
    overlap = train_ids & infer_ids

    train_label_null = train_out.filter(F.col("label").isNull()).count()
    train_status = {
        r["status_u"]: r["count"]
        for r in train.select("status_u").groupBy("status_u").count().collect()
    }
    train_angkatan_max = train.agg(F.max("angkatan")).collect()[0][0]
    train_label_dist = {
        str(r["label"]): r["count"]
        for r in train_out.groupBy("label").count().orderBy("label").collect()
    }
    train_null_features = null_feature_count(train_out)

    infer_status = {
        r["status_u"]: r["count"]
        for r in infer.select("status_u").groupBy("status_u").count().collect()
    }
    infer_angkatan = {
        int(r["angkatan"]): r["count"]
        for r in infer_out.groupBy("angkatan").count().orderBy("angkatan").collect()
    }
    infer_label_nonnull = infer.filter(F.col("label").isNotNull()).count()
    infer_label_null = infer.filter(F.col("label").isNull()).count()
    infer_label_bad = infer.filter(
        F.col("label").isNotNull()
        & ~((F.col("angkatan") == 2022) & (F.col("status_u") == "LULUS"))
    ).count()
    infer_angkatan_bad = infer.filter(~F.col("angkatan").between(2022, 2024)).count()
    infer_null_features = null_feature_count(infer_out)

    if overlap:
        raise RuntimeError(f"Overlap NIM: {len(overlap)}")
    if train_label_null:
        raise RuntimeError(f"Training label NULL: {train_label_null}")
    if train_angkatan_max > 2021:
        raise RuntimeError(f"Training masih memuat angkatan {train_angkatan_max}")
    if set(train_status) - {"AKTIF", "LULUS"}:
        raise RuntimeError(f"Status training tidak valid: {train_status}")
    if set(infer_status) - {"AKTIF", "LULUS"}:
        raise RuntimeError(f"Status inference tidak valid: {infer_status}")
    if infer_label_nonnull != EXPECTED_MOVED:
        raise RuntimeError(f"Label 2022 di inference: {infer_label_nonnull}, expected {EXPECTED_MOVED}")
    if infer_label_bad:
        raise RuntimeError(f"Label inference bukan Lulus 2022: {infer_label_bad}")
    if infer_angkatan_bad:
        raise RuntimeError(f"Angkatan inference di luar 2022-2024: {infer_angkatan_bad}")
    if train_null_features or infer_null_features:
        raise RuntimeError(
            f"Fitur NULL: training={train_null_features}, inference={infer_null_features}"
        )

    # Rekonsiliasi
    all_ids = id_set(raw)
    excluded_ids = all_ids - train_ids - infer_ids
    excluded = raw.filter(F.col("id_mahasiswa").isin(list(excluded_ids)))
    excluded_by_status = {
        r["status_u"]: r["count"]
        for r in excluded.groupBy("status_u").count().orderBy("status_u").collect()
    }
    excluded_by_angkatan = {
        r["grp"]: r["count"]
        for r in excluded.groupBy(
            F.when(F.col("angkatan") <= 2021, F.lit("2012-2021"))
            .otherwise(F.lit("2022-2024"))
            .alias("grp")
        ).count().collect()
    }
    excluded_2022_2024 = excluded.filter(F.col("angkatan").between(2022, 2024)).count()

    if len(train_ids) != EXPECTED_TRAIN:
        raise RuntimeError(f"Training {len(train_ids)} != {EXPECTED_TRAIN}")
    if len(infer_ids) != EXPECTED_INFER:
        raise RuntimeError(f"Inference {len(infer_ids)} != {EXPECTED_INFER}")
    if len(excluded_ids) != EXPECTED_EXCLUDED:
        raise RuntimeError(f"Excluded {len(excluded_ids)} != {EXPECTED_EXCLUDED}")
    if len(train_ids) + len(infer_ids) + len(excluded_ids) != EXPECTED_TOTAL:
        raise RuntimeError("Rekonsiliasi total gagal")

    # Perbandingan dengan v2: 99 Lulus 2022 pindah training -> inference.
    v2_train_ids = id_set(spark.table(V2_TRAINING_TABLE))
    v2_infer_ids = id_set(spark.table(V2_INFERENCE_TABLE))
    v2_train_only = v2_train_ids - train_ids
    v3_train_only = train_ids - v2_train_ids
    v3_infer_only = infer_ids - v2_infer_ids
    v2_infer_only = v2_infer_ids - infer_ids
    moved_ids = v2_train_only & v3_infer_only
    moved = raw.filter(F.col("id_mahasiswa").isin(list(moved_ids)))
    moved_status = {
        r["status_u"]: r["count"]
        for r in moved.groupBy("status_u").count().collect()
    }
    moved_angkatan = {
        int(r["angkatan"]): r["count"]
        for r in moved.groupBy("angkatan").count().collect()
    }
    moved_label = {
        str(r["label"]): r["count"]
        for r in moved.groupBy("label").count().collect()
    }
    if (
        len(v2_train_only) != EXPECTED_MOVED
        or len(v3_infer_only) != EXPECTED_MOVED
        or moved_ids != v2_train_only
        or moved_ids != v3_infer_only
        or moved_status != {"LULUS": EXPECTED_MOVED}
        or moved_angkatan != {2022: EXPECTED_MOVED}
    ):
        raise RuntimeError("Pemindahan 99 Lulus 2022 tidak konsisten")

    # Perbandingan dengan tabel lama
    old_train_ids = id_set(spark.table(OLD_TRAINING_TABLE))
    old_infer_ids = id_set(spark.table(OLD_INFERENCE_TABLE))
    v3_train_only_old = train_ids - old_train_ids
    old_train_only_v3 = old_train_ids - train_ids
    v3_infer_only_old = infer_ids - old_infer_ids
    old_infer_only_v3 = old_infer_ids - infer_ids

    old_infer_in_v3_infer = old_infer_ids & infer_ids
    old_infer_in_v3_train = old_infer_ids & train_ids

    # Rincian 168 baru di training dan 262 baru di inference
    train_new_old = raw.filter(F.col("id_mahasiswa").isin(list(v3_train_only_old)))
    infer_new_old = raw.filter(F.col("id_mahasiswa").isin(list(v3_infer_only_old)))
    train_new_status = {
        r["status_u"]: r["count"]
        for r in train_new_old.groupBy("status_u").count().collect()
    }
    infer_new_status = {
        r["status_u"]: r["count"]
        for r in infer_new_old.groupBy("status_u").count().collect()
    }
    train_new_no_khs = train_new_old.filter(F.col("sks").isNull()).count()
    infer_new_no_khs = infer_new_old.filter(F.col("sks").isNull()).count()

    # Tulis tabel
    print("=" * 70)
    print("MENULIS TABEL ICEBERG V3")
    print("=" * 70)
    train_out.writeTo(TRAINING_TABLE).using("iceberg").create()
    infer_out.writeTo(INFERENCE_TABLE).using("iceberg").create()
    print(f"OK: {TRAINING_TABLE}")
    print(f"OK: {INFERENCE_TABLE}")

    # Ekspor Excel
    print("=" * 70)
    print("MENULIS EXCEL V3")
    print("=" * 70)
    EXCEL_DIR.mkdir(parents=True, exist_ok=True)
    train_excel = EXCEL_DIR / "training_v3.xlsx"
    infer_excel = EXCEL_DIR / "inference_v3.xlsx"
    write_excel(train_out, train_excel, "training_v3")
    write_excel(infer_out, infer_excel, "inference_v3")
    print(f"OK: {train_excel}")
    print(f"OK: {infer_excel}")

    # Label 99 Lulus 2022 untuk audit/evaluasi (inference table tetap 11 kolom).
    moved_audit = moved.select(
        "id_mahasiswa", "status_u", "angkatan", "ip", "ipk",
        "total_sks", "jumlah_mk", "sks_seharusnya", "selisih_sks",
        "kecepatan_sks_per_semester", "ipk_kategori", "label",
    )
    moved_audit_pd = moved_audit.orderBy("id_mahasiswa").toPandas()
    moved_audit_path = OUTPUT_DIR / "inference_v3_lulus_2022_99.csv"
    moved_audit_pd.to_csv(moved_audit_path, index=False)

    report = {
        "sumber": {
            "file": "/opt/airflow/data/khs_join_full(1).xlsx",
            "rows": len(pdf),
            "unique_nim": int(pdf["id_mahasiswa"].nunique()),
            "duplicate_nim": int(len(pdf) - pdf["id_mahasiswa"].nunique()),
        },
        "training_v3": {
            "table": TRAINING_TABLE,
            "rows": len(train_ids),
            "unique_nim": len(train_ids),
            "label_null": train_label_null,
            "label_distribution": train_label_dist,
            "status": train_status,
            "angkatan_max": int(train_angkatan_max),
            "null_features": train_null_features,
            "dedupe": train_dedup,
        },
        "inference_v3": {
            "table": INFERENCE_TABLE,
            "rows": len(infer_ids),
            "unique_nim": len(infer_ids),
            "angkatan": infer_angkatan,
            "status": infer_status,
            "label_nonnull": infer_label_nonnull,
            "label_null": infer_label_null,
            "null_features": infer_null_features,
            "dedupe": infer_dedup,
        },
        "validasi": {
            "overlap_nim": len(overlap),
            "training_label_null": train_label_null,
            "training_angkatan_max": int(train_angkatan_max),
            "inference_label_nonnull": infer_label_nonnull,
            "inference_label_null": infer_label_null,
            "inference_label_bukan_lulus_2022": infer_label_bad,
            "inference_angkatan_di_luar_2022_2024": infer_angkatan_bad,
        },
        "rekonsiliasi": {
            "total_sumber": len(all_ids),
            "training": len(train_ids),
            "inference": len(infer_ids),
            "dikecualikan": len(excluded_ids),
            "cek_jumlah": len(train_ids) + len(infer_ids) + len(excluded_ids),
            "dikecualikan_per_status": excluded_by_status,
            "dikecualikan_per_angkatan": excluded_by_angkatan,
            "dikecualikan_2022_2024": excluded_2022_2024,
        },
        "pindah_dari_v2": {
            "dari_training_v2_ke_inference_v3": len(moved_ids),
            "status": moved_status,
            "angkatan": moved_angkatan,
            "label": moved_label,
            "training_v2_only": len(v2_train_only),
            "training_v3_only": len(v3_train_only),
            "inference_v2_only": len(v2_infer_only),
            "inference_v3_only": len(v3_infer_only),
            "v2_training": len(v2_train_ids),
            "v2_inference": len(v2_infer_ids),
            "v3_training": len(train_ids),
            "v3_inference": len(infer_ids),
        },
        "perbandingan_lama": {
            "lama_training": len(old_train_ids),
            "lama_inference": len(old_infer_ids),
            "v3_training": len(train_ids),
            "v3_inference": len(infer_ids),
            "selisih_training": len(train_ids) - len(old_train_ids),
            "selisih_inference": len(infer_ids) - len(old_infer_ids),
            "v3_training_only": len(v3_train_only_old),
            "lama_training_only": len(old_train_only_v3),
            "v3_inference_only": len(v3_infer_only_old),
            "lama_inference_only": len(old_infer_only_v3),
            "lama_inference_di_v3_inference": len(old_infer_in_v3_infer),
            "lama_inference_di_v3_training": len(old_infer_in_v3_train),
            "training_baru_status": train_new_status,
            "inference_baru_status": infer_new_status,
            "training_baru_tanpa_khs_gold": train_new_no_khs,
            "inference_baru_tanpa_khs_gold": infer_new_no_khs,
        },
    }

    report_path = OUTPUT_DIR / "split_v3_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    raw.filter(F.col("id_mahasiswa").isin(list(v3_train_only_old))).select(
        "id_mahasiswa", "status_mahasiswa", "angkatan", "ip", "ipk",
        "total_sks", "sks", "sks_filled", "label",
    ).orderBy("id_mahasiswa").toPandas().to_csv(
        OUTPUT_DIR / "baru_di_training_v3_vs_lama.csv", index=False
    )
    raw.filter(F.col("id_mahasiswa").isin(list(v3_infer_only_old))).select(
        "id_mahasiswa", "status_mahasiswa", "angkatan", "ip", "ipk",
        "total_sks", "sks", "sks_filled", "label",
    ).orderBy("id_mahasiswa").toPandas().to_csv(
        OUTPUT_DIR / "baru_di_inference_v3_vs_lama.csv", index=False
    )
    excluded.select(
        "id_mahasiswa", "status_mahasiswa", "angkatan", "ip", "ipk",
        "total_sks", "sks", "sks_filled", "label",
    ).orderBy("id_mahasiswa").toPandas().to_csv(
        OUTPUT_DIR / "dikecualikan.csv", index=False
    )

    print("=" * 70)
    print("HASIL SPLIT V3")
    print("=" * 70)
    print(f"training_v3  : {len(train_ids)} baris, label {train_label_dist}, status {train_status}")
    print(f"inference_v3 : {len(infer_ids)} baris, angkatan {infer_angkatan}")
    print(f"inference label: nonnull={infer_label_nonnull} (Lulus 2022), null={infer_label_null}")
    print(f"overlap NIM   : {len(overlap)}")
    print(f"pindah v2->v3 : {len(moved_ids)} Lulus 2022")
    print(f"rekonsiliasi  : {len(train_ids)} + {len(infer_ids)} + {len(excluded_ids)} = {len(all_ids)}")
    print(f"laporan       : {report_path}")
    print(f"audit 99      : {moved_audit_path}")
    print("=" * 70)

    spark.stop()


if __name__ == "__main__":
    main()
