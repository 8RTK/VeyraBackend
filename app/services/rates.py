import json
import ssl
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import lru_cache
from threading import Lock
from time import monotonic

import httpx
from pydantic import BaseModel, Field

from app.schemas.fx import LatestRates, RateHistory, RatePoint


class RatesUnavailable(Exception):
    pass


class NbpRate(BaseModel):
    code: str
    mid: Decimal = Field(gt=0, le=1000000)


class NbpTable(BaseModel):
    no: str
    effectiveDate: date
    rates: list[NbpRate]


@dataclass(frozen=True)
class CachedTables:
    tables: list[NbpTable]
    fetched_at: datetime
    expires_at: float


def cross_rate(rates: dict[str, Decimal], base: str, quote: str) -> Decimal:
    return (rates[base] / rates[quote]).quantize(Decimal("0.000000000001"))


class NbpProvider:
    CACHE_SIZE = 128
    CACHE_TTL_SECONDS = 300

    def __init__(self) -> None:
        self._cache: OrderedDict[str, CachedTables] = OrderedDict()
        self._lock = Lock()

    def tables(self, suffix: str) -> list[NbpTable]:
        return self._get_tables(suffix).tables

    def _get_tables(self, suffix: str) -> CachedTables:
        with self._lock:
            cached = self._cache.get(suffix)
            if cached is not None and monotonic() < cached.expires_at:
                self._cache.move_to_end(suffix)
                return cached

        # Fetch outside the lock so unrelated date ranges can load concurrently.
        tables = self._fetch_tables(suffix)
        entry = CachedTables(tables, datetime.now(timezone.utc), monotonic() + self.CACHE_TTL_SECONDS)
        with self._lock:
            self._cache[suffix] = entry
            self._cache.move_to_end(suffix)
            if len(self._cache) > self.CACHE_SIZE:
                self._cache.popitem(last=False)
        return entry

    @staticmethod
    def _fetch_tables(suffix: str) -> list[NbpTable]:
        try:
            with httpx.Client(timeout=10, verify=ssl.create_default_context()) as client:
                response = client.get("https://api.nbp.pl/api/exchangerates/tables/a/" + suffix,
                                      headers={"Accept": "application/json"})
                if response.status_code == 404 and suffix:
                    return []
                response.raise_for_status()
                data = json.loads(response.text, parse_float=Decimal)
                return [NbpTable.model_validate(item) for item in data]
        except (httpx.HTTPError, ValueError, TypeError) as error:
            raise RatesUnavailable("NBP rates temporarily unavailable") from error

    @staticmethod
    def rates(table: NbpTable) -> dict[str, Decimal]:
        rates = {item.code: item.mid for item in table.rates if item.code in ("EUR", "USD")}
        if set(rates) != {"EUR", "USD"}:
            raise RatesUnavailable("Incomplete NBP table")
        return {"PLN": Decimal("1"), **rates}

    def latest(self) -> LatestRates:
        entry = self._get_tables("")
        if not entry.tables:
            raise RatesUnavailable("No NBP table available")
        table = entry.tables[-1]
        age = (datetime.now(timezone.utc).date() - table.effectiveDate).days
        if age < 0 or age > 7:
            raise RatesUnavailable("NBP table is too old for exchange")
        return LatestRates(date=table.effectiveDate, table_number=table.no,
                           rates_in_pln=self.rates(table), fetched_at=entry.fetched_at)

    def history(self, base: str, quote: str, start: date, end: date) -> RateHistory:
        points = {}
        cursor = start
        while cursor <= end:
            stop = min(cursor + timedelta(days=92), end)
            for table in self.tables(f"{cursor.isoformat()}/{stop.isoformat()}/"):
                if start <= table.effectiveDate <= end:
                    points[table.effectiveDate] = cross_rate(self.rates(table), base, quote)
            cursor = stop + timedelta(days=1)
        return RateHistory(base=base, quote=quote,
                           points=[RatePoint(date=day, rate=points[day]) for day in sorted(points)])


@lru_cache
def get_rate_provider() -> NbpProvider:
    return NbpProvider()
