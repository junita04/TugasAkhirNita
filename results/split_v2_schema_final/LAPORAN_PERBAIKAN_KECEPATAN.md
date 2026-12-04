# Laporan Perbaikan Kecepatan SKS per Semester

Rumus final: `kecepatan_sks_per_semester = round_half_up(total_sks / semester, 2)`.

| Output | Baris | Nilai berubah | Selisih maksimum |
|---|---:|---:|---:|
| Training | 15,673 | 12,627 | 18.12 |
| Inference | 12,600 | 11 | 12.80 |
| Total | 28,273 | 12,638 | 18.12 |

File dan tabel yang diperbarui:

- `/opt/airflow/data/data fix/training_v2_schema_final.xlsx`
- `/opt/airflow/data/data fix/inference_v2_schema_final.xlsx`
- `hive_iceberg.feature_store.training_v2_schema_final`
- `hive_iceberg.feature_store.inference_v2_schema_final`

Validasi: seluruh 28,273 baris sekarang memakai rumus `total_sks / semester` dan tidak ada NULL fitur.
