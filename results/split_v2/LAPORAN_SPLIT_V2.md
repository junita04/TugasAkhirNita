# Laporan Split V2

Sumber: `Data/khs_join_full(1).xlsx`
Tabel baru: `iceberg.feature_store.training_v2`, `iceberg.feature_store.inference_v2`
Tabel lama tidak diubah: `training_dataset` 15.505, `inference_dataset` 12.338.

## 1. Penyebab utama selisih

Perbandingan angka:

| Sumber | Training | Inference | Total |
|---|---:|---:|---:|
| File/tabel lama | 15.505 | 12.338 | 27.843 |
| Excel/join | 15.772 | 12.501 | 28.273 |
| Selisih | +267 | +163 | +430 |

Rincian:

- **Training +267** = 168 baris berlabel angkatan 2012-2021 yang `ip`-nya NULL di Gold + 99 Lulus angkatan 2022. Dari 99 Lulus 2022 tersebut, 94 sebelumnya masuk inference lama dan 5 tidak ada di kedua tabel lama.
- **Inference +163** = 257 AKTIF angkatan 2022-2024 yang `ip`-nya NULL di Gold, dikurangi 94 Lulus 2022 yang dipindahkan ke training.
- **Total +430** = 173 baris berlabel (168 angkatan 2012-2021 + 5 Lulus 2022) + 257 AKTIF 2022-2024. Semuanya memiliki `ip` NULL di Gold tetapi terisi di Excel.
- Tabel lama hanya memuat 27.843 baris KHS mentah. Excel memuat 28.273 baris dengan fitur lengkap. Selisih 4.430 baris adalah mahasiswa non-AKTIF/non-LULUS tanpa KHS/fitur.

Bukti NIM:

- 168 baris training 2012-2021: `MHS000147`, `MHS000734`, `MHS000875`, `MHS000925`, `MHS001006`, ...
- 99 Lulus 2022 di training: `MHS015404`, `MHS015429`, `MHS015492`, ... (94 dari inference lama); 5 yang tidak ada di tabel lama: `MHS021437`, `MHS021460`, `MHS021501`, `MHS021520`, `MHS021525`.
- 257 AKTIF baru di inference: `MHS000042`, `MHS000121`, `MHS000182`, `MHS000645`, `MHS000965`, ...
- 94 Lulus 2022 yang dikeluarkan dari inference: `MHS015404`, `MHS015429`, `MHS015492`, ...
- 4.430 baris dikecualikan: `MHS028274` dan seterusnya; semuanya `ip` NULL.

Tidak ditemukan duplikat NIM, join one-to-many, null key, atau perbedaan format ID. Grain tetap satu baris per mahasiswa.

## 2. Aturan final

- `training_v2`: status AKTIF atau LULUS, `label` tidak kosong, seluruh fitur tidak NULL. Hasil 15.772 baris (AKTIF 2.444 + LULUS 13.328).
- `inference_v2`: angkatan 2022-2024, `label` kosong, seluruh fitur tidak NULL. Hasil 12.501 baris, seluruhnya AKTIF.
- Baris non-AKTIF/non-LULUS tanpa fitur (4.430) tidak dimasukkan.
- Deduplikasi memakai `id_mahasiswa`; tidak ada baris yang dibuang karena duplikat.
- Label diambil dari kolom `label` Excel, bukan dari string `status_kelulusan`.
- Fitur mengikuti Excel (`ip`, `ipk`, `total_sks`, `jumlah_mk`, `sks_seharusnya`, `selisih_sks`, `semester` untuk `kecepatan_sks_per_semester`, `ipk_kategori`, `jk_enc`).

Rekonsiliasi:

```text
15.772 training + 12.501 inference + 4.430 dikecualikan = 32.703
```

Dikecualikan per status:

| Status | Jumlah |
|---|---:|
| Mengundurkan diri | 2.567 |
| Dikeluarkan | 1.795 |
| Lainnya | 41 |
| Wafat | 27 |
| **Total** | **4.430** |

Dikecualikan per angkatan: 3.207 (2012-2021) + 1.223 (2022-2024).

## 3. Perbandingan lama vs baru

| Tabel | Lama | Baru | Selisih |
|---|---:|---:|---:|
| Training | 15.505 | 15.772 | +267 |
| Inference | 12.338 | 12.501 | +163 |
| Total | 27.843 | 28.273 | +430 |

Perubahan himpunan NIM:

| Kategori | Jumlah |
|---|---:|
| NIM baru di training_v2, tidak ada di training lama | 267 |
| NIM training lama yang hilang dari training_v2 | 0 |
| NIM baru di inference_v2, tidak ada di inference lama | 257 |
| NIM inference lama yang hilang dari inference_v2 | 94 |
| NIM inference lama yang sekarang masuk training_v2 | 94 |

## 4. Validasi

- `training_v2`: 15.772 baris, 15.772 NIM unik, 0 duplikat, 0 label NULL.
- Distribusi label training: 0 = 3.192; 1 = 12.580.
- Status training: AKTIF 2.444; LULUS 13.328. Tidak ada status lain.
- `inference_v2`: 12.501 baris, 12.501 NIM unik, 0 duplikat, 0 label tidak NULL.
- Angkatan inference: 2022 = 4.109; 2023 = 4.046; 2024 = 4.346. Tidak ada di luar 2022-2024.
- Status inference: AKTIF 12.501. Tidak ada status lain.
- Irisan NIM training vs inference: 0.
- Fitur NULL di training: 0 baris. Fitur NULL di inference: 0 baris.
- Label training sama dengan label Gold: 0 mismatch.
- Skema 12 kolom training dan 11 kolom inference sama dengan tabel lama; nama `ipk_kategori` tetap huruf kecil.

Catatan kompatibilitas fitur:

- `training_v2` dan `inference_v2` memakai nilai fitur Excel sesuai arahan. Untuk NIM yang juga ada di tabel lama, sejumlah nilai fitur berbeda dari tabel lama: training 2.549 baris berbeda pada `selisih_sks`, 46 pada `total_sks`, 43 pada `jumlah_mk`, 46 pada `kecepatan`; inference 12.244 baris berbeda pada `kecepatan` dan 8.259 pada `sks_seharusnya`/`selisih_sks`.
- Contoh: `MHS000015` (training) memiliki `total_sks=148`, `sks_seharusnya=144`; Excel `selisih_sks=-39`, sedangkan Gold/old `selisih_sks=4`. `MHS000006` (inference) memiliki `sks_seharusnya=0` dan `selisih_sks=0` di Excel, sedangkan Gold `sks_seharusnya=135` dan `selisih_sks=-31`.
- Ada 2 baris anomali `sks_seharusnya=0`: `MHS000007` (training) dan `MHS000006` (inference). Keduanya tetap disertakan karena Excel dijadikan acuan dan nilainya non-NULL; sebaiknya dibersihkan sebelum pelatihan.
- Karena fitur inference_v2 berbeda dari fitur inference lama, model lama sebaiknya tidak langsung dipakai pada `inference_v2`. Opsi: latih ulang model pada `training_v2`, atau buat varian fitur yang diselaraskan dengan definisi Gold lama.

## 5. File dan tabel yang dibuat

Tabel Iceberg:

- `iceberg.feature_store.training_v2` (15.772 baris)
- `iceberg.feature_store.inference_v2` (12.501 baris)

File:

- `scripts/create_split_v2.py` — skrip pembentuk dan validator split v2.
- `results/split_v2/split_v2_report.json` — ringkasan angka validasi.
- `results/split_v2/split_v2_evidence.json` — contoh NIM per kategori.
- `results/split_v2/baru_di_training_vs_lama.csv` — 267 NIM baru di training.
- `results/split_v2/baru_di_inference_vs_lama.csv` — 257 NIM baru di inference.
- `results/split_v2/lama_di_inference_tidak_di_v2.csv` — 94 Lulus 2022 yang keluar dari inference.
- `results/split_v2/dikecualikan.csv` — 4.430 baris yang dikecualikan.
- `Data/data fix/training_v2.xlsx` — 15.772 baris, 12 kolom, dari tabel `training_v2`.
- `Data/data fix/inference_v2.xlsx` — 12.501 baris, 11 kolom, dari tabel `inference_v2`.

Tabel lama tidak diubah. File lama tidak ditimpa. File uji sementara `scripts/_tmp_spark_s3_test.py` sudah dihapus.
