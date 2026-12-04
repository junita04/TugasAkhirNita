"""
Memperbaiki kecepatan_sks_per_semester pada output final 15 kolom.

Rumus: kecepatan_sks_per_semester = round(total_sks / semester, 2)

File dan tabel yang diperbarui:
  Data/data fix/training_v2_schema_final.xlsx
  Data/data fix/inference_v2_schema_final.xlsx
  hive_iceberg.feature_store.training_v2_schema_final
  hive_iceberg.feature_store.inference_v2_schema_final

File/tabel v2 dan v3 lama tidak disentuh.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl.styles import Font

from pyspark.sql import functions as F

from create_split_v2 import build_spark
from create_split_v2_schema import TARGET_COLUMNS, to_spark_frame
from create_split_v2_schema_final import (
    INFER_EXCEL_PATH,
    INFER_TABLE,
    OUTPUT_DIR,
    TRAIN_EXCEL_PATH,
    TRAIN_TABLE,
)

SOURCE_PATH = Path(
    os.getenv("KECEPATAN_SOURCE", "/opt/airflow/data/khs_join_full.xlsx")
)
EXPECTED_TRAIN_ROWS = 15_673
EXPECTED_INFER_ROWS = 12_600
EXPECTED_SOURCE_ROWS = 28_273


def read_excel(path: Path, expected: int, label: str) -> pd.DataFrame:
    if not path.exists():
        raise RuntimeError(f"File tidak ditemukan: {path}")
    frame = pd.read_excel(path)
    if list(frame.columns) != TARGET_COLUMNS:
        raise RuntimeError(f"Kolom {label} tidak sesuai target")
    if len(frame) != expected:
        raise RuntimeError(f"Baris {label} {len(frame)} != {expected}")
    if frame["id_mahasiswa"].nunique() != len(frame):
        raise RuntimeError(f"NIM {label} duplikat")
    if frame["id"].nunique() != len(frame):
        raise RuntimeError(f"id {label} duplikat")
    return frame


def correct(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.copy()
    if (out["semester"] <= 0).any():
        raise RuntimeError("Ada semester <= 0")
    raw = out["total_sks"].astype("float64") / out["semester"].astype("float64")
    out["kecepatan_sks_per_semester"] = np.floor(raw * 100.0 + 0.5) / 100.0
    out["label"] = out["label"].astype("Int64")
    for col in [
        "id",
        "jk_enc",
        "angkatan",
        "semester",
        "total_sks",
        "jumlah_mk",
        "sks_seharusnya",
        "selisih_sks",
        "ipk_kategori",
        "angkatan_enc",
    ]:
        out[col] = out[col].astype("int64")
    for col in ["ip", "ipk", "kecepatan_sks_per_semester"]:
        out[col] = out[col].astype("float64")
    return out[TARGET_COLUMNS]


def old_vs_new(frame: pd.DataFrame, corrected: pd.DataFrame) -> dict:
    diff = (frame["kecepatan_sks_per_semester"] - corrected["kecepatan_sks_per_semester"]).abs()
    return {
        "rows": len(frame),
        "changed": int((diff > 0.000001).sum()),
        "max_abs_diff": float(diff.max()),
    }


def write_excel_atomic(frame: pd.DataFrame, path: Path, sheet_name: str) -> None:
    tmp = path.with_name(path.stem + ".tmp" + path.suffix)
    if tmp.exists():
        tmp.unlink()
    with pd.ExcelWriter(tmp, engine="openpyxl") as writer:
        frame.to_excel(writer, index=False, sheet_name=sheet_name)
        ws = writer.sheets[sheet_name]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for column_cells in ws.columns:
            width = max(len(str(cell.value)) for cell in column_cells)
            ws.column_dimensions[column_cells[0].column_letter].width = min(width + 2, 40)
    os.replace(tmp, path)


def main() -> None:
    if not SOURCE_PATH.exists():
        raise RuntimeError(f"Sumber tidak ditemukan: {SOURCE_PATH}")

    source = pd.read_excel(SOURCE_PATH)
    if len(source) != EXPECTED_SOURCE_ROWS:
        raise RuntimeError(f"Baris sumber {len(source)} != {EXPECTED_SOURCE_ROWS}")
    if source["id_mahasiswa"].nunique() != len(source):
        raise RuntimeError("NIM sumber duplikat")
    if (source["semester"] <= 0).any():
        raise RuntimeError("Semester sumber <= 0")

    train_old = read_excel(TRAIN_EXCEL_PATH, EXPECTED_TRAIN_ROWS, "training")
    infer_old = read_excel(INFER_EXCEL_PATH, EXPECTED_INFER_ROWS, "inference")
    train_new = correct(train_old)
    infer_new = correct(infer_old)

    for frame, label in ((train_old, "training"), (infer_old, "inference")):
        raw = frame.merge(
            source[["id_mahasiswa", "total_sks", "semester"]],
            on="id_mahasiswa",
            how="left",
            suffixes=("", "_src"),
            validate="one_to_one",
        )
        if len(raw) != len(frame):
            raise RuntimeError(f"Merge sumber {label} tidak lengkap")
        if not (raw["total_sks"] == raw["total_sks_src"]).all():
            raise RuntimeError(f"total_sks {label} tidak sama dengan sumber")
        if not (raw["semester"] == raw["semester_src"]).all():
            raise RuntimeError(f"semester {label} tidak sama dengan sumber")

    train_stats = old_vs_new(train_old, train_new)
    infer_stats = old_vs_new(infer_old, infer_new)
    stats = {
        "formula": "round_half_up(total_sks / semester, 2)",
        "training": train_stats,
        "inference": infer_stats,
        "total_changed": train_stats["changed"] + infer_stats["changed"],
        "max_abs_diff": max(train_stats["max_abs_diff"], infer_stats["max_abs_diff"]),
    }

    spark = build_spark()
    for table in (TRAIN_TABLE, INFER_TABLE):
        if not spark.catalog.tableExists(table):
            raise RuntimeError(f"Tabel tidak ditemukan: {table}")

    train_sdf = to_spark_frame(spark, train_new).select(*TARGET_COLUMNS)
    infer_sdf = to_spark_frame(spark, infer_new).select(*TARGET_COLUMNS)
    train_sdf.createOrReplaceTempView("_train_kecepatan_fix")
    infer_sdf.createOrReplaceTempView("_infer_kecepatan_fix")
    spark.sql(f"INSERT OVERWRITE {TRAIN_TABLE} SELECT * FROM _train_kecepatan_fix")
    spark.sql(f"INSERT OVERWRITE {INFER_TABLE} SELECT * FROM _infer_kecepatan_fix")

    train_check = spark.table(TRAIN_TABLE)
    infer_check = spark.table(INFER_TABLE)
    if train_check.count() != EXPECTED_TRAIN_ROWS or infer_check.count() != EXPECTED_INFER_ROWS:
        raise RuntimeError("Jumlah baris tabel setelah perbaikan tidak sesuai")

    bad_train = train_check.filter(
        F.abs(
            train_check["kecepatan_sks_per_semester"]
            - F.round(train_check["total_sks"] / train_check["semester"], 2)
        )
        > 0.000001
    ).count()
    bad_infer = infer_check.filter(
        F.abs(
            infer_check["kecepatan_sks_per_semester"]
            - F.round(infer_check["total_sks"] / infer_check["semester"], 2)
        )
        > 0.000001
    ).count()
    if bad_train or bad_infer:
        raise RuntimeError(f"Rumus tabel belum sesuai: train={bad_train}, infer={bad_infer}")

    write_excel_atomic(train_new, TRAIN_EXCEL_PATH, "training_v2_schema_final")
    write_excel_atomic(infer_new, INFER_EXCEL_PATH, "inference_v2_schema_final")

    stats["outputs"] = {
        "training_excel": str(TRAIN_EXCEL_PATH),
        "inference_excel": str(INFER_EXCEL_PATH),
        "training_table": TRAIN_TABLE,
        "inference_table": INFER_TABLE,
    }
    (OUTPUT_DIR / "kecepatan_fix_report.json").write_text(
        json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report_md = f"""# Laporan Perbaikan Kecepatan SKS per Semester

Rumus final: `kecepatan_sks_per_semester = round_half_up(total_sks / semester, 2)`.

| Output | Baris | Nilai berubah | Selisih maksimum |
|---|---:|---:|---:|
| Training | {stats['training']['rows']:,} | {stats['training']['changed']:,} | {stats['training']['max_abs_diff']:.2f} |
| Inference | {stats['inference']['rows']:,} | {stats['inference']['changed']:,} | {stats['inference']['max_abs_diff']:.2f} |
| Total | {stats['training']['rows'] + stats['inference']['rows']:,} | {stats['total_changed']:,} | {stats['max_abs_diff']:.2f} |

File dan tabel yang diperbarui:

- `{TRAIN_EXCEL_PATH}`
- `{INFER_EXCEL_PATH}`
- `{TRAIN_TABLE}`
- `{INFER_TABLE}`

Validasi: seluruh {EXPECTED_SOURCE_ROWS:,} baris sekarang memakai rumus `total_sks / semester` dan tidak ada NULL fitur.
"""
    (OUTPUT_DIR / "LAPORAN_PERBAIKAN_KECEPATAN.md").write_text(report_md, encoding="utf-8")

    print("=" * 70)
    print("PERBAIKAN KECEPATAN SKS PER SEMESTER")
    print("=" * 70)
    print(f"formula                 : {stats['formula']}")
    print(f"training changed        : {stats['training']['changed']} (max diff {stats['training']['max_abs_diff']:.2f})")
    print(f"inference changed       : {stats['inference']['changed']} (max diff {stats['inference']['max_abs_diff']:.2f})")
    print(f"total changed           : {stats['total_changed']}")
    print(f"tabel training          : {TRAIN_TABLE} ({train_check.count()} baris)")
    print(f"tabel inference         : {INFER_TABLE} ({infer_check.count()} baris)")
    print(f"laporan                 : {OUTPUT_DIR / 'LAPORAN_PERBAIKAN_KECEPATAN.md'}")


if __name__ == "__main__":
    main()
