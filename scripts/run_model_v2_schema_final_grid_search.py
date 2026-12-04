from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedKFold, train_test_split

warnings.filterwarnings("ignore")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend" / "ml"))

from hybrid_nb import HybridNaiveBayes

DATA_DIR = ROOT / "Data" / "data fix"
TRAIN_PATH = DATA_DIR / "training_v2_schema_final.xlsx"
INFERENCE_PATH = DATA_DIR / "inference_v2_schema_final.xlsx"
AUDIT_LABEL_PATH = ROOT / "results" / "split_v2_schema_final" / "moved_99_lulus_2022.csv"
OUT_DIR = ROOT / "results" / "model_v2_schema_final_grid_search"
MODEL_DIR = ROOT / "models" / "v2_schema_final"

TARGET = "label"
ID_COL = "id_mahasiswa"
CAT_COLS = ["angkatan_enc", "jk_enc", "ipk_kategori"]
MODEL_A_NUM = ["total_sks", "jumlah_mk"]
MODEL_B_NUM = ["selisih_sks", "kecepatan_sks_per_semester"]

CV_FOLDS = 10
RANDOM_STATE = 42
TEST_SIZE = 0.2

WEIGHT_GRID = [round(float(w), 1) for w in np.arange(0.1, 1.0, 0.1)]

PINNED_WEIGHTS = {
    "model_a_utama": {"weight_cat": 0.2, "weight_gauss": 0.2},
    "model_b_pembanding": {"weight_cat": 0.1, "weight_gauss": 0.9},
}

SPECS = {
    "model_a_utama": {"label": "Model A (Utama)", "numerical": MODEL_A_NUM},
    "model_b_pembanding": {"label": "Model B (Pembanding)", "numerical": MODEL_B_NUM},
}

GRID_COLS = {
    "precision_tepat_waktu": "Precision Tepat Waktu",
    "recall_tepat_waktu": "Recall Tepat Waktu",
    "f1_tepat_waktu": "F1 Tepat Waktu",
    "precision_terlambat": "Precision Terlambat",
    "recall_terlambat": "Recall Terlambat",
    "f1_terlambat": "F1 Terlambat",
    "accuracy": "Accuracy",
    "roc_auc": "ROC-AUC",
}


def add_angkatan_enc(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["angkatan_enc"] = out["angkatan"].apply(lambda x: 0 if x <= 2015 else (1 if x <= 2018 else 2))
    if out["angkatan_enc"].isna().any():
        raise ValueError("angkatan_enc mengandung NULL")
    return out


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
            value = row[col]
            cells.append(f"{float(value):.{float_digits}f}" if isinstance(value, (float, np.floating)) else str(value))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def compute_metrics(y_true, y_pred, proba_pos) -> dict:
    y_true = np.asarray(y_true).astype(int)
    y_pred = np.asarray(y_pred).astype(int)
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
    return {
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "precision_tepat_waktu": float(precision_score(y_true, y_pred, pos_label=0, zero_division=0)),
        "recall_tepat_waktu": float(recall_score(y_true, y_pred, pos_label=0, zero_division=0)),
        "f1_tepat_waktu": float(f1_score(y_true, y_pred, pos_label=0, zero_division=0)),
        "precision_terlambat": float(precision_score(y_true, y_pred, pos_label=1, zero_division=0)),
        "recall_terlambat": float(recall_score(y_true, y_pred, pos_label=1, zero_division=0)),
        "f1_terlambat": float(f1_score(y_true, y_pred, pos_label=1, zero_division=0)),
        "roc_auc": float(roc_auc_score(y_true, proba_pos)) if len(np.unique(y_true)) > 1 else None,
        "n": int(len(y_true)),
        "confusion_matrix_labels": ["Tepat Waktu", "Terlambat"],
        "confusion_matrix": cm.tolist(),
    }


def grid_search(X_cat: np.ndarray, X_num: np.ndarray, y_train: np.ndarray, pinned: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    skf = StratifiedKFold(n_splits=CV_FOLDS, shuffle=True, random_state=RANDOM_STATE)
    y_train = np.asarray(y_train).astype(int)
    rows = []

    for weight_cat in WEIGHT_GRID:
        for weight_gauss in WEIGHT_GRID:
            oof = np.zeros((len(y_train), 2))
            fold_f1_tepat = []
            for train_idx, valid_idx in skf.split(X_cat, y_train):
                model = HybridNaiveBayes(weight_cat=weight_cat, weight_gauss=weight_gauss)
                model.fit(X_cat[train_idx], X_num[train_idx], y_train[train_idx])
                fold_proba = model.predict_proba(X_cat[valid_idx], X_num[valid_idx])
                oof[valid_idx] = fold_proba
                fold_pred = np.argmax(fold_proba, axis=1)
                fold_f1_tepat.append(f1_score(y_train[valid_idx], fold_pred, pos_label=0, zero_division=0))

            pred = np.argmax(oof, axis=1)
            cm = confusion_matrix(y_train, pred, labels=[0, 1])
            metrics = compute_metrics(y_train, pred, oof[:, 1])
            row = {
                "Weight Cat": round(float(weight_cat), 1),
                "Weight Gauss": round(float(weight_gauss), 1),
                "Total Weight": round(float(weight_cat) + float(weight_gauss), 1),
            }
            for key, col in GRID_COLS.items():
                row[col] = float(metrics[key]) if metrics[key] is not None else float("nan")
            row["CM Aktual Tepat, Pred Tepat"] = int(cm[0, 0])
            row["CM Aktual Tepat, Pred Terlambat"] = int(cm[0, 1])
            row["CM Aktual Terlambat, Pred Tepat"] = int(cm[1, 0])
            row["CM Aktual Terlambat, Pred Terlambat"] = int(cm[1, 1])
            row["F1 Tepat Waktu Std"] = float(np.std(fold_f1_tepat))
            row["CV Folds"] = CV_FOLDS
            rows.append(row)

    grid = pd.DataFrame(rows).sort_values(["Weight Cat", "Weight Gauss"], ascending=True).reset_index(drop=True)

    pinned_mask = np.isclose(grid["Weight Cat"], pinned["weight_cat"]) & np.isclose(grid["Weight Gauss"], pinned["weight_gauss"])
    pinned_rows = grid[pinned_mask].copy()
    pinned_rows["Konfigurasi"] = "PINNED (diminta user)"

    best = grid.sort_values(by=["F1 Tepat Waktu", "Recall Tepat Waktu", "Precision Tepat Waktu"], ascending=False).head(1).copy()
    best["Konfigurasi"] = "BEST GRID"
    return grid, pd.concat([pinned_rows, best], ignore_index=True)


def evaluate_holdout(model, X_test, y_test, test_ids, test_meta):
    X_cat = X_test[CAT_COLS].astype(int).to_numpy()
    num_cols = [c for c in X_test.columns if c not in CAT_COLS]
    X_num = X_test[num_cols].astype(float).to_numpy()
    y_arr = np.asarray(y_test).astype(int)
    proba = model.predict_proba(X_cat, X_num)
    pred = model.predict(X_cat, X_num).astype(int)
    metrics = compute_metrics(y_arr, pred, proba[:, 1])
    detail = pd.DataFrame(
        {
            "id_mahasiswa": test_ids,
            "angkatan": test_meta["angkatan"].to_numpy(),
            "label_aktual": y_arr,
            "prediksi": pred,
            "prob_tepat_waktu": proba[:, 0],
            "prob_terlambat": proba[:, 1],
        }
    )
    detail["prediksi_label"] = detail["prediksi"].map({0: "Tepat Waktu", 1: "Terlambat"})
    report = classification_report(y_arr, pred, labels=[0, 1], target_names=["Tepat Waktu", "Terlambat"], zero_division=0, output_dict=True)
    return metrics, detail, report


def predict_inference(model, df, num_cols, labels):
    X_cat = df[CAT_COLS].astype(int).to_numpy()
    X_num = df[num_cols].astype(float).to_numpy()
    proba = model.predict_proba(X_cat, X_num)
    pred = model.predict(X_cat, X_num).astype(int)
    out = df.copy()
    out["prob_tepat_waktu"] = proba[:, 0]
    out["prob_terlambat"] = proba[:, 1]
    out["prediksi"] = pred
    out["prediksi_label"] = out["prediksi"].map({0: "Tepat Waktu", 1: "Terlambat"})
    if "label" in out.columns:
        out = out.drop(columns=["label"])
    if labels is not None:
        out = out.merge(labels, on=ID_COL, how="left")
        out["label_aktual"] = out["label_aktual"].astype("Int64")
    return out


def distribution(df):
    counts = df["prediksi"].value_counts().reindex([0, 1], fill_value=0)
    total = int(counts.sum())
    return pd.DataFrame(
        [
            {"prediksi": 0, "label": "Tepat Waktu", "jumlah": int(counts.loc[0]), "persen": float(counts.loc[0] / total * 100)},
            {"prediksi": 1, "label": "Terlambat", "jumlah": int(counts.loc[1]), "persen": float(counts.loc[1] / total * 100)},
            {"prediksi": "TOTAL", "label": "", "jumlah": total, "persen": 100.0},
        ]
    )


def by_angkatan(df):
    table = (
        df.groupby("angkatan")
        .agg(total=("prediksi", "size"), tepat_waktu=("prediksi", lambda s: int((s == 0).sum())), terlambat=("prediksi", lambda s: int((s == 1).sum())), rata_prob_terlambat=("prob_terlambat", "mean"))
        .reset_index()
    )
    table["persen_terlambat"] = table["terlambat"] / table["total"] * 100
    total = pd.DataFrame([{"angkatan": "TOTAL", "total": int(table["total"].sum()), "tepat_waktu": int(table["tepat_waktu"].sum()), "terlambat": int(table["terlambat"].sum()), "rata_prob_terlambat": float(df["prob_terlambat"].mean()), "persen_terlambat": float(table["terlambat"].sum() / table["total"].sum() * 100)}])
    return pd.concat([table, total], ignore_index=True)


def eval_labeled(df, out_dir, model_name):
    labeled = df[df["label_aktual"].notna()].copy()
    if len(labeled) == 0:
        return None
    y_true = labeled["label_aktual"].astype(int).to_numpy()
    y_pred = labeled["prediksi"].astype(int).to_numpy()
    metrics = compute_metrics(y_true, y_pred, labeled["prob_terlambat"].to_numpy())
    report = classification_report(y_true, y_pred, labels=[0, 1], target_names=["Tepat Waktu", "Terlambat"], zero_division=0, output_dict=True)
    metrics["classification_report"] = report
    crosstab = pd.crosstab(
        pd.Series(y_true, name="Aktual").map({0: "Tepat Waktu", 1: "Terlambat"}),
        pd.Series(y_pred, name="Prediksi").map({0: "Tepat Waktu", 1: "Terlambat"}),
        margins=True,
    )
    crosstab.to_csv(out_dir / f"aktual_vs_prediksi_2022_99_{model_name}.csv")
    return metrics, crosstab


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    train_df = add_angkatan_enc(pd.read_excel(TRAIN_PATH))
    inference_df = add_angkatan_enc(pd.read_excel(INFERENCE_PATH))

    y_all = train_df[TARGET].astype(int)
    idx = np.arange(len(train_df))
    idx_train, idx_test, y_train, y_test = train_test_split(idx, y_all, test_size=TEST_SIZE, random_state=RANDOM_STATE, stratify=y_all)

    if AUDIT_LABEL_PATH.exists():
        audit = pd.read_csv(AUDIT_LABEL_PATH)
        audit_labels = audit[[ID_COL, "label"]].rename(columns={"label": "label_aktual"})
        if audit_labels[ID_COL].duplicated().any():
            raise ValueError("Audit label memiliki duplikat id_mahasiswa")
    elif "label" in inference_df.columns:
        audit_labels = inference_df.loc[inference_df["label"].notna(), [ID_COL, "label"]].rename(columns={"label": "label_aktual"}).reset_index(drop=True)
    else:
        audit_labels = None

    results = {}
    for model_name, spec in SPECS.items():
        num_cols = spec["numerical"]
        cat_cols = CAT_COLS
        feature_cols = cat_cols + num_cols
        pinned = PINNED_WEIGHTS[model_name]

        required_train = feature_cols + [TARGET, ID_COL]
        missing = [c for c in required_train if c not in train_df.columns]
        if missing:
            raise ValueError(f"Kolom training tidak lengkap: {missing}")
        if train_df[feature_cols].isna().any().any():
            raise ValueError(f"training {model_name} masih memiliki NULL pada kolom model")
        if inference_df[feature_cols].isna().any().any():
            raise ValueError(f"inference {model_name} masih memiliki NULL pada kolom model")

        X_full = train_df[feature_cols].copy()
        X_train_df = X_full.iloc[idx_train].copy()
        X_test_df = X_full.iloc[idx_test].copy()
        y_train_arr = np.asarray(y_train).astype(int)
        y_test_arr = np.asarray(y_test).astype(int)

        X_train_cat = X_train_df[cat_cols].astype(int).to_numpy()
        X_train_num = X_train_df[num_cols].astype(float).to_numpy()
        grid, selected = grid_search(X_train_cat, X_train_num, y_train_arr, pinned=pinned)
        grid.round(6).to_csv(OUT_DIR / f"grid_search_{model_name}.csv", index=False)
        selected.round(6).to_csv(OUT_DIR / f"grid_selected_{model_name}.csv", index=False)

        pinned_row = grid[np.isclose(grid["Weight Cat"], pinned["weight_cat"]) & np.isclose(grid["Weight Gauss"], pinned["weight_gauss"])].iloc[0]
        best_row = grid.sort_values(by=["F1 Tepat Waktu", "Recall Tepat Waktu", "Precision Tepat Waktu"], ascending=False).iloc[0]

        model = HybridNaiveBayes(weight_cat=pinned["weight_cat"], weight_gauss=pinned["weight_gauss"])
        model.fit(X_train_cat, X_train_num, y_train_arr)

        test_meta = train_df.iloc[idx_test][[ID_COL, "angkatan"]].copy()
        test_ids = test_meta[ID_COL].to_numpy()
        holdout_metrics, holdout_detail, holdout_report = evaluate_holdout(model, X_test_df[feature_cols], y_test_arr, test_ids, test_meta)
        holdout_detail.to_csv(OUT_DIR / f"holdout_predictions_{model_name}.csv", index=False)

        inference_result = predict_inference(model, inference_df, num_cols, audit_labels)
        inference_result.to_csv(OUT_DIR / f"inference_final_predictions_{model_name}.csv", index=False)
        inference_result.to_excel(OUT_DIR / f"inference_final_predictions_{model_name}.xlsx", index=False)

        dist = distribution(inference_result)
        dist.to_csv(OUT_DIR / f"distribusi_prediksi_{model_name}.csv", index=False)
        tbl = by_angkatan(inference_result)
        tbl.round(6).to_csv(OUT_DIR / f"prediksi_per_angkatan_{model_name}.csv", index=False)

        labeled_eval = eval_labeled(inference_result, OUT_DIR, model_name)

        model_path = MODEL_DIR / f"{model_name}.joblib"
        meta_path = MODEL_DIR / f"{model_name}_metadata.json"
        joblib.dump(model, model_path)

        pinned_cv = {k: float(pinned_row[v]) for k, v in GRID_COLS.items()}
        metadata = {
            "model_name": model_name,
            "weight_cat": pinned["weight_cat"],
            "weight_gauss": pinned["weight_gauss"],
            "total_weight": pinned["weight_cat"] + pinned["weight_gauss"],
            "weights_source": "pinned_by_user",
            "categorical_features": cat_cols,
            "numerical_features": num_cols,
            "cv_folds": CV_FOLDS,
            "cv_grid_search": {"param_grid": {"weight_cat": WEIGHT_GRID, "weight_gauss": WEIGHT_GRID}, "scoring_primary": "F1 Tepat Waktu", "tie_breakers": ["Recall Tepat Waktu", "Precision Tepat Waktu"]},
            "cv_pinned_oof_metrics": pinned_cv,
            "cv_pinned_f1_tepat_waktu_std": float(pinned_row["F1 Tepat Waktu Std"]),
            "cv_best_grid": {"weight_cat": float(best_row["Weight Cat"]), "weight_gauss": float(best_row["Weight Gauss"]), "metrics": {k: float(best_row[v]) for k, v in GRID_COLS.items()}},
            "holdout_metrics": {k: v for k, v in holdout_metrics.items() if k not in ("confusion_matrix", "confusion_matrix_labels")},
            "holdout_confusion_matrix": holdout_metrics["confusion_matrix"],
            "dataset": {"training": int(len(train_df)), "split_train": int(len(idx_train)), "split_test": int(len(idx_test)), "inference": int(len(inference_df))},
        }
        meta_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False, default=json_default), encoding="utf-8")

        results[model_name] = {
            "display_name": spec["label"],
            "pinned_weights": pinned,
            "pinned_cv": pinned_cv,
            "pinned_cv_f1_tepat_waktu_std": float(pinned_row["F1 Tepat Waktu Std"]),
            "best_grid": {"weight_cat": float(best_row["Weight Cat"]), "weight_gauss": float(best_row["Weight Gauss"]), **{k: float(best_row[v]) for k, v in GRID_COLS.items()}},
            "grid": grid.round(6).to_dict(orient="records"),
            "holdout": holdout_metrics,
            "holdout_classification_report": holdout_report,
            "inference_distribution": dist.round(6).to_dict(orient="records"),
            "by_angkatan": tbl.round(6).to_dict(orient="records"),
            "labeled_2022_99": labeled_eval[0] if labeled_eval else None,
        }

        print(
            f"{spec['label']}: PINNED Cat={pinned['weight_cat']:.1f}/Gauss={pinned['weight_gauss']:.1f} | "
            f"CV F1 Tepat={pinned_cv['f1_tepat_waktu']:.4f} Acc={pinned_cv['accuracy']:.4f} | "
            f"Holdout Acc={holdout_metrics['accuracy']:.4f} F1 Tepat={holdout_metrics['f1_tepat_waktu']:.4f} | "
            f"BestGrid {best_row['Weight Cat']:.1f}/{best_row['Weight Gauss']:.1f}"
        )

    pred_a = pd.read_csv(OUT_DIR / "inference_final_predictions_model_a_utama.csv")
    pred_b = pd.read_csv(OUT_DIR / "inference_final_predictions_model_b_pembanding.csv")
    combined = pred_a[[ID_COL, "angkatan", "label_aktual", "prediksi", "prediksi_label", "prob_tepat_waktu", "prob_terlambat"]].rename(
        columns={"prediksi": "prediksi_a", "prediksi_label": "prediksi_label_a", "prob_tepat_waktu": "prob_tepat_waktu_a", "prob_terlambat": "prob_terlambat_a"}
    )
    combined = combined.merge(
        pred_b[[ID_COL, "prediksi", "prediksi_label", "prob_tepat_waktu", "prob_terlambat"]].rename(
            columns={"prediksi": "prediksi_b", "prediksi_label": "prediksi_label_b", "prob_tepat_waktu": "prob_tepat_waktu_b", "prob_terlambat": "prob_terlambat_b"}
        ),
        on=ID_COL,
        how="left",
    )
    combined.to_csv(OUT_DIR / "inference_final_predictions_model_a_vs_b.csv", index=False)
    combined.to_excel(OUT_DIR / "inference_final_predictions_model_a_vs_b.xlsx", index=False)

    a = results["model_a_utama"]
    b = results["model_b_pembanding"]
    comparison = pd.DataFrame(
        {
            "Metrik": ["Weight Cat", "Weight Gauss", "CV (pinned) F1 Tepat Waktu", "CV (pinned) Accuracy", "CV (pinned) F1 Terlambat", "Holdout Accuracy", "Holdout Precision Tepat Waktu", "Holdout Recall Tepat Waktu", "Holdout F1 Tepat Waktu", "Holdout F1 Terlambat", "Holdout ROC-AUC"],
            "Model A": [a["pinned_weights"]["weight_cat"], a["pinned_weights"]["weight_gauss"], a["pinned_cv"]["f1_tepat_waktu"], a["pinned_cv"]["accuracy"], a["pinned_cv"]["f1_terlambat"], a["holdout"]["accuracy"], a["holdout"]["precision_tepat_waktu"], a["holdout"]["recall_tepat_waktu"], a["holdout"]["f1_tepat_waktu"], a["holdout"]["f1_terlambat"], a["holdout"]["roc_auc"]],
            "Model B": [b["pinned_weights"]["weight_cat"], b["pinned_weights"]["weight_gauss"], b["pinned_cv"]["f1_tepat_waktu"], b["pinned_cv"]["accuracy"], b["pinned_cv"]["f1_terlambat"], b["holdout"]["accuracy"], b["holdout"]["precision_tepat_waktu"], b["holdout"]["recall_tepat_waktu"], b["holdout"]["f1_tepat_waktu"], b["holdout"]["f1_terlambat"], b["holdout"]["roc_auc"]],
        }
    )
    comparison.to_csv(OUT_DIR / "perbandingan_model_final.csv", index=False)

    summary = {
        "dataset": {
            "training_v2_schema_final": int(len(train_df)),
            "training_tepat_waktu": int((train_df[TARGET] == 0).sum()),
            "training_terlambat": int((train_df[TARGET] == 1).sum()),
            "inference_v2_schema_final": int(len(inference_df)),
            "split_train": int(len(idx_train)),
            "split_test": int(len(idx_test)),
            "inference_labeled_2022": int(len(audit_labels)) if audit_labels is not None else 0,
        },
        "preprocessing": {
            "angkatan_enc": "2012-2015 -> 0; 2016-2018 -> 1; >=2019 -> 2",
            "categorical_features": CAT_COLS,
            "model_a_numerical": MODEL_A_NUM,
            "model_b_numerical": MODEL_B_NUM,
            "target": {"0": "Tepat Waktu", "1": "Terlambat"},
        },
        "grid_search": {"param_grid": {"weight_cat": WEIGHT_GRID, "weight_gauss": WEIGHT_GRID}, "n_candidates": len(WEIGHT_GRID) ** 2, "cv": f"StratifiedKFold {CV_FOLDS}-fold shuffle random_state={RANDOM_STATE}", "scoring": list(GRID_COLS.keys()), "primary": "f1_tepat_waktu", "weights_independent": True, "metric_aggregation": "pooled_out_of_fold"},
        "pinned_weights": PINNED_WEIGHTS,
        "models": results,
        "comparison": comparison.round(6).to_dict(orient="records"),
    }
    (OUT_DIR / "experiment_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False, default=json_default), encoding="utf-8")

    lines = [
        "# Laporan Pemodelan Hybrid Naive Bayes - Dataset v2 schema final + Grid Search",
        "",
        "## 1. Data",
        f"- Training: `Data/data fix/training_v2_schema_final.xlsx` (**{len(train_df):,}** baris; Tepat Waktu {int((train_df[TARGET] == 0).sum()):,}; Terlambat {int((train_df[TARGET] == 1).sum()):,}).",
        f"- Inference: `Data/data fix/inference_v2_schema_final.xlsx` (**{len(inference_df):,}** baris).",
        f"- Split holdout: 80% train ({len(idx_train):,}) / 20% test ({len(idx_test):,}), stratified, random_state={RANDOM_STATE}.",
        "- `angkatan_enc`: 2012-2015 -> 0; 2016-2018 -> 1; >=2019 -> 2.",
        "",
        "## 2. Konfigurasi Model",
        "- Algoritma: Hybrid Naive Bayes (CategoricalNB + GaussianNB berbobot log-probabilitas, softmax).",
        f"- Fitur kategorikal: {', '.join(CAT_COLS)}.",
        f"- Model A numerik: {', '.join(MODEL_A_NUM)}.",
        f"- Model B numerik: {', '.join(MODEL_B_NUM)}.",
        f"- **Grid search**: param grid weight_cat x weight_gauss = 0.1..0.9 ({len(WEIGHT_GRID) ** 2} kombinasi); bobot independen (tidak dipaksa jumlah 1); CV Stratified {CV_FOLDS}-fold; random_state={RANDOM_STATE}; metrik pooled out-of-fold (konvensi repo).",
        "- Skor: Accuracy, Precision/Recall/F1 Tepat Waktu (pos_label=0), Precision/Recall/F1 Terlambat (pos_label=1), ROC-AUC. Pemilihan best: F1 Tepat Waktu, lalu Recall Tepat Waktu, lalu Precision Tepat Waktu.",
        f"- **Bobot PINNED (diminta user)**: Model A Cat={a['pinned_weights']['weight_cat']}, Gauss={a['pinned_weights']['weight_gauss']}; Model B Cat={b['pinned_weights']['weight_cat']}, Gauss={b['pinned_weights']['weight_gauss']}. Model final dilatih dengan bobot ini (bukan best-from-grid).",
        "",
        "## 3. Hasil Perbandingan (bobot pinned)",
        markdown_table(comparison, 4),
        "",
    ]
    for model_name in ["model_a_utama", "model_b_pembanding"]:
        r = results[model_name]
        best = r["best_grid"]
        lines += [
            f"### {r['display_name']}",
            f"- Bobot pinned: Cat={r['pinned_weights']['weight_cat']}, Gauss={r['pinned_weights']['weight_gauss']}.",
            f"- CV pinned (OOF {CV_FOLDS}-fold): F1 Tepat Waktu={r['pinned_cv']['f1_tepat_waktu']:.4f} +- {r['pinned_cv_f1_tepat_waktu_std']:.4f}; Accuracy={r['pinned_cv']['accuracy']:.4f}; F1 Terlambat={r['pinned_cv']['f1_terlambat']:.4f}; ROC-AUC={r['pinned_cv']['roc_auc']:.4f}.",
            f"- Best dari grid (hanya informasi): Cat={best['weight_cat']:.1f}, Gauss={best['weight_gauss']:.1f}; F1 Tepat Waktu={best['f1_tepat_waktu']:.4f}.",
            f"- Holdout (20%): Accuracy={r['holdout']['accuracy']:.4f}; F1 Tepat Waktu={r['holdout']['f1_tepat_waktu']:.4f}; F1 Terlambat={r['holdout']['f1_terlambat']:.4f}; ROC-AUC={r['holdout']['roc_auc']:.4f}.",
            "",
        ]
    lines += ["## 4. Output", f"- Artefak model: `models/v2_schema_final/{'{model_a_utama,model_b_pembanding}'}.joblib`.", f"- `results/model_v2_schema_final_grid_search/grid_search_*.csv`, `perbandingan_model_final.csv`, `experiment_summary.json`."]
    (OUT_DIR / "LAPORAN_MODEL_V2_SCHEMA_FINAL_GRID_SEARCH.md").write_text("\n".join(lines), encoding="utf-8")

    print(f"Output: {OUT_DIR}")
    print(f"Model: {MODEL_DIR}")


if __name__ == "__main__":
    main()
