"""FSM-состояния."""
from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class Registration(StatesGroup):
    privacy = State()
    brand = State()
    plate = State()
    city = State()
    confirm = State()


class CreateRound(StatesGroup):
    city = State()
    station = State()
    fuel = State()
    date = State()
    places = State()
    work_hours = State()
    interval = State()
    price = State()
    confirm = State()


class StationForm(StatesGroup):
    name = State()
    address = State()
    work_hours = State()
    interval = State()


class StationEdit(StatesGroup):
    # Точечное редактирование одного поля (station_id хранится в данных FSM).
    name = State()
    address = State()
    work_hours = State()
    interval = State()


class CityForm(StatesGroup):
    name = State()


class FuelForm(StatesGroup):
    name = State()
    price = State()


class FuelEdit(StatesGroup):
    # Точечное редактирование (fuel_id хранится в данных FSM).
    name = State()
    price = State()


class Broadcast(StatesGroup):
    text = State()
    confirm = State()


class AddAdmin(StatesGroup):
    user_id = State()


class BanUser(StatesGroup):
    user_id = State()
    reason = State()


class ChangePlaces(StatesGroup):
    value = State()


class SetFreeze(StatesGroup):
    days = State()
