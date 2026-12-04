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

TARGET = "label"
ID_COL = "id_mahasiswa"
CAT_COLS = ["angkatan_enc", "jk_enc", "ipk_kategori"]
MODEL_A_NUM = ["total_sks", "jumlah_mk"]
MODEL_B_NUM = ["selisih_sks", "kecepatan_sks_per_semester"]

CV_FOLDS = 10
RANDOM_STATE = 42
TEST_SIZE = 0.2
WEIGHT_GRID = [round(float(w), 1) for w in np.arange(0.1, 1.0, 0.1)]
CAT_ALPHA = 1.0
GAUSS_VAR_SMOOTHING = 1e-9

CLASS_ORDER = [0, 1]
CLASS_NAMES = {0: "tepat waktu", 1: "tidak tepat waktu"}
CLASS_POSITIF = 0
SELECTION_ORDER = ["F1 tepat waktu", "Recall tepat waktu", "Precision tepat waktu"]

SPECS = {
    "model_a_utama": {"label": "Model A (Utama)", "numerical": MODEL_A_NUM},
    "model_b_pembanding": {"label": "Model B (Pembanding, ada kebocoran label)", "numerical": MODEL_B_NUM},
}

OUT_DIR = Path("/opt/airflow/results/output_v3")
MODEL_DIR = OUT_DIR / "models"

GRID_COLS = [
    "Accuracy",
    "Precision tepat waktu", "Recall tepat waktu", "F1 tepat waktu",
    "Precision tidak tepat waktu", "Recall tidak tepat waktu", "F1 tidak tepat waktu",
    "Precision Macro", "Recall Macro", "F1 Macro",
    "Precision Weighted", "Recall Weighted", "F1 Weighted",
]
FOLD_METRICS = [
    "Accuracy",
    "Precision tepat waktu", "Recall tepat waktu", "F1 tepat waktu",
    "Precision tidak tepat waktu", "Recall tidak tepat waktu", "F1 tidak tepat waktu",
    "F1 Macro", "F1 Weighted",
]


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
        "accuracy": acc,
        "n": int(len(y_true)),
        "per_class": {str(CLASS_ORDER[i]): {"nama": CLASS_NAMES[CLASS_ORDER[i]], "support": int(s[i]), "precision": float(p[i]), "recall": float(r[i]), "f1": float(f[i])} for i in range(len(CLASS_ORDER))},
        "precision_tepat_waktu": float(p[0]), "recall_tepat_waktu": float(r[0]), "f1_tepat_waktu": float(f[0]),
        "precision_tidak_tepat_waktu": float(p[1]), "recall_tidak_tepat_waktu": float(r[1]), "f1_tidak_tepat_waktu": float(f[1]),
        "precision_macro": float(pm), "recall_macro": float(rm), "f1_macro": float(fm),
        "precision_weighted": float(pw), "recall_weighted": float(rw), "f1_weighted": float(fw),
        "confusion_matrix": cm.tolist(),
        "confusion_matrix_labels": [CLASS_NAMES[0], CLASS_NAMES[1]],
    }


def grid_row(m: dict) -> dict:
    return {
        "Accuracy": m["accuracy"],
        "Precision tepat waktu": m["precision_tepat_waktu"], "Recall tepat waktu": m["recall_tepat_waktu"], "F1 tepat waktu": m["f1_tepat_waktu"],
        "Precision tidak tepat waktu": m["precision_tidak_tepat_waktu"], "Recall tidak tepat waktu": m["recall_tidak_tepat_waktu"], "F1 tidak tepat waktu": m["f1_tidak_tepat_waktu"],
        "Precision Macro": m["precision_macro"], "Recall Macro": m["recall_macro"], "F1 Macro": m["f1_macro"],
        "Precision Weighted": m["precision_weighted"], "Recall Weighted": m["recall_weighted"], "F1 Weighted": m["f1_weighted"],
    }


def fold_row(m: dict) -> dict:
    return {
        "Accuracy": m["accuracy"],
        "Precision tepat waktu": m["precision_tepat_waktu"], "Recall tepat waktu": m["recall_tepat_waktu"], "F1 tepat waktu": m["f1_tepat_waktu"],
        "Precision tidak tepat waktu": m["precision_tidak_tepat_waktu"], "Recall tidak tepat waktu": m["recall_tidak_tepat_waktu"], "F1 tidak tepat waktu": m["f1_tidak_tepat_waktu"],
        "F1 Macro": m["f1_macro"], "F1 Weighted": m["f1_weighted"],
    }


def make_hybrid(weight_cat, weight_gauss):
    return HybridNaiveBayes(weight_cat=weight_cat, weight_gauss=weight_gauss)


def cv_oof(cat, num, y, splitter, weight_cat, weight_gauss):
    y = np.asarray(y).astype(int)
    oof = np.zeros((len(y), len(CLASS_ORDER)))
    for train_idx, valid_idx in splitter.split(cat, y):
        model = make_hybrid(weight_cat, weight_gauss)
        model.fit(cat[train_idx], num[train_idx], y[train_idx])
        oof[valid_idx] = model.predict_proba(cat[valid_idx], num[valid_idx])
    return np.argmax(oof, axis=1)


def per_fold(cat, num, y, splitter, weight_cat, weight_gauss):
    y = np.asarray(y).astype(int)
    rows = []
    for fold, (train_idx, valid_idx) in enumerate(splitter.split(cat, y), start=1):
        model = make_hybrid(weight_cat, weight_gauss)
        model.fit(cat[train_idx], num[train_idx], y[train_idx])
        pred = np.argmax(model.predict_proba(cat[valid_idx], num[valid_idx]), axis=1)
        m = full_metrics(y[valid_idx], pred)
        r = {"Fold": fold, "Jumlah Validasi": int(len(valid_idx))}
        r.update(fold_row(m))
        rows.append(r)
    return pd.DataFrame(rows)


def weight_grid_search(cat, num, y, splitter):
    y = np.asarray(y).astype(int)
    rows = []
    for weight_cat in WEIGHT_GRID:
        weight_gauss = round(1.0 - weight_cat, 1)
        pred = cv_oof(cat, num, y, splitter, weight_cat, weight_gauss)
        m = full_metrics(y, pred)
        row = {"Weight Cat": weight_cat, "Weight Gauss": weight_gauss, "Total Weight": round(weight_cat + weight_gauss, 1)}
        row.update(grid_row(m))
        cm = np.array(m["confusion_matrix"])
        row["CM tepat->tepat"] = int(cm[0, 0]); row["CM tepat->tidak"] = int(cm[0, 1])
        row["CM tidak->tepat"] = int(cm[1, 0]); row["CM tidak->tidak"] = int(cm[1, 1])
        rows.append(row)
    return pd.DataFrame(rows).sort_values("Weight Cat").reset_index(drop=True)


def pick_best(grid: pd.DataFrame) -> pd.Series:
    return grid.sort_values(by=SELECTION_ORDER, ascending=False).iloc[0]


def confusion_csv_and_svg(cm, path_csv, path_svg, title):
    cm = np.array(cm)
    names = [CLASS_NAMES[0], CLASS_NAMES[1]]
    pd.DataFrame(cm, index=[f"Aktual {names[0]}", f"Aktual {names[1]}"], columns=[f"Pred {names[0]}", f"Pred {names[1]}"]).to_csv(path_csv)
    vmax = max(int(cm.max()), 1)
    cell = 120
    margin_l = 160
    margin_t = 70
    w = margin_l + cell * 2 + 20
    h = margin_t + cell * 2 + 40

    def shade(v):
        t = v / vmax
        r = int(255 - (255 - 33) * t)
        g = int(255 - (255 - 102) * t)
        b = int(255 - (255 - 172) * t)
        return f"rgb({r},{g},{b})"

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}">',
             f'<text x="{margin_l}" y="24" font-family="sans-serif" font-size="14">{title}</text>']
    parts.append(f'<text x="{margin_l + cell}" y="50" font-family="sans-serif" font-size="11" text-anchor="middle">Pred {names[0]}</text>')
    parts.append(f'<text x="{margin_l + cell * 1.5 + 20}" y="50" font-family="sans-serif" font-size="11" text-anchor="middle">Pred {names[1]}</text>')
    for i in range(2):
        for j in range(2):
            x = margin_l + j * cell
            y = margin_t + i * cell
            v = int(cm[i, j])
            txt_color = "#ffffff" if v / vmax > 0.5 else "#000000"
            parts.append(f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" fill="{shade(v)}" stroke="#333"/>')
            parts.append(f'<text x="{x + cell / 2}" y="{y + cell / 2 + 5}" font-family="sans-serif" font-size="18" text-anchor="middle" fill="{txt_color}">{v}</text>')
    parts.append(f'<text x="20" y="{margin_t + cell / 2 + 5}" font-family="sans-serif" font-size="11">Aktual {names[0]}</text>')
    parts.append(f'<text x="20" y="{margin_t + cell + cell / 2 + 5}" font-family="sans-serif" font-size="11">Aktual {names[1]}</text>')
    parts.append("</svg>")
    Path(path_svg).write_text("\n".join(parts), encoding="utf-8")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    spark = get_spark("Tahap2 Hybrid NB Grid Search v3")
    train_df = spark.table(TABLE_PELATIHAN).toPandas()
    spark.stop()

    feature_cols_all = CAT_COLS + MODEL_A_NUM + MODEL_B_NUM
    if train_df[feature_cols_all + [TARGET]].isna().any().any():
        raise ValueError("nilai kosong pada kolom model pelatihan")

    y_all = train_df[TARGET].astype(int)
    idx = np.arange(len(train_df))
    idx_train, idx_test, y_train, y_test = train_test_split(idx, y_all, test_size=TEST_SIZE, random_state=RANDOM_STATE, stratify=y_all)
    y_train = np.asarray(y_train).astype(int)
    y_test = np.asarray(y_test).astype(int)

    n_rows = int(len(train_df))
    n_unique = int(train_df[ID_COL].nunique())
    label_dist = {str(k): int(v) for k, v in y_all.value_counts().sort_index().items()}

    skf = StratifiedKFold(n_splits=CV_FOLDS, shuffle=True, random_state=RANDOM_STATE)
    results = {}

    for model_name, spec in SPECS.items():
        num_cols = spec["numerical"]
        feature_cols = CAT_COLS + num_cols
        X = train_df[feature_cols].copy()
        X_train = X.iloc[idx_train].copy()
        X_test = X.iloc[idx_test].copy()
        cat_train = X_train[CAT_COLS].astype(int).to_numpy()
        num_train = X_train[num_cols].astype(float).to_numpy()
        cat_test = X_test[CAT_COLS].astype(int).to_numpy()
        num_test = X_test[num_cols].astype(float).to_numpy()

        grid = weight_grid_search(cat_train, num_train, y_train, skf)
        best = pick_best(grid)
        best_wc = float(best["Weight Cat"]); best_wg = float(best["Weight Gauss"])
        grid.round(6).to_csv(OUT_DIR / f"grid_search_{model_name}_v3.csv", index=False)

        fold_df = per_fold(cat_train, num_train, y_train, skf, best_wc, best_wg)
        fold_df.insert(0, "Weight Cat", best_wc); fold_df.insert(1, "Weight Gauss", best_wg)
        fold_df.to_csv(OUT_DIR / f"metrik_per_fold_cv_{model_name}_v3.csv", index=False)
        metric_cols = [c for c in FOLD_METRICS if c in fold_df.columns]
        cv_mean = {c: float(fold_df[c].mean()) for c in metric_cols}
        cv_std = {c: float(fold_df[c].std(ddof=1)) for c in metric_cols}
        pd.DataFrame({"Metrik": metric_cols, "Mean": [cv_mean[c] for c in metric_cols], "Std": [cv_std[c] for c in metric_cols]}).round(6).to_csv(OUT_DIR / f"metrik_cv_mean_std_{model_name}_v3.csv", index=False)

        pred_cv = cv_oof(cat_train, num_train, y_train, skf, best_wc, best_wg)
        cv_full = full_metrics(y_train, pred_cv)
        confusion_csv_and_svg(cv_full["confusion_matrix"], OUT_DIR / f"confusion_matrix_cv_{model_name}_v3.csv", OUT_DIR / f"confusion_matrix_cv_{model_name}_v3.svg", f"CV OOF {model_name}")

        eval_model = make_hybrid(best_wc, best_wg)
        eval_model.fit(cat_train, num_train, y_train)
        proba_ho = eval_model.predict_proba(cat_test, num_test)
        pred_ho = np.argmax(proba_ho, axis=1)
        holdout = full_metrics(y_test, pred_ho)
        confusion_csv_and_svg(holdout["confusion_matrix"], OUT_DIR / f"confusion_matrix_holdout_{model_name}_v3.csv", OUT_DIR / f"confusion_matrix_holdout_{model_name}_v3.svg", f"Holdout {model_name}")
        holdout_report = classification_report(y_test, pred_ho, labels=CLASS_ORDER, target_names=[CLASS_NAMES[0], CLASS_NAMES[1]], zero_division=0, output_dict=True)

        final_model = make_hybrid(best_wc, best_wg)
        cat_all = X[CAT_COLS].astype(int).to_numpy()
        num_all = X[num_cols].astype(float).to_numpy()
        final_model.fit(cat_all, num_all, y_all.astype(int).to_numpy())

        model_path = MODEL_DIR / f"{model_name}_v3.joblib"
        joblib.dump(final_model, model_path)

        results[model_name] = {
            "display_name": spec["label"], "numerical_features": num_cols, "categorical_features": CAT_COLS,
            "best_weight_cat": best_wc, "best_weight_gauss": best_wg, "total_weight": best_wc + best_wg,
            "weights_source": "best_from_stratified_10fold_cv_on_pelatihan_only",
            "grid": grid.round(6).to_dict(orient="records"),
            "cv_oof": cv_full, "cv_mean": cv_mean, "cv_std": cv_std, "cv_per_fold": fold_df.to_dict(orient="records"),
            "holdout_eval_model_dilatih_80pct": holdout, "holdout_report": holdout_report,
            "evaluation_scheme": "(a) grid CV->holdout model-latih-80%; final model dilatih pelatihan PENUH untuk inferensi; holdout final tidak diukur karena final melihat test",
            "final_model_dilatih_pelatihan_penuh": True, "n_pelatihan_final": int(len(y_all)),
            "model_artifact": str(model_path),
            "smoothing": {"CategoricalNB.alpha": CAT_ALPHA, "GaussianNB.var_smoothing": GAUSS_VAR_SMOOTHING},
            "class_names": {"0": CLASS_NAMES[0], "1": CLASS_NAMES[1]}, "kelas_positif_seleksi": CLASS_POSITIF,
        }

        meta = {k: v for k, v in results[model_name].items() if k not in ("grid", "cv_per_fold")}
        meta["dataset"] = {"sumber": TABLE_PELATIHAN, "jumlah_baris": n_rows, "id_mahasiswa_unik": n_unique, "distribusi_label": label_dist, "split_train": int(len(idx_train)), "split_test": int(len(idx_test)), "nilai_kosong_kolom_model": 0, "multi_baris_per_mahasiswa": bool(n_unique != n_rows)}
        meta["random_state"] = RANDOM_STATE; meta["cv_folds"] = CV_FOLDS; meta["test_size"] = TEST_SIZE
        (MODEL_DIR / f"{model_name}_v3_metadata.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2, default=json_default), encoding="utf-8")

        print(f"{spec['label']}: best Cat={best_wc:.1f}/Gauss={best_wg:.1f} | CV F1tepat={cv_full['f1_tepat_waktu']:.4f} macro={cv_full['f1_macro']:.4f} | Holdout acc={holdout['accuracy']:.4f} F1tepat={holdout['f1_tepat_waktu']:.4f} F1tidak={holdout['f1_tidak_tepat_waktu']:.4f}")

    summary = {
        "sumber_pelatihan_iceberg": TABLE_PELATIHAN,
        "katalog": CATALOG, "namespace": NAMESPACE, "layer": "gold",
        "data": {"jumlah_baris": n_rows, "id_mahasiswa_unik": n_unique, "multi_baris_per_mahasiswa": bool(n_unique != n_rows), "nilai_kosong_kolom_model": 0, "distribusi_label": label_dist, "label_rule_terverifikasi": "label==1 iff semester>8; label==0 iff semester<=8", "split_train": int(len(idx_train)), "split_test": int(len(idx_test))},
        "desain": {
            "algoritma": "Hybrid Naive Bayes (CategoricalNB + GaussianNB, w_cat*logP_cat + w_gauss*logP_gauss, softmax argmax, tanpa threshold)",
            "fitur_kategorikal": CAT_COLS, "model_a_numerik": MODEL_A_NUM, "model_b_numerik": MODEL_B_NUM,
            "grid_bobot": WEIGHT_GRID, "komplemen": "w_gauss = 1 - w_cat (9 kombinasi; w_cat + w_gauss = 1)",
            "validasi": f"StratifiedKFold {CV_FOLDS} shuffle random_state={RANDOM_STATE}; OOF pooled; holdout test_size={TEST_SIZE} stratify random_state={RANDOM_STATE}",
            "seleksi_bobot": SELECTION_ORDER + ["hanya data pelatihan (CV), bukan data uji"],
            "smoothing": {"CategoricalNB.alpha": CAT_ALPHA, "GaussianNB.var_smoothing": GAUSS_VAR_SMOOTHING},
            "kelas": {"0": CLASS_NAMES[0], "1": CLASS_NAMES[1], "kelas_positif_seleksi": CLASS_POSITIF},
            "evaluasi": "(a) grid CV->holdout model-latih-80% + final full-pelatihan untuk inferensi; lapor jujur",
            "seed": RANDOM_STATE, "membaca_dari": "Iceberg (bukan file mentah)",
        },
        "models": results,
        "catatan_model_b": "Model B pembanding saja; kebocoran label: label==1 iff semester>8; kecepatan=total_sks/semester & selisih_sks merekonstruksi semester; performa tinggi bukan bukti generalisasi; jangan simpulkan Model B lebih baik.",
    }
    (OUT_DIR / "pemodelan_hybrid_nb_v3.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, default=json_default), encoding="utf-8")


if __name__ == "__main__":
    main()
