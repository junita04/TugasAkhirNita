from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend" / "ml"))

from backend.spark.session import get_spark

CATALOG = "hive_iceberg"
NAMESPACE = "gold"
TABLE_INFERENSI = f"{CATALOG}.{NAMESPACE}.inference_dataset_v3"
TABLE_HASIL = f"{CATALOG}.{NAMESPACE}.hasil_inferensi_v3"

CAT_COLS = ["angkatan_enc", "jk_enc", "ipk_kategori"]
MODEL_A_NUM = ["total_sks", "jumlah_mk"]
MODEL_B_NUM = ["selisih_sks", "kecepatan_sks_per_semester"]
ID_COL = "id_mahasiswa"

CLASS_NAMES = {0: "tepat waktu", 1: "tidak tepat waktu"}

OUT_DIR = Path("/opt/airflow/results/output_v3")
MODEL_DIR = OUT_DIR / "models"
TMP_DIR = Path("/opt/airflow/data/_tmp_v3")

FEATURE_MAIN = ["angkatan", "total_sks", "jumlah_mk", "selisih_sks", "kecepatan_sks_per_semester"] + CAT_COLS


def json_default(obj):
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    return str(obj)


def predict(model, df, num_cols):
    cat = df[CAT_COLS].astype(int).to_numpy()
    num = df[num_cols].astype(float).to_numpy()
    proba = model.predict_proba(cat, num)
    pred = model.predict(cat, num).astype(int)
    return pred, proba


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)

    model_a = joblib.load(MODEL_DIR / "model_a_utama_v3.joblib")
    model_b = joblib.load(MODEL_DIR / "model_b_pembanding_v3.joblib")

    spark = get_spark("Tahap3 Inferensi v3")
    inferensi = spark.table(TABLE_INFERENSI).toPandas()

    if inferensi[CAT_COLS + MODEL_A_NUM + MODEL_B_NUM].isna().any().any():
        raise ValueError("nilai kosong pada kolom model inferensi")

    n = int(len(inferensi))
    pred_a, proba_a = predict(model_a, inferensi, MODEL_A_NUM)
    pred_b, proba_b = predict(model_b, inferensi, MODEL_B_NUM)

    hasil = pd.DataFrame()
    hasil[ID_COL] = inferensi[ID_COL].to_numpy()
    for col in FEATURE_MAIN:
        if col in inferensi.columns:
            hasil[col] = inferensi[col].to_numpy()
    hasil["prediksi_model_a"] = pred_a
    hasil["prediksi_model_b"] = pred_b
    hasil["prediksi_label_model_a"] = [CLASS_NAMES[int(v)] for v in pred_a]
    hasil["prediksi_label_model_b"] = [CLASS_NAMES[int(v)] for v in pred_b]
    hasil["prob_tepat_waktu_model_a"] = proba_a[:, 0]
    hasil["prob_tidak_tepat_waktu_model_a"] = proba_a[:, 1]
    hasil["prob_tepat_waktu_model_b"] = proba_b[:, 0]
    hasil["prob_tidak_tepat_waktu_model_b"] = proba_b[:, 1]
    hasil["prediksi_berbeda"] = hasil["prediksi_model_a"] != hasil["prediksi_model_b"]

    n_berbeda = int(hasil["prediksi_berbeda"].sum())
    persen_berbeda = round(n_berbeda / n * 100, 4) if n else 0.0

    csv_path = OUT_DIR / "hasil_inferensi_v3.csv"
    hasil.to_csv(csv_path, index=False)

    tmp_path = TMP_DIR / "hasil_inferensi_tmp"
    hasil.to_parquet(tmp_path, index=False, engine="pyarrow")

    if spark.catalog.tableExists(TABLE_HASIL):
        print(f"STOP: tabel {TABLE_HASIL} SUDAH ADA; tidak menimpa diam-diam.")
        spark.stop()
        raise SystemExit(2)

    sdf = spark.read.parquet(str(tmp_path))
    sdf.writeTo(TABLE_HASIL).using("iceberg").create()
    ice = spark.table(TABLE_HASIL)
    ice_count = int(ice.count())
    spark.stop()

    dist_a = {CLASS_NAMES[int(k)]: int(v) for k, v in hasil["prediksi_model_a"].value_counts().reindex([0, 1], fill_value=0).items()}
    dist_b = {CLASS_NAMES[int(k)]: int(v) for k, v in hasil["prediksi_model_b"].value_counts().reindex([0, 1], fill_value=0).items()}

    summary = {
        "tabel_iceberg": TABLE_HASIL, "katalog": CATALOG, "namespace": NAMESPACE, "layer": "gold",
        "sumber_inferensi_iceberg": TABLE_INFERENSI,
        "jumlah_baris_inferensi": n, "jumlah_baris_hasil_iceberg": ice_count,
        "rows_match": ice_count == n,
        "id_mahasiswa_unik": int(hasil[ID_COL].nunique()),
        "identitas": "id_mahasiswa (NIM); inferensi tidak punya kolom id/label",
        "inferensi_berlabel": False, "metrik_inferensi": "tidak dihitung (inferensi tidak berlabel); hanya distribusi prediksi",
        "distribusi_prediksi_model_a": dist_a, "distribusi_prediksi_model_b": dist_b,
        "prediksi_berbeda": {"jumlah": n_berbeda, "persen": persen_berbeda, "definisi": "prediksi_model_a != prediksi_model_b"},
        "kelas": {"0": CLASS_NAMES[0], "1": CLASS_NAMES[1]},
        "model_a": {"weight_cat": model_a.weight_cat, "weight_gauss": model_a.weight_gauss, "numerik": MODEL_A_NUM},
        "model_b": {"weight_cat": model_b.weight_cat, "weight_gauss": model_b.weight_gauss, "numerik": MODEL_B_NUM, "catatan": "Model B pembanding saja; ada kebocoran label."},
        "csv": str(csv_path),
        "kolom_output": list(hasil.columns),
        "tidak_menimpa": True,
    }
    (OUT_DIR / "hasil_inferensi_v3_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=json_default), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2, default=json_default))


if __name__ == "__main__":
    main()
