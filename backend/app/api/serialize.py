from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from sqlalchemy import inspect


def jsonable(v):
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, (dt.datetime, dt.date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, list):
        return [jsonable(x) for x in v]
    if isinstance(v, dict):
        return {k: jsonable(x) for k, x in v.items()}
    return v


def row(obj, exclude: set[str] = frozenset(), **extra) -> dict:
    d = {c.key: jsonable(getattr(obj, c.key)) for c in inspect(obj).mapper.column_attrs if c.key not in exclude}
    d.update({k: jsonable(v) for k, v in extra.items()})
    return d
