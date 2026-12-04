# Laporan Split V3 (Final)

Perubahan dari v2: **99 Lulus angkatan 2022 dipindahkan dari training ke inference**.
Dengan demikian training v3 tidak lagi memuat angkatan 2022, sedangkan inference v3 memuat seluruh angkatan 2022-2024 yang fiturnya lengkap.

## 1. Hasil akhir

| Dataset | Baris | Keterangan |
|---|---:|---|
| `training_v3` | 15.673 | Angkatan 2012-2021, label tidak kosong, fitur lengkap |
| `inference_v3` | 12.600 | Angkatan 2022-2024, fitur lengkap, termasuk 99 Lulus 2022 |
| Dikecualikan | 4.430 | Non-AKTIF/non-LULUS tanpa KHS/fitur |
| **Total** | **32.703** | **15.673 + 12.600 + 4.430** |

## 2. Perubahan 99 Lulus 2022

- 99 baris Lulus angkatan 2022 dipindahkan dari `training_v2` ke `inference_v3`.
- Semuanya berstatus **LULUS**, angkatan **2022**, dan berlabel **0 (Tepat Waktu)**.
- Karena semuanya label 0, distribusi label training berubah:
  - v2: label 0 = 3.192; label 1 = 12.580
  - v3: label 0 = **3.093**; label 1 = **12.580**
- Distribusi status training v3: AKTIF 2.444; LULUS 13.229.
- Distribusi status inference v3: AKTIF 12.501; LULUS 99.

## 3. Perbandingan v2 vs v3

| Dataset | v2 | v3 | Selisih |
|---|---:|---:|---:|
| Training | 15.772 | 15.673 | -99 |
| Inference | 12.501 | 12.600 | +99 |
| Total | 28.273 | 28.273 | 0 |

Perubahan himpunan NIM:

- NIM yang keluar dari training v3: **99** (semuanya Lulus 2022, label 0).
- NIM yang masuk ke inference v3: **99** (himpunan yang sama).
- Tidak ada NIM lain yang berubah.

## 4. Perbandingan dengan tabel lama

| Dataset | Lama | v3 | Selisih |
|---|---:|---:|---:|
| Training | 15.505 | 15.673 | +168 |
| Inference | 12.338 | 12.600 | +262 |
| Total | 27.843 | 28.273 | +430 |

Rincian:

- **Training +168** = 26 AKTIF + 142 LULUS angkatan 2012-2021 yang `ip`-nya NULL di Gold tetapi terisi di Excel. Semua 168 memiliki `sks` NULL (tidak ada KHS mentah di Gold).
- **Inference +262** = 257 AKTIF + 5 LULUS angkatan 2022-2024 yang `ip`-nya NULL di Gold tetapi terisi di Excel. Semua 262 memiliki `sks` NULL.
- **Total +430** = 173 baris berlabel (168 training + 5 inference) + 257 AKTIF 2022-2024.
- Tidak ada baris lama yang hilang: seluruh 15.505 training lama dan 12.338 inference lama tetap ada di v3.

## 5. Validasi

- `training_v3`: 15.673 baris, 15.673 NIM unik, 0 duplikat, 0 label NULL, 0 fitur NULL.
- `inference_v3`: 12.600 baris, 12.600 NIM unik, 0 duplikat, 0 fitur NULL.
- Irisan NIM training vs inference: **0**.
- Inference v3: 2022 = 4.208; 2023 = 4.046; 2024 = 4.346.
- Label inference: 99 non-NULL (semua Lulus 2022, label 0/Tepat Waktu); 12.501 NULL.
- Label training sama dengan label Gold: 0 mismatch.
- Skema training 12 kolom; inference 11 kolom; sama dengan tabel lama.

## 6. Tabel dan file

Tabel Iceberg:

- `iceberg.feature_store.training_v3` (15.673 baris)
- `iceberg.feature_store.inference_v3` (12.600 baris)

File Excel:

- `Data/data fix/training_v3.xlsx` (15.673 baris, 12 kolom)
- `Data/data fix/inference_v3.xlsx` (12.600 baris, 11 kolom)

File audit:

- `results/split_v3/split_v3_report.json`
- `results/split_v3/inference_v3_lulus_2022_99.csv` — daftar 99 Lulus 2022 beserta label 0/Tepat Waktu.
- `results/split_v3/baru_di_training_v3_vs_lama.csv` — 168 NIM baru di training.
- `results/split_v3/baru_di_inference_v3_vs_lama.csv` — 262 NIM baru di inference.
- `results/split_v3/dikecualikan.csv` — 4.430 baris yang dikecualikan.
- `scripts/create_split_v3.py` — skrip pembentuk dan validator split v3.

## 7. Catatan

- Inference v3 tetap memakai skema 11 kolom tanpa `label`; label 99 Lulus 2022 disimpan di file audit `inference_v3_lulus_2022_99.csv`.
- Fitur tetap memakai nilai Excel. Perbedaan nilai fitur dengan tabel lama/model lama masih berlaku; model lama sebaiknya tidak langsung dipakai pada `inference_v3` tanpa penyesuaian atau pelatihan ulang.
- Tabel dan file v2 tidak dihapus/ditimpa; v3 adalah versi final sesuai aturan baru.
