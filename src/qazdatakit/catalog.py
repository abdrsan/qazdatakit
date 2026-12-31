import json
from importlib.resources import files

from pydantic import BaseModel, ConfigDict

from .indicators import DISCOVERY, ENERGY, ENERGY_CANDIDATES, FULL_WDI, WDI, WEO


class Dataset(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    title: str
    source: str
    url: str
    unit: str
    frequency: str = "annual"
    indicator: str = ""
    note: str = ""
    category: str = ""
    geography: str = "Kazakhstan"
    method: str = "GET"
    format: str = "JSON"
    observed_history: str | None = None
    terms: str | None = None
    status: str = "integrated"
    checked: str | None = (
        None  # Set only when the entry was actually re-verified on that date.
    )
    releases: dict[str, str] = {}
    refresh_code: str | None = None
    snapshot_page_size: int | None = None
    evidence: str = "local snapshot"
    live_check: dict[str, str | int | None] | None = None
    snapshot_updated: str | None = None
    names: dict[str, str] = {}


WB = "https://api.worldbank.org/v2/country/KAZ/indicator/"
NB = "https://nationalbank.kz/rss/"
BNS = "https://stat.gov.kz/api/iblock/element/6584/json/file/ru/"
CATALOG = {
    d.id: d
    for d in [
        Dataset(
            id="population",
            title="Population, total / Население / Халық саны",
            source="World Bank WDI",
            url=WB + "SP.POP.TOTL",
            unit="people",
            indicator="SP.POP.TOTL",
            note="National annual estimates, not interchangeable with BNS.",
        ),
        Dataset(
            id="inflation",
            title="CPI inflation / Инфляция",
            source="World Bank WDI",
            url=WB + "FP.CPI.TOTL.ZG",
            unit="annual %",
            indicator="FP.CPI.TOTL.ZG",
            note="Annual consumer price change, not monthly CPI.",
        ),
        Dataset(
            id="regional_population",
            title="Regional population / Численность населения / Халық саны",
            source="BNS Kazakhstan",
            url=BNS,
            unit="people",
            note="Table 6584 totals only. JSON labels may differ from recast XLSX totals, especially before 2022. Term IDs are not KATO.",
        ),
        Dataset(
            id="salary",
            title="Mean monthly nominal salary / Средняя зарплата / Жалақы",
            source="BNS Kazakhstan",
            url="https://stat.gov.kz/api/iblock/element/5676/file/ru/",
            unit="KZT per month",
            indicator="252101",
            note="Annual mean monthly nominal pay. Official annual columns only. Regional coverage changed in 2018 and 2022.",
        ),
        Dataset(
            id="population_recast",
            title="Population at start of year / Пересчитанное население / Халық саны",
            source="BNS Kazakhstan",
            url="https://stat.gov.kz/api/iblock/element/6584/file/ru/",
            unit="people",
            indicator="611101",
            note="XLSX totals from 2009 recast by BNS for new regions. JSON may differ. Compare before joining.",
        ),
        Dataset(
            id="exchange_rates",
            title="Exchange rates / Курсы валют / Валюта бағамы",
            source="National Bank of Kazakhstan",
            url=NB + "rates_all.xml",
            unit="KZT per 1 foreign currency unit",
            frequency="daily",
            note="Feed effective date may differ from today's date. Historical lookup uses get_rates.cfm.",
        ),
    ]
}


class DataError(Exception):
    """Upstream failure or incompatible source contract."""


class FetchError(DataError):
    """The request failed before a usable payload was received."""


WDI_TERMS = "https://www.worldbank.org/ext/en/legal/terms-conditions/datasets"
BNS_TERMS = "https://stat.gov.kz/ru/description/"
for dataset_id, (category, fmt, geo, history) in {
    "population": ("demography", "JSON", "Kazakhstan", "1960–2025"),
    "inflation": ("economy", "JSON", "Kazakhstan", "1994–2025"),
    "regional_population": (
        "demography",
        "JSON",
        "Kazakhstan and regions",
        "2000–2025 national",
    ),
    "population_recast": (
        "demography",
        "XLSX",
        "Kazakhstan and regions",
        "2009–2026 national",
    ),
    "salary": ("labor", "XLSX", "Kazakhstan and regions", "2010–2025 national"),
    "exchange_rates": ("finance", "XML", "Kazakhstan", "current and by date"),
}.items():
    d = CATALOG[dataset_id]
    CATALOG[dataset_id] = d.model_copy(
        update={
            "category": category,
            "format": fmt,
            "geography": geo,
            "observed_history": history,
            "terms": WDI_TERMS
            if d.url.startswith(WB)
            else BNS_TERMS
            if d.source.startswith("BNS")
            else None,
            "names": dict(zip(("en", "ru", "kk"), d.title.split(" / "))),
        }
    )

for dataset_id, code, en, ru, kk, unit, history, updated in WDI + FULL_WDI:
    CATALOG[dataset_id] = Dataset(
        id=dataset_id,
        title=f"{en} / {ru} / {kk}",
        names={"en": en, "ru": ru, "kk": kk},
        category=dataset_id.split(".")[0],
        source="World Bank WDI",
        url=WB + code,
        unit=unit,
        indicator=code,
        observed_history=history,
        snapshot_updated=updated,
        snapshot_page_size=50,
        terms=WDI_TERMS,
        evidence="public API page 1 and local parser",
        note="Observed span covers non-null values on page 1 only. National annual series.",
    )
CANDIDATES = {
    k: Dataset(
        id=k,
        title=t,
        names=dict(zip(("en", "ru", "kk"), t.split(" / "))),
        source=source,
        url=url,
        category=k.split(".")[0],
        unit="unknown",
        format="unverified",
        frequency="unknown",
        method="publisher page",
        status="discovered",
        evidence="publisher page only",
        geography="Almaty" if k == "education.schools" else "Kazakhstan",
        note="Not fetchable. Access, definitions and rights require review.",
    )
    for k, source, t, url in DISCOVERY
}

for entry in FULL_WDI:
    item = CATALOG[entry[0]]
    CATALOG[item.id] = item.model_copy(
        update={
            "evidence": "complete WDI snapshot",
            "snapshot_page_size": 100,
            "note": "Non-null span, gaps possible. National annual series.",
            "checked": "2026-12-27",
        }
    )

LABOUR = {
    "labor.regional_force": (
        "102800",
        "251101",
        "Labour force",
        "Рабочая сила",
        "Жұмыс күші",
    ),
    "labor.employed": (
        "102798",
        "251201",
        "Employed population",
        "Занятое население",
        "Жұмыспен қамтылған халық",
    ),
    "labor.employees": (
        "102796",
        "251301",
        "Employees",
        "Наемные работники",
        "Жалдамалы қызметкерлер",
    ),
    "labor.self_employed": (
        "102793",
        "251501",
        "Self-employed",
        "Самостоятельно занятые работники",
        "Өзін-өзі жұмыспен қамтығандар",
    ),
    "labor.unemployed": (
        "102791",
        "251601",
        "Unemployed population",
        "Безработное население",
        "Жұмыссыз халық",
    ),
    "labor.inactive": (
        "102786",
        "251701",
        "Outside labour force",
        "Лица, не входящие в состав рабочей силы",
        "Жұмыс күшіне кірмейтін адамдар",
    ),
    "labor.regional_unemployment": (
        "102790",
        "25160101",
        "Regional unemployment rate",
        "Уровень безработицы",
        "Жұмыссыздық деңгейі",
    ),
    "labor.regional_youth": (
        "102789",
        "25160113",
        "Youth unemployment rate",
        "Уровень молодежной безработицы",
        "Жастар жұмыссыздығы",
    ),
}
HOUSING = {
    "housing.prices": (
        "New apartment prices",
        "Продажа нового жилья (квартиры)",
        "Жаңа тұрғын үй бағасы",
    ),
    "housing.resale": (
        "Apartment resale prices",
        "Перепродажа квартир",
        "Пәтерлерді қайта сату",
    ),
    "housing.rent": (
        "Rent for equipped housing",
        "Арендная плата за благоустроенное жилье",
        "Жайлы тұрғын үйді жалдау ақысы",
    ),
}
HOUSING_RELEASES = {
    f"2026-{month:02}": f"https://stat.gov.kz/api/iblock/element/{element}/file/ru/"
    for month, element in enumerate(
        [
            281093,
            281460,
            341265,
            346515,
            346899,
            347719,
            335773,
            347973,
            353622,
            355089,
            358660,
        ],
        1,
    )
}
DEPOSITS = "finance.deposits"
REGIONAL = set(LABOUR) | set(HOUSING) | {DEPOSITS}
for key in sorted(REGIONAL):
    bank = key == DEPOSITS
    city = key in HOUSING
    if key in LABOUR:
        element, code, en, ru, kk = LABOUR[key]
        unit = (
            "%"
            if code.startswith("2516010") or code == "25160113"
            else "thousand people"
        )
        note = "BNS survey. Review 2015 standards, 2018 and 2022 boundaries and source notes before comparisons."
        if key == "labor.regional_youth":
            note += " Ages 15–28 through 2022, 15–34 since 2023."
    elif city:
        en, ru, kk = HOUSING[key]
        element, code, unit = "358660", ru, "KZT/m²"
        note = "Недвижимость. January through November 2026. City observations do not represent oblasts."
    else:
        en, ru, kk = (
            "Regional bank deposits",
            "Вклады в банках по регионам",
            "Өңірлер бойынша банктердегі салымдар",
        )
        code, unit = "Всего", "million KZT"
        note = "Депозиты. First day balances in 2026. Excludes current and nonresident accounts."
    CATALOG[key] = Dataset(
        id=key,
        title=f"{en} / {ru} / {kk}",
        names={"en": en, "ru": ru, "kk": kk},
        unit=unit,
        indicator=code,
        category=key.split(".")[0],
        url="https://nationalbank.kz/file/download/142996"
        if bank
        else f"https://stat.gov.kz/api/iblock/element/{element}/file/ru/",
        source="National Bank of Kazakhstan" if bank else "BNS Kazakhstan",
        terms=None if bank else BNS_TERMS,
        geography="Kazakhstan and cities" if city else "Kazakhstan and regions",
        format="XLSX",
        frequency="annual" if key in LABOUR else "monthly",
        observed_history="2001–2025"
        if key in LABOUR
        else "2026-01 to 2026-11"
        if city
        else "2026-01-01 to 2026-12-01",
        checked="2026-12-27",
        note=note,
        releases=HOUSING_RELEASES if city else {},
        evidence="publisher workbook",
    )

UN_SERIES = {
    "energy.primary": (
        "Energy production, primary",
        "Производство первичной энергии",
        "Бастапқы энергия өндірісі",
        "Petajoules",
        "o",
    ),
    "energy.supply_per_capita": (
        "Energy supply per capita",
        "Энергоснабжение на душу населения",
        "Жан басына шаққандағы энергиямен жабдықтау",
        "Gigajoules",
        "o",
    ),
    "tourism.arrivals": (
        "Tourist/visitor arrivals at national borders",
        "Прибытия туристов и посетителей на границе",
        "Шекарадағы туристер мен келушілер саны",
        "000",
        "o",
    ),
    "environment.threatened": (
        "Threatened species",
        "Виды под угрозой исчезновения",
        "Жойылу қаупі бар түрлер",
        "number",
        "d",
    ),
    "science.research_spending": (
        "Research & Development expenditure",
        "Расходы на исследования и разработки",
        "Зерттеулер мен әзірлемелерге жұмсалған шығындар",
        "% of GDP",
        "o",
    ),
    "environment.protected_sites": (
        "Important sites for terrestrial biodiversity protected",
        "Охраняемые ключевые территории наземного биоразнообразия",
        "Қорғалатын маңызды құрлық биоалуантүрлілігі аумақтары",
        "%",
        "d",
    ),
}
for key, (en, ru, kk, display, footnote) in UN_SERIES.items():
    CATALOG[key] = Dataset(
        id=key,
        title=f"{en} / {ru} / {kk}",
        names={"en": en, "ru": ru, "kk": kk},
        source="UN Data",
        category=key.split(".")[0],
        url="https://data.un.org/legacy/en/iso/kz.html",
        format="HTML",
        indicator=f"{en} ({display})",
        unit="thousand arrivals" if display == "000" else display,
        frequency="annual benchmarks",
        observed_history="2015, 2020, " + ("2022" if footnote == "o" else "2024"),
        checked="2026-12-27",
        evidence="UN country profile",
        note="Sparse benchmarks. Final reference year from UN footnote, not the column heading.",
    )

for package in json.loads(
    files("qazdatakit").joinpath("hdx.json").read_text(encoding="utf-8")
):
    candidate = Dataset(
        **package,
        unit="resource-specific",
        frequency="unknown",
        method="HDX CKAN metadata",
        status="verified",
        evidence="Kazakhstan-only public package metadata and resource listing",
        note="Metadata only. Verify resource terms and units before use. Category inferred from title.",
    )
    CANDIDATES[candidate.id] = candidate

CANDIDATES["geography.osm"] = CANDIDATES["geography.osm"].model_copy(
    update={
        "status": "verified",
        "terms": "ODbL 1.0",
        "format": "OSM PBF, SHP ZIP, GPKG ZIP",
        "evidence": "Publisher lists extracts and terms. Contents untested.",
    }
)

# Point-in-time runtime evidence. Never use it as a source for returned observations.
ENERGY_ROOT = "https://owid-public.owid.io/data/energy/"
ENERGY_BOOK = ENERGY_ROOT + "owid-energy-data.xlsx"
INTERNATIONAL = set()
for code, en, ru, kk in ENERGY_CANDIDATES:
    key = f"energy.{code}"
    CANDIDATES[key] = Dataset(
        id=key,
        indicator=code,
        title=f"{en} / {ru} / {kk}",
        names={"en": en, "ru": ru, "kk": kk},
        category="energy",
        source="OWID Energy",
        url=ENERGY_ROOT + "owid-energy-data.csv",
        unit="terawatt-hours (TWh)",
        format="CSV",
        status="discovered",
        observed_history="1985–2024",
        evidence=ENERGY_BOOK,
        terms="https://ourworldindata.org/faqs",
        note="Local CSV only. Pre-1992 values may be retrospective. Live contract pending.",
    )

for group, imf in [(WEO, True), (ENERGY, False)]:
    for key, code, en, ru, kk, unit, span in group:
        INTERNATIONAL.add(key)
        CATALOG[key] = Dataset(
            id=key,
            indicator=code,
            title=f"{en} / {ru} / {kk}",
            names={"en": en, "ru": ru, "kk": kk},
            unit=unit,
            category=key.split(".")[0],
            observed_history=span,
            source="IMF WEO" if imf else "OWID Energy",
            url=f"https://www.imf.org/external/datamapper/api/v2/{code}/KAZ"
            if imf
            else ENERGY_ROOT + "owid-energy-data.csv",
            format="JSON" if imf else "CSV",
            terms="https://www.imf.org/en/About/copyright-and-terms"
            if imf
            else "https://ourworldindata.org/faqs",
            evidence="DataMapper v2" if imf else ENERGY_BOOK,
            note="Before WEO projection year only. May include estimates and revisions."
            if imf
            else "Frozen legacy compilation. Check upstream credits and terms per variable. Pre-1992 coverage may be retrospective.",
        )
for key, check in json.loads(
    files("qazdatakit").joinpath("live_checks.json").read_text(encoding="utf-8")
).items():
    if key in CATALOG:
        CATALOG[key] = CATALOG[key].model_copy(update={"live_check": check})
