"""Where Optuna keeps its own tables: a separate database on the same MySQL server (PRD 10.2.6)."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import TYPE_CHECKING

from sqlalchemy import make_url

from idlegrid.db.engine import DatabaseUnavailable

if TYPE_CHECKING:
    from optuna.storages import RDBStorage

DEFAULT_DATABASE = "idlegrid_optuna"


def optuna_url() -> str:
    """IDLEGRID_OPTUNA_DB_URL, or the same server and login as IDLEGRID_DB_URL."""
    if url := os.environ.get("IDLEGRID_OPTUNA_DB_URL"):
        return url
    main_url = os.environ.get("IDLEGRID_DB_URL")
    if not main_url:
        raise DatabaseUnavailable("Set IDLEGRID_OPTUNA_DB_URL or IDLEGRID_DB_URL")
    return make_url(main_url).set(database=DEFAULT_DATABASE).render_as_string(hide_password=False)


def get_optuna_storage() -> RDBStorage:
    return _storage(optuna_url())


@lru_cache(maxsize=2)
def _storage(url: str) -> RDBStorage:
    import optuna  # slow to import, and only needed for tuning

    return optuna.storages.RDBStorage(url, engine_kwargs={"pool_pre_ping": True, "pool_recycle": 1800})
