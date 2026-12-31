# QazDataKit

**Публичная альфа. Экспериментальная версия, пока не рекомендуем для промышленного использования.**

100 рядов из шести источников Казахстана и международных организаций доступны через Python, CLI и MCP. Установите проверяемую версию из конкретного коммита в новом виртуальном окружении с Git и Python 3.11–3.14. Релизный тег пока не создан.

```sh
python -m pip install "qazdatakit[export,mcp] @ git+https://github.com/abdrsan/qazdatakit.git@7ff58441cad24f5f500f90cddbaaf123aa6ea5f9"
qazdata search population
qazdata refresh study.sqlite population
qazdata status population --warehouse study.sqlite
qazdata cite population --warehouse study.sqlite --format apa
```

Повторная команда refresh проверяет срок обновления. Для внеплановой проверки добавьте --force. Дата загрузки и дата публикации могут различаться. Последняя бывает неизвестна. Проверяйте период с числовым значением и предупреждения об устаревании. OWID Energy legacy заморожен. KI-001 отмечает расхождение уровня безработицы по Казахстану за 2019 год с расчётом по данным БНС.

[Примеры](docs/ru.md) · [Версии и цитирование](docs/living.md) · [Ограничения](KNOWN_ISSUES.md) · [Права на данные](DATA_LICENSES.md) · [Сообщить об уязвимости](SECURITY.md)
