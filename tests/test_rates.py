from datetime import date
from decimal import Decimal
from unittest.mock import patch

import httpx
import pytest

from app.schemas.fx import RateHistory, RatePoint
from app.services.rates import NbpProvider, RatesUnavailable, cross_rate
from app.services.rate_chart import render_chart


def test_decimal_cross_rate():
    assert cross_rate({"EUR": Decimal("4.2"), "USD": Decimal("4")}, "EUR", "USD") == Decimal("1.050000000000")


def test_nbp_decimal_parsing_and_cache():
    provider = NbpProvider()
    response = httpx.Response(200, text='[{"no":"test","effectiveDate":"2026-11-16","rates":[{"code":"EUR","mid":4.1234},{"code":"USD","mid":3.1234}]}]', request=httpx.Request("GET", "https://api.nbp.pl"))
    with patch("httpx.Client.get", return_value=response) as get:
        tables = provider.tables("")
        assert tables[0].rates[0].mid == Decimal("4.1234")
        provider.tables("")
        assert get.call_count == 1


def test_history_chunking_and_empty_weekend():
    provider = NbpProvider()
    with patch.object(provider, "tables", return_value=[]) as tables:
        assert provider.history("EUR", "PLN", date(2026, 1, 1), date(2026, 12, 31)).points == []
        assert tables.call_count == 4


def test_timeout():
    with patch("httpx.Client.get", side_effect=httpx.ReadTimeout("timeout")):
        with pytest.raises(RatesUnavailable):
            NbpProvider().latest()


def test_chart_empty_single_and_flat():
    for points in ([], [RatePoint(date=date(2026, 1, 1), rate=Decimal("4"))],
                   [RatePoint(date=date(2026, 1, i), rate=Decimal("4")) for i in (1, 2)]):
        svg = render_chart(RateHistory(base="EUR", quote="PLN", points=points))
        assert svg.startswith("<svg") and svg.endswith("</svg>")
        assert "nan" not in svg.lower()
