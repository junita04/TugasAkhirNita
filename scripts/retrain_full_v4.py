from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    precision_recall_fscore_support,
)
from sklearn.model_selection import StratifiedKFold, train_test_split

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend" / "ml"))

from hybrid_nb import HybridNaiveBayes

from backend.spark.session import get_spark

CATALOG = "hive_iceberg"
NAMESPACE = "gold"
TABLE_PELATIHAN = f"{CATALOG}.{NAMESPACE}.training_dataset_v3"
TABLE_INFERENSI = f"{CATALOG}.{NAMESPACE}.inference_dataset_v3"
TABLE_HASIL_V4 = f"{CATALOG}.{NAMESPACE}.hasil_inferensi_v4"

CAT_COLS = ["angkatan_enc", "jk_enc", "ipk_kategori"]
MODEL_A_NUM = ["total_sks", "jumlah_mk"]
MODEL_B_NUM = ["selisih_sks", "kecepatan_sks_per_semester"]
ID_COL = "id_mahasiswa"
TARGET = "label"

CV_FOLDS = 10
RANDOM_STATE = 42
TEST_SIZE = 0.2
WEIGHT_GRID = [round(float(w), 1) for w in np.arange(0.1, 1.0, 0.1)]
CAT_ALPHA = 1.0
GAUSS_VAR_SMOOTHING = 1e-9

CLASS_ORDER = [0, 1]
CLASS_NAMES = {0: "tepat waktu", 1: "tidak tepat waktu"}
CLASS_NAMES_NOTEBOOK = {0: "Tepat Waktu", 1: "Terlambat"}
SELECTION_ORDER = ["F1 tepat waktu", "Recall tepat waktu", "Precision tepat waktu"]

SPECS = {
    "model_a_utama": {"label": "Model A (Utama)", "numerical": MODEL_A_NUM, "feature_engineering": False},
    "model_b_pembanding": {"label": "Model B (Pembanding, ada kebocoran label)", "numerical": MODEL_B_NUM, "feature_engineering": True},
}

OUT_DIR = Path("/opt/airflow/results/output_v4")
MODEL_DIR = OUT_DIR / "models"
TMP_DIR = Path("/opt/airflow/data/_tmp_v4")

FEATURE_MAIN = ["angkatan", "total_sks", "jumlah_mk", "selisih_sks", "kecepatan_sks_per_semester"] + CAT_COLS


def json_default(obj):
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    return str(obj)


def feature_engineering_fitur(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    numeric_columns = ["ip", "ipk", "total_sks", "jumlah_mk", "semester", "selisih_sks", "sks_seharusnya"]
    for col in numeric_columns:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    if "semester" not in df.columns and "Semester" in df.columns:
        df["semester"] = pd.to_numeric(df["Semester"], errors="coerce")
    if "semester" in df.columns:
        df["kecepatan_sks_per_semester"] = np.where(
            df["semester"].fillna(0) > 0,
            df["total_sks"].fillna(0) / df["semester"].where(df["semester"].fillna(0) > 0),
            np.nan,
        )
    return df


def full_metrics(y_true, y_pred) -> dict:
    y_true = np.asarray(y_true).astype(int)
    y_pred = np.asarray(y_pred).astype(int)
    acc = float(accuracy_score(y_true, y_pred))
    p, r, f, s = precision_recall_fscore_support(y_true, y_pred, labels=CLASS_ORDER, zero_division=0)
    pm, rm, fm, _ = precision_recall_fscore_support(y_true, y_pred, average="macro", zero_division=0)
    pw, rw, fw, _ = precision_recall_fscore_support(y_true, y_pred, average="weighted", zero_division=0)
    cm = confusion_matrix(y_true, y_pred, labels=CLASS_ORDER)
    return {
        "accuracy": acc, "n": int(len(y_true)),
        "precision_tepat_waktu": float(p[0]), "recall_tepat_waktu": float(r[0]), "f1_tepat_waktu": float(f[0]),
        "precision_tidak_tepat_waktu": float(p[1]), "recall_tidak_tepat_waktu": float(r[1]), "f1_tidak_tepat_waktu": float(f[1]),
        "precision_macro": float(pm), "recall_macro": float(rm), "f1_macro": float(fm),
        "precision_weighted": float(pw), "recall_weighted": float(rw), "f1_weighted": float(fw),
        "confusion_matrix": cm.tolist(),
    }


def make_hybrid(wc, wg):
    return HybridNaiveBayes(weight_cat=wc, weight_gauss=wg)


def cv_oof(cat, num, y, splitter, wc, wg):
    y = np.asarray(y).astype(int)
    oof = np.zeros((len(y), len(CLASS_ORDER)))
    for tr, va in splitter.split(cat, y):
        m = make_hybrid(wc, wg)
        m.fit(cat[tr], num[tr], y[tr])
        oof[va] = m.predict_proba(cat[va], num[va])
    return np.argmax(oof, axis=1)


def per_fold(cat, num, y, splitter, wc, wg):
    y = np.asarray(y).astype(int)
    rows = []
    for fold, (tr, va) in enumerate(splitter.split(cat, y), start=1):
        m = make_hybrid(wc, wg)
        m.fit(cat[tr], num[tr], y[tr])
        pred = np.argmax(m.predict_proba(cat[va], num[va]), axis=1)
        met = full_metrics(y[va], pred)
        rows.append({"Fold": fold, **{k: met[k] for k in met if k not in ("confusion_matrix", "n")}})
    return pd.DataFrame(rows)


def weight_grid_search(cat, num, y, splitter):
    y = np.asarray(y).astype(int)
    rows = []
    for wc in WEIGHT_GRID:
        wg = round(1.0 - wc, 1)
        m = full_metrics(y, cv_oof(cat, num, y, splitter, wc, wg))
        row = {"Weight Cat": wc, "Weight Gauss": wg, "Total Weight": round(wc + wg, 1)}
        row.update({
            "Accuracy": m["accuracy"],
            "Precision tepat waktu": m["precision_tepat_waktu"], "Recall tepat waktu": m["recall_tepat_waktu"], "F1 tepat waktu": m["f1_tepat_waktu"],
            "Precision tidak tepat waktu": m["precision_tidak_tepat_waktu"], "Recall tidak tepat waktu": m["recall_tidak_tepat_waktu"], "F1 tidak tepat waktu": m["f1_tidak_tepat_waktu"],
            "Precision Macro": m["precision_macro"], "Recall Macro": m["recall_macro"], "F1 Macro": m["f1_macro"],
            "Precision Weighted": m["precision_weighted"], "Recall Weighted": m["recall_weighted"], "F1 Weighted": m["f1_weighted"],
        })
        rows.append(row)
    return pd.DataFrame(rows).sort_values("Weight Cat").reset_index(drop=True)


def pick_best(grid):
    return grid.sort_values(by=SELECTION_ORDER, ascending=False).iloc[0]


def predict_counts(model, df, num_cols):
    c = model.predict(df[CAT_COLS].astype(int).to_numpy(), df[num_cols].astype(float).to_numpy())
    return int((c == 0).sum()), int((c == 1).sum())


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)

    spark = get_spark("Tahap2 Retry Training v4")
    pelatihan_raw = spark.table(TABLE_PELATIHAN).toPandas()
    inferensi_raw = spark.table(TABLE_INFERENSI).toPandas()
    spark.stop()

    y_all = pelatihan_raw[TARGET].astype(int)
    idx = np.arange(len(pelatihan_raw))
    idx_train, idx_test, y_train, y_test = train_test_split(idx, y_all, test_size=TEST_SIZE, random_state=RANDOM_STATE, stratify=y_all)
    y_train = np.asarray(y_train).astype(int)
    y_test = np.asarray(y_test).astype(int)

    results = {}
    summary_rows = []

    for model_name, spec in SPECS.items():
        num_cols = spec["numerical"]
        fe = spec["feature_engineering"]

        pelatihan = feature_engineering_fitur(pelatihan_raw) if fe else pelatihan_raw.copy()
        inferensi = feature_engineering_fitur(inferensi_raw) if fe else inferensi_raw.copy()

        feature_cols = CAT_COLS + num_cols
        X = pelatihan[feature_cols].copy()
        X_tr = X.iloc[idx_train].copy()
        X_te = X.iloc[idx_test].copy()
        cat_tr = X_tr[CAT_COLS].astype(int).to_numpy(); num_tr = X_tr[num_cols].astype(float).to_numpy()
        cat_te = X_te[CAT_COLS].astype(int).to_numpy(); num_te = X_te[num_cols].astype(float).to_numpy()

        skf = StratifiedKFold(n_splits=CV_FOLDS, shuffle=True, random_state=RANDOM_STATE)
        grid = weight_grid_search(cat_tr, num_tr, y_train, skf)
        best = pick_best(grid)
        best_wc = float(best["Weight Cat"]); best_wg = float(best["Weight Gauss"])
        grid.round(6).to_csv(OUT_DIR / f"grid_search_{model_name}_v4.csv", index=False)

        fold_df = per_fold(cat_tr, num_tr, y_train, skf, best_wc, best_wg)
        fold_df.insert(0, "Weight Cat", best_wc); fold_df.insert(1, "Weight Gauss", best_wg)
        fold_df.round(6).to_csv(OUT_DIR / f"metrik_per_fold_cv_{model_name}_v4.csv", index=False)
        metric_cols = [c for c in fold_df.columns if c not in ("Fold", "Weight Cat", "Weight Gauss")]
        pd.DataFrame({"Metrik": metric_cols, "Mean": [fold_df[c].mean() for c in metric_cols], "Std": [fold_df[c].std(ddof=1) for c in metric_cols]}).round(6).to_csv(OUT_DIR / f"metrik_cv_mean_std_{model_name}_v4.csv", index=False)

        pred_cv = cv_oof(cat_tr, num_tr, y_train, skf, best_wc, best_wg)
        cv_full = full_metrics(y_train, pred_cv)
        pd.DataFrame(np.array(cv_full["confusion_matrix"]), index=["Aktual tepat waktu", "Aktual tidak tepat waktu"], columns=["Pred tepat waktu", "Pred tidak tepat waktu"]).to_csv(OUT_DIR / f"confusion_matrix_cv_{model_name}_v4.csv")

        eval_model = make_hybrid(best_wc, best_wg)
        eval_model.fit(cat_tr, num_tr, y_train)
        pred_ho = np.argmax(eval_model.predict_proba(cat_te, num_te), axis=1)
        holdout = full_metrics(y_test, pred_ho)
        pd.DataFrame(np.array(holdout["confusion_matrix"]), index=["Aktual tepat waktu", "Aktual tidak tepat waktu"], columns=["Pred tepat waktu", "Pred tidak tepat waktu"]).to_csv(OUT_DIR / f"confusion_matrix_holdout_{model_name}_v4.csv")
        holdout_report = classification_report(y_test, pred_ho, labels=CLASS_ORDER, target_names=[CLASS_NAMES[0], CLASS_NAMES[1]], zero_division=0, output_dict=True)

        inf_cat = inferensi[CAT_COLS].astype(int).to_numpy()
        inf_num = inferensi[num_cols].astype(float).to_numpy()

        model_train80 = make_hybrid(best_wc, best_wg)
        model_train80.fit(cat_tr, num_tr, y_train)
        proba80 = model_train80.predict_proba(inf_cat, inf_num)
        pred80 = np.argmax(proba80, axis=1)

        model_full = make_hybrid(best_wc, best_wg)
        cat_all = X[CAT_COLS].astype(int).to_numpy(); num_all = X[num_cols].astype(float).to_numpy()
        model_full.fit(cat_all, num_all, y_all.astype(int).to_numpy())
        proba_full = model_full.predict_proba(inf_cat, inf_num)
        pred_full = np.argmax(proba_full, axis=1)

        joblib.dump(model_train80, MODEL_DIR / f"{model_name}_v4_train80.joblib")
        joblib.dump(model_full, MODEL_DIR / f"{model_name}_v4_full.joblib")

        n = len(inferensi)
        d80 = (int((pred80 == 0).sum()), int((pred80 == 1).sum()))
        dfull = (int((pred_full == 0).sum()), int((pred_full == 1).sum()))

        results[model_name] = {
            "display_name": spec["label"], "feature_engineering": fe, "numerical_features": num_cols, "categorical_features": CAT_COLS,
            "best_weight_cat": best_wc, "best_weight_gauss": best_wg, "weights_source": "best_from_stratified_10fold_cv_on_pelatihan_only",
            "cv_oof": cv_full, "holdout_model_dilatih_80pct": holdout, "holdout_report": holdout_report,
            "smoothing": {"CategoricalNB.alpha": CAT_ALPHA, "GaussianNB.var_smoothing": GAUSS_VAR_SMOOTHING},
            "inference_n": n,
            "scheme_80pct_notebook": {"model_final_fit": "X_train (80%)", "counts_tepat_tidak": d80},
            "scheme_full_pelatihan": {"model_final_fit": "pelatihan penuh", "counts_tepat_tidak": dfull},
            "inference_output_scheme": "_v4 = scheme notebook 80% (match Colab kamu); _v4_full = pelatihan penuh (schema (a))",
            "_pred80": pred80, "_proba80": proba80, "_predfull": pred_full, "_probafull": proba_full,
        }

        summary_rows.append({"model": model_name, "best_wc": best_wc, "best_wg": best_wg, "cv_f1_tepat": cv_full["f1_tepat_waktu"], "holdout_acc": holdout["accuracy"], "n80_tepat": d80[0], "n80_tidak": d80[1], "nfull_tepat": dfull[0], "nfull_tidak": dfull[1]})
        print(f"{spec['label']}: best {best_wc:.1f}/{best_wg:.1f} | CV F1tepat={cv_full['f1_tepat_waktu']:.4f} | Holdout acc={holdout['accuracy']:.4f} | 80% {d80} | full {dfull}")

    inf_base = inferensi_raw.copy()
    pelatihan_fe = feature_engineering_fitur(pelatihan_raw)
    inf_fe = feature_engineering_fitur(inferensi_raw)

    def build_output(model_name, pred, proba, inf):
        A = model_name == "model_a_utama"
        n = len(inf)
        out = pd.DataFrame({ID_COL: inf[ID_COL].to_numpy()})
        for col in FEATURE_MAIN:
            src = inf_fe if not A else inf
            if col in src.columns:
                out[col] = src[col].to_numpy()
        key = "prediksi_model_a" if A else "prediksi_model_b"
        out[key] = pred
        out[("prediksi_label_model_a" if A else "prediksi_label_model_b")] = [CLASS_NAMES[int(v)] for v in pred]
        out[("prob_tepat_waktu_model_a" if A else "prob_tepat_waktu_model_b")] = proba[:, 0]
        out[("prob_tidak_tepat_waktu_model_a" if A else "prob_tidak_tepat_waktu_model_b")] = proba[:, 1]
        return out

    a = results["model_a_utama"]; b = results["model_b_pembanding"]
    outA80 = build_output("model_a_utama", a["_pred80"], a["_proba80"], inf_base)
    outB80 = build_output("model_b_pembanding", b["_pred80"], b["_proba80"], inf_base)
    hasil_v4 = outA80.merge(outB80.drop(columns=[c for c in outB80.columns if c in FEATURE_MAIN and c != ID_COL]), on=ID_COL, how="left")
    hasil_v4["prediksi_berbeda"] = hasil_v4["prediksi_model_a"] != hasil_v4["prediksi_model_b"]
    hasil_v4.to_csv(OUT_DIR / "hasil_inferensi_v4.csv", index=False)

    outAf = build_output("model_a_utama", a["_predfull"], a["_probafull"], inf_base)
    outBf = build_output("model_b_pembanding", b["_predfull"], b["_probafull"], inf_base)
    hasil_full = outAf.merge(outBf.drop(columns=[c for c in outBf.columns if c in FEATURE_MAIN and c != ID_COL]), on=ID_COL, how="left")
    hasil_full["prediksi_berbeda"] = hasil_full["prediksi_model_a"] != hasil_full["prediksi_model_b"]
    hasil_full.to_csv(OUT_DIR / "hasil_inferensi_v4_full.csv", index=False)

    n_berbeda = int(hasil_v4["prediksi_berbeda"].sum())
    summary = {
        "scheme_primary_v4": "notebook model_final dilatih X_train 80% (match Colab); _v4_full = pelatihan penuh (schema a)",
        "metode": "Hybrid NB CategoricalNB+GaussianNB w_cat+w_gauss=1 grid0.1-0.9 komplemen StratifiedKFold10 rs42 seleksi F1->Recall->Precision tepat waktu holdout0.2/42; alpha=1.0 var_smoothing=1e-9; argmax; tidak threshold",
        "model_b_feature_engineering": "notebook feature_engineering_fitur + recompute kecepatan=total_sks/semester (semester>0) + fix semester<->Semester inferensi (salinan _v4; skrip lama tidak diubah)",
        "sumber_pelatihan_iceberg": TABLE_PELATIHAN, "sumber_inferensi_iceberg": TABLE_INFERENSI,
        "kelas": {"0": CLASS_NAMES[0], "1": CLASS_NAMES[1], "notebook_asli": {"0": CLASS_NAMES_NOTEBOOK[0], "1": CLASS_NAMES_NOTEBOOK[1]}, "label_rule": "label==1 iff semester>8"},
        "models": {k: {kk: vv for kk, vv in v.items() if not kk.startswith("_")} for k, v in results.items()},
        "ringkasan": summary_rows,
        "prediksi_berbeda_80pct": {"jumlah": n_berbeda, "persen": round(n_berbeda / len(hasil_v4) * 100, 4)},
        "user_colab_reference": {"model_a": "tepat 1764 / tidak 10836", "model_b": "tepat 7144 / tidak 5456"},
        "output": {"csv_80pct": "hasil_inferensi_v4.csv", "csv_full": "hasil_inferensi_v4_full.csv", "iceberg": TABLE_HASIL_V4},
        "tidak_menimpa_v3": True, "tidak_mengubah_skrip_lama": True, "tidak_mengubah_metode": True, "seed": RANDOM_STATE,
    }
    (OUT_DIR / "hasil_inferensi_v4_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=json_default), encoding="utf-8")

    tmp_path = TMP_DIR / "hasil_inferensi_v4_tmp"
    hasil_v4.to_parquet(tmp_path, index=False, engine="pyarrow")
    spark = get_spark("Tahap3 Inferensi v4")
    if not spark.catalog.tableExists(TABLE_HASIL_V4):
        spark.read.parquet(str(tmp_path)).writeTo(TABLE_HASIL_V4).using("iceberg").create()
        print("ICEBERG", TABLE_HASIL_V4, spark.table(TABLE_HASIL_V4).count())
    else:
        print("STOP iceberg exists", TABLE_HASIL_V4)
    spark.stop()

    print(json.dumps(summary_rows, ensure_ascii=False, indent=1))
    print("prediksi_berbeda_80pct", summary["prediksi_berbeda_80pct"])
    print("OUT", OUT_DIR)


if __name__ == "__main__":
    main()
