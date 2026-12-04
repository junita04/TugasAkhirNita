"""
Split final 15 kolom: 99 Lulus 2022 dipindahkan dari pelatihan ke inferensi.

Sumber baris/label/raw : Data/khs_join_full.xlsx
Sumber fitur turunan   : training_v2.xlsx + inference_v2.xlsx
Sumber id/angkatan_enc : file lama 27.843 baris + derivasi 430 baris.

Output baru:
  Data/data fix/training_v2_schema_final.xlsx
  Data/data fix/inference_v2_schema_final.xlsx
  hive_iceberg.feature_store.training_v2_schema_final
  hive_iceberg.feature_store.inference_v2_schema_final
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
from openpyxl.styles import Font
from pyspark.sql.types import (
    DoubleType,
    IntegerType,
    StringType,
    StructField,
    StructType,
)

from create_split_v2 import build_spark
from create_split_v2_schema import (
    CATALOG,
    FEATURE_COLUMNS,
    OLD_INFER_PATH,
    OLD_TRAIN_PATH,
    SCHEMA,
    SOURCE_COLUMNS,
    SOURCE_PATH,
    TARGET_COLUMNS,
    V2_INFER_PATH,
    V2_TRAIN_PATH,
    build_target,
    read_inputs,
    to_spark_frame,
    validate_inputs,
)

TRAIN_EXCEL_PATH = Path(
    os.getenv(
        "SPLIT_V2_SCHEMA_FINAL_TRAIN_EXCEL",
        "/opt/airflow/data/data fix/training_v2_schema_final.xlsx",
    )
)
INFER_EXCEL_PATH = Path(
    os.getenv(
        "SPLIT_V2_SCHEMA_FINAL_INFER_EXCEL",
        "/opt/airflow/data/data fix/inference_v2_schema_final.xlsx",
    )
)
OUTPUT_DIR = Path(
    os.getenv("SPLIT_V2_SCHEMA_FINAL_OUTPUT_DIR", "/opt/airflow/results/split_v2_schema_final")
)

TRAIN_TABLE = f"{CATALOG}.{SCHEMA}.training_v2_schema_final"
INFER_TABLE = f"{CATALOG}.{SCHEMA}.inference_v2_schema_final"

EXPECTED_SOURCE_ROWS = 28_273
EXPECTED_TRAIN_ROWS = 15_673
EXPECTED_INFER_ROWS = 12_600
EXPECTED_MOVED_ROWS = 99
EXPECTED_OLD_TRAIN_ROWS = 15_505
EXPECTED_OLD_INFER_ROWS = 12_338

SPARK_SCHEMA = StructType(
    [
        StructField("id", IntegerType(), False),
        StructField("id_mahasiswa", StringType(), False),
        StructField("jk_enc", IntegerType(), True),
        StructField("angkatan", IntegerType(), True),
        StructField("semester", IntegerType(), True),
        StructField("ip", DoubleType(), True),
        StructField("ipk", DoubleType(), True),
        StructField("total_sks", IntegerType(), True),
        StructField("jumlah_mk", IntegerType(), True),
        StructField("sks_seharusnya", IntegerType(), True),
        StructField("selisih_sks", IntegerType(), True),
        StructField("label", IntegerType(), True),
        StructField("kecepatan_sks_per_semester", DoubleType(), True),
        StructField("ipk_kategori", IntegerType(), True),
        StructField("angkatan_enc", IntegerType(), True),
    ]
)


def norm(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy().sort_values("id").reset_index(drop=True)
    for col in ["id", "jk_enc", "angkatan", "semester", "total_sks", "jumlah_mk", "sks_seharusnya", "selisih_sks", "ipk_kategori", "angkatan_enc"]:
        frame[col] = frame[col].astype("int64")
    for col in ["ip", "ipk", "kecepatan_sks_per_semester"]:
        frame[col] = frame[col].astype("float64")
    frame["label"] = frame["label"].astype("Int64")
    return frame[TARGET_COLUMNS]


def write_excel(frame: pd.DataFrame, path: Path, sheet_name: str) -> None:
    if path.exists():
        raise RuntimeError(f"File sudah ada, tidak ditimpa: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        frame.to_excel(writer, index=False, sheet_name=sheet_name)
        ws = writer.sheets[sheet_name]
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for column_cells in ws.columns:
            width = max(len(str(cell.value)) for cell in column_cells)
            ws.column_dimensions[column_cells[0].column_letter].width = min(width + 2, 40)


def main() -> None:
    for path in (TRAIN_EXCEL_PATH, INFER_EXCEL_PATH):
        if path.exists():
            raise RuntimeError(f"File sudah ada, tidak ditimpa: {path}")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    source, v2_train, v2_infer, old_train, old_infer = read_inputs()
    v2 = pd.concat([v2_train, v2_infer], ignore_index=True)
    old = pd.concat(
        [
            old_train[["id_mahasiswa", "id", "angkatan_enc"]],
            old_infer[["id_mahasiswa", "id", "angkatan_enc"]],
        ],
        ignore_index=True,
    )
    validate_inputs(source, v2, old)

    train_v2, infer_v2 = build_target(source, v2, old)
    moved = train_v2[train_v2["angkatan"] == 2022].copy()
    train = norm(train_v2[train_v2["angkatan"] <= 2021])
    infer = norm(pd.concat([infer_v2, moved], ignore_index=True))

    if len(moved) != EXPECTED_MOVED_ROWS:
        raise RuntimeError(f"Baris 2022 yang dipindahkan {len(moved)} != {EXPECTED_MOVED_ROWS}")
    moved_source = source[source["id_mahasiswa"].isin(moved["id_mahasiswa"])]
    if set(moved_source["status_mahasiswa"].str.upper()) != {"LULUS"}:
        raise RuntimeError("Baris yang dipindahkan bukan Lulus")
    if set(moved["label"].dropna().astype(int)) != {0}:
        raise RuntimeError("Label baris yang dipindahkan bukan 0")

    if len(train) != EXPECTED_TRAIN_ROWS:
        raise RuntimeError(f"Training {len(train)} != {EXPECTED_TRAIN_ROWS}")
    if len(infer) != EXPECTED_INFER_ROWS:
        raise RuntimeError(f"Inference {len(infer)} != {EXPECTED_INFER_ROWS}")
    if set(train["id_mahasiswa"]) & set(infer["id_mahasiswa"]):
        raise RuntimeError("Ada irisan NIM")
    if train["id"].duplicated().any() or infer["id"].duplicated().any():
        raise RuntimeError("Ada duplikat id")
    if train["id_mahasiswa"].duplicated().any() or infer["id_mahasiswa"].duplicated().any():
        raise RuntimeError("Ada duplikat NIM")
    if train["label"].isna().any():
        raise RuntimeError("Label training NULL")
    if train["angkatan"].max() > 2021:
        raise RuntimeError("Training masih memuat angkatan 2022+")
    if not infer["angkatan"].between(2022, 2024).all():
        raise RuntimeError("Inference di luar 2022-2024")
    if infer["label"].notna().sum() != EXPECTED_MOVED_ROWS:
        raise RuntimeError("Jumlah label inferensi bukan 99")
    if not (infer.loc[infer["label"].notna(), "angkatan"] == 2022).all():
        raise RuntimeError("Label inferensi bukan dari angkatan 2022")
    if infer[FEATURE_COLUMNS].isna().any().any() or train[FEATURE_COLUMNS].isna().any().any():
        raise RuntimeError("Fitur NULL")
    if list(train.columns) != TARGET_COLUMNS or list(infer.columns) != TARGET_COLUMNS:
        raise RuntimeError("Kolom output tidak sesuai target")

    all_ids = set(train["id"]) | set(infer["id"])
    if all_ids != set(range(1, EXPECTED_SOURCE_ROWS + 1)):
        raise RuntimeError("Union id tidak lengkap 1..28.273")

    validation = {
        "source_rows": len(source),
        "training_rows": len(train),
        "inference_rows": len(infer),
        "excluded_rows": len(source) - len(train) - len(infer),
        "moved_rows": len(moved),
        "training_unique_nim": int(train["id_mahasiswa"].nunique()),
        "inference_unique_nim": int(infer["id_mahasiswa"].nunique()),
        "training_duplicate_nim": int(len(train) - train["id_mahasiswa"].nunique()),
        "inference_duplicate_nim": int(len(infer) - infer["id_mahasiswa"].nunique()),
        "overlap_nim": len(set(train["id_mahasiswa"]) & set(infer["id_mahasiswa"])),
        "training_label_distribution": {str(k): int(v) for k, v in train["label"].value_counts().sort_index().items()},
        "inference_label_not_null": int(infer["label"].notna().sum()),
        "inference_label_null": int(infer["label"].isna().sum()),
        "inference_label_distribution": {str(k): int(v) for k, v in infer["label"].dropna().value_counts().sort_index().items()},
        "inference_angkatan": {str(int(k)): int(v) for k, v in infer["angkatan"].value_counts().sort_index().items()},
        "training_angkatan_max": int(train["angkatan"].max()),
        "training_null_features": int(train[FEATURE_COLUMNS].isna().sum().sum()),
        "inference_null_features": int(infer[FEATURE_COLUMNS].isna().sum().sum()),
        "old_training_rows": len(old_train),
        "old_inference_rows": len(old_infer),
        "old_total_rows": len(old),
        "delta_training_vs_old": len(train) - len(old_train),
        "delta_inference_vs_old": len(infer) - len(old_infer),
        "delta_total_vs_old": len(train) + len(infer) - len(old),
        "v2_schema_training_rows": 15_772,
        "v2_schema_inference_rows": 12_501,
        "delta_training_vs_v2_schema": len(train) - 15_772,
        "delta_inference_vs_v2_schema": len(infer) - 12_501,
        "columns": TARGET_COLUMNS,
        "outputs": {
            "training_excel": str(TRAIN_EXCEL_PATH),
            "inference_excel": str(INFER_EXCEL_PATH),
            "training_table": TRAIN_TABLE,
            "inference_table": INFER_TABLE,
        },
    }
    if validation["inference_label_distribution"] != {"0": 99}:
        raise RuntimeError("Distribusi label inferensi tidak sesuai")

    write_excel(train, TRAIN_EXCEL_PATH, "training_v2_schema_final")
    write_excel(infer, INFER_EXCEL_PATH, "inference_v2_schema_final")

    spark = build_spark()
    for table in (TRAIN_TABLE, INFER_TABLE):
        if spark.catalog.tableExists(table):
            raise RuntimeError(f"Tabel sudah ada, tidak ditimpa: {table}")

    to_spark_frame(spark, train).select(*TARGET_COLUMNS).writeTo(TRAIN_TABLE).using("iceberg").create()
    to_spark_frame(spark, infer).select(*TARGET_COLUMNS).writeTo(INFER_TABLE).using("iceberg").create()

    train_count = spark.table(TRAIN_TABLE).count()
    infer_count = spark.table(INFER_TABLE).count()
    if train_count != len(train) or infer_count != len(infer):
        raise RuntimeError("Jumlah baris tabel tidak sama dengan DataFrame")

    report_path = OUTPUT_DIR / "split_v2_schema_final_report.json"
    report_path.write_text(json.dumps(validation, indent=2, ensure_ascii=False), encoding="utf-8")
    moved[["id", "id_mahasiswa", "angkatan", "angkatan_enc", "label"]].to_csv(
        OUTPUT_DIR / "moved_99_lulus_2022.csv", index=False
    )

    report_md = f"""# Laporan Split V2 Schema Final 15 Kolom

Sumber baris/label/raw: `{SOURCE_PATH}`
Sumber fitur turunan: `{V2_TRAIN_PATH}` dan `{V2_INFER_PATH}`
Sumber `id`/`angkatan_enc`: file lama 27.843 baris; 430 baris baru memakai derivasi yang disetujui.

## Hasil

| Output | Baris | Kolom |
|---|---:|---:|
| `training_v2_schema_final` | {validation['training_rows']:,} | 15 |
| `inference_v2_schema_final` | {validation['inference_rows']:,} | 15 |
| Dikecualikan | {validation['excluded_rows']:,} | - |
| Total sumber | {validation['source_rows']:,} | - |

Rekonsiliasi: {validation['training_rows']:,} + {validation['inference_rows']:,} + {validation['excluded_rows']:,} = {validation['source_rows']:,}.

## Pemindahan 99 Lulus 2022

- Pelatihan v2 schema sebelumnya: 15.772 baris.
- Dipindahkan ke inferensi: {validation['moved_rows']} baris Lulus angkatan 2022, label 0.
- Pelatihan final: 15.772 - 99 = {validation['training_rows']:,}.
- Inferensi final: 12.501 + 99 = {validation['inference_rows']:,}.
- Rincian NIM: `{OUTPUT_DIR / 'moved_99_lulus_2022.csv'}`.

## Validasi

- NIM unik: training {validation['training_unique_nim']:,}; inference {validation['inference_unique_nim']:,}.
- Duplikat NIM: training {validation['training_duplicate_nim']}; inference {validation['inference_duplicate_nim']}.
- Irisan NIM: {validation['overlap_nim']}.
- Label training: {validation['training_label_distribution']}; maks angkatan {validation['training_angkatan_max']}.
- Label inferensi: {validation['inference_label_not_null']} tidak kosong ({validation['inference_label_distribution']}), {validation['inference_label_null']:,} kosong.
- Angkatan inferensi: {validation['inference_angkatan']}.
- Fitur NULL: training {validation['training_null_features']}; inference {validation['inference_null_features']}.
- Union `id`: lengkap 1..28.273.

## Perbandingan File Lama

| Output | Lama | Final | Selisih |
|---|---:|---:|---:|
| Training | {validation['old_training_rows']:,} | {validation['training_rows']:,} | {validation['delta_training_vs_old']:+d} |
| Inference | {validation['old_inference_rows']:,} | {validation['inference_rows']:,} | {validation['delta_inference_vs_old']:+d} |
| Total | {validation['old_total_rows']:,} | {validation['training_rows'] + validation['inference_rows']:,} | {validation['delta_total_vs_old']:+d} |

## Output

- `{TRAIN_EXCEL_PATH}`
- `{INFER_EXCEL_PATH}`
- `{TRAIN_TABLE}`
- `{INFER_TABLE}`
"""
    (OUTPUT_DIR / "LAPORAN_SPLIT_V2_SCHEMA_FINAL.md").write_text(report_md, encoding="utf-8")

    print("=" * 70)
    print("SPLIT V2 SCHEMA FINAL - 99 LULUS 2022 DIPINDAHKAN")
    print("=" * 70)
    print(f"training_rows           : {validation['training_rows']}")
    print(f"inference_rows          : {validation['inference_rows']}")
    print(f"moved_rows              : {validation['moved_rows']}")
    print(f"excluded_rows           : {validation['excluded_rows']}")
    print(f"overlap_nim             : {validation['overlap_nim']}")
    print(f"training labels         : {validation['training_label_distribution']}")
    print(f"inference labels        : {validation['inference_label_distribution']}")
    print(f"inference label null    : {validation['inference_label_null']}")
    print(f"Excel training          : {TRAIN_EXCEL_PATH}")
    print(f"Excel inference         : {INFER_EXCEL_PATH}")
    print(f"Tabel training          : {TRAIN_TABLE} ({train_count} baris)")
    print(f"Tabel inference         : {INFER_TABLE} ({infer_count} baris)")
    print(f"Laporan                 : {OUTPUT_DIR / 'LAPORAN_SPLIT_V2_SCHEMA_FINAL.md'}")


if __name__ == "__main__":
    main()
