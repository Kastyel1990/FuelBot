"""Генерация кода талона."""
from __future__ import annotations

import secrets


def gen_code() -> str:
    """4-значный код, как в оригинале (напр. 1634)."""
    return f"{secrets.randbelow(9000) + 1000}"
