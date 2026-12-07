import json
import ssl
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import lru_cache
from threading import Lock
from time import monotonic

import httpx
from pydantic import BaseModel, Field, ValidationError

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


def cross_rate(rates: dict[str, Decimal], base: str, quote: str) -> Decimal:
    return (rates[base] / rates[quote]).quantize(Decimal("0.000000000001"))


class NbpProvider:
    def __init__(self):
        self._cache: dict[str, tuple[float, list[NbpTable]]] = {}
        self._lock = Lock()

    def tables(self, suffix: str) -> list[NbpTable]:
        with self._lock:
            cached = self._cache.get(suffix)
            if cached and monotonic() - cached[0] < 300:
                return cached[1]
        try:
            with httpx.Client(timeout=10, verify=ssl.create_default_context()) as client:
                response = client.get("https://api.nbp.pl/api/exchangerates/tables/a/" + suffix,
                                      headers={"Accept": "application/json"})
                if response.status_code == 404 and suffix:
                    tables = []
                else:
                    response.raise_for_status()
                    tables = [NbpTable.model_validate(item) for item in
                              json.loads(response.text, parse_float=Decimal)]
        except (httpx.HTTPError, ValueError, TypeError, ValidationError) as error:
            raise RatesUnavailable("NBP rates temporarily unavailable") from error
        with self._lock:
            if len(self._cache) >= 128:
                self._cache.clear()
            self._cache[suffix] = (monotonic(), tables)
        return tables

    @staticmethod
    def rates(table: NbpTable) -> dict[str, Decimal]:
        rates = {item.code: item.mid for item in table.rates if item.code in ("EUR", "USD")}
        if set(rates) != {"EUR", "USD"}:
            raise RatesUnavailable("Incomplete NBP table")
        return {"PLN": Decimal("1"), **rates}

    def latest(self) -> LatestRates:
        tables = self.tables("")
        if not tables:
            raise RatesUnavailable("No NBP table available")
        table = tables[-1]
        age = (datetime.now(timezone.utc).date() - table.effectiveDate).days
        if age < 0 or age > 7:
            raise RatesUnavailable("NBP table is too old for exchange")
        return LatestRates(date=table.effectiveDate, table_number=table.no,
                           rates_in_pln=self.rates(table), fetched_at=datetime.now(timezone.utc)
                           - timedelta(seconds=monotonic() - self._cache[""][0]))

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
