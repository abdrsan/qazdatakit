from qazdatakit import DataError, FetchError, Kazakhstan

with Kazakhstan() as kz:
    # National Bank FX — works wherever nationalbank.kz is reachable.
    df = kz.finance.exchange_rates(on="2024-01-15", currency="UZS")
    print(df.to_string(index=False))
    print(df.attrs["requests"])
    print(kz.validate(df).model_dump_json())

    # World Bank — independent of Kazakhstani endpoints.
    print(kz.get("inflation", start=2020).tail(3).to_string(index=False))

    # BNS needs live access to stat.gov.kz.
    try:
        print(kz.demographics.regional_population("Алматы қаласы", start=2023))
    except FetchError as exc:
        print(f"BNS unavailable from this network: {exc}")
    except DataError as exc:
        print(f"BNS contract changed: {exc}")
