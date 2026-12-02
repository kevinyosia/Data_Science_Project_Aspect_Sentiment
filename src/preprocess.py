import json
import logging
import os
import re
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import create_engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

BASE_DIR = Path(__file__).resolve().parent.parent
SLANG_PATH = BASE_DIR / "config" / "slang_dict.json"
OUTPUT_PATH = BASE_DIR / "data" / "processed" / "reviews_clean.parquet"

# Review 3 kata generik tanpa informasi aspek spesifik
GENERIC_NOISE = {
    "game bagus banget",
    "game sangat bagus",
    "game ini bagus",
    "game seru banget",
    "game nya bagus",
    "mantap banget game",
    "bagus banget game",
    "game paling bagus",
    "game terbaik banget",
    "sangat bagus sekali",
    "bagus sekali game",
    "keren banget game",
}


def load_slang_dict(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def get_db_engine():
    load_dotenv(BASE_DIR / ".env")
    db_user = os.getenv("DB_USER", "postgres")
    db_pass = os.getenv("DB_PASSWORD", "")
    db_host = os.getenv("DB_HOST", "localhost")
    db_port = os.getenv("DB_PORT", "5432")
    db_name = os.getenv("DB_NAME", "mlbb_reviews")
    return create_engine(
        f"postgresql+psycopg2://{db_user}:{db_pass}@{db_host}:{db_port}/{db_name}"
    )


def clean_text(text: str, slang_dict: dict) -> str:
    if not isinstance(text, str):
        return ""

    text = text.lower()
    # Hapus URL
    text = re.sub(r"http\S+|www\S+", " ", text)
    # Hapus karakter selain huruf, angka, dan spasi
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    # Reduksi huruf berulang >= 3 kali (misal: "laaaag" -> "lag", "mm"/"cc" tetap utuh)
    text = re.sub(r"(.)\1{2,}", r"\1", text)
    # Rapikan spasi ganda
    text = re.sub(r"\s+", " ", text).strip()

    # Normalisasi slang per kata
    tokens = [slang_dict.get(word, word) for word in text.split()]
    normalized = " ".join(tokens)

    # Normalisasi frasa umum yang sering terpisah
    normalized = re.sub(r"\bmatch making\b", "matchmaking", normalized)
    normalized = re.sub(r"\bdark sistem\b", "dark system", normalized)
    normalized = re.sub(r"\bpatah patah\b", "lag", normalized)

    return re.sub(r"\s+", " ", normalized).strip()


def run_preprocessing():
    logging.info("Memuat kamus slang dan menarik data dari PostgreSQL...")
    slang_dict = load_slang_dict(SLANG_PATH)
    engine = get_db_engine()

    df = pd.read_sql("SELECT * FROM reviews;", engine)
    initial_count = len(df)
    logging.info(f"Total data mentah: {initial_count:,} baris")

    # Pastikan unik per review_id
    df = df.drop_duplicates(subset=["review_id"]).copy()
    df["reviewed_at"] = pd.to_datetime(df["reviewed_at"])

    # Cleaning & normalisasi
    df["content_clean"] = df["content"].apply(lambda x: clean_text(x, slang_dict))
    df["word_count_clean"] = df["content_clean"].apply(lambda x: len(x.split()))

    # Filter 1: Buang review < 3 kata
    df_filtered = df[df["word_count_clean"] >= 3].copy()
    after_short_filter = len(df_filtered)
    logging.info(
        f"Setelah filter < 3 kata: {after_short_filter:,} baris "
        f"(dibuang {initial_count - after_short_filter:,})"
    )

    # Filter 2: Buang review generik tanpa aspek
    df_filtered = df_filtered[~df_filtered["content_clean"].isin(GENERIC_NOISE)].copy()
    final_count = len(df_filtered)
    logging.info(
        f"Setelah filter noise generik: {final_count:,} baris "
        f"(dibuang {after_short_filter - final_count:,})"
    )

    # Simpan ke Parquet
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    df_filtered.to_parquet(OUTPUT_PATH, index=False)
    logging.info(f"Data bersih berhasil disimpan ke: {OUTPUT_PATH}")

    # Tampilkan 5 sampel perbandingan sebelum vs sesudah
    print("\n=== SAMPEL PERBANDINGAN (RAW vs CLEAN) ===")
    sample = df_filtered[["content", "content_clean"]].head(5)
    for idx, row in sample.iterrows():
        print(f"[{idx}] RAW  : {row['content'][:120]}")
        print(f"    CLEAN: {row['content_clean'][:120]}\n")


if __name__ == "__main__":
    run_preprocessing()