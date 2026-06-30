"""JSON API для Telegram Mini App. Переиспользует те же сервисы, что и бот."""
from __future__ import annotations

import asyncio
import logging
from datetime import date as date_cls
from datetime import time as time_cls
from functools import wraps

from aiohttp import web

from app.cache.locks import user_lock
from app.cache.redis import redis
from app.config import settings
from app.db import repo
from app.db.engine import session_factory
from app.services import booking as booking_svc
from app.services import broadcast as broadcast_svc
from app.services import flags
from app.services import rounds as rounds_svc
from app.services import stats as stats_svc
from app.services.booking import ClaimResult
from app.services.resolve import resolve_user
from app.utils.plate import is_valid_plate, normalize_plate
from app.utils.timezone import now, today

log = logging.getLogger("webapp.api")


# ---------- Инфраструктура ----------

def _init_data(request: web.Request) -> str:
    return request.headers.get("X-Init-Data", "")


def authed(admin_only: bool = False):
    """Декоратор: валидирует initData, открывает сессию, кладёт user/is_admin/bot."""
    from app.webapp.auth import validate_init_data

    def deco(handler):
        @wraps(handler)
        async def wrapper(request: web.Request):
            data = validate_init_data(_init_data(request))
            if not data:
                return web.json_response({"error": "unauthorized"}, status=401)
            tg = data["user"]
            async with session_factory() as session:
                user = await repo.get_or_create_user(
                    session, tg["id"], tg.get("username"), tg.get("first_name")
                )
                is_admin = await repo.is_admin(session, tg["id"])
                if user.is_banned and not is_admin:
                    await session.commit()
                    return web.json_response({"error": "banned"}, status=403)
                if admin_only and not is_admin:
                    await session.commit()
                    return web.json_response({"error": "forbidden"}, status=403)
                request["session"] = session
                request["user"] = user
                request["is_admin"] = is_admin
                request["bot"] = request.app["bot"]
                try:
                    resp = await handler(request)
                    await session.commit()
                    return resp
                except web.HTTPException:
                    raise
                except Exception:
                    await session.rollback()
                    log.exception("API error in %s", handler.__name__)
                    return web.json_response({"error": "server"}, status=500)

        return wrapper

    return deco


async def _body(request: web.Request) -> dict:
    try:
        return await request.json()
    except Exception:
        return {}


# ---------- Сериализаторы ----------

async def serialize_talon(session, talon) -> dict | None:
    if talon is None:
        return None
    rnd = await repo.get_round(session, talon.round_id)
    station = await repo.get_station(session, rnd.station_id) if rnd else None
    fuel = None
    if rnd and rnd.fuel_type_id:
        ft = await repo.get_fuel_type(session, rnd.fuel_type_id)
        fuel = ft.name if ft else None
    return {
        "code": talon.code,
        "active_from": talon.active_from.isoformat(),
        "station": station.name if station else "—",
        "address": station.address if station else None,
        "fuel": fuel,
        "brand": talon.car_brand,
        "plate": talon.car_plate,
        "price": rnd.price if rnd else None,
        "canisters": rnd.canisters_allowed if rnd else False,
        "status": talon.status.value,
    }


async def serialize_me(session, user, is_admin) -> dict:
    city = await repo.get_city(session, user.city_id) if user.city_id else None
    talon = await repo.get_active_talon(session, user.telegram_id)
    block = await booking_svc.booking_block(session, user.telegram_id)
    return {
        "registered": user.is_registered,
        "is_admin": is_admin,
        "booking_enabled": await flags.booking_enabled(session),
        "city": {"id": city.id, "name": city.name} if city else None,
        "car": (
            {"brand": user.car_brand, "plate": user.car_plate}
            if user.car_plate
            else None
        ),
        "talon": await serialize_talon(session, talon),
        "block": (
            {"kind": block[0], "until": block[1].isoformat()} if block else None
        ),
    }


# ========== USER API ==========

@authed()
async def api_me(request):
    return web.json_response(
        await serialize_me(request["session"], request["user"], request["is_admin"])
    )


@authed()
async def api_cities(request):
    cities = await repo.list_cities(request["session"])
    return web.json_response([{"id": c.id, "name": c.name} for c in cities])


@authed()
async def api_register(request):
    session = request["session"]
    user = request["user"]
    data = await _body(request)
    brand = (data.get("brand") or "").strip()[:80]
    plate = normalize_plate(data.get("plate") or "")
    city_id = data.get("city_id")

    if not brand:
        return web.json_response({"error": "bad_brand"}, status=400)
    if not is_valid_plate(plate):
        return web.json_response({"error": "bad_plate"}, status=400)
    city = await repo.get_city(session, int(city_id)) if city_id else None
    if city is None:
        return web.json_response({"error": "bad_city"}, status=400)

    if user.privacy_accepted_at is None:
        user.privacy_accepted_at = now()
    # Город фиксируется навсегда.
    if user.city_id is None:
        user.city_id = city.id
    user.car_brand = brand
    user.car_plate = plate
    await session.flush()
    return web.json_response(await serialize_me(session, user, request["is_admin"]))


async def _station_status(session, station) -> dict:
    if station.is_paused:
        return {"free": 0, "has": False, "label": "Временно не работает"}
    rounds = await repo.get_open_rounds_for_station(session, station.id, today())
    if not rounds:
        return {"free": 0, "has": False, "label": "Записи нет"}
    free = 0
    for r in rounds:
        free += await repo.count_free_windows(session, r.id)
    return {
        "free": free,
        "has": free > 0,
        "label": f"Свободно мест: {free}" if free else "Мест нет",
    }


@authed()
async def api_stations(request):
    session = request["session"]
    user = request["user"]
    if not user.is_registered or user.city_id is None:
        return web.json_response({"error": "not_registered"}, status=400)
    if not await flags.booking_enabled(session):
        return web.json_response({"error": "booking_disabled", "stations": []})
    block = await booking_svc.booking_block(session, user.telegram_id)
    if block is not None:
        return web.json_response(
            {"error": "blocked", "block": {"kind": block[0], "until": block[1].isoformat()}}
        )
    stations = await repo.list_stations(session, user.city_id)
    out = []
    for st in stations:
        status = await _station_status(session, st)
        out.append(
            {
                "id": st.id,
                "name": st.name,
                "paused": st.is_paused,
                **status,
            }
        )
    return web.json_response({"stations": out})


@authed()
async def api_station_rounds(request):
    session = request["session"]
    user = request["user"]
    station_id = int(request.match_info["sid"])
    station = await repo.get_station(session, station_id)
    if station is None or station.city_id != user.city_id:
        return web.json_response({"error": "not_found"}, status=404)
    if station.is_paused:
        return web.json_response({"error": "paused"}, status=409)
    rounds = await repo.get_open_rounds_for_station(session, station.id, today())
    multi_date = len({r.date for r in rounds}) > 1
    out = []
    for r in rounds:
        fuel = None
        if r.fuel_type_id:
            ft = await repo.get_fuel_type(session, r.fuel_type_id)
            fuel = {"id": ft.id, "name": ft.name} if ft else None
        free = await repo.count_free_windows(session, r.id)
        label_parts = []
        if multi_date:
            label_parts.append(r.date.strftime("%d.%m"))
        if fuel:
            label_parts.append(fuel["name"])
        out.append(
            {
                "id": r.id,
                "date": r.date.isoformat(),
                "fuel": fuel,
                "free": free,
                "label": " · ".join(label_parts) or "Записаться",
            }
        )
    return web.json_response({"station": station.name, "rounds": out})


@authed()
async def api_round_windows(request):
    session = request["session"]
    rid = int(request.match_info["rid"])
    rnd = await repo.get_round(session, rid)
    if rnd is None:
        return web.json_response({"error": "not_found"}, status=404)
    windows = [
        {"id": w.id, "time": w.start_at.strftime("%H:%M")}
        for w in await repo.free_windows(session, rid)
        if w.start_at > now()
    ][:60]
    fuel = None
    if rnd.fuel_type_id:
        ft = await repo.get_fuel_type(session, rnd.fuel_type_id)
        fuel = ft.name if ft else None
    return web.json_response(
        {"date": rnd.date.isoformat(), "fuel": fuel, "windows": windows}
    )


@authed()
async def api_claim(request):
    session = request["session"]
    user = request["user"]
    rid = int(request.match_info["rid"])
    data = await _body(request)
    window_id = data.get("window_id")
    if window_id is None:
        return web.json_response({"error": "bad_request"}, status=400)

    rnd = await repo.get_round(session, rid)
    if rnd is None:
        return web.json_response({"result": ClaimResult.not_found.value})
    if not user.is_registered:
        return web.json_response({"error": "not_registered"}, status=400)

    async with user_lock(redis, user.telegram_id) as acquired:
        if not acquired:
            return web.json_response({"result": "processing"})
        result, talon = await booking_svc.claim_window(
            redis, session, user, rnd, int(window_id)
        )

    payload = {"result": result.value}
    if result == ClaimResult.ok:
        payload["talon"] = await serialize_talon(session, talon)
    return web.json_response(payload)


@authed()
async def api_talon(request):
    session = request["session"]
    talon = await repo.get_active_talon(session, request["user"].telegram_id)
    return web.json_response({"talon": await serialize_talon(session, talon)})


@authed()
async def api_talon_cancel(request):
    session = request["session"]
    user = request["user"]
    talon = await repo.get_active_talon(session, user.telegram_id)
    if talon is None:
        return web.json_response({"result": "none"})
    res = await booking_svc.cancel_talon(
        redis, session, talon, settings.safe_cancel_hours
    )
    return web.json_response({"result": res})


# ========== ADMIN API ==========

def _parse_time(s: str) -> time_cls:
    h, m = str(s).strip().split(":")
    return time_cls(int(h), int(m))


async def serialize_round(session, rnd) -> dict:
    station = await repo.get_station(session, rnd.station_id)
    fuel = None
    if rnd.fuel_type_id:
        ft = await repo.get_fuel_type(session, rnd.fuel_type_id)
        fuel = ft.name if ft else None
    issued = await repo.count_issued_in_round(session, rnd.id)
    free = await repo.count_free_windows(session, rnd.id)
    return {
        "id": rnd.id,
        "station": station.name if station else "?",
        "station_id": rnd.station_id,
        "date": rnd.date.isoformat(),
        "fuel": fuel,
        "status": rnd.status.value,
        "places_total": rnd.places_total,
        "issued": issued,
        "free": free,
        "price": rnd.price,
        "work": f"{rnd.work_start.strftime('%H:%M')}–{rnd.work_end.strftime('%H:%M')}",
        "interval_min": rnd.interval_min,
    }


@authed(admin_only=True)
async def api_admin_overview(request):
    session = request["session"]
    return web.json_response(
        {
            "booking_enabled": await flags.booking_enabled(session),
            "freeze_days": await flags.get_freeze_days(session),
            "stats": await stats_svc.gather_stats(session),
        }
    )


@authed(admin_only=True)
async def api_admin_booking(request):
    session = request["session"]
    enabled = bool((await _body(request)).get("enabled"))
    await flags.set_booking_enabled(session, enabled)
    return web.json_response({"booking_enabled": enabled})


@authed(admin_only=True)
async def api_admin_freeze(request):
    session = request["session"]
    try:
        days = max(0, int((await _body(request)).get("days", 0)))
    except (TypeError, ValueError):
        return web.json_response({"error": "bad_request"}, status=400)
    await flags.set_freeze_days(session, days)
    return web.json_response({"freeze_days": days})


# ----- Города -----

@authed(admin_only=True)
async def api_admin_cities(request):
    cs = await repo.list_cities(request["session"], only_active=False)
    return web.json_response(
        [{"id": c.id, "name": c.name, "is_active": c.is_active} for c in cs]
    )


@authed(admin_only=True)
async def api_admin_city_create(request):
    name = ((await _body(request)).get("name") or "").strip()[:100]
    if not name:
        return web.json_response({"error": "bad_name"}, status=400)
    await repo.create_city(request["session"], name)
    return web.json_response({"ok": True})


@authed(admin_only=True)
async def api_admin_city_toggle(request):
    session = request["session"]
    cid = int(request.match_info["cid"])
    c = await repo.get_city(session, cid)
    if c:
        await repo.update_city(session, cid, is_active=not c.is_active)
    return web.json_response({"ok": True})


# ----- Топливо -----

@authed(admin_only=True)
async def api_admin_fuels(request):
    fs = await repo.list_fuel_types(request["session"], only_active=False)
    return web.json_response(
        [
            {"id": f.id, "name": f.name, "price": f.price, "is_active": f.is_active}
            for f in fs
        ]
    )


@authed(admin_only=True)
async def api_admin_fuel_create(request):
    data = await _body(request)
    name = (data.get("name") or "").strip()[:50]
    if not name:
        return web.json_response({"error": "bad_name"}, status=400)
    price = data.get("price")
    await repo.create_fuel_type(
        request["session"], name, int(price) if price else None
    )
    return web.json_response({"ok": True})


@authed(admin_only=True)
async def api_admin_fuel_update(request):
    session = request["session"]
    fid = int(request.match_info["fid"])
    data = await _body(request)
    fields = {}
    if "name" in data and data["name"]:
        fields["name"] = str(data["name"]).strip()[:50]
    if "price" in data:
        fields["price"] = int(data["price"]) if data["price"] else None
    if "is_active" in data:
        fields["is_active"] = bool(data["is_active"])
    if fields:
        await repo.update_fuel_type(session, fid, **fields)
    return web.json_response({"ok": True})


@authed(admin_only=True)
async def api_admin_fuel_delete(request):
    session = request["session"]
    fid = int(request.match_info["fid"])
    if await repo.fuel_in_use(session, fid):
        return web.json_response({"error": "in_use"}, status=409)
    await repo.delete_fuel_type(session, fid)
    return web.json_response({"ok": True})


# ----- АЗС -----

@authed(admin_only=True)
async def api_admin_stations(request):
    session = request["session"]
    city_id = int(request.query.get("city_id", "0"))
    stations = await repo.list_stations(session, city_id, only_active=False)
    return web.json_response(
        [
            {
                "id": s.id,
                "name": s.name,
                "address": s.address,
                "work_start": s.work_start.strftime("%H:%M"),
                "work_end": s.work_end.strftime("%H:%M"),
                "interval_min": s.interval_min,
                "is_active": s.is_active,
                "is_paused": s.is_paused,
            }
            for s in stations
        ]
    )


@authed(admin_only=True)
async def api_admin_station_create(request):
    from app.db.models import Station

    session = request["session"]
    data = await _body(request)
    if not (data.get("name") and data.get("city_id")):
        return web.json_response({"error": "bad_request"}, status=400)
    try:
        s = Station(
            city_id=int(data["city_id"]),
            name=str(data["name"]).strip()[:120],
            address=(str(data["address"]).strip()[:255] if data.get("address") else None),
            work_start=_parse_time(data.get("work_start", "08:00")),
            work_end=_parse_time(data.get("work_end", "20:00")),
            interval_min=int(data.get("interval_min", 30)),
        )
    except Exception:
        return web.json_response({"error": "bad_request"}, status=400)
    session.add(s)
    return web.json_response({"ok": True})


@authed(admin_only=True)
async def api_admin_station_update(request):
    session = request["session"]
    sid = int(request.match_info["sid"])
    data = await _body(request)
    fields = {}
    if data.get("name"):
        fields["name"] = str(data["name"]).strip()[:120]
    if "address" in data:
        fields["address"] = str(data["address"]).strip()[:255] or None
    if data.get("work_start") and data.get("work_end"):
        fields["work_start"] = _parse_time(data["work_start"])
        fields["work_end"] = _parse_time(data["work_end"])
    if data.get("interval_min"):
        fields["interval_min"] = int(data["interval_min"])
    if fields:
        await repo.update_station(session, sid, **fields)
    return web.json_response({"ok": True})


@authed(admin_only=True)
async def api_admin_station_pause(request):
    session = request["session"]
    sid = int(request.match_info["sid"])
    s = await repo.get_station(session, sid)
    if s:
        await repo.update_station(session, sid, is_paused=not s.is_paused)
    return web.json_response({"ok": True})


@authed(admin_only=True)
async def api_admin_station_active(request):
    session = request["session"]
    sid = int(request.match_info["sid"])
    s = await repo.get_station(session, sid)
    if s:
        await repo.update_station(session, sid, is_active=not s.is_active)
    return web.json_response({"ok": True})


@authed(admin_only=True)
async def api_admin_station_delete(request):
    session = request["session"]
    sid = int(request.match_info["sid"])
    for rid in await repo.station_round_ids(session, sid):
        await rounds_svc.clear_round_cache(redis, rid)
    await repo.delete_station(session, sid)
    return web.json_response({"ok": True})


# ----- Раздачи -----

@authed(admin_only=True)
async def api_admin_rounds(request):
    from datetime import timedelta

    session = request["session"]
    rnds = await repo.list_rounds(session, from_date=today() - timedelta(days=1))
    return web.json_response([await serialize_round(session, r) for r in rnds[:100]])


@authed(admin_only=True)
async def api_admin_round_create(request):
    session = request["session"]
    user = request["user"]
    data = await _body(request)
    try:
        station = await repo.get_station(session, int(data["station_id"]))
        rnd, count = await rounds_svc.create_round(
            session,
            station_id=int(data["station_id"]),
            fuel_type_id=(int(data["fuel_type_id"]) if data.get("fuel_type_id") else None),
            d=date_cls.fromisoformat(data["date"]),
            places=int(data["places"]),
            work_start=_parse_time(data["work_start"]),
            work_end=_parse_time(data["work_end"]),
            interval_min=int(data["interval_min"]),
            price=(int(data["price"]) if data.get("price") else None),
            canisters_allowed=bool(station.canisters_allowed if station else False),
            created_by=user.telegram_id,
        )
    except Exception as e:
        log.warning("round create failed: %s", e)
        return web.json_response({"error": "create_failed"}, status=400)
    if data.get("open"):
        await rounds_svc.open_round(redis, session, rnd.id)
    return web.json_response({"ok": True, "round_id": rnd.id, "windows": count})


@authed(admin_only=True)
async def api_admin_round_open(request):
    await rounds_svc.open_round(
        redis, request["session"], int(request.match_info["rid"])
    )
    return web.json_response({"ok": True})


@authed(admin_only=True)
async def api_admin_round_close(request):
    await rounds_svc.close_round(
        redis, request["session"], int(request.match_info["rid"])
    )
    return web.json_response({"ok": True})


@authed(admin_only=True)
async def api_admin_round_places(request):
    session = request["session"]
    rid = int(request.match_info["rid"])
    places = int((await _body(request)).get("places", 0))
    final, note = await rounds_svc.change_places(redis, session, rid, places)
    return web.json_response({"ok": True, "places": final, "note": note})


@authed(admin_only=True)
async def api_admin_round_delete(request):
    from sqlalchemy import delete

    from app.db.models import Round

    session = request["session"]
    rid = int(request.match_info["rid"])
    await rounds_svc.clear_round_cache(redis, rid)
    await session.execute(delete(Round).where(Round.id == rid))
    return web.json_response({"ok": True})


# ----- Рассылка / модерация / админы -----

@authed(admin_only=True)
async def api_admin_broadcast(request):
    text = ((await _body(request)).get("text") or "").strip()
    if not text:
        return web.json_response({"error": "empty"}, status=400)
    bot = request["bot"]
    admin_id = request["user"].telegram_id
    asyncio.create_task(
        broadcast_svc.run_broadcast(bot, text, settings.broadcast_rate, admin_id)
    )
    return web.json_response({"ok": True})


@authed(admin_only=True)
async def api_admin_ban(request):
    session = request["session"]
    bot = request["bot"]
    user = request["user"]
    data = await _body(request)
    target = str(data.get("target", ""))
    ban = bool(data.get("ban"))
    resolved = await resolve_user(session, bot, target)
    if resolved.user_id is None:
        return web.json_response({"error": "not_found", "note": resolved.note}, status=404)
    if ban and resolved.user_id in await repo.admin_ids(session):
        return web.json_response({"error": "is_admin"}, status=409)
    await repo.set_user_banned(
        session, resolved.user_id, ban, "забанен админом" if ban else None
    )
    await repo.add_audit(
        session, user.telegram_id, "ban" if ban else "unban", f"user={resolved.user_id}"
    )
    return web.json_response(
        {"ok": True, "user_id": resolved.user_id, "username": resolved.username}
    )


@authed(admin_only=True)
async def api_admin_admins(request):
    from app.db.models import AdminRole

    session = request["session"]
    admins = await repo.list_admins(session)
    return web.json_response(
        {
            "is_super": (
                (a := await repo.get_admin(session, request["user"].telegram_id))
                is not None
                and a.role == AdminRole.super
            ),
            "admins": [
                {"user_id": a.user_id, "role": a.role.value} for a in admins
            ],
        }
    )


@authed(admin_only=True)
async def api_admin_admin_add(request):
    from app.db.models import AdminRole

    session = request["session"]
    bot = request["bot"]
    actor = request["user"]
    a = await repo.get_admin(session, actor.telegram_id)
    if a is None or a.role != AdminRole.super:
        return web.json_response({"error": "forbidden"}, status=403)
    resolved = await resolve_user(session, bot, str((await _body(request)).get("target", "")))
    if resolved.user_id is None:
        return web.json_response({"error": "not_found", "note": resolved.note}, status=404)
    await repo.add_admin(session, resolved.user_id, AdminRole.admin, actor.telegram_id)
    try:
        await redis.delete("cache:admins")
    except Exception:
        pass
    return web.json_response({"ok": True, "user_id": resolved.user_id})


@authed(admin_only=True)
async def api_admin_admin_delete(request):
    from app.db.models import AdminRole

    session = request["session"]
    actor = request["user"]
    a = await repo.get_admin(session, actor.telegram_id)
    if a is None or a.role != AdminRole.super:
        return web.json_response({"error": "forbidden"}, status=403)
    target = int(request.match_info["uid"])
    victim = await repo.get_admin(session, target)
    if victim and victim.role == AdminRole.super:
        return web.json_response({"error": "is_super"}, status=409)
    await repo.remove_admin(session, target)
    try:
        await redis.delete("cache:admins")
    except Exception:
        pass
    return web.json_response({"ok": True})


# ----- Статистика / экспорт -----

@authed(admin_only=True)
async def api_admin_stats(request):
    return web.json_response(await stats_svc.gather_stats(request["session"]))


async def _send_xlsx(request, buf, fname: str, caption: str) -> web.Response:
    """Отправить XLSX документом в чат админа с ботом (надёжнее, чем скачивание
    в Telegram WebView)."""
    from aiogram.types import BufferedInputFile

    await request["bot"].send_document(
        request["user"].telegram_id,
        BufferedInputFile(buf.getvalue(), filename=fname),
        caption=caption,
    )
    return web.json_response({"ok": True, "sent_to_chat": True})


@authed(admin_only=True)
async def api_admin_export_talons(request):
    buf, fname = await stats_svc.export_talons(request["session"])
    return await _send_xlsx(request, buf, fname, "📥 Экспорт талонов")


@authed(admin_only=True)
async def api_admin_export_users(request):
    buf, fname = await stats_svc.export_users(request["session"])
    return await _send_xlsx(request, buf, fname, "👥 Список пользователей бота")


# ========== РОУТЫ ==========

def setup_routes(app: web.Application) -> None:
    r = app.router
    # user
    r.add_get("/api/me", api_me)
    r.add_get("/api/cities", api_cities)
    r.add_post("/api/register", api_register)
    r.add_get("/api/stations", api_stations)
    r.add_get("/api/stations/{sid}/rounds", api_station_rounds)
    r.add_get("/api/rounds/{rid}/windows", api_round_windows)
    r.add_post("/api/rounds/{rid}/claim", api_claim)
    r.add_get("/api/talon", api_talon)
    r.add_post("/api/talon/cancel", api_talon_cancel)
    # admin
    r.add_get("/api/admin/overview", api_admin_overview)
    r.add_post("/api/admin/booking", api_admin_booking)
    r.add_post("/api/admin/freeze", api_admin_freeze)
    r.add_get("/api/admin/cities", api_admin_cities)
    r.add_post("/api/admin/cities", api_admin_city_create)
    r.add_post("/api/admin/cities/{cid}/toggle", api_admin_city_toggle)
    r.add_get("/api/admin/fuels", api_admin_fuels)
    r.add_post("/api/admin/fuels", api_admin_fuel_create)
    r.add_post("/api/admin/fuels/{fid}", api_admin_fuel_update)
    r.add_post("/api/admin/fuels/{fid}/delete", api_admin_fuel_delete)
    r.add_get("/api/admin/stations", api_admin_stations)
    r.add_post("/api/admin/stations", api_admin_station_create)
    r.add_post("/api/admin/stations/{sid}", api_admin_station_update)
    r.add_post("/api/admin/stations/{sid}/pause", api_admin_station_pause)
    r.add_post("/api/admin/stations/{sid}/active", api_admin_station_active)
    r.add_post("/api/admin/stations/{sid}/delete", api_admin_station_delete)
    r.add_get("/api/admin/rounds", api_admin_rounds)
    r.add_post("/api/admin/rounds", api_admin_round_create)
    r.add_post("/api/admin/rounds/{rid}/open", api_admin_round_open)
    r.add_post("/api/admin/rounds/{rid}/close", api_admin_round_close)
    r.add_post("/api/admin/rounds/{rid}/places", api_admin_round_places)
    r.add_post("/api/admin/rounds/{rid}/delete", api_admin_round_delete)
    r.add_post("/api/admin/broadcast", api_admin_broadcast)
    r.add_post("/api/admin/ban", api_admin_ban)
    r.add_get("/api/admin/admins", api_admin_admins)
    r.add_post("/api/admin/admins", api_admin_admin_add)
    r.add_post("/api/admin/admins/{uid}/delete", api_admin_admin_delete)
    r.add_get("/api/admin/stats", api_admin_stats)
    r.add_get("/api/admin/export/talons", api_admin_export_talons)
    r.add_get("/api/admin/export/users", api_admin_export_users)
