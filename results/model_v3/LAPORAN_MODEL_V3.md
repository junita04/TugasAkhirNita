# Laporan Pemodelan Hybrid Naive Bayes - Dataset v3

## 1. Data

- Training v3: **15,673** baris (Tepat Waktu 3,093; Terlambat 12,580).
- Inference v3: **12,600** baris.
- Evaluasi berlabel 2022: **99** mahasiswa Lulus 2022 (semua label aktual Tepat Waktu).
- Split holdout: 80% train (12,538) / 20% test (3,135), stratified, random_state=42.
- `angkatan_enc`: 2012-2015 -> 0; 2016-2018 -> 1; >=2019 -> 2.

## 2. Konfigurasi Model

- Algoritma: Hybrid Naive Bayes (CategoricalNB + GaussianNB berbobot log-probabilitas, softmax).
- Fitur kategorikal: angkatan_enc, jk_enc, ipk_kategori.
- Model A numerik: total_sks, jumlah_mk.
- Model B numerik: selisih_sks, kecepatan_sks_per_semester.
- Grid bobot: 0.1-0.9 (9 kombinasi, w_cat + w_gauss = 1.0); CV Stratified 10-fold; random_state=42.
- Pemilihan bobot: F1 Tepat Waktu, lalu Recall Tepat Waktu, lalu Precision Tepat Waktu.

## 3. Hasil Grid Search

### Model A (Utama)

Bobot terbaik: **Cat=0.9, Gauss=0.1**.

| Weight Cat | Weight Gauss | Accuracy | Precision Tepat Waktu | Recall Tepat Waktu | F1 Tepat Waktu | F1 Terlambat | ROC-AUC |
|---|---|---|---|---|---|---|---|
| 0.1000 | 0.9000 | 0.8027 | 0.0000 | 0.0000 | 0.0000 | 0.8905 | 0.6963 |
| 0.2000 | 0.8000 | 0.8027 | 0.0000 | 0.0000 | 0.0000 | 0.8905 | 0.7388 |
| 0.3000 | 0.7000 | 0.8028 | 1.0000 | 0.0004 | 0.0008 | 0.8906 | 0.7564 |
| 0.4000 | 0.6000 | 0.8028 | 0.5263 | 0.0040 | 0.0080 | 0.8905 | 0.7703 |
| 0.5000 | 0.5000 | 0.8071 | 0.6167 | 0.0598 | 0.1091 | 0.8919 | 0.7840 |
| 0.6000 | 0.4000 | 0.8186 | 0.6774 | 0.1536 | 0.2504 | 0.8968 | 0.7916 |
| 0.7000 | 0.3000 | 0.8195 | 0.6641 | 0.1726 | 0.2740 | 0.8969 | 0.7992 |
| 0.8000 | 0.2000 | 0.8264 | 0.6511 | 0.2595 | 0.3711 | 0.8993 | 0.8019 |
| 0.9000 | 0.1000 | 0.8310 | 0.6621 | 0.2930 | 0.4063 | 0.9015 | 0.8022 |

### Model B (Pembanding)

Bobot terbaik: **Cat=0.9, Gauss=0.1**.

| Weight Cat | Weight Gauss | Accuracy | Precision Tepat Waktu | Recall Tepat Waktu | F1 Tepat Waktu | F1 Terlambat | ROC-AUC |
|---|---|---|---|---|---|---|---|
| 0.1000 | 0.9000 | 0.8004 | 0.1957 | 0.0036 | 0.0071 | 0.8891 | 0.7090 |
| 0.2000 | 0.8000 | 0.8008 | 0.2195 | 0.0036 | 0.0072 | 0.8893 | 0.7442 |
| 0.3000 | 0.7000 | 0.8010 | 0.2308 | 0.0036 | 0.0072 | 0.8894 | 0.7573 |
| 0.4000 | 0.6000 | 0.8012 | 0.2432 | 0.0036 | 0.0072 | 0.8895 | 0.7701 |
| 0.5000 | 0.5000 | 0.8032 | 0.5280 | 0.0267 | 0.0508 | 0.8902 | 0.7838 |
| 0.6000 | 0.4000 | 0.8175 | 0.6615 | 0.1540 | 0.2498 | 0.8961 | 0.7917 |
| 0.7000 | 0.3000 | 0.8181 | 0.6574 | 0.1629 | 0.2611 | 0.8963 | 0.7990 |
| 0.8000 | 0.2000 | 0.8263 | 0.6495 | 0.2599 | 0.3712 | 0.8992 | 0.8030 |
| 0.9000 | 0.1000 | 0.8303 | 0.6578 | 0.2914 | 0.4039 | 0.9011 | 0.8039 |

## 4. Evaluasi Holdout (20%)

| Metrik | Model A | Model B |
|---|---|---|
| Best Weight Cat | 0.9000 | 0.9000 |
| Best Weight Gauss | 0.1000 | 0.1000 |
| CV Accuracy | 0.8310 | 0.8303 |
| CV Precision Tepat Waktu | 0.6621 | 0.6578 |
| CV Recall Tepat Waktu | 0.2930 | 0.2914 |
| CV F1 Tepat Waktu | 0.4063 | 0.4039 |
| CV F1 Terlambat | 0.9015 | 0.9011 |
| Holdout Accuracy | 0.8396 | 0.8392 |
| Holdout Precision Tepat Waktu | 0.7042 | 0.7018 |
| Holdout Recall Tepat Waktu | 0.3231 | 0.3231 |
| Holdout F1 Tepat Waktu | 0.4430 | 0.4425 |
| Holdout F1 Terlambat | 0.9063 | 0.9061 |
| Holdout ROC-AUC | 0.8369 | 0.8393 |

### Confusion Matrix Holdout - Model A (Utama)

| Aktual | Pred Tepat Waktu | Pred Terlambat | Total |
|---|---|---|---|
| Aktual Tepat Waktu | 200 | 419 | 619 |
| Aktual Terlambat | 84 | 2432 | 2516 |

### Confusion Matrix Holdout - Model B (Pembanding)

| Aktual | Pred Tepat Waktu | Pred Terlambat | Total |
|---|---|---|---|
| Aktual Tepat Waktu | 200 | 419 | 619 |
| Aktual Terlambat | 85 | 2431 | 2516 |

## 5. Prediksi Inference v3

### Distribusi Prediksi - Model A (Utama)

| label | jumlah | persen |
|---|---|---|
| Tepat Waktu | 315 | 2.50 |
| Terlambat | 12285 | 97.50 |
|  | 12600 | 100.00 |

### Prediksi per Angkatan - Model A (Utama)

| angkatan | total | tepat_waktu | terlambat | rata_prob_terlambat | persen_terlambat |
|---|---|---|---|---|---|
| 2022 | 4208 | 315 | 3893 | 0.80 | 92.51 |
| 2023 | 4046 | 0 | 4046 | 1.00 | 100.00 |
| 2024 | 4346 | 0 | 4346 | 1.00 | 100.00 |
| TOTAL | 12600 | 315 | 12285 | 0.93 | 97.50 |

### Distribusi Prediksi - Model B (Pembanding)

| label | jumlah | persen |
|---|---|---|
| Tepat Waktu | 59 | 0.47 |
| Terlambat | 12541 | 99.53 |
|  | 12600 | 100.00 |

### Prediksi per Angkatan - Model B (Pembanding)

| angkatan | total | tepat_waktu | terlambat | rata_prob_terlambat | persen_terlambat |
|---|---|---|---|---|---|
| 2022 | 4208 | 58 | 4150 | 0.92 | 98.62 |
| 2023 | 4046 | 0 | 4046 | 0.98 | 100.00 |
| 2024 | 4346 | 1 | 4345 | 0.97 | 99.98 |
| TOTAL | 12600 | 59 | 12541 | 0.96 | 99.53 |

## 6. Evaluasi 99 Lulus 2022

### Model A (Utama)

- Akurasi: **0.5051**
- Prediksi Tepat Waktu: 50; Terlambat: 49.
- Confusion matrix: [[50, 49], [0, 0]].

### Model B (Pembanding)

- Akurasi: **0.5051**
- Prediksi Tepat Waktu: 50; Terlambat: 49.
- Confusion matrix: [[50, 49], [0, 0]].

## 7. Catatan dan Diagnostik Fitur

| Fitur | Rata-rata Tepat Waktu | Rata-rata Terlambat | Korelasi dengan label | Min | Max |
|---|---|---|---|---|---|
| total_sks | 146.5383 | 146.5955 | 0.0042 | 37.0000 | 183.0000 |
| jumlah_mk | 57.5082 | 57.1645 | -0.0367 | 14.0000 | 75.0000 |
| selisih_sks | 2.7578 | 2.9339 | 0.0088 | -104.0000 | 39.0000 |
| kecepatan_sks_per_semester | 18.3191 | 18.3265 | 0.0044 | 4.6300 | 22.8800 |
| ipk | 3.4086 | 2.9481 | -0.4196 | 0.6600 | 3.9900 |
| ip | 3.3907 | 2.9516 | -0.4183 | 0.0000 | 4.0000 |

- Pada v3, `kecepatan_sks_per_semester` memakai pembagi tetap 8 (median `total_sks / kecepatan` = 8.00); korelasinya dengan label hanya 0.0044. Model lama memakai jumlah semester aktual, sehingga keunggulan leakage Model B (sekitar 99,5%) tidak tereproduksi pada v3.
- `selisih_sks` v3 memiliki outlier (min -104) dan korelasi sangat rendah; fitur ini tidak memberi sinyal kuat.
- Fitur `ipk` dan `ip` jauh lebih informatif (korelasi sekitar -0,42), tetapi bukan fitur Model A/B yang diminta.
- Model A dan Model B pada v3 hampir identik karena fitur numerik Model B tidak lagi informatif; keduanya cenderung memprediksi Terlambat (kelas mayoritas).
- Inference 2023/2024 dan sebagian 2022 tidak memiliki label aktual; tabel per angkatan berisi hasil prediksi model, bukan akurasi.
- Evaluasi aktual hanya tersedia untuk 99 Lulus 2022; seluruh label aktualnya Tepat Waktu, sehingga metrik kelas Terlambat pada subset ini tidak informatif.

## 8. Output

- `models/v3/model_a_utama.joblib`, `models/v3/model_b_pembanding.joblib`.
- `results/model_v3/grid_search_model_a_utama.csv`, `grid_search_model_b_pembanding.csv`.
- `results/model_v3/inference_v3_predictions_model_a_utama.xlsx`, `inference_v3_predictions_model_b_pembanding.xlsx`, `inference_v3_predictions_model_a_vs_b.xlsx`.
- `results/model_v3/prediksi_per_angkatan_model_a_utama.csv`, `prediksi_per_angkatan_model_b_pembanding.csv`.
- `results/model_v3/experiment_summary.json`, `perbandingan_model_v3.csv`.