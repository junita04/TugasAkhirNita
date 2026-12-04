# Laporan Split V2 Schema Final 15 Kolom

Sumber baris/label/raw: `/opt/airflow/data/khs_join_full.xlsx`
Sumber fitur turunan: `/opt/airflow/data/data fix/training_v2.xlsx` dan `/opt/airflow/data/data fix/inference_v2.xlsx`
Sumber `id`/`angkatan_enc`: file lama 27.843 baris; 430 baris baru memakai derivasi yang disetujui.

## Hasil

| Output | Baris | Kolom |
|---|---:|---:|
| `training_v2_schema_final` | 15,673 | 15 |
| `inference_v2_schema_final` | 12,600 | 15 |
| Dikecualikan | 0 | - |
| Total sumber | 28,273 | - |

Rekonsiliasi: 15,673 + 12,600 + 0 = 28,273.

## Pemindahan 99 Lulus 2022

- Pelatihan v2 schema sebelumnya: 15.772 baris.
- Dipindahkan ke inferensi: 99 baris Lulus angkatan 2022, label 0.
- Pelatihan final: 15.772 - 99 = 15,673.
- Inferensi final: 12.501 + 99 = 12,600.
- Rincian NIM: `/opt/airflow/results/split_v2_schema_final/moved_99_lulus_2022.csv`.

## Validasi

- NIM unik: training 15,673; inference 12,600.
- Duplikat NIM: training 0; inference 0.
- Irisan NIM: 0.
- Label training: {'0': 3093, '1': 12580}; maks angkatan 2021.
- Label inferensi: 99 tidak kosong ({'0': 99}), 12,501 kosong.
- Angkatan inferensi: {'2022': 4208, '2023': 4046, '2024': 4346}.
- Fitur NULL: training 0; inference 0.
- Union `id`: lengkap 1..28.273.

## Perbandingan File Lama

| Output | Lama | Final | Selisih |
|---|---:|---:|---:|
| Training | 15,505 | 15,673 | +168 |
| Inference | 12,338 | 12,600 | +262 |
| Total | 27,843 | 28,273 | +430 |

## Output

- `/opt/airflow/data/data fix/training_v2_schema_final.xlsx`
- `/opt/airflow/data/data fix/inference_v2_schema_final.xlsx`
- `hive_iceberg.feature_store.training_v2_schema_final`
- `hive_iceberg.feature_store.inference_v2_schema_final`
