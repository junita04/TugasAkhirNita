from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.spark.session import get_spark

V5_INPUT_DIR = Path(os.environ.get("V5_INPUT_DIR", str(ROOT / "output" / "_v5")))
if not (V5_INPUT_DIR / "hasil_inferensi_v5.csv").exists() and (Path("/opt/airflow/data/_v5_input") / "hasil_inferensi_v5.csv").exists():
    V5_INPUT_DIR = Path("/opt/airflow/data/_v5_input")
V5_CSV = V5_INPUT_DIR / "hasil_inferensi_v5.csv"
V5_PER_ANGKATAN = V5_INPUT_DIR / "prediksi_per_angkatan_model_a_utama_v5.csv"

NAMESPACE = "gold"
CATALOGS = ["iceberg", "hive_iceberg"]
TABLE_PRED = "hasil_inferensi_model_a_utama_v5"
TABLE_ANG = "prediksi_per_angkatan_model_a_utama_v5"

TMP_DIR = Path("/opt/airflow/data/_tmp_v5_gold")
OUT_DIR = ROOT / "output" / "_v5" / "gold"

MODEL_A_FEATURES = ["angkatan_enc", "jk_enc", "ipk_kategori", "total_sks", "jumlah_mk"]
KEEP_FEATURES = ["id_mahasiswa", "angkatan", "total_sks", "jumlah_mk", "selisih_sks", "kecepatan_sks_per_semester", "angkatan_enc", "jk_enc", "ipk_kategori"]


def json_default(obj):
    if isinstance(obj, (pd.Timestamp,)):
        return str(obj)
    return str(obj)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)

    hasil = pd.read_csv(V5_CSV)
    kolom_a = KEEP_FEATURES + ["prediksi_model_a", "prediksi_label_model_a", "prob_tepat_waktu_model_a", "prob_tidak_tepat_waktu_model_a"]
    pred = hasil[[c for c in kolom_a if c in hasil.columns]].copy()
    pred = pred.rename(columns={"prediksi_model_a": "prediksi", "prediksi_label_model_a": "prediksi_label", "prob_tepat_waktu_model_a": "prob_tepat_waktu", "prob_tidak_tepat_waktu_model_a": "prob_terlambat"})
    pred["model"] = "Model A (Utama)"
    pred["sumber_prediksi"] = "_v5 scripts/retrain_full_v5.py; Hybrid Naive Bayes; w_cat=0.9 w_gauss=0.1; seed=42; model_final.fit(X_train) 80%"
    n = int(len(pred))

    ang = pd.read_csv(V5_PER_ANGKATAN)

    per_angkatan_pred = (
        pred[pred["angkatan"].notna()]
        .groupby("angkatan")
        .agg(total=("prediksi", "size"), tepat_waktu=("prediksi", lambda s: int((s == 0).sum())), tidak_tepat_waktu=("prediksi", lambda s: int((s == 1).sum())), rata_prob_terlambat=("prob_terlambat", "mean"))
        .reset_index()
    )
    per_angkatan_pred["persen_tidak_tepat_waktu"] = per_angkatan_pred["tidak_tepat_waktu"] / per_angkatan_pred["total"] * 100

    spark = get_spark("Simpan _v5 Model A ke Gold v5")
    results = []

    for df, table in [(pred, TABLE_PRED), (per_angkatan_pred, TABLE_ANG + "_v5_summary"), (ang, TABLE_ANG)]:
        tmp = TMP_DIR / table
        df.to_parquet(tmp, index=False, engine="pyarrow")
        sdf = spark.read.parquet(str(tmp))
        src_rows = int(sdf.count())
        for catalog in CATALOGS:
            full = f"{catalog}.{NAMESPACE}.{table}"
            if spark.catalog.tableExists(full):
                print("STOP tabel sudah ada, tidak menimpa:", full)
                results.append({"tabel": full, "status": "SKIPPED_EXISTS"})
                continue
            sdf.writeTo(full).using("iceberg").create()
            ice_rows = int(spark.table(full).count())
            results.append({"tabel": full, "source_rows": src_rows, "iceberg_rows": ice_rows, "rows_match": ice_rows == src_rows, "status": "CREATED"})
            print("CREATED", full, ice_rows)

    spark.stop()

    summary = {
        "sumber": str(V5_CSV), "model": "Model A (Utama)", "weight_cat": 0.9, "weight_gauss": 0.1,
        "kelas": {"0": "tepat waktu", "1": "tidak tepat waktu"},
        "jumlah_baris_prediksi": n,
        "distribusi_model_a": {"tepat_waktu": int((pred["prediksi"] == 0).sum()), "tidak_tepat_waktu": int((pred["prediksi"] == 1).sum())},
        "katalog": CATALOGS, "namespace": NAMESPACE, "layer": "gold",
        "tabel": [r["tabel"] for r in results], "results": results,
        "superset": {"trino": "trino://trino@trino:8082/iceberg", "katalog_superset": "iceberg", "schema": "gold", "dataset_kandidat": [f"iceberg.gold.{TABLE_PRED}", f"iceberg.gold.{TABLE_ANG}", f"iceberg.gold.{TABLE_ANG}_v5_summary"], "catatan": "Superset membaca Trino iceberg; tambahkan dataset iceberg.gold.<tabel>; tidak menimpa tabel existing"},
        "tidak_menimpa": True, "jalur": "Jalur A (tidak re-run khs_join_full)", "khs_join": "tidak dipakai; sumber _v5 Training_Dataset_Full(1)+Inference_Dataset_Full(1)",
        "kolom_prediksi": list(pred.columns),
    }
    (OUT_DIR / "gold_v5_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=json_default), encoding="utf-8")
    pred.to_csv(OUT_DIR / f"{TABLE_PRED}.csv", index=False)
    print(json.dumps({k: summary[k] for k in ("jumlah_baris_prediksi", "distribusi_model_a", "tabel")}, ensure_ascii=False, indent=1))
    print("OUT", OUT_DIR)


if __name__ == "__main__":
    main()
