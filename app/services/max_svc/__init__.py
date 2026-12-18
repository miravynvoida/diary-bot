"""Транспортный слой MAX: адаптер над max_api + тонкое меню + опрос без FSM."""
from __future__ import annotations

from app.services.max_svc.service import MaxService, get_max_service

__all__ = ["MaxService", "get_max_service"]
