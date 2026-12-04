from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import warnings
from pathlib import Path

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

ROOT = Path("/opt/airflow")
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend" / "ml"))

from hybrid_nb import HybridNaiveBayes
from backend.ml.train import CV_FOLDS, RANDOM_STATE, WEIGHT_GRID, train_model

DATA_DIR = ROOT / "data" / "data fix"
TRAIN_PATH = DATA_DIR / "training_v2_schema_final.xlsx"
INFERENCE_PATH = DATA_DIR / "inference_v2_schema_final.xlsx"
AUDIT_LABEL_PATH = ROOT / "results" / "split_v2_schema_final" / "moved_99_lulus_2022.csv"
OUT_DIR = ROOT / "results" / "model_final"
MODEL_DIR = ROOT / "models" / "final"

TARGET = "label"
ID_COL = "id_mahasiswa"
CAT_COLS = ["angkatan_enc", "jk_enc", "ipk_kategori"]
MODEL_A_NUM = ["total_sks", "jumlah_mk"]
MODEL_B_NUM = ["selisih_sks", "kecepatan_sks_per_semester"]

METRIC_COLS = [
    "Accuracy",
    "Precision Tepat Waktu",
    "Recall Tepat Waktu",
    "F1 Tepat Waktu",
    "Precision Terlambat",
    "Recall Terlambat",
    "F1 Terlambat",
]


def add_angkatan_enc(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["angkatan_enc"] = out["angkatan"].apply(
        lambda x: 0 if x <= 2015 else (1 if x <= 2018 else 2)
    )
    if out["angkatan_enc"].isna().any():
        raise ValueError("angkatan_enc mengandung NULL")
    return out


def json_default(obj):
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    return str(obj)


def markdown_table(df: pd.DataFrame, float_digits: int = 4) -> str:
    cols = list(df.columns)
    lines = [
        "| " + " | ".join(str(c) for c in cols) + " |",
        "|" + "|".join(["---"] * len(cols)) + "|",
    ]
    for _, row in df.iterrows():
        cells = []
        for col in cols:
            value = row[col]
            if isinstance(value, (float, np.floating)):
                cells.append(f"{float(value):.{float_digits}f}")
            else:
                cells.append(str(value))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def split_data(df: pd.DataFrame):
    y = df[TARGET].astype(int)
    indices = np.arange(len(df))
    idx_train, idx_test, y_train, y_test = train_test_split(
        indices,
        y,
        test_size=0.2,
        random_state=RANDOM_STATE,
        stratify=y,
    )
    return idx_train, idx_test, y_train, y_test


def grid_audit(X: pd.DataFrame, y: pd.Series, cat_cols: list[str], num_cols: list[str]) -> pd.DataFrame:
    X_cat = X[cat_cols].astype(int).to_numpy()
    X_num = X[num_cols].astype(float).to_numpy()
    y_arr = np.asarray(y).astype(int)
    skf = StratifiedKFold(n_splits=CV_FOLDS, shuffle=True, random_state=RANDOM_STATE)
    rows = []

    for weight_cat in WEIGHT_GRID:
        weight_cat = round(float(weight_cat), 1)
        weight_gauss = round(1.0 - weight_cat, 1)
        oof = np.zeros((len(y_arr), 2))

        for train_idx, valid_idx in skf.split(X_cat, y_arr):
            model = HybridNaiveBayes(weight_cat=weight_cat, weight_gauss=weight_gauss)
            model.fit(
                X_cat[train_idx],
                X_num[train_idx],
                y_arr[train_idx],
            )
            oof[valid_idx] = model.predict_proba(
                X_cat[valid_idx],
                X_num[valid_idx],
            )

        pred = np.argmax(oof, axis=1)
        cm = confusion_matrix(y_arr, pred, labels=[0, 1])
        rows.append(
            {
                "Weight Cat": weight_cat,
                "Weight Gauss": weight_gauss,
                "Total Weight": weight_cat + weight_gauss,
                "Accuracy": accuracy_score(y_arr, pred),
                "Precision Tepat Waktu": precision_score(y_arr, pred, pos_label=0, zero_division=0),
                "Recall Tepat Waktu": recall_score(y_arr, pred, pos_label=0, zero_division=0),
                "F1 Tepat Waktu": f1_score(y_arr, pred, pos_label=0, zero_division=0),
                "Precision Terlambat": precision_score(y_arr, pred, pos_label=1, zero_division=0),
                "Recall Terlambat": recall_score(y_arr, pred, pos_label=1, zero_division=0),
                "F1 Terlambat": f1_score(y_arr, pred, pos_label=1, zero_division=0),
                "ROC-AUC": roc_auc_score(y_arr, oof[:, 1]),
                "CM Aktual Tepat, Pred Tepat": int(cm[0, 0]),
                "CM Aktual Tepat, Pred Terlambat": int(cm[0, 1]),
                "CM Aktual Terlambat, Pred Tepat": int(cm[1, 0]),
                "CM Aktual Terlambat, Pred Terlambat": int(cm[1, 1]),
            }
        )

    return pd.DataFrame(rows)


def evaluate_holdout(
    model,
    X_test: pd.DataFrame,
    y_test: pd.Series,
    cat_cols: list[str],
    num_cols: list[str],
    test_ids: np.ndarray,
    test_meta: pd.DataFrame,
):
    X_cat = X_test[cat_cols].astype(int).to_numpy()
    X_num = X_test[num_cols].astype(float).to_numpy()
    y_arr = np.asarray(y_test).astype(int)
    proba = model.predict_proba(X_cat, X_num)
    pred = model.predict(X_cat, X_num).astype(int)
    cm = confusion_matrix(y_arr, pred, labels=[0, 1])

    metrics = {
        "accuracy": accuracy_score(y_arr, pred),
        "precision_tepat_waktu": precision_score(y_arr, pred, pos_label=0, zero_division=0),
        "recall_tepat_waktu": recall_score(y_arr, pred, pos_label=0, zero_division=0),
        "f1_tepat_waktu": f1_score(y_arr, pred, pos_label=0, zero_division=0),
        "precision_terlambat": precision_score(y_arr, pred, pos_label=1, zero_division=0),
        "recall_terlambat": recall_score(y_arr, pred, pos_label=1, zero_division=0),
        "f1_terlambat": f1_score(y_arr, pred, pos_label=1, zero_division=0),
        "roc_auc": roc_auc_score(y_arr, proba[:, 1]),
        "n_test": int(len(y_arr)),
        "n_test_tepat_waktu": int((y_arr == 0).sum()),
        "n_test_terlambat": int((y_arr == 1).sum()),
        "confusion_matrix_labels": ["Tepat Waktu", "Terlambat"],
        "confusion_matrix": cm.tolist(),
    }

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

    report = classification_report(
        y_arr,
        pred,
        labels=[0, 1],
        target_names=["Tepat Waktu", "Terlambat"],
        zero_division=0,
        output_dict=True,
    )
    return metrics, detail, report


def predict_inference(
    model,
    df: pd.DataFrame,
    cat_cols: list[str],
    num_cols: list[str],
    labels: pd.DataFrame,
) -> pd.DataFrame:
    X_cat = df[cat_cols].astype(int).to_numpy()
    X_num = df[num_cols].astype(float).to_numpy()
    proba = model.predict_proba(X_cat, X_num)
    pred = model.predict(X_cat, X_num).astype(int)

    out = df.copy()
    out["prob_tepat_waktu"] = proba[:, 0]
    out["prob_terlambat"] = proba[:, 1]
    out["prediksi"] = pred
    out["prediksi_label"] = out["prediksi"].map({0: "Tepat Waktu", 1: "Terlambat"})
    out = out.merge(labels, on=ID_COL, how="left")
    out["label_aktual"] = out["label_aktual"].astype("Int64")
    return out


def distribution(df: pd.DataFrame) -> pd.DataFrame:
    counts = df["prediksi"].value_counts().reindex([0, 1], fill_value=0)
    total = int(counts.sum())
    return pd.DataFrame(
        [
            {
                "prediksi": 0,
                "label": "Tepat Waktu",
                "jumlah": int(counts.loc[0]),
                "persen": float(counts.loc[0] / total * 100),
            },
            {
                "prediksi": 1,
                "label": "Terlambat",
                "jumlah": int(counts.loc[1]),
                "persen": float(counts.loc[1] / total * 100),
            },
            {
                "prediksi": "TOTAL",
                "label": "",
                "jumlah": total,
                "persen": 100.0,
            },
        ]
    )


def by_angkatan(df: pd.DataFrame) -> pd.DataFrame:
    table = (
        df.groupby("angkatan")
        .agg(
            total=("prediksi", "size"),
            tepat_waktu=("prediksi", lambda s: int((s == 0).sum())),
            terlambat=("prediksi", lambda s: int((s == 1).sum())),
            rata_prob_terlambat=("prob_terlambat", "mean"),
        )
        .reset_index()
    )
    table["persen_terlambat"] = table["terlambat"] / table["total"] * 100
    total = pd.DataFrame(
        [
            {
                "angkatan": "TOTAL",
                "total": int(table["total"].sum()),
                "tepat_waktu": int(table["tepat_waktu"].sum()),
                "terlambat": int(table["terlambat"].sum()),
                "rata_prob_terlambat": float(df["prob_terlambat"].mean()),
                "persen_terlambat": float(table["terlambat"].sum() / table["total"].sum() * 100),
            }
        ]
    )
    return pd.concat([table, total], ignore_index=True)


def feature_diagnostics(df: pd.DataFrame) -> dict:
    result = {}
    for col in ["total_sks", "jumlah_mk", "selisih_sks", "kecepatan_sks_per_semester", "ipk", "ip"]:
        if col not in df.columns:
            continue
        result[col] = {
            "mean_label_0": float(df.loc[df[TARGET] == 0, col].mean()),
            "mean_label_1": float(df.loc[df[TARGET] == 1, col].mean()),
            "min": float(df[col].min()),
            "max": float(df[col].max()),
            "n_unique": int(df[col].nunique(dropna=True)),
            "corr_with_label": float(df[col].corr(df[TARGET])),
        }
    speed = df["kecepatan_sks_per_semester"]
    denominator = (df["total_sks"] / speed).replace([np.inf, -np.inf], np.nan).dropna()
    result["kecepatan_sks_per_semester"]["median_denominator_total_sks"] = (
        float(denominator.median()) if len(denominator) else None
    )
    return result


def eval_labeled_2022(df: pd.DataFrame) -> dict:
    labeled = df[df["label_aktual"].notna()].copy()
    y_true = labeled["label_aktual"].astype(int).to_numpy()
    y_pred = labeled["prediksi"].astype(int).to_numpy()
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
    report = classification_report(
        y_true,
        y_pred,
        labels=[0, 1],
        target_names=["Tepat Waktu", "Terlambat"],
        zero_division=0,
        output_dict=True,
    )
    metrics = {
        "n": int(len(labeled)),
        "n_aktual_tepat_waktu": int((y_true == 0).sum()),
        "n_aktual_terlambat": int((y_true == 1).sum()),
        "n_pred_tepat_waktu": int((y_pred == 0).sum()),
        "n_pred_terlambat": int((y_pred == 1).sum()),
        "accuracy": accuracy_score(y_true, y_pred),
        "precision_tepat_waktu": precision_score(y_true, y_pred, pos_label=0, zero_division=0),
        "recall_tepat_waktu": recall_score(y_true, y_pred, pos_label=0, zero_division=0),
        "f1_tepat_waktu": f1_score(y_true, y_pred, pos_label=0, zero_division=0),
        "precision_terlambat": precision_score(y_true, y_pred, pos_label=1, zero_division=0),
        "recall_terlambat": recall_score(y_true, y_pred, pos_label=1, zero_division=0),
        "f1_terlambat": f1_score(y_true, y_pred, pos_label=1, zero_division=0),
        "confusion_matrix": cm.tolist(),
        "classification_report": report,
    }
    crosstab = pd.crosstab(
        pd.Series(y_true, name="Aktual").map({0: "Tepat Waktu", 1: "Terlambat"}),
        pd.Series(y_pred, name="Prediksi").map({0: "Tepat Waktu", 1: "Terlambat"}),
        margins=True,
    )
    crosstab.to_csv(OUT_DIR / "aktual_vs_prediksi_2022_99.csv")
    return metrics, crosstab


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    os.environ["PIPELINE_MODEL_DIR"] = str(MODEL_DIR)

    train_df = add_angkatan_enc(pd.read_excel(TRAIN_PATH))
    inference_df = add_angkatan_enc(pd.read_excel(INFERENCE_PATH))

    required_train = CAT_COLS + MODEL_A_NUM + MODEL_B_NUM + [TARGET, ID_COL]
    required_inference = CAT_COLS + MODEL_A_NUM + MODEL_B_NUM + [ID_COL]
    missing_train = [c for c in required_train if c not in train_df.columns]
    missing_inference = [c for c in required_inference if c not in inference_df.columns]
    if missing_train:
        raise ValueError(f"Kolom training_final tidak lengkap: {missing_train}")
    if missing_inference:
        raise ValueError(f"Kolom inference_final tidak lengkap: {missing_inference}")
    if train_df[required_train].isna().any().any():
        raise ValueError("training_final masih memiliki NULL pada kolom model")
    if inference_df[required_inference].isna().any().any():
        raise ValueError("inference_final masih memiliki NULL pada kolom model")

    idx_train, idx_test, y_train, y_test = split_data(train_df)
    test_meta = train_df.iloc[idx_test][[ID_COL, "angkatan"]].copy()
    test_ids = test_meta[ID_COL].to_numpy()

    audit = pd.read_csv(AUDIT_LABEL_PATH)
    audit_labels = audit[[ID_COL, "label"]].rename(columns={"label": "label_aktual"})
    if audit_labels[ID_COL].duplicated().any():
        raise ValueError("Audit label 2022 memiliki duplikat id_mahasiswa")

    feature_diag = feature_diagnostics(train_df)

    specs = {
        "model_a_utama": {
            "label": "Model A (Utama)",
            "numerical": MODEL_A_NUM,
        },
        "model_b_pembanding": {
            "label": "Model B (Pembanding)",
            "numerical": MODEL_B_NUM,
        },
    }

    results = {}
    for model_name, spec in specs.items():
        num_cols = spec["numerical"]
        X = train_df[CAT_COLS + num_cols].copy()
        X_train = X.iloc[idx_train].copy()
        X_test = X.iloc[idx_test].copy()

        log_buffer = io.StringIO()
        with contextlib.redirect_stdout(log_buffer):
            model, metadata = train_model(
                X_train,
                y_train,
                X_test,
                y_test,
                CAT_COLS,
                num_cols,
                model_name,
            )
        log_text = log_buffer.getvalue()
        (OUT_DIR / f"training_log_{model_name}.txt").write_text(log_text, encoding="utf-8")

        grid = grid_audit(X_train, y_train, CAT_COLS, num_cols)
        grid_path = OUT_DIR / f"grid_search_{model_name}.csv"
        grid.round(6).to_csv(grid_path, index=False)

        best = grid.sort_values(
            by=["F1 Tepat Waktu", "Recall Tepat Waktu", "Precision Tepat Waktu"],
            ascending=False,
        ).iloc[0]
        if not np.isclose(best["Weight Cat"], metadata["weight_cat"]) or not np.isclose(
            best["Weight Gauss"], metadata["weight_gauss"]
        ):
            raise AssertionError(
                f"Best grid {model_name} tidak sama dengan metadata: "
                f"{best['Weight Cat']}/{best['Weight Gauss']} vs "
                f"{metadata['weight_cat']}/{metadata['weight_gauss']}"
            )

        holdout_metrics, holdout_detail, holdout_report = evaluate_holdout(
            model,
            X_test,
            y_test,
            CAT_COLS,
            num_cols,
            test_ids,
            test_meta,
        )
        holdout_detail.to_csv(OUT_DIR / f"holdout_predictions_{model_name}.csv", index=False)

        inference_result = predict_inference(
            model,
            inference_df,
            CAT_COLS,
            num_cols,
            audit_labels,
        )
        inference_result.to_csv(OUT_DIR / f"inference_final_predictions_{model_name}.csv", index=False)
        inference_result.to_excel(
            OUT_DIR / f"inference_final_predictions_{model_name}.xlsx",
            index=False,
        )

        dist = distribution(inference_result)
        dist.to_csv(OUT_DIR / f"distribusi_prediksi_{model_name}.csv", index=False)
        tbl = by_angkatan(inference_result)
        tbl.round(6).to_csv(OUT_DIR / f"prediksi_per_angkatan_{model_name}.csv", index=False)

        labeled_metrics, labeled_crosstab = eval_labeled_2022(inference_result)
        (OUT_DIR / f"evaluasi_2022_99_{model_name}.md").write_text(
            f"# Evaluasi 99 Lulus 2022 - {spec['label']}\n\n"
            f"Akurasi: {labeled_metrics['accuracy']:.4f}\n\n"
            + markdown_table(labeled_crosstab.reset_index().rename(columns={"index": "Aktual"})),
            encoding="utf-8",
        )

        results[model_name] = {
            "display_name": spec["label"],
            "best_params": {
                "weight_cat": float(metadata["weight_cat"]),
                "weight_gauss": float(metadata["weight_gauss"]),
            },
            "cv_folds": int(metadata["cv_folds"]),
            "cv_best_oof_metrics": metadata["cv_results"]["best_oof_metrics"],
            "cv_per_fold_summary": metadata["cv_results"]["per_fold_summary"],
            "grid": grid.round(6).to_dict(orient="records"),
            "holdout": holdout_metrics,
            "holdout_classification_report": holdout_report,
            "inference_distribution": dist.round(6).to_dict(orient="records"),
            "by_angkatan": tbl.round(6).to_dict(orient="records"),
            "labeled_2022_99": labeled_metrics,
        }

        print(
            f"{spec['label']}: best Cat={metadata['weight_cat']:.1f}/Gauss={metadata['weight_gauss']:.1f} | "
            f"CV Acc={metadata['cv_results']['best_oof_metrics']['Accuracy']:.4f} "
            f"F1 Tepat={metadata['cv_results']['best_oof_metrics']['F1 Tepat Waktu']:.4f} | "
            f"Holdout Acc={holdout_metrics['accuracy']:.4f} "
            f"F1 Tepat={holdout_metrics['f1_tepat_waktu']:.4f}"
        )

    pred_a = pd.read_csv(OUT_DIR / "inference_final_predictions_model_a_utama.csv")
    pred_b = pd.read_csv(OUT_DIR / "inference_final_predictions_model_b_pembanding.csv")
    combined = pred_a[
        [ID_COL, "angkatan", "label_aktual", "prediksi", "prediksi_label", "prob_tepat_waktu", "prob_terlambat"]
    ].rename(
        columns={
            "prediksi": "prediksi_a",
            "prediksi_label": "prediksi_label_a",
            "prob_tepat_waktu": "prob_tepat_waktu_a",
            "prob_terlambat": "prob_terlambat_a",
        }
    )
    combined = combined.merge(
        pred_b[[ID_COL, "prediksi", "prediksi_label", "prob_tepat_waktu", "prob_terlambat"]].rename(
            columns={
                "prediksi": "prediksi_b",
                "prediksi_label": "prediksi_label_b",
                "prob_tepat_waktu": "prob_tepat_waktu_b",
                "prob_terlambat": "prob_terlambat_b",
            }
        ),
        on=ID_COL,
        how="left",
    )
    combined.to_csv(OUT_DIR / "inference_final_predictions_model_a_vs_b.csv", index=False)
    combined.to_excel(OUT_DIR / "inference_final_predictions_model_a_vs_b.xlsx", index=False)

    comparison = pd.DataFrame(
        {
            "Metrik": [
                "Best Weight Cat",
                "Best Weight Gauss",
                "CV Accuracy",
                "CV Precision Tepat Waktu",
                "CV Recall Tepat Waktu",
                "CV F1 Tepat Waktu",
                "CV F1 Terlambat",
                "Holdout Accuracy",
                "Holdout Precision Tepat Waktu",
                "Holdout Recall Tepat Waktu",
                "Holdout F1 Tepat Waktu",
                "Holdout F1 Terlambat",
                "Holdout ROC-AUC",
            ],
            "Model A": [
                results["model_a_utama"]["best_params"]["weight_cat"],
                results["model_a_utama"]["best_params"]["weight_gauss"],
                results["model_a_utama"]["cv_best_oof_metrics"]["Accuracy"],
                results["model_a_utama"]["cv_best_oof_metrics"]["Precision Tepat Waktu"],
                results["model_a_utama"]["cv_best_oof_metrics"]["Recall Tepat Waktu"],
                results["model_a_utama"]["cv_best_oof_metrics"]["F1 Tepat Waktu"],
                results["model_a_utama"]["cv_best_oof_metrics"]["F1 Terlambat"],
                results["model_a_utama"]["holdout"]["accuracy"],
                results["model_a_utama"]["holdout"]["precision_tepat_waktu"],
                results["model_a_utama"]["holdout"]["recall_tepat_waktu"],
                results["model_a_utama"]["holdout"]["f1_tepat_waktu"],
                results["model_a_utama"]["holdout"]["f1_terlambat"],
                results["model_a_utama"]["holdout"]["roc_auc"],
            ],
            "Model B": [
                results["model_b_pembanding"]["best_params"]["weight_cat"],
                results["model_b_pembanding"]["best_params"]["weight_gauss"],
                results["model_b_pembanding"]["cv_best_oof_metrics"]["Accuracy"],
                results["model_b_pembanding"]["cv_best_oof_metrics"]["Precision Tepat Waktu"],
                results["model_b_pembanding"]["cv_best_oof_metrics"]["Recall Tepat Waktu"],
                results["model_b_pembanding"]["cv_best_oof_metrics"]["F1 Tepat Waktu"],
                results["model_b_pembanding"]["cv_best_oof_metrics"]["F1 Terlambat"],
                results["model_b_pembanding"]["holdout"]["accuracy"],
                results["model_b_pembanding"]["holdout"]["precision_tepat_waktu"],
                results["model_b_pembanding"]["holdout"]["recall_tepat_waktu"],
                results["model_b_pembanding"]["holdout"]["f1_tepat_waktu"],
                results["model_b_pembanding"]["holdout"]["f1_terlambat"],
                results["model_b_pembanding"]["holdout"]["roc_auc"],
            ],
        }
    )
    comparison.to_csv(OUT_DIR / "perbandingan_model_final.csv", index=False)

    summary = {
        "dataset": {
            "training_final": int(len(train_df)),
            "training_tepat_waktu": int((train_df[TARGET] == 0).sum()),
            "training_terlambat": int((train_df[TARGET] == 1).sum()),
            "training_angkatan_min": int(train_df["angkatan"].min()),
            "training_angkatan_max": int(train_df["angkatan"].max()),
            "inference_final": int(len(inference_df)),
            "inference_angkatan": {
                str(k): int(v) for k, v in inference_df["angkatan"].value_counts().sort_index().items()
            },
            "inference_labeled_2022": int(len(audit_labels)),
            "split_train": int(len(idx_train)),
            "split_test": int(len(idx_test)),
        },
        "preprocessing": {
            "angkatan_enc": "2012-2015 -> 0; 2016-2018 -> 1; >=2019 -> 2",
            "categorical_features": CAT_COLS,
            "model_a_numerical": MODEL_A_NUM,
            "model_b_numerical": MODEL_B_NUM,
            "target": {"0": "Tepat Waktu", "1": "Terlambat"},
        },
        "feature_diagnostics": feature_diag,
        "models": results,
        "comparison": comparison.round(6).to_dict(orient="records"),
    }
    (OUT_DIR / "experiment_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False, default=json_default),
        encoding="utf-8",
    )

    report_lines = [
        "# Laporan Pemodelan Hybrid Naive Bayes - Dataset Final 15 Kolom",
        "",
        "## 1. Data",
        "",
        f"- Training final: **{len(train_df):,}** baris (Tepat Waktu {int((train_df[TARGET] == 0).sum()):,}; Terlambat {int((train_df[TARGET] == 1).sum()):,}).",
        f"- Inference final: **{len(inference_df):,}** baris.",
        f"- Evaluasi berlabel 2022: **{len(audit_labels):,}** mahasiswa Lulus 2022 (semua label aktual Tepat Waktu).",
        f"- Split holdout: 80% train ({len(idx_train):,}) / 20% test ({len(idx_test):,}), stratified, random_state={RANDOM_STATE}.",
        "- `angkatan_enc`: 2012-2015 -> 0; 2016-2018 -> 1; >=2019 -> 2.",
        "",
        "## 2. Konfigurasi Model",
        "",
        f"- Algoritma: Hybrid Naive Bayes (CategoricalNB + GaussianNB berbobot log-probabilitas, softmax).",
        f"- Fitur kategorikal: {', '.join(CAT_COLS)}.",
        f"- Model A numerik: {', '.join(MODEL_A_NUM)}.",
        f"- Model B numerik: {', '.join(MODEL_B_NUM)}.",
        f"- Grid bobot: 0.1-0.9 (9 kombinasi, w_cat + w_gauss = 1.0); CV Stratified {CV_FOLDS}-fold; random_state={RANDOM_STATE}.",
        "- Pemilihan bobot: F1 Tepat Waktu, lalu Recall Tepat Waktu, lalu Precision Tepat Waktu.",
        "",
        "## 3. Hasil Grid Search",
        "",
    ]

    for model_name in ["model_a_utama", "model_b_pembanding"]:
        display = results[model_name]["display_name"]
        grid = pd.DataFrame(results[model_name]["grid"])
        show = grid[
            ["Weight Cat", "Weight Gauss", "Accuracy", "Precision Tepat Waktu", "Recall Tepat Waktu", "F1 Tepat Waktu", "F1 Terlambat", "ROC-AUC"]
        ].copy()
        report_lines.extend(
            [
                f"### {display}",
                "",
                f"Bobot terbaik: **Cat={results[model_name]['best_params']['weight_cat']:.1f}, Gauss={results[model_name]['best_params']['weight_gauss']:.1f}**.",
                "",
                markdown_table(show, 4),
                "",
            ]
        )

    report_lines.extend(
        [
            "## 4. Evaluasi Holdout (20%)",
            "",
            markdown_table(comparison, 4),
            "",
        ]
    )

    for model_name in ["model_a_utama", "model_b_pembanding"]:
        display = results[model_name]["display_name"]
        cm = np.array(results[model_name]["holdout"]["confusion_matrix"])
        cm_df = pd.DataFrame(
            cm,
            index=["Aktual Tepat Waktu", "Aktual Terlambat"],
            columns=["Pred Tepat Waktu", "Pred Terlambat"],
        )
        cm_df["Total"] = cm_df.sum(axis=1)
        report_lines.extend(
            [
                f"### Confusion Matrix Holdout - {display}",
                "",
                markdown_table(cm_df.reset_index().rename(columns={"index": "Aktual"}), 0),
                "",
            ]
        )

    report_lines.extend(["## 5. Prediksi Inference final", ""])
    for model_name in ["model_a_utama", "model_b_pembanding"]:
        display = results[model_name]["display_name"]
        dist = pd.DataFrame(results[model_name]["inference_distribution"])
        tbl = pd.DataFrame(results[model_name]["by_angkatan"])
        report_lines.extend(
            [
                f"### Distribusi Prediksi - {display}",
                "",
                markdown_table(dist[["label", "jumlah", "persen"]], 2),
                "",
                f"### Prediksi per Angkatan - {display}",
                "",
                markdown_table(tbl, 2),
                "",
            ]
        )

    report_lines.extend(["## 6. Evaluasi 99 Lulus 2022", ""])
    for model_name in ["model_a_utama", "model_b_pembanding"]:
        display = results[model_name]["display_name"]
        m = results[model_name]["labeled_2022_99"]
        report_lines.extend(
            [
                f"### {display}",
                "",
                f"- Akurasi: **{m['accuracy']:.4f}**",
                f"- Prediksi Tepat Waktu: {m['n_pred_tepat_waktu']}; Terlambat: {m['n_pred_terlambat']}.",
                f"- Confusion matrix: {m['confusion_matrix']}.",
                "",
            ]
        )

    diagnostics_table = pd.DataFrame(
        [
            {
                "Fitur": col,
                "Rata-rata Tepat Waktu": values["mean_label_0"],
                "Rata-rata Terlambat": values["mean_label_1"],
                "Korelasi dengan label": values["corr_with_label"],
                "Min": values["min"],
                "Max": values["max"],
            }
            for col, values in feature_diag.items()
        ]
    )
    speed_diag = feature_diag["kecepatan_sks_per_semester"]
    report_lines.extend(
        [
            "## 7. Catatan dan Diagnostik Fitur",
            "",
            markdown_table(diagnostics_table, 4),
            "",
            f"- Pada dataset final, `kecepatan_sks_per_semester` dihitung dari `total_sks / semester` (median denominator = {speed_diag['median_denominator_total_sks']:.2f}); korelasinya dengan label {speed_diag['corr_with_label']:.4f}. Model B diuji ulang dengan nilai fitur yang sudah dikoreksi.",
            "- `selisih_sks` memiliki outlier (min -104) dan korelasi sangat rendah; fitur ini tidak memberi sinyal kuat.",
            "- Fitur `ipk` dan `ip` lebih informatif, tetapi bukan fitur Model A/B yang diminta.",
            "- Perbandingan performa Model A dan Model B pada data final ada pada bagian 4.",
            "- **Peringatan leakage Model B:** label ditentukan oleh `semester` (Tepat Waktu <= 8; Terlambat >= 9). Fitur `kecepatan_sks_per_semester` dan `selisih_sks` hampir dapat merekonstruksi `semester` karena `kecepatan = total_sks / semester` dan `total_sks` berkorelasi langsung dengan `selisih_sks`; akibatnya performa Model B yang sangat tinggi bukan bukti generalisasi. Gunakan Model A sebagai model utama.",
            "- Inference 2023/2024 dan sebagian 2022 tidak memiliki label aktual; tabel per angkatan berisi hasil prediksi model, bukan akurasi.",
            "- Evaluasi aktual hanya tersedia untuk 99 Lulus 2022; seluruh label aktualnya Tepat Waktu, sehingga metrik kelas Terlambat pada subset ini tidak informatif.",
            "",
            "## 8. Output",
            "",
            "- `models/final/model_a_utama.joblib`, `models/final/model_b_pembanding.joblib`.",
            "- `results/model_final/grid_search_model_a_utama.csv`, `grid_search_model_b_pembanding.csv`.",
            "- `results/model_final/inference_final_predictions_model_a_utama.xlsx`, `inference_final_predictions_model_b_pembanding.xlsx`, `inference_final_predictions_model_a_vs_b.xlsx`.",
            "- `results/model_final/prediksi_per_angkatan_model_a_utama.csv`, `prediksi_per_angkatan_model_b_pembanding.csv`.",
            "- `results/model_final/experiment_summary.json`, `perbandingan_model_final.csv`.",
        ]
    )
    (OUT_DIR / "LAPORAN_MODEL_FINAL.md").write_text("\n".join(report_lines), encoding="utf-8")

    print(f"Output: {OUT_DIR}")
    print(f"Model: {MODEL_DIR}")


if __name__ == "__main__":
    main()
