"""Locate the installation root from anywhere inside it (no hard-coded paths)."""
from pathlib import Path


def find_game_root(start):
    """Walk up from ``start`` until backend/service.py is found."""
    candidate = Path(start).resolve()
    if candidate.is_file():
        candidate = candidate.parent
    for folder in (candidate, *candidate.parents):
        if (folder / 'backend' / 'service.py').is_file():
            return folder
    raise RuntimeError('找不到游戏根目录（backend/service.py）')
