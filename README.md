# TradeRadar

Кросс-биржевой радар аномалий, фандинга, спредов и умных алертов для криптотрейдеров в формате **Telegram-бота + Telegram Mini App**.

Модель монетизации: **Freemium + бесплатный PRO-доступ через привязку реферального UID** (Bybit, OKX, Bitget, BingX, MEXC).

## Документация
* [Техническое задание (ТЗ)](docs/TZ.md)
* [Архитектура и стек](docs/ARCHITECTURE.md)

## Основные возможности (Roadmap)

### Этап 1 — MVP (в разработке)
- [x] **Market Data Engine:** сбор цен, объёмов, Funding Rate и Open Interest с Bybit, OKX, Bitget, BingX, MEXC.
- [x] **Скринер аномалий:** всплески Open Interest, объёмов и импульсов цены за 5м / 15м / 24ч (`/api/anomalies`).
- [x] **Сканер арбитража:** рейтинг экстремального фандинга (`/api/funding`) и межбиржевых спредов (`/api/spreads`).
- [ ] **Конструктор алертов:** неограниченные ценовые и комбинированные алерты с доставкой в Telegram.
- [ ] **UID-Gating:** автоматическая и ручная проверка реферальных UID для активации PRO-статуса.
- [ ] **Telegram Mini App:** мобильный дашборд внутри Telegram.

## Быстрый старт (Backend)

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt

# Проверить живой сбор данных со всех 5 бирж
python scripts\smoke_test.py

# Запустить FastAPI-сервер (Swagger UI: http://127.0.0.1:8000/docs)
uvicorn app.main:app --reload
```

### Этап 2 — Post-MVP
- [ ] **Zero-Effort AI-Дневник:** авто-импорт сделок по Read-Only API, честный PnL (с учётом комиссий и фандинга).
- [ ] **Анти-Тильт монитор:** контроль дневного лимита убытка, овертрейдинга и циркадная AI-аналитика.
