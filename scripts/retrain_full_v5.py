from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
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

DATA_DIR = ROOT / "Data" / "data fix"
TRAIN_FILE = DATA_DIR / "Training_Dataset_Full(1).xlsx"
INFER_FILE = DATA_DIR / "Inference_Dataset_Full(1).xlsx"

CAT_COLS = ["angkatan_enc", "jk_enc", "ipk_kategori"]
MODEL_A_NUM = ["total_sks", "jumlah_mk"]
MODEL_B_NUM = ["selisih_sks", "kecepatan_sks_per_semester"]
ID_COL = "id_mahasiswa"
TARGET = "label"

CV_FOLDS = 10
RANDOM_STATE = 42
TEST_SIZE = 0.2
WEIGHT_GRID = [round(float(w), 1) for w in np.arange(0.1, 1.0, 0.1)]

CLASS_ORDER = [0, 1]
CLASS_NAMES = {0: "tepat waktu", 1: "tidak tepat waktu"}
CLASS_NAMES_NOTEBOOK = {0: "Tepat Waktu", 1: "Terlambat"}
SELECTION_ORDER = ["F1 tepat waktu", "Recall tepat waktu", "Precision tepat waktu"]

SPECS = {
    "model_a_utama": {"label": "Model A (Utama)", "numerical": MODEL_A_NUM},
    "model_b_pembanding": {"label": "Model B (Pembanding, ada kebocoran label)", "numerical": MODEL_B_NUM},
}

OUT_DIR = ROOT / "output" / "_v5"
MODEL_DIR = OUT_DIR / "models"

FEATURE_MAIN = ["angkatan", "total_sks", "jumlah_mk", "selisih_sks", "kecepatan_sks_per_semester"] + CAT_COLS


def by_angkatan(df, pred_col, prob_col):
    table = (
        df.groupby("angkatan")
        .agg(total=(pred_col, "size"), tepat_waktu=(pred_col, lambda s: int((s == 0).sum())), tidak_tepat_waktu=(pred_col, lambda s: int((s == 1).sum())), rata_prob_tidak_tepat_waktu=(prob_col, "mean"))
        .reset_index()
    )
    table["persen_tidak_tepat_waktu"] = table["tidak_tepat_waktu"] / table["total"] * 100
    table["persen_tepat_waktu"] = table["tepat_waktu"] / table["total"] * 100
    total = pd.DataFrame([{"angkatan": "TOTAL", "total": int(table["total"].sum()), "tepat_waktu": int(table["tepat_waktu"].sum()), "tidak_tepat_waktu": int(table["tidak_tepat_waktu"].sum()), "rata_prob_tidak_tepat_waktu": float(df[prob_col].mean()), "persen_tidak_tepat_waktu": float(table["tidak_tepat_waktu"].sum() / table["total"].sum() * 100), "persen_tepat_waktu": float(table["tepat_waktu"].sum() / table["total"].sum() * 100)}])
    return pd.concat([table, total], ignore_index=True)


def json_default(obj):
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    return str(obj)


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
        rows.append({
            "Weight Cat": wc, "Weight Gauss": wg, "Total Weight": round(wc + wg, 1),
            "Accuracy": m["accuracy"],
            "Precision tepat waktu": m["precision_tepat_waktu"], "Recall tepat waktu": m["recall_tepat_waktu"], "F1 tepat waktu": m["f1_tepat_waktu"],
            "Precision tidak tepat waktu": m["precision_tidak_tepat_waktu"], "Recall tidak tepat waktu": m["recall_tidak_tepat_waktu"], "F1 tidak tepat waktu": m["f1_tidak_tepat_waktu"],
            "Precision Macro": m["precision_macro"], "Recall Macro": m["recall_macro"], "F1 Macro": m["f1_macro"],
            "Precision Weighted": m["precision_weighted"], "Recall Weighted": m["recall_weighted"], "F1 Weighted": m["f1_weighted"],
        })
    return pd.DataFrame(rows).sort_values("Weight Cat").reset_index(drop=True)


def pick_best(grid):
    return grid.sort_values(by=SELECTION_ORDER, ascending=False).iloc[0]


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    pelatihan = pd.read_excel(TRAIN_FILE)
    inferensi = pd.read_excel(INFER_FILE)

    y_all = pelatihan[TARGET].astype(int)
    idx = np.arange(len(pelatihan))
    idx_train, idx_test, y_train, y_test = train_test_split(idx, y_all, test_size=TEST_SIZE, random_state=RANDOM_STATE, stratify=y_all)
    y_train = np.asarray(y_train).astype(int)
    y_test = np.asarray(y_test).astype(int)

    print("scikit-learn", sklearn.__version__, "| python", sys.version.split()[0])
    print("pelatihan", pelatihan.shape, "inferensi", inferensi.shape, "sumber", TRAIN_FILE.name, INFER_FILE.name)

    results = {}
    inf_cat_all = inferensi[CAT_COLS].astype(int).to_numpy()

    for model_name, spec in SPECS.items():
        num_cols = spec["numerical"]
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
        grid.round(6).to_csv(OUT_DIR / f"grid_search_{model_name}_v5.csv", index=False)

        fold_df = per_fold(cat_tr, num_tr, y_train, skf, best_wc, best_wg)
        fold_df.insert(0, "Weight Cat", best_wc); fold_df.insert(1, "Weight Gauss", best_wg)
        fold_df.round(6).to_csv(OUT_DIR / f"metrik_per_fold_cv_{model_name}_v5.csv", index=False)
        metric_cols = [c for c in fold_df.columns if c not in ("Fold", "Weight Cat", "Weight Gauss")]
        pd.DataFrame({"Metrik": metric_cols, "Mean": [fold_df[c].mean() for c in metric_cols], "Std": [fold_df[c].std(ddof=1) for c in metric_cols]}).round(6).to_csv(OUT_DIR / f"metrik_cv_mean_std_{model_name}_v5.csv", index=False)

        pred_cv = cv_oof(cat_tr, num_tr, y_train, skf, best_wc, best_wg)
        cv_full = full_metrics(y_train, pred_cv)
        pd.DataFrame(np.array(cv_full["confusion_matrix"]), index=["Aktual tepat waktu", "Aktual tidak tepat waktu"], columns=["Pred tepat waktu", "Pred tidak tepat waktu"]).to_csv(OUT_DIR / f"confusion_matrix_cv_{model_name}_v5.csv")

        eval_model = make_hybrid(best_wc, best_wg)
        eval_model.fit(cat_tr, num_tr, y_train)
        pred_ho = np.argmax(eval_model.predict_proba(cat_te, num_te), axis=1)
        holdout = full_metrics(y_test, pred_ho)
        pd.DataFrame(np.array(holdout["confusion_matrix"]), index=["Aktual tepat waktu", "Aktual tidak tepat waktu"], columns=["Pred tepat waktu", "Pred tidak tepat waktu"]).to_csv(OUT_DIR / f"confusion_matrix_holdout_{model_name}_v5.csv")
        holdout_report = classification_report(y_test, pred_ho, labels=CLASS_ORDER, target_names=[CLASS_NAMES[0], CLASS_NAMES[1]], zero_division=0, output_dict=True)

        inf_num = inferensi[num_cols].astype(float).to_numpy()

        model_final = make_hybrid(best_wc, best_wg)
        model_final.fit(cat_tr, num_tr, y_train)
        proba = model_final.predict_proba(inf_cat_all, inf_num)
        pred = np.argmax(proba, axis=1)

        joblib.dump(model_final, MODEL_DIR / f"{model_name}_v5.joblib")

        n = len(inferensi)
        counts = (int((pred == 0).sum()), int((pred == 1).sum()))
        results[model_name] = {
            "display_name": spec["label"], "numerical_features": num_cols, "categorical_features": CAT_COLS,
            "best_weight_cat": best_wc, "best_weight_gauss": best_wg, "weights_source": "best_from_stratified_10fold_cv_on_pelatihan_only",
            "cv_oof": cv_full, "holdout_model_dilatih_80pct": holdout, "holdout_report": holdout_report,
            "evaluation_scheme": "notebook lama: model_final.fit(X_train) 80% pelatihan; grid CV hanya data pelatihan; holdout 0.2/42",
            "inference_n": n, "inference_counts_tepat_tidak": counts,
            "_pred": pred, "_proba": proba,
        }
        print(f"{spec['label']}: best {best_wc:.1f}/{best_wg:.1f} | CV F1tepat={cv_full['f1_tepat_waktu']:.4f} | Holdout acc={holdout['accuracy']:.4f} | inferensi {counts}")

    inf_base = inferensi.copy()

    def build_output(model_name, pred, proba):
        A = model_name == "model_a_utama"
        out = pd.DataFrame({ID_COL: inf_base[ID_COL].to_numpy()})
        for col in FEATURE_MAIN:
            if col in inf_base.columns:
                out[col] = inf_base[col].to_numpy()
        key = "prediksi_model_a" if A else "prediksi_model_b"
        out[key] = pred
        out[("prediksi_label_model_a" if A else "prediksi_label_model_b")] = [CLASS_NAMES[int(v)] for v in pred]
        out[("prob_tepat_waktu_model_a" if A else "prob_tepat_waktu_model_b")] = proba[:, 0]
        out[("prob_tidak_tepat_waktu_model_a" if A else "prob_tidak_tepat_waktu_model_b")] = proba[:, 1]
        return out

    a = results["model_a_utama"]; b = results["model_b_pembanding"]
    outA = build_output("model_a_utama", a["_pred"], a["_proba"])
    outB = build_output("model_b_pembanding", b["_pred"], b["_proba"])
    hasil = outA.merge(outB.drop(columns=[c for c in outB.columns if c in FEATURE_MAIN and c != ID_COL]), on=ID_COL, how="left")
    hasil["prediksi_berbeda"] = hasil["prediksi_model_a"] != hasil["prediksi_model_b"]
    hasil.to_csv(OUT_DIR / "hasil_inferensi_v5.csv", index=False)

    if "angkatan" in hasil.columns:
        by_angkatan(hasil, "prediksi_model_a", "prob_tidak_tepat_waktu_model_a").round(6).to_csv(OUT_DIR / "prediksi_per_angkatan_model_a_utama_v5.csv", index=False)
        by_angkatan(hasil, "prediksi_model_b", "prob_tidak_tepat_waktu_model_b").round(6).to_csv(OUT_DIR / "prediksi_per_angkatan_model_b_pembanding_v5.csv", index=False)
        per_ang = hasil.groupby("angkatan").agg(
            total=("id_mahasiswa", "size"),
            a_tepat=("prediksi_model_a", lambda s: int((s == 0).sum())), a_tidak=("prediksi_model_a", lambda s: int((s == 1).sum())),
            b_tepat=("prediksi_model_b", lambda s: int((s == 0).sum())), b_tidak=("prediksi_model_b", lambda s: int((s == 1).sum())),
            berbeda=("prediksi_berbeda", lambda s: int(s.sum())),
        ).reset_index()
        per_ang["persen_a_tidak"] = per_ang["a_tidak"] / per_ang["total"] * 100
        per_ang["persen_b_tidak"] = per_ang["b_tidak"] / per_ang["total"] * 100
        per_ang["persen_berbeda"] = per_ang["berbeda"] / per_ang["total"] * 100
        total = pd.DataFrame([{"angkatan": "TOTAL", "total": int(per_ang["total"].sum()), "a_tepat": int(per_ang["a_tepat"].sum()), "a_tidak": int(per_ang["a_tidak"].sum()), "b_tepat": int(per_ang["b_tepat"].sum()), "b_tidak": int(per_ang["b_tidak"].sum()), "berbeda": int(per_ang["berbeda"].sum()), "persen_a_tidak": float(hasil["prediksi_model_a"].eq(1).mean() * 100), "persen_b_tidak": float(hasil["prediksi_model_b"].eq(1).mean() * 100), "persen_berbeda": float(hasil["prediksi_berbeda"].mean() * 100)}])
        per_ang = pd.concat([per_ang, total], ignore_index=True)
        per_ang.round(6).to_csv(OUT_DIR / "prediksi_per_angkatan_model_a_vs_b_v5.csv", index=False)

    n_berbeda = int(hasil["prediksi_berbeda"].sum())
    summary = {
        "tujuan": "Colab == sistem: metode identik + sumber identik + versi identik + seed + schema",
        "scikit_learn_version": sklearn.__version__, "python_version": sys.version.split()[0],
        "repo_requirements": "scikit-learn==1.9.0", "seed": RANDOM_STATE,
        "sumber_pelatihan": str(TRAIN_FILE), "sumber_inferensi": str(INFER_FILE),
        "sumber_atau_iceberg_setara": "Iceberg _v3 (training_dataset_v3/inference_dataset_v3) dibuktikan identik dengan file sumber",
        "metode": "Hybrid NB CategoricalNB(alpha=1.0)+GaussianNB(var_smoothing=1e-9); w_cat*logP_cat + w_gauss*logP_gauss; softmax; argmax; tidak threshold; w_cat+w_gauss=1; grid np.arange(0.1,1.0,0.1) w_gauss=1-w_cat; StratifiedKFold-10 shuffle rs=42; seleksi F1->Recall->Precision tepat waktu; holdout 0.2/42 stratify; model_final.fit(X_train) 80% (notebook); kategorikal angkatan_enc/jk_enc/ipk_kategori; no-FE kecepatan (pakai kolom data 2dp; NB kecepatan dari total_sks/semester ~ sama); no nulls; no re-split/shuffle/change",
        "model_b_kecepatan_catatan": "skrip notebook Model B recompute kecepatan=total_sks/semester penuh; data kolom dibulatkan 2dp; angka kamu Colab == kolom data no-recompute; untuk parity pakai kolom data (atau selaraskan dgn skrip notebook + 'semester' vs 'Semester' inferensi + versi sklearn)",
        "kelas": {"0": CLASS_NAMES[0], "1": CLASS_NAMES[1], "notebook_asli": {"0": CLASS_NAMES_NOTEBOOK[0], "1": CLASS_NAMES_NOTEBOOK[1]}},
        "models": {k: {kk: vv for kk, vv in v.items() if not kk.startswith("_")} for k, v in results.items()},
        "prediksi_berbeda": {"jumlah": n_berbeda, "persen": round(n_berbeda / len(hasil) * 100, 4)},
        "user_colab_reference": {"model_a": "tepat 1764 / tidak 10836", "model_b": "tepat 7144 / tidak 5456"},
        "csv": "hasil_inferensi_v5.csv", "tidak_menimpa": True, "tidak_mengubah_skrip_lama": True, "tidak_mengubah_metode": True,
    }
    (OUT_DIR / "hasil_inferensi_v5_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=json_default), encoding="utf-8")

    print("prediksi_berbeda", summary["prediksi_berbeda"])
    print("OUT", OUT_DIR)


if __name__ == "__main__":
    main()
