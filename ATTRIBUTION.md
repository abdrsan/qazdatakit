# Attribution

When you publish analysis built with QazDataKit, attribute the data sources —
not this SDK — per the terms in DATA_LICENSES.md:

- **BNS**: "Bureau of National Statistics of the Republic of Kazakhstan
  (stat.gov.kz), <workbook title>, retrieved <date>."
- **NBK**: "National Bank of Kazakhstan (nationalbank.kz), official exchange
  rates, <date>."
- **World Bank WDI**: "World Bank, World Development Indicators, retrieved
  <date>" (CC BY 4.0 — attribution required).
- **IMF**: "International Monetary Fund, World Economic Outlook database."
- **OWID**: "Our World in Data, Energy dataset" (+ OWID's upstream source
  where shown).
- **UN**: "United Nations, <series>, data.un.org."

Every QazDataKit result carries `requests` (the exact publisher URLs fetched),
`source_updated` (publisher revision stamp) and `raw_*` fields so the citation
can always be traced back to the publisher artifact.
