"""BACAZO SCORELINE-74: historical football score prediction."""
from .history import HistoryStore, MatchRecord, load_history_archives
from .engine import MODEL_VERSION, ScorelinePredictor, load_default_predictor

__all__ = [
    "HistoryStore",
    "MatchRecord",
    "load_history_archives",
    "ScorelinePredictor",
    "load_default_predictor",
]

__version__ = MODEL_VERSION
