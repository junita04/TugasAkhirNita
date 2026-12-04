# Laporan Split V2 Schema 15 Kolom

Sumber baris/label/raw: `/opt/airflow/data/khs_join_full.xlsx`
Sumber fitur turunan: `/opt/airflow/data/data fix/training_v2.xlsx` dan `/opt/airflow/data/data fix/inference_v2.xlsx`
Sumber `id`/`angkatan_enc`: file lama 27.843 baris; 430 baris baru memakai derivasi yang disetujui.

## Hasil

| Output | Baris | Kolom |
|---|---:|---:|
| `training_v2_schema` | 15,772 | 15 |
| `inference_v2_schema` | 12,501 | 15 |
| Dikecualikan | 0 | - |
| Total sumber | 28,273 | - |

Rekonsiliasi: 15,772 + 12,501 + 0 = 28,273.

## Validasi

- NIM unik: training 15,772; inference 12,501.
- Duplikat NIM: training 0; inference 0.
- Irisan NIM: 0.
- Label training NULL: 0; distribusi {'0': 3192, '1': 12580}.
- Label inference tidak NULL: 0.
- Angkatan inference: {'2022': 4109, '2023': 4046, '2024': 4346}.
- Fitur NULL: training 0; inference 0.
- Urutan 15 kolom sesuai target.

## Derivasi 430 Baris

- `id`: id = nomor baris 1-based khs_join_full.
- `angkatan_enc`: 2012-2015=0; 2016-2018=1; >=2019=2.
- Jumlah: 430 baris.
- Rincian tersimpan di `/opt/airflow/results/split_v2_schema/derived_430.csv`.

## Perbandingan File Lama

| Output | Lama | Baru | Selisih |
|---|---:|---:|---:|
| Training | 15,505 | 15,772 | +267 |
| Inference | 12,338 | 12,501 | +163 |
| Total | 27,843 | 28,273 | +430 |

## Output

- `/opt/airflow/data/data fix/training_v2_schema.xlsx`
- `/opt/airflow/data/data fix/inference_v2_schema.xlsx`
- `hive_iceberg.feature_store.training_v2_schema`
- `hive_iceberg.feature_store.inference_v2_schema`
