# Laporan Pemodelan Hybrid Naive Bayes - Dataset Final 15 Kolom

## 1. Data

- Training final: **15,673** baris (Tepat Waktu 3,093; Terlambat 12,580).
- Inference final: **12,600** baris.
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

Bobot terbaik: **Cat=0.1, Gauss=0.9**.

| Weight Cat | Weight Gauss | Accuracy | Precision Tepat Waktu | Recall Tepat Waktu | F1 Tepat Waktu | F1 Terlambat | ROC-AUC |
|---|---|---|---|---|---|---|---|
| 0.1000 | 0.9000 | 0.9927 | 0.9822 | 0.9810 | 0.9816 | 0.9955 | 0.9977 |
| 0.2000 | 0.8000 | 0.9921 | 0.9857 | 0.9741 | 0.9799 | 0.9951 | 0.9979 |
| 0.3000 | 0.7000 | 0.9848 | 0.9880 | 0.9345 | 0.9605 | 0.9906 | 0.9979 |
| 0.4000 | 0.6000 | 0.9773 | 0.9884 | 0.8953 | 0.9396 | 0.9860 | 0.9977 |
| 0.5000 | 0.5000 | 0.9474 | 0.9892 | 0.7413 | 0.8475 | 0.9682 | 0.9971 |
| 0.6000 | 0.4000 | 0.9122 | 0.9858 | 0.5631 | 0.7167 | 0.9480 | 0.9954 |
| 0.7000 | 0.3000 | 0.8725 | 0.9670 | 0.3666 | 0.5317 | 0.9262 | 0.9887 |
| 0.8000 | 0.2000 | 0.8652 | 0.9495 | 0.3347 | 0.4949 | 0.9222 | 0.9710 |
| 0.9000 | 0.1000 | 0.8537 | 0.8125 | 0.3363 | 0.4757 | 0.9150 | 0.9361 |

## 4. Evaluasi Holdout (20%)

| Metrik | Model A | Model B |
|---|---|---|
| Best Weight Cat | 0.9000 | 0.1000 |
| Best Weight Gauss | 0.1000 | 0.9000 |
| CV Accuracy | 0.8310 | 0.9927 |
| CV Precision Tepat Waktu | 0.6621 | 0.9822 |
| CV Recall Tepat Waktu | 0.2930 | 0.9810 |
| CV F1 Tepat Waktu | 0.4063 | 0.9816 |
| CV F1 Terlambat | 0.9015 | 0.9955 |
| Holdout Accuracy | 0.8396 | 0.9930 |
| Holdout Precision Tepat Waktu | 0.7042 | 0.9791 |
| Holdout Recall Tepat Waktu | 0.3231 | 0.9855 |
| Holdout F1 Tepat Waktu | 0.4430 | 0.9823 |
| Holdout F1 Terlambat | 0.9063 | 0.9956 |
| Holdout ROC-AUC | 0.8369 | 0.9978 |

### Confusion Matrix Holdout - Model A (Utama)

| Aktual | Pred Tepat Waktu | Pred Terlambat | Total |
|---|---|---|---|
| Aktual Tepat Waktu | 200 | 419 | 619 |
| Aktual Terlambat | 84 | 2432 | 2516 |

### Confusion Matrix Holdout - Model B (Pembanding)

| Aktual | Pred Tepat Waktu | Pred Terlambat | Total |
|---|---|---|---|
| Aktual Tepat Waktu | 610 | 9 | 619 |
| Aktual Terlambat | 13 | 2503 | 2516 |

## 5. Prediksi Inference final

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
| Tepat Waktu | 4954 | 39.32 |
| Terlambat | 7646 | 60.68 |
|  | 12600 | 100.00 |

### Prediksi per Angkatan - Model B (Pembanding)

| angkatan | total | tepat_waktu | terlambat | rata_prob_terlambat | persen_terlambat |
|---|---|---|---|---|---|
| 2022 | 4208 | 757 | 3451 | 0.80 | 82.01 |
| 2023 | 4046 | 771 | 3275 | 0.77 | 80.94 |
| 2024 | 4346 | 3426 | 920 | 0.42 | 21.17 |
| TOTAL | 12600 | 4954 | 7646 | 0.66 | 60.68 |

## 6. Evaluasi 99 Lulus 2022

### Model A (Utama)

- Akurasi: **0.5051**
- Prediksi Tepat Waktu: 50; Terlambat: 49.
- Confusion matrix: [[50, 49], [0, 0]].

### Model B (Pembanding)

- Akurasi: **0.9091**
- Prediksi Tepat Waktu: 90; Terlambat: 9.
- Confusion matrix: [[90, 9], [0, 0]].

## 7. Catatan dan Diagnostik Fitur

| Fitur | Rata-rata Tepat Waktu | Rata-rata Terlambat | Korelasi dengan label | Min | Max |
|---|---|---|---|---|---|
| total_sks | 146.5383 | 146.5955 | 0.0042 | 37.0000 | 183.0000 |
| jumlah_mk | 57.5082 | 57.1645 | -0.0367 | 14.0000 | 75.0000 |
| selisih_sks | 2.7578 | 2.9339 | 0.0088 | -104.0000 | 39.0000 |
| kecepatan_sks_per_semester | 18.3633 | 14.8355 | -0.6340 | 4.1100 | 36.2500 |
| ipk | 3.4086 | 2.9481 | -0.4196 | 0.6600 | 3.9900 |
| ip | 3.3907 | 2.9516 | -0.4183 | 0.0000 | 4.0000 |

- Pada dataset final, `kecepatan_sks_per_semester` dihitung dari `total_sks / semester` (median denominator = 9.00); korelasinya dengan label -0.6340. Model B diuji ulang dengan nilai fitur yang sudah dikoreksi.
- `selisih_sks` memiliki outlier (min -104) dan korelasi sangat rendah; fitur ini tidak memberi sinyal kuat.
- Fitur `ipk` dan `ip` lebih informatif, tetapi bukan fitur Model A/B yang diminta.
- Perbandingan performa Model A dan Model B pada data final ada pada bagian 4.
- **Peringatan leakage Model B:** label ditentukan oleh `semester` (Tepat Waktu <= 8; Terlambat >= 9). Fitur `kecepatan_sks_per_semester` dan `selisih_sks` hampir dapat merekonstruksi `semester` karena `kecepatan = total_sks / semester` dan `total_sks` berkorelasi langsung dengan `selisih_sks`; akibatnya performa Model B yang sangat tinggi bukan bukti generalisasi. Gunakan Model A sebagai model utama.
- Inference 2023/2024 dan sebagian 2022 tidak memiliki label aktual; tabel per angkatan berisi hasil prediksi model, bukan akurasi.
- Evaluasi aktual hanya tersedia untuk 99 Lulus 2022; seluruh label aktualnya Tepat Waktu, sehingga metrik kelas Terlambat pada subset ini tidak informatif.

## 8. Output

- `models/final/model_a_utama.joblib`, `models/final/model_b_pembanding.joblib`.
- `results/model_final/grid_search_model_a_utama.csv`, `grid_search_model_b_pembanding.csv`.
- `results/model_final/inference_final_predictions_model_a_utama.xlsx`, `inference_final_predictions_model_b_pembanding.xlsx`, `inference_final_predictions_model_a_vs_b.xlsx`.
- `results/model_final/prediksi_per_angkatan_model_a_utama.csv`, `prediksi_per_angkatan_model_b_pembanding.csv`.
- `results/model_final/experiment_summary.json`, `perbandingan_model_final.csv`.