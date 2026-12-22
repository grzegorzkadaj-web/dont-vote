import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache

from src.backend.database import (
    delete_economic_aggregator,
    get_cached_economic_country_series,
    get_economic_aggregators,
    save_cached_economic_country_series,
    save_economic_aggregator,
)

WORLD_BANK_API_BASE = "https://api.worldbank.org/v2"
EUROSTAT_API_BASE = (
    "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"
)
EUROSTAT_DEBT_TO_GDP_DATASET = "gov_10dd_edpt1"


@dataclass(frozen=True)
class CountryOption:
    code: str
    name: str
    region: str


EUROPEAN_COUNTRIES: list[CountryOption] = [
    CountryOption("AL", "Albania", "Europa"),
    CountryOption("AD", "Andora", "Europa"),
    CountryOption("AM", "Armenia", "Europa"),
    CountryOption("AT", "Austria", "Europa"),
    CountryOption("AZ", "Azerbejdżan", "Europa"),
    CountryOption("BY", "Białoruś", "Europa"),
    CountryOption("BE", "Belgia", "Europa"),
    CountryOption("BA", "Bośnia i Hercegowina", "Europa"),
    CountryOption("BG", "Bułgaria", "Europa"),
    CountryOption("HR", "Chorwacja", "Europa"),
    CountryOption("CY", "Cypr", "Europa"),
    CountryOption("CZ", "Czechy", "Europa"),
    CountryOption("DK", "Dania", "Europa"),
    CountryOption("EE", "Estonia", "Europa"),
    CountryOption("FI", "Finlandia", "Europa"),
    CountryOption("FR", "Francja", "Europa"),
    CountryOption("GE", "Gruzja", "Europa"),
    CountryOption("DE", "Niemcy", "Europa"),
    CountryOption("GR", "Grecja", "Europa"),
    CountryOption("HU", "Węgry", "Europa"),
    CountryOption("IS", "Islandia", "Europa"),
    CountryOption("IE", "Irlandia", "Europa"),
    CountryOption("IT", "Włochy", "Europa"),
    CountryOption("LV", "Łotwa", "Europa"),
    CountryOption("LI", "Liechtenstein", "Europa"),
    CountryOption("LT", "Litwa", "Europa"),
    CountryOption("LU", "Luksemburg", "Europa"),
    CountryOption("MT", "Malta", "Europa"),
    CountryOption("MD", "Mołdawia", "Europa"),
    CountryOption("MC", "Monako", "Europa"),
    CountryOption("ME", "Czarnogóra", "Europa"),
    CountryOption("NL", "Holandia", "Europa"),
    CountryOption("MK", "Macedonia Północna", "Europa"),
    CountryOption("NO", "Norwegia", "Europa"),
    CountryOption("PL", "Polska", "Europa"),
    CountryOption("PT", "Portugalia", "Europa"),
    CountryOption("RO", "Rumunia", "Europa"),
    CountryOption("RU", "Rosja", "Europa"),
    CountryOption("SM", "San Marino", "Europa"),
    CountryOption("RS", "Serbia", "Europa"),
    CountryOption("SK", "Słowacja", "Europa"),
    CountryOption("SI", "Słowenia", "Europa"),
    CountryOption("ES", "Hiszpania", "Europa"),
    CountryOption("SE", "Szwecja", "Europa"),
    CountryOption("CH", "Szwajcaria", "Europa"),
    CountryOption("TR", "Turcja", "Europa"),
    CountryOption("UA", "Ukraina", "Europa"),
    CountryOption("GB", "Wielka Brytania", "Europa"),
]

NON_EUROPEAN_BENCHMARKS: list[CountryOption] = [
    CountryOption("US", "Stany Zjednoczone", "Ameryka Północna"),
    CountryOption("JP", "Japonia", "Azja"),
]

ALL_COUNTRIES: list[CountryOption] = EUROPEAN_COUNTRIES + NON_EUROPEAN_BENCHMARKS

INDICATOR_UNEMPLOYMENT = "SL.UEM.TOTL.ZS"
INDICATOR_INFLATION = "FP.CPI.TOTL.ZG"
INDICATOR_GDP_GROWTH = "NY.GDP.MKTP.KD.ZG"
INDICATOR_GDP_PC_GROWTH = "NY.GDP.PCAP.KD.ZG"
INDICATOR_DEBT_TO_GDP = "GC.DOD.TOTL.GD.ZS"


def _http_get_json(url: str, timeout: float = 25.0) -> object:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "PoliticsApp/1.0 (Mozilla/5.0)",
            "Accept": "application/json",
        },
    )
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            last_error = exc
            time.sleep(0.35 * (attempt + 1))
    if last_error is None:
        raise RuntimeError("Unknown HTTP error")
    raise last_error


@lru_cache(maxsize=1)
def _fetch_world_bank_country_options() -> list[CountryOption]:
    url = f"{WORLD_BANK_API_BASE}/country?format=json&per_page=400"
    try:
        data = _http_get_json(url, timeout=8.0)
    except Exception:
        return []
    if not isinstance(data, list) or len(data) < 2 or not isinstance(data[1], list):
        return []

    countries: list[CountryOption] = []
    seen_codes: set[str] = set()

    for row in data[1]:
        if not isinstance(row, dict):
            continue
        code = str(row.get("iso2Code") or "").strip().upper()
        name = str(row.get("name") or "").strip()
        region_raw = row.get("region")
        region_name = ""
        if isinstance(region_raw, dict):
            region_name = str(region_raw.get("value") or "").strip()

        if not code or len(code) != 2 or not name:
            continue
        if region_name.lower() == "aggregates":
            continue
        if code in seen_codes:
            continue

        seen_codes.add(code)
        countries.append(
            CountryOption(code=code, name=name, region=region_name or "Unknown")
        )

    countries.sort(key=lambda country: country.name)
    return countries


def _add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    linear_month = year * 12 + (month - 1) + delta
    new_year = linear_month // 12
    new_month = (linear_month % 12) + 1
    return new_year, new_month


def _build_month_range(last_n_months: int = 240) -> list[str]:
    now = datetime.now()
    start_year, start_month = _add_months(now.year, now.month, -(last_n_months - 1))
    months: list[str] = []
    for i in range(last_n_months):
        y, m = _add_months(start_year, start_month, i)
        months.append(f"{y:04d}-{m:02d}")
    return months


def _clamp(value: float, lower: float, upper: float) -> float:
    return max(lower, min(upper, value))


def _score_unemployment(value: float) -> float:
    # 0% bezrobocia => 100 pkt, 20% => 0 pkt
    return _clamp(100.0 - value * 5.0, 0.0, 100.0)


def _score_inflation(value: float) -> float:
    # Najlepiej blisko celu inflacyjnego 2%
    return _clamp(100.0 - abs(value - 2.0) * 6.0, 0.0, 100.0)


def _score_gdp_growth(value: float) -> float:
    # 0% => 50 pkt, +6.25% => 100 pkt, -6.25% => 0 pkt
    return _clamp(50.0 + value * 8.0, 0.0, 100.0)


def _score_gdp_per_capita_growth(value: float) -> float:
    # 0% => 50 pkt, +5% => 100 pkt, -5% => 0 pkt
    return _clamp(50.0 + value * 10.0, 0.0, 100.0)


def _score_debt_to_gdp(value: float) -> float:
    # 0% długu do PKB => 100 pkt, 150% => 0 pkt
    return _clamp(100.0 - (value / 150.0) * 100.0, 0.0, 100.0)


@lru_cache(maxsize=1024)
def _fetch_yearly_indicator(country_code: str, indicator_code: str) -> dict[int, float]:
    url = (
        f"{WORLD_BANK_API_BASE}/country/{country_code}/indicator/{indicator_code}"
        "?format=json&per_page=200"
    )
    try:
        data = _http_get_json(url)
    except Exception:
        return {}
    if not isinstance(data, list) or len(data) < 2 or not isinstance(data[1], list):
        return {}
    values: dict[int, float] = {}
    for row in data[1]:
        if not isinstance(row, dict):
            continue
        year_raw = row.get("date")
        value_raw = row.get("value")
        if year_raw is None or value_raw is None:
            continue
        try:
            year = int(year_raw)
            value = float(value_raw)
        except (TypeError, ValueError):
            continue
        values[year] = value
    return values


@lru_cache(maxsize=1024)
def _fetch_eurostat_debt_to_gdp_yearly(country_code: str) -> dict[int, float]:
    params = urllib.parse.urlencode(
        {
            "geo": country_code,
            "unit": "PC_GDP",
            "sector": "S13",
            "na_item": "GD",
        }
    )
    url = f"{EUROSTAT_API_BASE}/{EUROSTAT_DEBT_TO_GDP_DATASET}?{params}"
    try:
        data = _http_get_json(url)
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}

    time_category_index = (
        data.get("dimension", {}).get("time", {}).get("category", {}).get("index", {})
    )
    raw_values = data.get("value", {})
    if not isinstance(time_category_index, dict) or not isinstance(raw_values, dict):
        return {}

    flat_index_to_year: dict[int, int] = {}
    for year_label, flat_index in time_category_index.items():
        try:
            year = int(year_label)
            index = int(flat_index)
        except (TypeError, ValueError):
            continue
        flat_index_to_year[index] = year

    values: dict[int, float] = {}
    for flat_index_raw, raw_value in raw_values.items():
        try:
            flat_index = int(flat_index_raw)
            value = float(raw_value)
        except (TypeError, ValueError):
            continue
        year = flat_index_to_year.get(flat_index)
        if year is None:
            continue
        values[year] = value
    return values


def _nearest_year_value(values_by_year: dict[int, float], year: int) -> float | None:
    if year in values_by_year:
        return values_by_year[year]
    if not values_by_year:
        return None
    nearest_year = min(values_by_year.keys(), key=lambda y: abs(y - year))
    return values_by_year[nearest_year]


def _monthly_from_yearly(
    values_by_year: dict[int, float], month_label: str
) -> float | None:
    if not values_by_year:
        return None
    year = int(month_label[:4])
    month = int(month_label[5:7])
    current_value = _nearest_year_value(values_by_year, year)
    next_value = _nearest_year_value(values_by_year, year + 1)
    if current_value is None and next_value is None:
        return None
    if current_value is None:
        return float(next_value)
    if next_value is None:
        return float(current_value)
    progress = (month - 1) / 12.0
    return float(current_value + (next_value - current_value) * progress)


def _calculate_overall_score(
    unemployment: float | None,
    inflation: float | None,
    gdp_growth: float | None,
    gdp_per_capita_growth: float | None,
    debt_to_gdp: float | None,
) -> float | None:
    weighted_components: list[tuple[float, float]] = []
    if unemployment is not None:
        weighted_components.append((_score_unemployment(unemployment), 0.22))
    if inflation is not None:
        weighted_components.append((_score_inflation(inflation), 0.20))
    if gdp_growth is not None:
        weighted_components.append((_score_gdp_growth(gdp_growth), 0.23))
    if gdp_per_capita_growth is not None:
        weighted_components.append(
            (_score_gdp_per_capita_growth(gdp_per_capita_growth), 0.15)
        )
    if debt_to_gdp is not None:
        weighted_components.append((_score_debt_to_gdp(debt_to_gdp), 0.20))
    if not weighted_components:
        return None
    total_weight = sum(weight for _, weight in weighted_components)
    weighted_sum = sum(score * weight for score, weight in weighted_components)
    return round(weighted_sum / total_weight, 2)


class EconomicIndicatorsService:
    def __init__(self) -> None:
        self._months = _build_month_range(last_n_months=240)
        world_bank_countries = _fetch_world_bank_country_options()
        self._countries = (
            world_bank_countries if world_bank_countries else ALL_COUNTRIES
        )
        self._countries_by_code = {country.code: country for country in self._countries}
        self._country_codes = set(self._countries_by_code.keys())

    @property
    def months(self) -> list[str]:
        return self._months

    def list_supported_countries(self) -> list[dict[str, str]]:
        return [
            {"code": country.code, "name": country.name, "region": country.region}
            for country in self._countries
        ]

    def normalize_country_codes(self, country_codes: list[str]) -> list[str]:
        cleaned_codes: list[str] = []
        seen: set[str] = set()
        for code in country_codes:
            normalized = code.strip().upper()
            if normalized in self._country_codes and normalized not in seen:
                cleaned_codes.append(normalized)
                seen.add(normalized)
        return cleaned_codes

    def list_aggregators(self) -> list[dict[str, object]]:
        return get_economic_aggregators()

    def create_aggregator(
        self, name: str, country_codes: list[str]
    ) -> dict[str, object]:
        cleaned_name = name.strip()
        if len(cleaned_name) < 2:
            raise ValueError("Nazwa agregatora musi mieć co najmniej 2 znaki.")

        cleaned_codes = self.normalize_country_codes(country_codes)
        if not cleaned_codes:
            raise ValueError("Wybierz co najmniej jeden poprawny kod kraju.")

        return save_economic_aggregator(cleaned_name, cleaned_codes)

    def delete_aggregator(self, aggregator_id: int) -> bool:
        return delete_economic_aggregator(aggregator_id)

    def get_overall_economic_level(
        self, country_codes: list[str], force_refresh: bool = False
    ) -> list[dict[str, object]]:
        cleaned_codes = self.normalize_country_codes(country_codes)
        if not cleaned_codes:
            cleaned_codes = ["PL"]

        period_start = self._months[0]
        period_end = self._months[-1]
        country_payloads: list[dict[str, object]] = []
        for country_code in cleaned_codes:
            if not force_refresh:
                cached_payload = get_cached_economic_country_series(
                    country_code=country_code,
                    period_start=period_start,
                    period_end=period_end,
                )
                if cached_payload is not None:
                    country_payloads.append(cached_payload)
                    continue

            country = self._countries_by_code.get(country_code)
            if country is None:
                continue
            unemployment = _fetch_yearly_indicator(country_code, INDICATOR_UNEMPLOYMENT)
            inflation = _fetch_yearly_indicator(country_code, INDICATOR_INFLATION)
            gdp_growth = _fetch_yearly_indicator(country_code, INDICATOR_GDP_GROWTH)
            gdp_pc_growth = _fetch_yearly_indicator(
                country_code, INDICATOR_GDP_PC_GROWTH
            )
            debt_to_gdp = _fetch_yearly_indicator(country_code, INDICATOR_DEBT_TO_GDP)
            if not debt_to_gdp:
                debt_to_gdp = _fetch_eurostat_debt_to_gdp_yearly(country_code)

            values: list[dict[str, object]] = []
            for month_label in self._months:
                unemployment_value = _monthly_from_yearly(unemployment, month_label)
                inflation_value = _monthly_from_yearly(inflation, month_label)
                gdp_growth_value = _monthly_from_yearly(gdp_growth, month_label)
                gdp_pc_growth_value = _monthly_from_yearly(gdp_pc_growth, month_label)
                debt_to_gdp_value = _monthly_from_yearly(debt_to_gdp, month_label)
                overall_score = _calculate_overall_score(
                    unemployment=unemployment_value,
                    inflation=inflation_value,
                    gdp_growth=gdp_growth_value,
                    gdp_per_capita_growth=gdp_pc_growth_value,
                    debt_to_gdp=debt_to_gdp_value,
                )
                if overall_score is None:
                    continue
                values.append(
                    {
                        "month": month_label,
                        "value": overall_score,
                        "components": {
                            "unemployment_rate": (
                                round(unemployment_value, 3)
                                if unemployment_value is not None
                                else None
                            ),
                            "inflation_rate": (
                                round(inflation_value, 3)
                                if inflation_value is not None
                                else None
                            ),
                            "gdp_growth_rate": (
                                round(gdp_growth_value, 3)
                                if gdp_growth_value is not None
                                else None
                            ),
                            "gdp_per_capita_growth_rate": (
                                round(gdp_pc_growth_value, 3)
                                if gdp_pc_growth_value is not None
                                else None
                            ),
                            "debt_to_gdp_rate": (
                                round(debt_to_gdp_value, 3)
                                if debt_to_gdp_value is not None
                                else None
                            ),
                        },
                    }
                )
            payload = {
                "country_code": country.code,
                "country_name": country.name,
                "region": country.region,
                "values": values,
            }
            country_payloads.append(payload)
            save_cached_economic_country_series(
                country_code=country.code,
                period_start=period_start,
                period_end=period_end,
                payload=payload,
            )
        return country_payloads
