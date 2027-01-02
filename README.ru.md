# QazDataKit

**Публичная альфа. Экспериментальная версия, пока не рекомендуем для промышленного использования.**

100 рядов из шести источников Казахстана и международных организаций доступны через Python, CLI и MCP. Для установки первой публичной альфы нужны Git и Python 3.11–3.14. Используйте новое виртуальное окружение.

```sh
python -m pip install "qazdatakit[export,mcp] @ git+https://github.com/abdrsan/qazdatakit.git@v0.1.0a1"
qazdata search population
qazdata refresh study.sqlite population
qazdata status population --warehouse study.sqlite
qazdata cite population --warehouse study.sqlite --format apa
```

Повторная команда refresh проверяет срок обновления. Для внеплановой проверки добавьте --force. Дата загрузки и дата публикации могут различаться. Последняя бывает неизвестна. Проверяйте период с числовым значением и предупреждения об устаревании. OWID Energy legacy заморожен. KI-001 отмечает расхождение уровня безработицы по Казахстану за 2019 год с расчётом по данным БНС.

[Примеры](docs/ru.md) · [Версии и цитирование](docs/living.md) · [Ограничения](KNOWN_ISSUES.md) · [Права на данные](DATA_LICENSES.md) · [Сообщить об уязвимости](SECURITY.md)

## Аналитика в разработке · 0.1.0a2

В теге v0.1.0a1 этих команд ещё нет. Установите текущую ветку из корня проекта. Ранги рассчитываются среди выбранных территорий отдельно для каждого периода. Первый ранг означает самое большое значение. Отчёт показывает последний доступный год для каждого ряда и оставляет пропуски пустыми. [Формулы и примеры Python](docs/api.md#analytics).

```sh
python -m pip install -e ".[export,mcp]"
qazdata analyze population yoy
qazdata analyze inflation pp
qazdata compare-regions 2025 labor.employed labor.regional_unemployment --region Astana --region Almaty
qazdata report economy --output economy.xlsx
```
