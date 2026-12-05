"""Scripted M1 strategies and the deterministic bot-only game runner."""

from .runner import run_bot_game
from .strategies import AlwaysCooperateBot, AlwaysDefectBot, TitForTatBot

__all__ = [
    "AlwaysCooperateBot",
    "AlwaysDefectBot",
    "TitForTatBot",
    "run_bot_game",
]
