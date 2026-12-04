"""
Membuat split v2 skema 15 kolom tanpa menghitung ulang fitur.

Sumber baris/label/raw : Data/khs_join_full.xlsx
Sumber fitur turunan   : Data/data fix/training_v2.xlsx + inference_v2.xlsx
Sumber id/angkatan_enc : file lama untuk 27.843 baris; 430 baris baru
                         memakai id nomor baris dan aturan angkatan_enc
                         yang telah disetujui.

Output baru:
  Data/data fix/training_v2_schema.xlsx
  Data/data fix/inference_v2_schema.xlsx
  hive_iceberg.feature_store.training_v2_schema
  hive_iceberg.feature_store.inference_v2_schema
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

SOURCE_PATH = Path(
    os.getenv("SPLIT_V2_SCHEMA_SOURCE", "/opt/airflow/data/khs_join_full.xlsx")
)
V2_TRAIN_PATH = Path(
    os.getenv(
        "SPLIT_V2_SCHEMA_V2_TRAIN",
        "/opt/airflow/data/data fix/training_v2.xlsx",
    )
)
V2_INFER_PATH = Path(
    os.getenv(
        "SPLIT_V2_SCHEMA_V2_INFER",
        "/opt/airflow/data/data fix/inference_v2.xlsx",
    )
)
OLD_TRAIN_PATH = Path(
    os.getenv(
        "SPLIT_V2_SCHEMA_OLD_TRAIN",
        "/opt/airflow/data/data fix/training_dataset_full.xlsx",
    )
)
OLD_INFER_PATH = Path(
    os.getenv(
        "SPLIT_V2_SCHEMA_OLD_INFER",
        "/opt/airflow/data/data fix/inference_dataset_full.xlsx",
    )
)

TRAIN_EXCEL_PATH = Path(
    os.getenv(
        "SPLIT_V2_SCHEMA_TRAIN_EXCEL",
        "/opt/airflow/data/data fix/training_v2_schema.xlsx",
    )
)
INFER_EXCEL_PATH = Path(
    os.getenv(
        "SPLIT_V2_SCHEMA_INFER_EXCEL",
        "/opt/airflow/data/data fix/inference_v2_schema.xlsx",
    )
)
OUTPUT_DIR = Path(os.getenv("SPLIT_V2_SCHEMA_OUTPUT_DIR", "/opt/airflow/results/split_v2_schema"))

CATALOG = "hive_iceberg"
SCHEMA = "feature_store"
TRAIN_TABLE = f"{CATALOG}.{SCHEMA}.training_v2_schema"
INFER_TABLE = f"{CATALOG}.{SCHEMA}.inference_v2_schema"

TARGET_COLUMNS = [
    "id",
    "id_mahasiswa",
    "jk_enc",
    "angkatan",
    "semester",
    "ip",
    "ipk",
    "total_sks",
    "jumlah_mk",
    "sks_seharusnya",
    "selisih_sks",
    "label",
    "kecepatan_sks_per_semester",
    "ipk_kategori",
    "angkatan_enc",
]

SOURCE_COLUMNS = [
    "id_mahasiswa",
    "angkatan",
    "semester",
    "ip",
    "ipk",
    "total_sks",
    "jumlah_mk",
    "sks_seharusnya",
    "selisih_sks",
    "label",
    "status_mahasiswa",
]

FEATURE_COLUMNS = [
    "jk_enc",
    "kecepatan_sks_per_semester",
    "ipk_kategori",
]

EXPECTED_SOURCE_ROWS = 28_273
EXPECTED_TRAIN_ROWS = 15_772
EXPECTED_INFER_ROWS = 12_501
EXPECTED_OLD_ROWS = 27_843
EXPECTED_DERIVED_ROWS = 430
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


def read_inputs() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    source = pd.read_excel(SOURCE_PATH)
    v2_train = pd.read_excel(V2_TRAIN_PATH)
    v2_infer = pd.read_excel(V2_INFER_PATH)
    old_train = pd.read_excel(OLD_TRAIN_PATH)
    old_infer = pd.read_excel(OLD_INFER_PATH)
    return source, v2_train, v2_infer, old_train, old_infer


def validate_inputs(source: pd.DataFrame, v2: pd.DataFrame, old: pd.DataFrame) -> None:
    if len(source) != EXPECTED_SOURCE_ROWS:
        raise RuntimeError(f"Baris sumber {len(source)} != {EXPECTED_SOURCE_ROWS}")
    if source["id_mahasiswa"].nunique() != len(source):
        raise RuntimeError("Sumber memiliki NIM duplikat")
    if source["id_mahasiswa"].isna().any():
        raise RuntimeError("Sumber memiliki NIM kosong")

    missing_source = set(SOURCE_COLUMNS) - set(source.columns)
    if missing_source:
        raise RuntimeError(f"Kolom sumber tidak lengkap: {sorted(missing_source)}")
    if source[["angkatan", "semester", "ip", "ipk", "total_sks", "jumlah_mk", "sks_seharusnya", "selisih_sks"]].isna().any().any():
        raise RuntimeError("Ada NULL pada kolom raw target")

    if v2["id_mahasiswa"].nunique() != len(v2):
        raise RuntimeError("Sumber fitur v2 memiliki NIM duplikat")
    if len(v2) != EXPECTED_SOURCE_ROWS:
        raise RuntimeError(f"Baris fitur v2 {len(v2)} != {EXPECTED_SOURCE_ROWS}")
    if set(v2["id_mahasiswa"]) != set(source["id_mahasiswa"]):
        raise RuntimeError("NIM fitur v2 tidak sama dengan NIM sumber")
    if v2[FEATURE_COLUMNS].isna().any().any():
        raise RuntimeError("Ada NULL pada fitur v2")

    if old["id_mahasiswa"].nunique() != len(old):
        raise RuntimeError("Sumber id lama memiliki NIM duplikat")
    if len(old) != EXPECTED_OLD_ROWS:
        raise RuntimeError(f"Baris id lama {len(old)} != {EXPECTED_OLD_ROWS}")


def build_target(source: pd.DataFrame, v2: pd.DataFrame, old: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    df = source.copy()
    df.insert(0, "id", range(1, len(df) + 1))

    df["angkatan_enc"] = 2
    df.loc[df["angkatan"] <= 2018, "angkatan_enc"] = 1
    df.loc[df["angkatan"] <= 2015, "angkatan_enc"] = 0
    df["angkatan_enc"] = df["angkatan_enc"].astype("int64")

    df = df.merge(
        v2[["id_mahasiswa", *FEATURE_COLUMNS]],
        on="id_mahasiswa",
        how="left",
        validate="one_to_one",
    )
    if df[FEATURE_COLUMNS].isna().any().any():
        raise RuntimeError("Merge fitur v2 menghasilkan NULL")

    old = old.rename(columns={"id": "id_lama", "angkatan_enc": "angkatan_enc_lama"})
    df = df.merge(
        old[["id_mahasiswa", "id_lama", "angkatan_enc_lama"]],
        on="id_mahasiswa",
        how="left",
        validate="one_to_one",
    )

    covered = df["id_lama"].notna()
    if int(covered.sum()) != EXPECTED_OLD_ROWS:
        raise RuntimeError(f"Cakupan id lama {int(covered.sum())} != {EXPECTED_OLD_ROWS}")
    if int((~covered).sum()) != EXPECTED_DERIVED_ROWS:
        raise RuntimeError(f"Baris derivasi {int((~covered).sum())} != {EXPECTED_DERIVED_ROWS}")

    if not (df.loc[covered, "id_lama"].astype("int64") == df.loc[covered, "id"]).all():
        raise RuntimeError("id lama tidak sama dengan nomor baris sumber")
    if not (df.loc[covered, "angkatan_enc_lama"].astype("int64") == df.loc[covered, "angkatan_enc"]).all():
        raise RuntimeError("angkatan_enc lama tidak sama dengan aturan yang disetujui")

    df["id"] = df["id_lama"].fillna(df["id"]).astype("int64")
    df["angkatan_enc"] = df["angkatan_enc_lama"].fillna(df["angkatan_enc"]).astype("int64")
    df = df.drop(columns=["id_lama", "angkatan_enc_lama"])

    status_u = df["status_mahasiswa"].astype("string").str.upper().str.strip()
    train_mask = status_u.isin(["AKTIF", "LULUS"]) & df["label"].notna()
    infer_mask = df["label"].isna() & df["angkatan"].between(2022, 2024)

    train = df.loc[train_mask, TARGET_COLUMNS].copy()
    infer = df.loc[infer_mask, TARGET_COLUMNS].copy()

    for frame in (train, infer):
        frame["id"] = frame["id"].astype("int64")
        frame["label"] = frame["label"].astype("Int64")
        for col in ["jk_enc", "angkatan", "semester", "total_sks", "jumlah_mk", "sks_seharusnya", "selisih_sks", "ipk_kategori", "angkatan_enc"]:
            frame[col] = frame[col].astype("int64")
        for col in ["ip", "ipk", "kecepatan_sks_per_semester"]:
            frame[col] = frame[col].astype("float64")

    return train, infer


def validate_output(train: pd.DataFrame, infer: pd.DataFrame) -> dict:
    result = {
        "training_rows": len(train),
        "inference_rows": len(infer),
        "excluded_rows": EXPECTED_SOURCE_ROWS - len(train) - len(infer),
        "training_unique_nim": int(train["id_mahasiswa"].nunique()),
        "inference_unique_nim": int(infer["id_mahasiswa"].nunique()),
        "training_duplicate_nim": int(len(train) - train["id_mahasiswa"].nunique()),
        "inference_duplicate_nim": int(len(infer) - infer["id_mahasiswa"].nunique()),
        "overlap_nim": len(set(train["id_mahasiswa"]) & set(infer["id_mahasiswa"])),
        "training_label_null": int(train["label"].isna().sum()),
        "inference_label_not_null": int(infer["label"].notna().sum()),
        "training_label_distribution": {
            str(k): int(v) for k, v in train["label"].value_counts().sort_index().items()
        },
        "inference_angkatan": {
            str(int(k)): int(v) for k, v in infer["angkatan"].value_counts().sort_index().items()
        },
        "training_null_features": int(train[FEATURE_COLUMNS].isna().sum().sum()),
        "inference_null_features": int(infer[FEATURE_COLUMNS].isna().sum().sum()),
        "training_columns": list(train.columns),
        "inference_columns": list(infer.columns),
    }

    if len(train) != EXPECTED_TRAIN_ROWS:
        raise RuntimeError(f"Training {len(train)} != {EXPECTED_TRAIN_ROWS}")
    if len(infer) != EXPECTED_INFER_ROWS:
        raise RuntimeError(f"Inference {len(infer)} != {EXPECTED_INFER_ROWS}")
    if result["excluded_rows"] != 0:
        raise RuntimeError(f"Excluded {result['excluded_rows']} != 0")
    if result["overlap_nim"] != 0:
        raise RuntimeError(f"Overlap NIM {result['overlap_nim']}")
    if result["training_label_null"] != 0:
        raise RuntimeError("Training label NULL")
    if result["inference_label_not_null"] != 0:
        raise RuntimeError("Inference label tidak NULL")
    if result["training_duplicate_nim"] or result["inference_duplicate_nim"]:
        raise RuntimeError("Duplikasi NIM pada output")
    if result["training_null_features"] or result["inference_null_features"]:
        raise RuntimeError("Fitur NULL pada output")
    if result["training_columns"] != TARGET_COLUMNS or result["inference_columns"] != TARGET_COLUMNS:
        raise RuntimeError("Urutan/daftar kolom output tidak sesuai target")

    return result


def to_spark_frame(spark, frame: pd.DataFrame):
    prepared = frame.astype(object).where(pd.notnull(frame), None)
    return spark.createDataFrame(prepared, schema=SPARK_SCHEMA)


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
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    for path in (TRAIN_EXCEL_PATH, INFER_EXCEL_PATH):
        if path.exists():
            raise RuntimeError(f"File output sudah ada, tidak ditimpa: {path}")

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
    train, infer = build_target(source, v2, old)
    validation = validate_output(train, infer)
    validation["old_training_rows"] = len(old_train)
    validation["old_inference_rows"] = len(old_infer)
    validation["old_total_rows"] = len(old)
    validation["delta_training"] = len(train) - len(old_train)
    validation["delta_inference"] = len(infer) - len(old_infer)
    validation["delta_total"] = len(train) + len(infer) - len(old)

    derived = source.merge(
        old[["id_mahasiswa", "id"]],
        on="id_mahasiswa",
        how="left",
        validate="one_to_one",
    )
    derived = derived[derived["id"].isna()].copy()
    derived["id"] = derived.index + 1
    derived["angkatan_enc"] = 2
    derived.loc[derived["angkatan"] <= 2018, "angkatan_enc"] = 1
    derived.loc[derived["angkatan"] <= 2015, "angkatan_enc"] = 0
    derived["split"] = "training"
    derived.loc[derived["label"].isna(), "split"] = "inference"
    derived = derived[["id", "id_mahasiswa", "angkatan", "angkatan_enc", "split"]].sort_values("id")

    if len(derived) != EXPECTED_DERIVED_ROWS:
        raise RuntimeError(f"Baris derivasi {len(derived)} != {EXPECTED_DERIVED_ROWS}")

    print("=" * 70)
    print("VALIDASI SPLIT V2 SKEMA 15 KOLOM")
    print("=" * 70)
    for key in [
        "training_rows",
        "inference_rows",
        "excluded_rows",
        "overlap_nim",
        "training_label_null",
        "inference_label_not_null",
        "derived_rows",
    ]:
        if key == "derived_rows":
            print(f"{key:24}: {len(derived)}")
        else:
            print(f"{key:24}: {validation[key]}")
    print(f"training labels         : {validation['training_label_distribution']}")
    print(f"inference angkatan      : {validation['inference_angkatan']}")
    print(f"delta vs file lama      : train {validation['delta_training']:+d}, infer {validation['delta_inference']:+d}")

    write_excel(train, TRAIN_EXCEL_PATH, "training_v2_schema")
    write_excel(infer, INFER_EXCEL_PATH, "inference_v2_schema")
    print(f"Excel training          : {TRAIN_EXCEL_PATH}")
    print(f"Excel inference         : {INFER_EXCEL_PATH}")

    spark = build_spark()
    for table in (TRAIN_TABLE, INFER_TABLE):
        if spark.catalog.tableExists(table):
            raise RuntimeError(f"Tabel sudah ada, tidak ditimpa: {table}")

    train_sdf = to_spark_frame(spark, train).select(*TARGET_COLUMNS)
    infer_sdf = to_spark_frame(spark, infer).select(*TARGET_COLUMNS)

    train_sdf.writeTo(TRAIN_TABLE).using("iceberg").create()
    infer_sdf.writeTo(INFER_TABLE).using("iceberg").create()
    print(f"Tabel training          : {TRAIN_TABLE} ({spark.table(TRAIN_TABLE).count()} baris)")
    print(f"Tabel inference         : {INFER_TABLE} ({spark.table(INFER_TABLE).count()} baris)")

    validation["source_rows"] = len(source)
    validation["v2_feature_rows"] = len(v2)
    validation["derived_rows"] = len(derived)
    validation["derived_id_rule"] = "id = nomor baris 1-based khs_join_full"
    validation["derived_angkatan_enc_rule"] = "2012-2015=0; 2016-2018=1; >=2019=2"
    validation["outputs"] = {
        "training_excel": str(TRAIN_EXCEL_PATH),
        "inference_excel": str(INFER_EXCEL_PATH),
        "training_table": TRAIN_TABLE,
        "inference_table": INFER_TABLE,
    }

    report_path = OUTPUT_DIR / "split_v2_schema_report.json"
    report_path.write_text(json.dumps(validation, indent=2, ensure_ascii=False), encoding="utf-8")
    derived_path = OUTPUT_DIR / "derived_430.csv"
    derived.to_csv(derived_path, index=False)

    report_md = f"""# Laporan Split V2 Schema 15 Kolom

Sumber baris/label/raw: `{SOURCE_PATH}`
Sumber fitur turunan: `{V2_TRAIN_PATH}` dan `{V2_INFER_PATH}`
Sumber `id`/`angkatan_enc`: file lama 27.843 baris; 430 baris baru memakai derivasi yang disetujui.

## Hasil

| Output | Baris | Kolom |
|---|---:|---:|
| `training_v2_schema` | {validation['training_rows']:,} | 15 |
| `inference_v2_schema` | {validation['inference_rows']:,} | 15 |
| Dikecualikan | {validation['excluded_rows']:,} | - |
| Total sumber | {validation['source_rows']:,} | - |

Rekonsiliasi: {validation['training_rows']:,} + {validation['inference_rows']:,} + {validation['excluded_rows']:,} = {validation['source_rows']:,}.

## Validasi

- NIM unik: training {validation['training_unique_nim']:,}; inference {validation['inference_unique_nim']:,}.
- Duplikat NIM: training {validation['training_duplicate_nim']}; inference {validation['inference_duplicate_nim']}.
- Irisan NIM: {validation['overlap_nim']}.
- Label training NULL: {validation['training_label_null']}; distribusi {validation['training_label_distribution']}.
- Label inference tidak NULL: {validation['inference_label_not_null']}.
- Angkatan inference: {validation['inference_angkatan']}.
- Fitur NULL: training {validation['training_null_features']}; inference {validation['inference_null_features']}.
- Urutan 15 kolom sesuai target.

## Derivasi 430 Baris

- `id`: {validation['derived_id_rule']}.
- `angkatan_enc`: {validation['derived_angkatan_enc_rule']}.
- Jumlah: {validation['derived_rows']} baris.
- Rincian tersimpan di `{derived_path}`.

## Perbandingan File Lama

| Output | Lama | Baru | Selisih |
|---|---:|---:|---:|
| Training | {validation['old_training_rows']:,} | {validation['training_rows']:,} | {validation['delta_training']:+d} |
| Inference | {validation['old_inference_rows']:,} | {validation['inference_rows']:,} | {validation['delta_inference']:+d} |
| Total | {validation['old_total_rows']:,} | {validation['training_rows'] + validation['inference_rows']:,} | {validation['delta_total']:+d} |

## Output

- `{TRAIN_EXCEL_PATH}`
- `{INFER_EXCEL_PATH}`
- `{TRAIN_TABLE}`
- `{INFER_TABLE}`
"""
    (OUTPUT_DIR / "LAPORAN_SPLIT_V2_SCHEMA.md").write_text(report_md, encoding="utf-8")
    print(f"Laporan                 : {OUTPUT_DIR / 'LAPORAN_SPLIT_V2_SCHEMA.md'}")


if __name__ == "__main__":
    main()
