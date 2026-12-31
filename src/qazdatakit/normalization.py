"""Aliases describe labels, never equivalence of historical boundaries."""

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation

_LABELS = """
Kazakhstan|Республика Казахстан|Қазақстан|Казахстан
Astana|г.Астана|Астана|Нур-Султан|Нұр-Сұлтан|Nur-Sultan|Астана қаласы|Астана қ.
Almaty|г.Алматы|Алматы|Алматы қаласы|Алматы қ.
Shymkent|г.Шымкент|Шымкент|Шымкент қаласы|Шымкент қ.
Abai|область Абай|Абай облысы|Абай|Abay
Akmola|Акмолинская область|Ақмола облысы
Aktobe|Актюбинская область|Ақтөбе облысы
Almaty Region|Алматинская область|Алматы облысы
Atyrau|Атырауская область|Атырау облысы
East Kazakhstan|Восточно-Казахстанская область|Шығыс Қазақстан облысы|ВКО
Karaganda|Карагандинская область|Қарағанды облысы|Karagandy
Kostanay|Костанайская область|Қостанай облысы
Kyzylorda|Кызылординская область|Қызылорда облысы
Mangystau|Мангистауская область|Маңғыстау облысы
North Kazakhstan|Северо-Казахстанская область|Солтүстік Қазақстан облысы|СКО
Pavlodar|Павлодарская область|Павлодар облысы
South Kazakhstan|Южно-Казахстанская область|Оңтүстік Қазақстан облысы|ЮКО
Turkistan|Туркестанская область|Түркістан облысы|Turkestan
Ulytau|область Ұлытау|Ұлытау облысы|область Улытау
West Kazakhstan|Западно-Казахстанская область|Батыс Қазақстан облысы|ЗКО
Zhambyl|Жамбылская область|Жамбыл облысы
Zhetysu|область Жетісу|Жетісу облысы|область Жетысу|Jetisu
"""


def key(label: str) -> str:
    return re.sub(r"[\s.‐‑–-]+", "", label.casefold())


aliases: dict[str, str] = {}
for line in _LABELS.strip().splitlines():
    name, *variants = line.split("|")
    for label in [
        name,
        *variants,
        name + " Region"
        if name not in ("Almaty", "Astana", "Shymkent", "Kazakhstan", "Almaty Region")
        else name,
    ]:
        aliases[key(label)] = name


def region(label: str) -> str | None:
    return aliases.get(key(label))


def number(raw: object) -> Decimal | None:
    if raw is None:
        return None
    s = str(raw).strip()
    if not re.fullmatch(
        r"[+-]?(?:\d+|\d{1,3}(?:[ \u00a0\u202f]\d{3})+)(?:[.,]\d+)?", s
    ):
        raise ValueError("Invalid numeric value")
    try:
        return Decimal("".join(s.split()).replace(",", "."))
    except InvalidOperation as exc:
        raise ValueError("Invalid numeric value") from exc


def iso(raw: str) -> str:
    return datetime.strptime(raw, "%d.%m.%Y").date().isoformat()
