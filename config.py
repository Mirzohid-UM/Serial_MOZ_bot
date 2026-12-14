"""Sozlamalar muhitdan (yoki .env dan) olinadi. Qiymatlar logga chiqarilmaydi."""

from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv(override=False)


def _int_set(name: str) -> set[int]:
    raw = os.getenv(name, "").strip()
    try:
        return {int(x.strip()) for x in raw.split(",") if x.strip()}
    except ValueError as exc:
        raise RuntimeError(
            f"{name} noto'g'ri: raqamlarni vergul bilan ajrating."
        ) from exc


BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

# Faqat import skripti uchun (Kino MOZ bazasi, faqat o'qiladi)
KINO_DATABASE_URL = os.getenv("KINO_DATABASE_URL", "").strip()

# Kodga yozilgan "default" admin yo'q: faqat muhitdan.
ADMIN_IDS = _int_set("ADMIN_IDS")

# Faqat shu kanallardagi postlar qism sifatida saqlanadi.
CHANNEL_IDS = _int_set("CHANNEL_IDS")
