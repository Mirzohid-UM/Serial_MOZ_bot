"""Kino MOZ bazasidagi seriallarni (movies.kind = 'series') serial bazasiga ko'chirish.

Manba (KINO_DATABASE_URL) faqat o'qiladi: ulanish read-only rejimda ochiladi.
Maqsad (DATABASE_URL) - serial bot'ning o'z bazasi.

Standart rejim - dry-run: hech narsa yozilmaydi.

    python -m scripts.import_from_kino_moz                     # dry-run
    python -m scripts.import_from_kino_moz --apply             # maqsad faqat localhost
    python -m scripts.import_from_kino_moz --apply --i-know-this-is-prod

- Kino MOZ'da avval kind ustunlari bo'lishi kerak (Kino MOZ migratsiyasi,
  keyin scripts/classify_kinds_pg.py va /kinds).
- Serial bazasida shu post (channel_id, message_id) allaqachon bo'lsa,
  tegilmaydi: kanal posti asosiy manba.
- Qismni yuborish uchun serial bot o'sha kanalda (Kino MOZ kanali) a'zo
  yoki admin bo'lishi kerak: copy_message o'sha kanaldan oladi.
"""

from __future__ import annotations

KIND_COLUMNS = ("kind", "season", "episode")


def _host_key(dsn: str) -> tuple:
    from urllib.parse import urlsplit

    p = urlsplit(dsn.replace("postgres://", "postgresql://", 1))
    return ((p.hostname or "").lower(), p.port or 5432, (p.path or "").lstrip("/"))


def build_episode(row: dict, aliases: list[str]):
    """Kino MOZ qatoridan EpisodeInfo. Kino aniqlagan fasl/qism ustun turadi."""
    from dataclasses import replace

    from db.utils import normalize
    from service.episodes import DEFAULT_SEASON, parse_episode_post, series_name

    info = parse_episode_post(row["title"])
    if info is None:
        return None

    season = row["season"] if row["season"] is not None else info.season
    episode = row["episode"] if row["episode"] is not None else info.episode

    extra, seen = list(info.aliases), {info.name_norm, *map(normalize, info.aliases)}
    for a in aliases:
        name, _ = series_name(a)
        key = normalize(name)
        if key and key not in seen:
            seen.add(key)
            extra.append(name)

    return replace(info, season=season or DEFAULT_SEASON, episode=episode, aliases=extra)


def main() -> None:
    import argparse
    import asyncio
    import collections
    import os
    from urllib.parse import urlsplit

    parser = argparse.ArgumentParser(
        description="Kino MOZ seriallarini (kind='series') serial bazasiga ko'chirish"
    )
    parser.add_argument("--apply", action="store_true",
                        help="serial bazasiga yozish (aks holda dry-run)")
    parser.add_argument("--i-know-this-is-prod", action="store_true",
                        help="localhost bo'lmagan serial bazasiga --apply bilan yozishga ruxsat")
    parser.add_argument("--examples", type=int, default=15)
    args = parser.parse_args()

    import asyncpg
    from dotenv import load_dotenv

    load_dotenv(override=False)

    src = os.getenv("KINO_DATABASE_URL", "").strip()
    dst = os.getenv("DATABASE_URL", "").strip()
    if not src:
        raise SystemExit("KINO_DATABASE_URL berilmagan.")
    if args.apply and not dst:
        raise SystemExit("DATABASE_URL (serial bazasi) berilmagan.")
    if dst and _host_key(src) == _host_key(dst):
        raise SystemExit("Rad etildi: KINO_DATABASE_URL va DATABASE_URL bir xil baza.")

    src_host = urlsplit(src).hostname or "(unix socket)"
    dst_host = (urlsplit(dst).hostname or "(unix socket)") if dst else "-"
    dst_local = bool(dst) and (urlsplit(dst).hostname or "") in ("", "localhost", "127.0.0.1", "::1")

    print(f"Manba (Kino MOZ, read-only): host={src_host}")
    print(f"Maqsad (serial bazasi): host={dst_host} local={dst_local}")
    print(f"Rejim: {'APPLY' if args.apply else 'DRY-RUN'}")

    if args.apply and not dst_local and not args.i_know_this_is_prod:
        raise SystemExit(
            "Rad etildi: DATABASE_URL localhost emas. Haqiqiy bazaga yozish uchun "
            "--i-know-this-is-prod ni ham qo'shing."
        )

    async def read_source():
        conn = await asyncpg.connect(dsn=src, command_timeout=120)
        try:
            await conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
            have = {
                r["column_name"] for r in await conn.fetch(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = 'movies'"
                )
            }
            if not all(c in have for c in KIND_COLUMNS):
                raise SystemExit(
                    "Kino MOZ bazasida movies.kind ustunlari yo'q: avval Kino MOZ "
                    "migratsiyasi va scripts/classify_kinds_pg.py kerak."
                )
            rows = [dict(r) for r in await conn.fetch(
                """
                SELECT id, channel_id, message_id,
                       COALESCE(title_raw, title) AS title, season, episode
                FROM movies
                WHERE kind = 'series'
                ORDER BY channel_id, message_id
                """
            )]
            aliases = collections.defaultdict(list)
            for r in await conn.fetch(
                """
                SELECT a.channel_id, a.message_id, a.alias_raw
                FROM movie_aliases a
                JOIN movies m ON m.channel_id = a.channel_id
                             AND m.message_id = a.message_id
                WHERE m.kind = 'series'
                ORDER BY a.id
                """
            ):
                aliases[(r["channel_id"], r["message_id"])].append(r["alias_raw"])
            return rows, aliases
        finally:
            await conn.close()

    async def existing_posts() -> set:
        if not dst:
            return set()
        conn = await asyncpg.connect(dsn=dst, command_timeout=60)
        try:
            await conn.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
            if not await conn.fetchval("SELECT to_regclass('public.episodes') IS NOT NULL"):
                return set()
            return {(r["channel_id"], r["message_id"]) for r in await conn.fetch(
                "SELECT channel_id, message_id FROM episodes")}
        finally:
            await conn.close()

    async def run():
        rows, aliases = await read_source()
        exists = await existing_posts()

        plan, skipped, already = [], [], 0
        for r in rows:
            key = (r["channel_id"], r["message_id"])
            if key in exists:
                already += 1
                continue
            info = build_episode(r, aliases.get(key, []))
            if info is None:
                skipped.append(r)
            else:
                plan.append((r, info))

        by_series = collections.Counter(info.name_norm for _, info in plan)
        print(f"\nKino MOZ seriallari: {len(rows)} ta qator")
        print(f"Serial bazasida allaqachon bor: {already}")
        print(f"Nomi aniqlanmadi (o'tkazildi): {len(skipped)}")
        print(f"Ko'chiriladi: {len(plan)} ta qism, {len(by_series)} ta serial")
        for r, info in plan[: args.examples]:
            print(f"  ch={r['channel_id']} msg={r['message_id']}: {r['title']!r} -> "
                  f"{info.name!r} s={info.season} e={info.episode}")
        for r in skipped[: args.examples]:
            print(f"  o'tkazildi: id={r['id']} {r['title']!r}")

        if not args.apply:
            print("\nDRY-RUN: hech narsa yozilmadi. Yozish uchun --apply.")
            return

        import db.core as core
        from db.migrations import init_db
        from db.series import upsert_episode

        await core.init_pool(dsn=dst, min_size=1, max_size=2)
        try:
            await init_db()
            async with core.get_pool().acquire() as conn:
                async with conn.transaction():
                    for r, info in plan:
                        await upsert_episode(info, channel_id=r["channel_id"],
                                             message_id=r["message_id"],
                                             source="kino_import", conn=conn)
        finally:
            await core.close_pool()
        print(f"\nAPPLY: {len(plan)} ta qism yozildi.")

    asyncio.run(run())


if __name__ == "__main__":
    main()
