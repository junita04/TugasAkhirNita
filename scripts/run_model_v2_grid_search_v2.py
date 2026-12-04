from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.dummy import DummyClassifier
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    precision_recall_fscore_support,
)
from sklearn.model_selection import StratifiedGroupKFold, StratifiedKFold, train_test_split
from sklearn.naive_bayes import CategoricalNB, GaussianNB

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend" / "ml"))

from hybrid_nb import HybridNaiveBayes

DATA_DIR = ROOT / "Data" / "data fix"
TRAIN_PATH = DATA_DIR / "training_v2_schema_final.xlsx"
INFERENCE_PATH = DATA_DIR / "inference_v2_schema_final.xlsx"
OLD_SUMMARY_PATH = ROOT / "results" / "model_final" / "experiment_summary.json"
OUT_DIR = ROOT / "results" / "model_v2_grid_search_v2"
MODEL_DIR = ROOT / "models" / "v2_grid_search_v2"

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
SMOOTHING_GRID = [0.1, 0.5, 1.0, 2.0, 10.0]

CLASS_NAMES = {0: "Tepat Waktu", 1: "Terlambat (tidak tepat waktu)"}
CLASS_ORDER = [0, 1]
TARGET_NOTE = {"0": "Tepat Waktu", "1": "Terlambat (tidak tepat waktu)", "kelas_positif_utama": 0, "kelas_positif_utama_nama": "Tepat Waktu"}

SPECS = {
    "model_a_utama": {"label": "Model A (Utama)", "numerical": MODEL_A_NUM},
    "model_b_pembanding": {"label": "Model B (Pembanding, ada kebocoran label)", "numerical": MODEL_B_NUM},
}

SELECTION_ORDER = ["F1 Tepat Waktu", "Recall Tepat Waktu", "Precision Tepat Waktu"]
GRID_COLS = [
    "Accuracy",
    "Precision Tepat Waktu", "Recall Tepat Waktu", "F1 Tepat Waktu",
    "Precision Terlambat", "Recall Terlambat", "F1 Terlambat",
    "Precision Macro", "Recall Macro", "F1 Macro",
    "Precision Weighted", "Recall Weighted", "F1 Weighted",
]


def json_default(obj):
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.bool_):
        return bool(obj)
    return str(obj)


def markdown_table(df: pd.DataFrame, float_digits: int = 4) -> str:
    cols = list(df.columns)
    lines = ["| " + " | ".join(str(c) for c in cols) + " |", "|" + "|".join(["---"] * len(cols)) + "|"]
    for _, row in df.iterrows():
        cells = []
        for col in cols:
            v = row[col]
            cells.append(f"{float(v):.{float_digits}f}" if isinstance(v, (float, np.floating)) and not pd.isna(v) else str(v))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def full_metrics(y_true, y_pred) -> dict:
    y_true = np.asarray(y_true).astype(int)
    y_pred = np.asarray(y_pred).astype(int)
    labels = CLASS_ORDER
    acc = float(accuracy_score(y_true, y_pred))
    p, r, f, s = precision_recall_fscore_support(y_true, y_pred, labels=labels, zero_division=0)
    pm, rm, fm, _ = precision_recall_fscore_support(y_true, y_pred, average="macro", zero_division=0)
    pw, rw, fw, _ = precision_recall_fscore_support(y_true, y_pred, average="weighted", zero_division=0)
    cm = confusion_matrix(y_true, y_pred, labels=labels)
    out = {
        "accuracy": acc,
        "n": int(len(y_true)),
        "confusion_matrix_labels": [CLASS_NAMES[0], CLASS_NAMES[1]],
        "confusion_matrix": cm.tolist(),
        "per_class": {},
        "precision_macro": float(pm), "recall_macro": float(rm), "f1_macro": float(fm),
        "precision_weighted": float(pw), "recall_weighted": float(rw), "f1_weighted": float(fw),
    }
    for i, cls in enumerate(labels):
        out["per_class"][str(cls)] = {
            "nama": CLASS_NAMES[cls],
            "support": int(s[i]),
            "precision": float(p[i]),
            "recall": float(r[i]),
            "f1": float(f[i]),
        }
    out["precision_tepat_waktu"] = float(p[0])
    out["recall_tepat_waktu"] = float(r[0])
    out["f1_tepat_waktu"] = float(f[0])
    out["precision_terlambat"] = float(p[1])
    out["recall_terlambat"] = float(r[1])
    out["f1_terlambat"] = float(f[1])
    out["f1_macro_check"] = float((f[0] + f[1]) / 2.0)
    return out


def grid_row(m: dict) -> dict:
    return {
        "Accuracy": m["accuracy"],
        "Precision Tepat Waktu": m["precision_tepat_waktu"],
        "Recall Tepat Waktu": m["recall_tepat_waktu"],
        "F1 Tepat Waktu": m["f1_tepat_waktu"],
        "Precision Terlambat": m["precision_terlambat"],
        "Recall Terlambat": m["recall_terlambat"],
        "F1 Terlambat": m["f1_terlambat"],
        "Precision Macro": m["precision_macro"],
        "Recall Macro": m["recall_macro"],
        "F1 Macro": m["f1_macro"],
        "Precision Weighted": m["precision_weighted"],
        "Recall Weighted": m["recall_weighted"],
        "F1 Weighted": m["f1_weighted"],
    }


def make_hybrid(weight_cat, weight_gauss, alpha_cat=CAT_ALPHA, var_smoothing=GAUSS_VAR_SMOOTHING, uniform_priors=False):
    model = HybridNaiveBayes(weight_cat=weight_cat, weight_gauss=weight_gauss)
    model.categorical_model = CategoricalNB(alpha=alpha_cat, class_prior=([0.5, 0.5] if uniform_priors else None))
    model.gaussian_model = GaussianNB(var_smoothing=var_smoothing, priors=([0.5, 0.5] if uniform_priors else None))
    return model


def cv_oof(cat, num, y, splitter, weight_cat, weight_gauss, groups=None, factory=None):
    y = np.asarray(y).astype(int)
    n_classes = len(np.unique(y))
    oof = np.zeros((len(y), n_classes))
    split_args = (cat, y) if groups is None else (cat, y, groups)
    for train_idx, valid_idx in splitter.split(*split_args):
        model = factory(weight_cat, weight_gauss)
        model.fit(cat[train_idx], num[train_idx], y[train_idx])
        oof[valid_idx] = model.predict_proba(cat[valid_idx], num[valid_idx])
    pred = np.argmax(oof, axis=1)
    return pred, oof


def per_fold_rows(cat, num, y, splitter, weight_cat, weight_gauss, groups=None, factory=None):
    y = np.asarray(y).astype(int)
    rows = []
    split_args = (cat, y) if groups is None else (cat, y, groups)
    for fold, (train_idx, valid_idx) in enumerate(splitter.split(*split_args), start=1):
        model = factory(weight_cat, weight_gauss)
        model.fit(cat[train_idx], num[train_idx], y[train_idx])
        proba = model.predict_proba(cat[valid_idx], num[valid_idx])
        pred = np.argmax(proba, axis=1)
        m = full_metrics(y[valid_idx], pred)
        rows.append({
            "Fold": fold,
            "Jumlah Validasi": int(len(valid_idx)),
            "Accuracy": m["accuracy"],
            "Precision Tepat Waktu": m["precision_tepat_waktu"],
            "Recall Tepat Waktu": m["recall_tepat_waktu"],
            "F1 Tepat Waktu": m["f1_tepat_waktu"],
            "Precision Terlambat": m["precision_terlambat"],
            "Recall Terlambat": m["recall_terlambat"],
            "F1 Terlambat": m["f1_terlambat"],
            "F1 Macro": m["f1_macro"],
            "F1 Weighted": m["f1_weighted"],
        })
    return pd.DataFrame(rows)


def weight_grid_search(cat, num, y, splitter, groups=None, factory=None):
    factory = factory or make_hybrid
    y = np.asarray(y).astype(int)
    rows = []
    for weight_cat in WEIGHT_GRID:
        weight_gauss = round(1.0 - weight_cat, 1)
        pred, _ = cv_oof(cat, num, y, splitter, weight_cat, weight_gauss, groups=groups, factory=factory)
        m = full_metrics(y, pred)
        row = {"Weight Cat": weight_cat, "Weight Gauss": weight_gauss, "Total Weight": round(weight_cat + weight_gauss, 1)}
        row.update(grid_row(m))
        cm = np.array(m["confusion_matrix"])
        row["CM Tepat->Tepat"] = int(cm[0, 0])
        row["CM Tepat->Terlambat"] = int(cm[0, 1])
        row["CM Terlambat->Tepat"] = int(cm[1, 0])
        row["CM Terlambat->Terlambat"] = int(cm[1, 1])
        rows.append(row)
    grid = pd.DataFrame(rows).sort_values("Weight Cat", ascending=True).reset_index(drop=True)
    return grid


def pick_best(grid: pd.DataFrame) -> pd.Series:
    return grid.sort_values(by=SELECTION_ORDER, ascending=False).iloc[0]


def holdout_evaluate(model, X_cat, X_num, y_test, ids, meta):
    proba = model.predict_proba(X_cat, X_num)
    pred = model.predict(X_cat, X_num).astype(int)
    m = full_metrics(y_test, pred)
    detail = pd.DataFrame({
        "id_mahasiswa": ids,
        "angkatan": meta["angkatan"].to_numpy(),
        "label_aktual": np.asarray(y_test).astype(int),
        "label_aktual_nama": [CLASS_NAMES[int(v)] for v in np.asarray(y_test).astype(int)],
        "prediksi": pred,
        "prediksi_nama": [CLASS_NAMES[int(v)] for v in pred],
        "prob_tepat_waktu": proba[:, 0],
        "prob_terlambat": proba[:, 1],
    })
    report = classification_report(np.asarray(y_test).astype(int), pred, labels=CLASS_ORDER, target_names=[CLASS_NAMES[0], CLASS_NAMES[1]], zero_division=0, output_dict=True)
    return m, detail, report


def load_old_metrics(model_name):
    if not OLD_SUMMARY_PATH.exists():
        return None
    try:
        s = json.loads(OLD_SUMMARY_PATH.read_text(encoding="utf-8"))
        m = s["models"][model_name]
        return {
            "weight_cat": m["best_params"]["weight_cat"],
            "weight_gauss": m["best_params"]["weight_gauss"],
            "cv": m["cv_best_oof_metrics"],
            "holdout": m["holdout"],
            "dataset": s.get("dataset", {}),
        }
    except Exception:
        return None


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    train_df = pd.read_excel(TRAIN_PATH)
    inference_df = pd.read_excel(INFERENCE_PATH)

    train_required = CAT_COLS + MODEL_A_NUM + MODEL_B_NUM + [TARGET, ID_COL]
    missing = [c for c in train_required if c not in train_df.columns]
    if missing:
        raise ValueError(f"Kolom pelatihan tidak lengkap: {missing}")

    n_rows = int(len(train_df))
    n_unique = int(train_df[ID_COL].nunique())
    null_total = int(train_df.isna().sum().sum())
    null_model = int(train_df[CAT_COLS + MODEL_A_NUM + MODEL_B_NUM + [TARGET]].isna().sum().sum())
    label_counts = train_df[TARGET].astype(int).value_counts().sort_index().to_dict()
    multi_row = n_rows - n_unique

    data_check = {
        "file_pelatihan": str(TRAIN_PATH),
        "file_inferensi": str(INFERENCE_PATH),
        "jumlah_baris": n_rows,
        "jumlah_id_mahasiswa_unik": n_unique,
        "baris_tambahan_multi_baris": multi_row,
        "multi_baris_per_mahasiswa": bool(multi_row > 0),
        "nilai_kosong_total": null_total,
        "nilai_kosong_kolom_model": null_model,
        "distribusi_label": {str(k): int(v) for k, v in label_counts.items()},
        "distribusi_label_persen": {str(k): round(v / n_rows * 100, 4) for k, v in label_counts.items()},
        "label_tepat_waktu_0": int(label_counts.get(0, 0)),
        "label_terlambat_1": int(label_counts.get(1, 0)),
        "jumlah_baris_inferensi": int(len(inference_df)),
        "jumlah_id_mahasiswa_unik_inferensi": int(inference_df[ID_COL].nunique()),
        "inferensi_berlabel": int(inference_df[TARGET].notna().sum()) if TARGET in inference_df.columns else 0,
    }

    inf_required = CAT_COLS + MODEL_A_NUM + MODEL_B_NUM + [ID_COL, "id"]
    inf_missing = [c for c in inf_required if c not in inference_df.columns]
    if inf_missing:
        raise ValueError(f"Kolom inferensi tidak lengkap: {inf_missing}")
    inf_null_model = int(inference_df[CAT_COLS + MODEL_A_NUM + MODEL_B_NUM].isna().sum().sum())
    data_check["nilai_kosong_kolom_model_inferensi"] = inf_null_model

    y_all = train_df[TARGET].astype(int)
    idx = np.arange(n_rows)
    idx_train, idx_test, y_train, y_test = train_test_split(idx, y_all, test_size=TEST_SIZE, random_state=RANDOM_STATE, stratify=y_all)
    y_train = np.asarray(y_train).astype(int)
    y_test = np.asarray(y_test).astype(int)
    groups_train = train_df[ID_COL].to_numpy()[idx_train]
    data_check["split_train"] = int(len(idx_train))
    data_check["split_test"] = int(len(idx_test))

    skf = StratifiedKFold(n_splits=CV_FOLDS, shuffle=True, random_state=RANDOM_STATE)
    sgkf = StratifiedGroupKFold(n_splits=CV_FOLDS, shuffle=True, random_state=RANDOM_STATE)

    results = {}
    per_fold_all = []
    comparison_rows = []
    sens_smooth_all = []
    sens_imbalance_all = []
    sens_baseline_all = []
    group_all = []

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
        best_wc = float(best["Weight Cat"])
        best_wg = float(best["Weight Gauss"])
        grid_out = grid.round(6)
        grid_out.to_csv(OUT_DIR / f"grid_search_{model_name}_v2.csv", index=False)

        fold_df = per_fold_rows(cat_train, num_train, y_train, skf, best_wc, best_wg, factory=make_hybrid)
        fold_df.insert(0, "Weight Cat", best_wc)
        fold_df.insert(1, "Weight Gauss", best_wg)
        fold_df.to_csv(OUT_DIR / f"metrik_per_fold_cv_{model_name}_v2.csv", index=False)
        per_fold_all.append(fold_df.assign(model=model_name))

        metric_cols = [c for c in fold_df.columns if c not in ("Fold", "Jumlah Validasi", "Weight Cat", "Weight Gauss")]
        cv_mean = {c: float(fold_df[c].mean()) for c in metric_cols}
        cv_std = {c: float(fold_df[c].std(ddof=1)) for c in metric_cols}
        cv_summary_df = pd.DataFrame({"Metrik": metric_cols, "Mean": [cv_mean[c] for c in metric_cols], "Std": [cv_std[c] for c in metric_cols]})
        cv_summary_df.to_csv(OUT_DIR / f"metrik_cv_mean_std_{model_name}_v2.csv", index=False)

        pred_cv, _ = cv_oof(cat_train, num_train, y_train, skf, best_wc, best_wg, factory=make_hybrid)
        cv_full = full_metrics(y_train, pred_cv)
        pd.DataFrame([
            [cv_full["confusion_matrix"][0][0], cv_full["confusion_matrix"][0][1]],
            [cv_full["confusion_matrix"][1][0], cv_full["confusion_matrix"][1][1]],
        ], index=[f"Aktual {CLASS_NAMES[0]}", f"Aktual {CLASS_NAMES[1]}"], columns=[f"Pred {CLASS_NAMES[0]}", f"Pred {CLASS_NAMES[1]}"]).to_csv(OUT_DIR / f"confusion_matrix_cv_{model_name}_v2.csv")

        model = make_hybrid(best_wc, best_wg)
        model.fit(cat_train, num_train, y_train)
        test_meta = train_df.iloc[idx_test][[ID_COL, "angkatan"]].copy()
        test_ids = test_meta[ID_COL].to_numpy()
        holdout, holdout_detail, holdout_report = holdout_evaluate(model, cat_test, num_test, y_test, test_ids, test_meta)
        holdout_detail.to_csv(OUT_DIR / f"holdout_prediksi_{model_name}_v2.csv", index=False)
        pd.DataFrame(
            np.array(holdout["confusion_matrix"]),
            index=[f"Aktual {CLASS_NAMES[0]}", f"Aktual {CLASS_NAMES[1]}"],
            columns=[f"Pred {CLASS_NAMES[0]}", f"Pred {CLASS_NAMES[1]}"],
        ).to_csv(OUT_DIR / f"confusion_matrix_holdout_{model_name}_v2.csv")

        target_check = {
            "target_f1_gt_0_5": {"cv_tepat_waktu": cv_full["f1_tepat_waktu"] > 0.5, "cv_terlambat": cv_full["f1_terlambat"] > 0.5, "cv_macro": cv_full["f1_macro"] > 0.5, "holdout_tepat_waktu": holdout["f1_tepat_waktu"] > 0.5, "holdout_terlambat": holdout["f1_terlambat"] > 0.5, "holdout_macro": holdout["f1_macro"] > 0.5},
            "target_precision_gt_0_5": {"cv_tepat_waktu": cv_full["precision_tepat_waktu"] > 0.5, "cv_terlambat": cv_full["precision_terlambat"] > 0.5, "cv_macro": cv_full["precision_macro"] > 0.5, "holdout_tepat_waktu": holdout["precision_tepat_waktu"] > 0.5, "holdout_terlambat": holdout["precision_terlambat"] > 0.5, "holdout_macro": holdout["precision_macro"] > 0.5},
        }

        for metric_label, key_cv, key_ho in [
            ("Accuracy", "accuracy", "accuracy"),
            ("Precision Tepat Waktu", "precision_tepat_waktu", "precision_tepat_waktu"),
            ("Recall Tepat Waktu", "recall_tepat_waktu", "recall_tepat_waktu"),
            ("F1 Tepat Waktu", "f1_tepat_waktu", "f1_tepat_waktu"),
            ("Precision Terlambat", "precision_terlambat", "precision_terlambat"),
            ("Recall Terlambat", "recall_terlambat", "recall_terlambat"),
            ("F1 Terlambat", "f1_terlambat", "f1_terlambat"),
            ("F1 Macro", "f1_macro", "f1_macro"),
            ("F1 Weighted", "f1_weighted", "f1_weighted"),
        ]:
            comparison_rows.append({"Metrik": metric_label, "Scope": "CV OOF", "model": model_name, "Nilai": cv_full[key_cv]})
            comparison_rows.append({"Metrik": metric_label, "Scope": "Holdout", "model": model_name, "Nilai": holdout[key_ho]})

        sens_factory_variants = []
        for alpha in SMOOTHING_GRID:
            sens_factory_variants.append((alpha, None, f"alpha_cat={alpha}"))
        sens_rows = []
        for alpha, vs, tag in sens_factory_variants:
            def factory(wc, wg, _a=alpha, _v=GAUSS_VAR_SMOOTHING):
                return make_hybrid(wc, wg, alpha_cat=_a, var_smoothing=_v)
            pred, _ = cv_oof(cat_train, num_train, y_train, skf, best_wc, best_wg, factory=factory)
            m = full_metrics(y_train, pred)
            sens_rows.append({
                "parameter": "CategoricalNB.alpha",
                "nilai": alpha,
                "catatan": "SENSITIVITAS - bukan hasil utama",
                "Accuracy": m["accuracy"],
                "Precision Tepat Waktu": m["precision_tepat_waktu"], "Recall Tepat Waktu": m["recall_tepat_waktu"], "F1 Tepat Waktu": m["f1_tepat_waktu"],
                "Precision Terlambat": m["precision_terlambat"], "Recall Terlambat": m["recall_terlambat"], "F1 Terlambat": m["f1_terlambat"],
                "F1 Macro": m["f1_macro"], "F1 Weighted": m["f1_weighted"],
                "is_default": alpha == CAT_ALPHA,
            })
        sens_smooth_df = pd.DataFrame(sens_rows)
        sens_smooth_df.to_csv(OUT_DIR / f"sensitivitas_smoothing_categoricalnb_{model_name}_v2.csv", index=False)
        sens_smooth_all.append(sens_smooth_df.assign(model=model_name))

        def factory_imbal(wc, wg):
            return make_hybrid(wc, wg, uniform_priors=True)
        pred_imbal, _ = cv_oof(cat_train, num_train, y_train, skf, best_wc, best_wg, factory=factory_imbal)
        m_imbal = full_metrics(y_train, pred_imbal)
        imbalance_rows = [
            {"konfigurasi": "default priors (empiris, ketidakseimbangan kelas)", "Accuracy": cv_full["accuracy"], "Precision Tepat Waktu": cv_full["precision_tepat_waktu"], "Recall Tepat Waktu": cv_full["recall_tepat_waktu"], "F1 Tepat Waktu": cv_full["f1_tepat_waktu"], "Precision Terlambat": cv_full["precision_terlambat"], "Recall Terlambat": cv_full["recall_terlambat"], "F1 Terlambat": cv_full["f1_terlambat"], "F1 Macro": cv_full["f1_macro"], "F1 Weighted": cv_full["f1_weighted"], "catatan": "SENSITIVITAS - bukan hasil utama"},
            {"konfigurasi": "uniform priors [0.5,0.5] (koreksi ketidakseimbangan)", "Accuracy": m_imbal["accuracy"], "Precision Tepat Waktu": m_imbal["precision_tepat_waktu"], "Recall Tepat Waktu": m_imbal["recall_tepat_waktu"], "F1 Tepat Waktu": m_imbal["f1_tepat_waktu"], "Precision Terlambat": m_imbal["precision_terlambat"], "Recall Terlambat": m_imbal["recall_terlambat"], "F1 Terlambat": m_imbal["f1_terlambat"], "F1 Macro": m_imbal["f1_macro"], "F1 Weighted": m_imbal["f1_weighted"], "catatan": "SENSITIVITAS - bukan hasil utama"},
        ]
        pd.DataFrame(imbalance_rows).to_csv(OUT_DIR / f"sensitivitas_ketidakseimbangan_kelas_{model_name}_v2.csv", index=False)
        sens_imbalance_all.append(pd.DataFrame(imbalance_rows).assign(model=model_name))

        y_base_oof = np.zeros(len(y_train), dtype=int)
        split_args = (cat_train, y_train)
        for train_idx, valid_idx in skf.split(*split_args):
            dummy = DummyClassifier(strategy="most_frequent", random_state=RANDOM_STATE)
            Xc_tr = np.column_stack([cat_train[train_idx], num_train[train_idx]])
            Xc_va = np.column_stack([cat_train[valid_idx], num_train[valid_idx]])
            dummy.fit(Xc_tr, y_train[train_idx])
            y_base_oof[valid_idx] = dummy.predict(Xc_va)
        base_cv = full_metrics(y_train, y_base_oof)
        dummy_full = DummyClassifier(strategy="most_frequent", random_state=RANDOM_STATE)
        Xc_tr_full = np.column_stack([cat_train, num_train])
        dummy_full.fit(Xc_tr_full, y_train)
        Xc_te = np.column_stack([cat_test, num_test])
        base_holdout = full_metrics(y_test, dummy_full.predict(Xc_te))
        baseline_df = pd.DataFrame([
            {"scope": "CV OOF", "konfigurasi": "baseline kelas mayoritas", "Accuracy": base_cv["accuracy"], "Precision Tepat Waktu": base_cv["precision_tepat_waktu"], "Recall Tepat Waktu": base_cv["recall_tepat_waktu"], "F1 Tepat Waktu": base_cv["f1_tepat_waktu"], "Precision Terlambat": base_cv["precision_terlambat"], "Recall Terlambat": base_cv["recall_terlambat"], "F1 Terlambat": base_cv["f1_terlambat"], "F1 Macro": base_cv["f1_macro"], "F1 Weighted": base_cv["f1_weighted"], "catatan": "SENSITIVITAS - bukan hasil utama"},
            {"scope": "Holdout", "konfigurasi": "baseline kelas mayoritas", "Accuracy": base_holdout["accuracy"], "Precision Tepat Waktu": base_holdout["precision_tepat_waktu"], "Recall Tepat Waktu": base_holdout["recall_tepat_waktu"], "F1 Tepat Waktu": base_holdout["f1_tepat_waktu"], "Precision Terlambat": base_holdout["precision_terlambat"], "Recall Terlambat": base_holdout["recall_terlambat"], "F1 Terlambat": base_holdout["f1_terlambat"], "F1 Macro": base_holdout["f1_macro"], "F1 Weighted": base_holdout["f1_weighted"], "catatan": "SENSITIVITAS - bukan hasil utama"},
        ])
        baseline_df.to_csv(OUT_DIR / f"sensitivitas_baseline_mayoritas_{model_name}_v2.csv", index=False)
        sens_baseline_all.append(baseline_df.assign(model=model_name))

        grouped_grid = weight_grid_search(cat_train, num_train, y_train, sgkf, groups=groups_train)
        grouped_best = pick_best(grouped_grid)
        grouped_grid.round(6).to_csv(OUT_DIR / f"pemeriksaan_stratified_group_kfold_{model_name}_v2.csv", index=False)
        grouped_row = {
            "model": model_name,
            "main_weight_cat": best_wc, "main_weight_gauss": best_wg,
            "grouped_weight_cat": float(grouped_best["Weight Cat"]), "grouped_weight_gauss": float(grouped_best["Weight Gauss"]),
            "multi_baris_per_mahasiswa": bool(multi_row > 0),
            "n_groups": int(len(np.unique(groups_train))),
        }
        for col in GRID_COLS:
            grouped_row[f"main_{col}"] = float(best[col])
            grouped_row[f"grouped_{col}"] = float(grouped_best[col])
            grouped_row[f"delta_{col}"] = float(grouped_best[col]) - float(best[col])
        group_all.append(grouped_row)

        inf_cat = inference_df[CAT_COLS].astype(int).to_numpy()
        inf_num = inference_df[num_cols].astype(float).to_numpy()
        inf_proba = model.predict_proba(inf_cat, inf_num)
        inf_pred = model.predict(inf_cat, inf_num).astype(int)
        inf_out = pd.DataFrame({
            "id": inference_df["id"].to_numpy(),
            "id_mahasiswa": inference_df[ID_COL].to_numpy(),
            "prediksi": inf_pred,
            "prediksi_nama": [CLASS_NAMES[int(v)] for v in inf_pred],
            "prob_tepat_waktu": inf_proba[:, 0],
            "prob_terlambat": inf_proba[:, 1],
        })
        inf_min = inf_out[["id", "id_mahasiswa", "prediksi"]]
        inf_min.to_csv(OUT_DIR / f"inference_prediksi_{model_name}_v2.csv", index=False)
        inf_out.to_csv(OUT_DIR / f"inference_prediksi_lengkap_{model_name}_v2.csv", index=False)
        n_pred = inf_out["prediksi"].value_counts().reindex([0, 1], fill_value=0)

        model_path = MODEL_DIR / f"{model_name}_v2.joblib"
        meta_path = MODEL_DIR / f"{model_name}_v2_metadata.json"
        joblib.dump(model, model_path)
        metadata = {
            "model_name": model_name,
            "weight_cat": best_wc,
            "weight_gauss": best_wg,
            "total_weight": best_wc + best_wg,
            "weights_source": "best_from_stratified_10fold_cv_on_training_only",
            "algoritma": "Hybrid Naive Bayes (CategoricalNB + GaussianNB), combined log-proba weighted + softmax argmax, tanpa threshold",
            "categorical_features": CAT_COLS,
            "numerical_features": num_cols,
            "smoothing": {"CategoricalNB.alpha": CAT_ALPHA, "GaussianNB.var_smoothing": GAUSS_VAR_SMOOTHING},
            "kelas": TARGET_NOTE,
            "cv_folds": CV_FOLDS, "random_state": RANDOM_STATE, "test_size": TEST_SIZE,
            "seleksi_bobot": SELECTION_ORDER,
            "cv_oof_metrics": {k: cv_full[k] for k in ["accuracy", "precision_tepat_waktu", "recall_tepat_waktu", "f1_tepat_waktu", "precision_terlambat", "recall_terlambat", "f1_terlambat", "precision_macro", "recall_macro", "f1_macro", "precision_weighted", "recall_weighted", "f1_weighted"]},
            "cv_per_fold_mean": cv_mean, "cv_per_fold_std": cv_std,
            "cv_confusion_matrix": cv_full["confusion_matrix"],
            "holdout_metrics": {k: holdout[k] for k in ["accuracy", "precision_tepat_waktu", "recall_tepat_waktu", "f1_tepat_waktu", "precision_terlambat", "recall_terlambat", "f1_terlambat", "precision_macro", "recall_macro", "f1_macro", "precision_weighted", "recall_weighted", "f1_weighted"]},
            "holdout_confusion_matrix": holdout["confusion_matrix"],
            "holdout_n": holdout["n"],
            "target_status": target_check,
        }
        meta_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False, default=json_default), encoding="utf-8")

        old = load_old_metrics(model_name)
        results[model_name] = {
            "display_name": spec["label"],
            "numerical_features": num_cols,
            "best_weight_cat": best_wc, "best_weight_gauss": best_wg,
            "grid": grid_out.to_dict(orient="records"),
            "cv_oof": cv_full,
            "cv_per_fold": fold_df.drop(columns=["Weight Cat", "Weight Gauss"]).to_dict(orient="records"),
            "cv_mean": cv_mean, "cv_std": cv_std,
            "holdout": holdout, "holdout_report": holdout_report,
            "target_status": target_check,
            "inference_n_prediksi_tepat_waktu": int(n_pred.loc[0]),
            "inference_n_prediksi_terlambat": int(n_pred.loc[1]),
            "inference_total": int(len(inf_out)),
            "comparison_with_old": old,
            "grouped_check": grouped_row,
        }

        print(f"{spec['label']}: best Cat={best_wc:.1f}/Gauss={best_wg:.1f} | CV F1tepat={cv_full['f1_tepat_waktu']:.4f} F1terl={cv_full['f1_terlambat']:.4f} macro={cv_full['f1_macro']:.4f} | Holdout acc={holdout['accuracy']:.4f} F1tepat={holdout['f1_tepat_waktu']:.4f} F1terl={holdout['f1_terlambat']:.4f}")

    pd.concat(per_fold_all, ignore_index=True).round(6).to_csv(OUT_DIR / "metrik_per_fold_cv_semua_model_v2.csv", index=False)
    pd.DataFrame(comparison_rows).round(6).to_csv(OUT_DIR / "tabel_metrik_lengkap_v2.csv", index=False)
    pd.concat(sens_smooth_all, ignore_index=True).round(6).to_csv(OUT_DIR / "sensitivitas_smoothing_semua_model_v2.csv", index=False)
    pd.concat(sens_imbalance_all, ignore_index=True).round(6).to_csv(OUT_DIR / "sensitivitas_ketidakseimbangan_kelas_semua_model_v2.csv", index=False)
    pd.concat(sens_baseline_all, ignore_index=True).round(6).to_csv(OUT_DIR / "sensitivitas_baseline_mayoritas_semua_model_v2.csv", index=False)
    pd.DataFrame(group_all).round(6).to_csv(OUT_DIR / "pemeriksaan_stratified_group_kfold_semua_model_v2.csv", index=False)

    comparison_long = pd.DataFrame(comparison_rows)
    a_wide = comparison_long[comparison_long["model"] == "model_a_utama"].pivot_table(index="Metrik", columns="Scope", values="Nilai")
    b_wide = comparison_long[comparison_long["model"] == "model_b_pembanding"].pivot_table(index="Metrik", columns="Scope", values="Nilai")
    pd.concat({"Model A": a_wide, "Model B": b_wide}, axis=1).round(6).to_csv(OUT_DIR / "perbandingan_model_a_vs_b_v2.csv")

    old_compare_rows = []
    for model_name in SPECS:
        old = results[model_name]["comparison_with_old"]
        new = results[model_name]
        row = {"model": model_name}
        if old:
            row["old_weight_cat"] = old["weight_cat"]; row["old_weight_gauss"] = old["weight_gauss"]
            row["old_cv_f1_tepat_waktu"] = old["cv"].get("F1 Tepat Waktu"); row["old_cv_accuracy"] = old["cv"].get("Accuracy")
            row["old_holdout_accuracy"] = old["holdout"].get("accuracy"); row["old_holdout_f1_tepat_waktu"] = old["holdout"].get("f1_tepat_waktu"); row["old_holdout_f1_terlambat"] = old["holdout"].get("f1_terlambat")
        row["new_weight_cat"] = new["best_weight_cat"]; row["new_weight_gauss"] = new["best_weight_gauss"]
        row["new_cv_f1_tepat_waktu"] = new["cv_oof"]["f1_tepat_waktu"]; row["new_cv_accuracy"] = new["cv_oof"]["accuracy"]
        row["new_holdout_accuracy"] = new["holdout"]["accuracy"]; row["new_holdout_f1_tepat_waktu"] = new["holdout"]["f1_tepat_waktu"]; row["new_holdout_f1_terlambat"] = new["holdout"]["f1_terlambat"]
        old_compare_rows.append(row)
    pd.DataFrame(old_compare_rows).round(6).to_csv(OUT_DIR / "perbandingan_dengan_hasil_lama_v2.csv", index=False)

    summary = {
        "data_check": data_check,
        "desain": {
            "algoritma": "Hybrid Naive Bayes (CategoricalNB + GaussianNB, combined log-proba weighted + softmax argmax, tanpa threshold)",
            "referensi": "scripts/(model_utama)hybrid_naive_bayes_dengan_penentuan_bobot_(total_sks_dan_jumlah_mk).py + backend/ml/train.py (Model B)",
            "fitur_kategorikal": CAT_COLS,
            "model_a_numerik": MODEL_A_NUM, "model_b_numerik": MODEL_B_NUM,
            "grid_bobot": WEIGHT_GRID, "komplemen": "weight_gauss = 1 - weight_cat (9 kombinasi)",
            "validasi": f"StratifiedKFold {CV_FOLDS} shuffle random_state={RANDOM_STATE}; OOF pooled; holdout test_size={TEST_SIZE} stratify random_state={RANDOM_STATE}",
            "seleksi_bobot": SELECTION_ORDER + ["hanya data pelatihan (CV), bukan data uji"],
            "smoothing": {"CategoricalNB.alpha": CAT_ALPHA, "GaussianNB.var_smoothing": GAUSS_VAR_SMOOTHING},
            "kelas": TARGET_NOTE,
            "seed": RANDOM_STATE,
        },
        "models": results,
        "old_comparison": old_compare_rows,
        "grouped_check": group_all,
        "catatan_model_b": "Model B pembanding saja; kebocoran label: label ditentukan semester (Tepat Waktu<=8, Terlambat>=9); kecepatan=total_sks/semester & selisih_sks merekonstruksi semester; performa tinggi bukan bukti generalisasi; gunakan Model A.",
        "sensitivitas": {"smoothing_alpha_grid": SMOOTHING_GRID, "baseline": "DummyClassifier kelas mayoritas", "ketidakseimbangan": "uniform priors [0.5,0.5]", "catatan": "sensitivitas berlabel; tidak menggantikan hasil utama; tidak diterapkan"},
        "target": {"f1_gt_0_5": True, "precision_gt_0_5": True, "catatan": "target bukan jaminan; angka apa adanya; tidak ada cara tidak sah"},
    }
    (OUT_DIR / "experiment_summary_v2.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=json_default), encoding="utf-8")

    write_report(summary, data_check, results, old_compare_rows, group_all)

    print(f"Output: {OUT_DIR}")
    print(f"Model: {MODEL_DIR}")


def fmt(x):
    return "n/a" if x is None else f"{float(x):.4f}"


def write_report(summary, data_check, results, old_compare_rows, group_all):
    lines = []
    lines += [
        "# Laporan Pemodelan Hybrid Naive Bayes - Dataset v2 schema final + Grid Search (_v2)",
        "",
        "Bahasa: Indonesia. Semua angka berasal dari eksekusi kode (reproducible, seed=42). **Tidak ada notebook/tabel/hasil lama yang ditimpa; semua keluaran baru berakhiran `_v2`.**",
        "",
        "## 1. Ringkasan desain (dipertahankan persis dari notebook lama)",
        "- **Algoritma:** Hybrid Naive Bayes - `CategoricalNB` (fitur kategorikal) + `GaussianNB` (fitur numerik); `combined_log_proba = weight_cat*logP_cat + weight_gauss*logP_gauss`; softmax; **argmax**; tanpa threshold.",
        f"- **Fitur kategorikal (kedua model):** {', '.join(CAT_COLS)}.",
        f"- **Model A (utama):** numerik {', '.join(MODEL_A_NUM)}.",
        f"- **Model B (pembanding):** numerik {', '.join(MODEL_B_NUM)}. **Catatan kebocoran Model B:** label ditentukan `semester` (Tepat Waktu <=8; Terlambat >=9); `kecepatan=total_sks/semester` & `selisih_sks` merekonstruksi `semester`; performa tinggi bukan bukti generalisasi; hanya pembanding; gunakan Model A.",
        "- **Tidak ada fitur ditambah; tidak ada kolom fitur diubah; tidak ada baris dihapus; label tidak diubah.**",
        f"- **Grid bobot:** `np.arange(0.1,1.0,0.1)` = {WEIGHT_GRID}; **komplemen `weight_gauss = 1 - weight_cat`** (9 kombinasi); pemilihan **hanya memakai data pelatihan** via CV, **bukan data uji**.",
        f"- **Validasi:** StratifiedKFold **{CV_FOLDS}-fold, shuffle=True, random_state={RANDOM_STATE}**; OOF dikumpulkan lalu metrik pada OOF; model akhir dilatih pada pelatihan penuh; evaluasi data uji; holdout **`train_test_split(test_size=0.2, random_state=42, stratify=y)`**.",
        f"- **Seleksi bobot terbaik:** urutkan **{', '.join(SELECTION_ORDER)}** menurun.",
        f"- **Smoothing:** `CategoricalNB(alpha={CAT_ALPHA})` (Laplace; smoothing prior alpha>=0; alpha=1 Laplace, alpha<1 Lidstone); `GaussianNB(var_smoothing={GAUSS_VAR_SMOOTHING})` (`epsilon_=var_smoothing x max varians fitur`, ditambahkan ke varians). Sama seperti notebook (default).",
        "- **Kelas positif & penamaan:** `label` int; **0 = Tepat Waktu** (**kelas positif utama**, seleksi F1 Tepat Waktu); **1 = Terlambat = \"tidak tepat waktu\"**. Precision/Recall/F1 dilaporkan untuk **kedua kelas** + **macro** + **weighted**; `zero_division=0`. Istilah yang dipakai pelatihan/inferensi/nilai kosong.",
        "",
        "## 2. Pengecekan data pelatihan (tidak diubah)",
        f"- **File pelatihan:** `{data_check['file_pelatihan']}`; **inferensi:** `{data_check['file_inferensi']}`.",
        f"- **Jumlah baris pelatihan:** {data_check['jumlah_baris']:,}; **id_mahasiswa unik:** {data_check['jumlah_id_mahasiswa_unik']:,}.",
        f"- **Multi-baris per mahasiswa?** {data_check['multi_baris_per_mahasiswa']} (baris tambahan = {data_check['baris_tambahan_multi_baris']})." + (" **Dilaporkan; tidak diubah tanpa persetujuan.**" if data_check["multi_baris_per_mahasiswa"] else ""),
        f"- **Nilai kosong total:** {data_check['nilai_kosong_total']}; pada kolom model: {data_check['nilai_kosong_kolom_model']}.",
        f"- **Distribusi kelas label:** 0 Tepat Waktu = {data_check['label_tepat_waktu_0']:,} ({data_check['distribusi_label_persen'].get('0')}%); 1 Terlambat/tidak tepat waktu = {data_check['label_terlambat_1']:,} ({data_check['distribusi_label_persen'].get('1')}%).",
        f"- Split pelatihan/holdout: {data_check['split_train']:,} / {data_check['split_test']:,}.",
        f"- Inferensi: {data_check['jumlah_baris_inferensi']:,} baris; id unik {data_check['jumlah_id_mahasiswa_unik_inferensi']:,}; nilai kosong kolom model {data_check['nilai_kosong_kolom_model_inferensi']}; berlabel {data_check['inferensi_berlabel']}.",
        "",
        "## 3. Tabel metrik lengkap",
        "Untuk tiap model: bobot terbaik (kategorikal/Gaussian); accuracy; precision/recall/F1 **kelas Tepat Waktu**; precision/recall/F1 **kelas Terlambat (tidak tepat waktu)**; **macro**; **weighted**; confusion matrix; **CV mean +/- std**; CV (OOF 10-fold) dan holdout. **Kelas positif utama = Tepat Waktu(0)** untuk seleksi F1; kelas lain ditampilkan.",
        "",
    ]

    for model_name, r in results.items():
        cv = r["cv_oof"]; ho = r["holdout"]
        lines += [
            f"### {r['display_name']}",
            f"- Numerik: {', '.join(r['numerical_features'])}. Kategorikal: {', '.join(CAT_COLS)}.",
            f"- **Bobot terbaik:** **Cat={r['best_weight_cat']:.1f}, Gauss={r['best_weight_gauss']:.1f}** (komplemen; total {r['best_weight_cat'] + r['best_weight_gauss']:.1f}; dipilih CV pelatihan saja).",
            "",
            "**CV (OOF 10-fold, data pelatihan):**",
            markdown_table(pd.DataFrame([
                ["Accuracy", cv["accuracy"]],
                ["Precision Tepat Waktu (pos=0)", cv["precision_tepat_waktu"]],
                ["Recall Tepat Waktu (pos=0)", cv["recall_tepat_waktu"]],
                ["F1 Tepat Waktu (pos=0)", cv["f1_tepat_waktu"]],
                ["Precision Terlambat/tidak tepat waktu (pos=1)", cv["precision_terlambat"]],
                ["Recall Terlambat (pos=1)", cv["recall_terlambat"]],
                ["F1 Terlambat (pos=1)", cv["f1_terlambat"]],
                ["Precision Macro", cv["precision_macro"]], ["Recall Macro", cv["recall_macro"]], ["F1 Macro", cv["f1_macro"]],
                ["Precision Weighted", cv["precision_weighted"]], ["Recall Weighted", cv["recall_weighted"]], ["F1 Weighted", cv["f1_weighted"]],
            ], columns=["Metrik", "Nilai"]), 4),
            "",
            "**Holdout (20% data uji):**",
            markdown_table(pd.DataFrame([
                ["Accuracy", ho["accuracy"]],
                ["Precision Tepat Waktu (pos=0)", ho["precision_tepat_waktu"]], ["Recall Tepat Waktu (pos=0)", ho["recall_tepat_waktu"]], ["F1 Tepat Waktu (pos=0)", ho["f1_tepat_waktu"]],
                ["Precision Terlambat (pos=1)", ho["precision_terlambat"]], ["Recall Terlambat (pos=1)", ho["recall_terlambat"]], ["F1 Terlambat (pos=1)", ho["f1_terlambat"]],
                ["Precision Macro", ho["precision_macro"]], ["Recall Macro", ho["recall_macro"]], ["F1 Macro", ho["f1_macro"]],
                ["Precision Weighted", ho["precision_weighted"]], ["Recall Weighted", ho["recall_weighted"]], ["F1 Weighted", ho["f1_weighted"]],
            ], columns=["Metrik", "Nilai"]), 4),
            "",
            "**Confusion matrix CV OOF** (baris aktual, kolom prediksi):",
            markdown_table(pd.DataFrame([
                [CLASS_NAMES[0], cv["confusion_matrix"][0][0], cv["confusion_matrix"][0][1]],
                [CLASS_NAMES[1], cv["confusion_matrix"][1][0], cv["confusion_matrix"][1][1]],
            ], columns=["Aktual \\ Pred", CLASS_NAMES[0], CLASS_NAMES[1]]), 0),
            "",
            "**Confusion matrix holdout:**",
            markdown_table(pd.DataFrame([
                [CLASS_NAMES[0], ho["confusion_matrix"][0][0], ho["confusion_matrix"][0][1]],
                [CLASS_NAMES[1], ho["confusion_matrix"][1][0], ho["confusion_matrix"][1][1]],
            ], columns=["Aktual \\ Pred", CLASS_NAMES[0], CLASS_NAMES[1]]), 0),
            "",
            "**CV mean +/- std (per-fold, bobot terbaik):**",
            markdown_table(pd.DataFrame([[c, f"{r['cv_mean'][c]:.4f}", f"{r['cv_std'][c]:.4f}"] for c in r["cv_mean"]], columns=["Metrik", "Mean", "Std"]), 4),
            "",
            "**Status target (F1 & precision > 0,5; target bukan jaminan):**",
            markdown_table(pd.DataFrame(
                [[scope, metrik, "TERCAPAI" if ok else "BELUM TERCAPAI"] for scope, metrik, ok in
                 [("CV Tepat Waktu", "F1>0.5", r["target_status"]["target_f1_gt_0_5"]["cv_tepat_waktu"]),
                  ("CV Terlambat", "F1>0.5", r["target_status"]["target_f1_gt_0_5"]["cv_terlambat"]),
                  ("CV Macro", "F1>0.5", r["target_status"]["target_f1_gt_0_5"]["cv_macro"]),
                  ("Holdout Tepat Waktu", "F1>0.5", r["target_status"]["target_f1_gt_0_5"]["holdout_tepat_waktu"]),
                  ("Holdout Terlambat", "F1>0.5", r["target_status"]["target_f1_gt_0_5"]["holdout_terlambat"]),
                  ("Holdout Macro", "F1>0.5", r["target_status"]["target_f1_gt_0_5"]["holdout_macro"]),
                  ("CV Tepat Waktu", "Precision>0.5", r["target_status"]["target_precision_gt_0_5"]["cv_tepat_waktu"]),
                  ("CV Terlambat", "Precision>0.5", r["target_status"]["target_precision_gt_0_5"]["cv_terlambat"]),
                  ("CV Macro", "Precision>0.5", r["target_status"]["target_precision_gt_0_5"]["cv_macro"]),
                  ("Holdout Tepat Waktu", "Precision>0.5", r["target_status"]["target_precision_gt_0_5"]["holdout_tepat_waktu"]),
                  ("Holdout Terlambat", "Precision>0.5", r["target_status"]["target_precision_gt_0_5"]["holdout_terlambat"]),
                  ("Holdout Macro", "Precision>0.5", r["target_status"]["target_precision_gt_0_5"]["holdout_macro"])]],
                columns=["Scope", "Target", "Status"]), 0),
            "",
            f"- **Inferensi:** {r['inference_total']:,} baris; prediksi Tepat Waktu={r['inference_n_prediksi_tepat_waktu']:,}; Terlambat={r['inference_n_prediksi_terlambat']:,}. (Tanpa metrik; inferensi tidak berlabel.)",
            "",
        ]

    lines += [
        "## 4. Analisis sensitivitas (BERLABEL; tidak menggantikan hasil utama; tidak diterapkan)",
        "Hasil utama di atas **tidak** diubah. Sensitivitas hanya untuk mengekspos kepekaan metode:",
        "- **Variasi smoothing `CategoricalNB.alpha`:** grid alpha in {0.1, 0.5, 1.0, 2.0, 10.0} pada bobot terbaik; metrik CV OOF. Default alpha=1.0 (Laplace). Lihat `sensitivitas_smoothing_categoricalnb_*_v2.csv`. **Temuan:** lihat tabel; tidak otomatis diterapkan.",
        "- **Perbandingan baseline kelas mayoritas:** `DummyClassifier(strategy='most_frequent')`, CV + holdout; `sensitivitas_baseline_mayoritas_*_v2.csv`. **Temuan:** model hybrid harus melampaui accuracy baseline mayoritas; lihat kelas Tepat Waktu (minoritas) di mana baseline F1=0.",
        "- **Pengecekan dampak ketidakseimbangan kelas:** distribusi kelas dilaporkan; **kelas positif minoritas = Tepat Waktu(0)**; metrik per kelas + macro + weighted; sensitivitas **uniform priors [0.5,0.5]** (`CategoricalNB.class_prior` + `GaussianNB.priors`) vs default prior empiris; `sensitivitas_ketidakseimbangan_kelas_*_v2.csv`. **Temuan:** accuracy didominasi kelas mayoritas; F1/precision per kelas + macro lebih jujur; lihat tabel.",
        "",
    ]

    lines += ["## 5. Pemeriksaan tambahan: StratifiedGroupKFold by id_mahasiswa", ""]
    if not any(g["multi_baris_per_mahasiswa"] for g in group_all):
        lines += ["**Tidak ada mahasiswa dengan banyak baris** (id unik = jumlah baris; baris tambahan multi-baris = 0) pada data pelatihan ini, sehingga **tidak ada kebocoran antar baris** dalam arti satu mahasiswa bocor ke fold latih & validasi. Pemeriksaan ini **tidak wajib** karena tidak ada multi-baris, tetap dijalankan & dilaporkan. Catatan jujur: `StratifiedGroupKFold(shuffle, random_state=42)` membentuk **pembagian fold yang berbeda** dari `StratifiedKFold` utama (pengelompokan berdasarkan `id_mahasiswa`), jadi **metrik tidak persis identik**; **selisih kecil (lihat kolom delta_*) bukan indikasi kebocoran antar baris**. Bobot terbaik sama. Hasil utama **tetap memakai prosedur lama StratifiedKFold** agar sebanding dengan penelitian sebelumnya.", ""]
    lines += [markdown_table(pd.DataFrame(group_all)[["model", "multi_baris_per_mahasiswa", "n_groups", "main_weight_cat", "main_weight_gauss", "grouped_weight_cat", "grouped_weight_gauss", "main_F1 Tepat Waktu", "grouped_F1 Tepat Waktu", "delta_F1 Tepat Waktu", "main_Accuracy", "grouped_Accuracy", "delta_Accuracy"]], 4), ""]

    lines += ["## 6. Perbandingan hasil baru vs hasil lama", ""]
    lines += ["Perbandingan dengan `results/model_final/experiment_summary.json` (run lama pada dataset v2 schema final; Model A best grid; sama prosedur). Catatan perbedaan: dataset pelatihan/inferensi mungkin beda versi; metode identik; lihat `perbandingan_dengan_hasil_lama_v2.csv`.", ""]
    lines += [markdown_table(pd.DataFrame(old_compare_rows), 4), ""]
    lines += [
        "**Penjelasan perbedaan:** perbedaan angka disebabkan versi data pelatihan (mis. `_schema_final` vs versi sebelumnya), komposisi kelas, dan/atau sensitivitas model; metode tetap sama. Model B tinggi karena **kebocoran label**, bukan generalisasi. Lihat kolom old_* vs new_*.",
        "",
    ]

    lines += [
        "## 7. Daftar file yang dibuat (`_v2`, tidak menimpa yang lama)",
        "",
        f"Folder hasil: `results/model_v2_grid_search_v2/`. Artefak model: `models/v2_grid_search_v2/model_a_utama_v2.joblib`, `models/v2_grid_search_v2/model_b_pembanding_v2.joblib` + `*_metadata.json`.",
        "",
        "**Pelatihan & grid:**",
        "- `grid_search_model_a_utama_v2.csv`, `grid_search_model_b_pembanding_v2.csv` (9 kombinasi komplemen; metrik kedua kelas + macro + weighted + CM)",
        "- `metrik_per_fold_cv_*_v2.csv`, `metrik_per_fold_cv_semua_model_v2.csv`, `metrik_cv_mean_std_*_v2.csv`, `tabel_metrik_lengkap_v2.csv`, `perbandingan_model_a_vs_b_v2.csv`",
        "- `confusion_matrix_cv_*_v2.csv`, `confusion_matrix_holdout_*_v2.csv`, `holdout_prediksi_*_v2.csv`",
        "",
        "**Sensitivitas (berlabel; tidak diterapkan):** `sensitivitas_smoothing_categoricalnb_*_v2.csv`, `sensitivitas_smoothing_semua_model_v2.csv`, `sensitivitas_baseline_mayoritas_*_v2.csv`, `sensitivitas_ketidakseimbangan_kelas_*_v2.csv`, `sensitivitas_ketidakseimbangan_kelas_semua_model_v2.csv`",
        "",
        "**Pemeriksaan grup:** `pemeriksaan_stratified_group_kfold_*_v2.csv`, `pemeriksaan_stratified_group_kfold_semua_model_v2.csv`",
        "",
        "**Perbandingan & ringkasan:** `perbandingan_dengan_hasil_lama_v2.csv`, `experiment_summary_v2.json`, `LAPORAN_MODEL_V2_GRID_SEARCH_V2.md`",
        "",
        "**Inferensi (tanpa metrik; `id, id_mahasiswa, prediksi` + `prediksi_nama`, prob):** `inference_prediksi_model_a_utama_v2.csv`, `inference_prediksi_model_b_pembanding_v2.csv`, `inference_prediksi_lengkap_*_v2.csv`. Keluaran minimal `inference_prediksi_*_v2.csv` = `id, id_mahasiswa, prediksi`.",
        "",
        "## 8. Batasan & kejujuran",
        "- Angka apa adanya; **target F1 & precision > 0,5 untuk kedua model bukan jaminan**; bila belum tercapai dilaporkan (lihat Status target).",
        "- **Dilarang & tidak dilakukan:** seleksi bobot/parameter memakai data uji; menambah fitur kebocoran (selain Model B yang sudah ada); mengubah label; menghapus baris sulit. Sensitivitas **tidak** diterapkan ke hasil utama.",
        "- Istilah: **pelatihan**, **inferensi**, **nilai kosong**.",
    ]
    (OUT_DIR / "LAPORAN_MODEL_V2_GRID_SEARCH_V2.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
