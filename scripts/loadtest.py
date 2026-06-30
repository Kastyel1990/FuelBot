"""Нагрузочный тест атомарности захвата окон.

Симулирует ШТОРМ: N пользователей одновременно хватают M окон по тем же
Lua-скриптам, что и боевой код. Проверяет:
  * выдано ровно min(N, M) талонов (нет переподписки);
  * один пользователь не получает больше одного окна;
  * двойной выдачи одного окна не происходит.

Запуск (нужен доступный Redis):
    REDIS_HOST=localhost python -m scripts.loadtest --users 3000 --windows 100

Можно прогнать без реального Redis на fakeredis:
    python -m scripts.loadtest --fake --users 3000 --windows 100
"""
from __future__ import annotations

import argparse
import asyncio
import random
import sys
import time

# На Windows консоль может быть в cp1251 — принудительно UTF-8 для эмодзи.
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# Те же скрипты, что и в проде.
from app.cache.scripts import Scripts


async def _build_redis(fake: bool):
    if fake:
        import fakeredis.aioredis as fakeredis

        return fakeredis.FakeRedis(decode_responses=True)
    from app.cache.redis import redis

    return redis


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--users", type=int, default=3000)
    ap.add_argument("--windows", type=int, default=100)
    ap.add_argument("--fake", action="store_true", help="использовать fakeredis")
    args = ap.parse_args()

    redis = await _build_redis(args.fake)
    scripts = Scripts(redis)

    free_key = "lt:free"
    holders_key = "lt:holders"
    await redis.delete(free_key, holders_key)
    window_ids = list(range(1, args.windows + 1))
    await redis.sadd(free_key, *window_ids)

    results: dict[str, int] = {"OK": 0, "ALREADY": 0, "TAKEN": 0, "SOLDOUT": 0}
    claimed_by_window: dict[int, int] = {}
    claimed_by_user: dict[int, int] = {}
    lock = asyncio.Lock()

    async def one_user(uid: int) -> None:
        # Каждый «пользователь» бьёт по случайному окну (как толпа по кнопкам).
        target = random.choice(window_ids)
        res = await scripts.claim_window(
            keys=[free_key, holders_key], args=[uid, target]
        )
        async with lock:
            results[res if res in results else "TAKEN"] = (
                results.get(res, 0) + 1
            )
            if res == "OK":
                # Двойной захват окна?
                assert target not in claimed_by_window, f"DOUBLE BOOK window {target}!"
                claimed_by_window[target] = uid
                claimed_by_user[uid] = claimed_by_user.get(uid, 0) + 1

    t0 = time.perf_counter()
    # Запускаем всех «одновременно».
    await asyncio.gather(*(one_user(uid) for uid in range(1, args.users + 1)))
    dt = time.perf_counter() - t0

    ok = results["OK"]
    expected = min(args.users, args.windows)
    over = [u for u, c in claimed_by_user.items() if c > 1]

    print("=" * 50)
    print(f"Пользователей:        {args.users}")
    print(f"Окон (мест):          {args.windows}")
    print(f"Выдано талонов (OK):  {ok}")
    print(f"Ожидалось:            {expected}")
    print(f"Распределение:        {results}")
    print(f"Двойной талон у юзера:{len(over)}")
    print(f"Время:                {dt*1000:.0f} ms ({args.users/dt:.0f} claim/s)")
    print("=" * 50)

    assert ok == expected, f"ПЕРЕПОДПИСКА/НЕДОДАЧА: {ok} != {expected}"
    assert not over, f"У {len(over)} пользователей больше одного талона!"
    assert len(claimed_by_window) == ok, "Несовпадение окон и талонов!"
    print("✅ УСПЕХ: переподписки нет, дублей нет.")

    await redis.delete(free_key, holders_key)
    if args.fake:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
