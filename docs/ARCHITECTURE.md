# Архитектура проекта: TradeRadar

## 1. Технологический стек

| Слой | Технология | Почему выбрано |
| :--- | :--- | :--- |
| **Backend API** | Python 3.11+ / **FastAPI** | Высокая скорость разработки, нативный `async`, встроенный OpenAPI/Swagger |
| **Telegram Bot** | **aiogram 3.x** | Лучшая асинхронная библиотека для TG-ботов и работы с WebApp (Mini App) |
| **Биржевые данные** | **ccxt** (`ccxt.pro` / `ccxt.async_support`) + прямые REST-запросы (OI/Funding) | Единый интерфейс для Bybit, OKX, Bitget, BingX, MEXC |
| **База данных** | **SQLite** (aiosqlite + SQLAlchemy 2.0) на MVP → **PostgreSQL** на прод | Нулевой порог запуска локально и на VPS, лёгкая миграция через SQLAlchemy/Alembic |
| **Кэш / Real-time снимки** | In-memory store на MVP → **Redis** при росте нагрузки | Мгновенный доступ к текущим тикерам, OI и спредам без лишних запросов в БД |
| **Frontend (Mini App)** | **React + TypeScript + Vite + TailwindCSS** + `@twa-dev/sdk` | Быстрая сборка, нативная интеграция с темой и кнопками Telegram |
| **Деплой** | **Docker + Docker Compose** + Caddy/Nginx (авто-HTTPS для Mini App) | Простой перенос на любой VPS за 5 минут |

---

## 2. Высокоуровневая схема системы

```mermaid
flowchart TD
    Exchanges["Криптобиржи (Bybit, OKX, Bitget, BingX, MEXC)"] -->|Async Polling / WS| Collector["Market Data Collector"]
    Collector -->|Снимки цен, OI, Funding| Cache["In-Memory / Redis Snapshot Store"]
    Cache --> Analyzer["Anomaly & Spread Analyzer"]
    Analyzer -->|Спреды, OI-спайки, Экстр. фандинг| AlertEngine["Alert Matching Engine"]
    AlertEngine -->|Триггеры| Bot["Telegram Bot (aiogram 3)"]
    
    User["Трейдер в Telegram"] <--> Bot
    User <--> MiniApp["Telegram Mini App (React)"]
    MiniApp <-->|REST API + TG initData Auth| API["FastAPI Backend"]
    API <--> Cache
    API <--> DB["SQLite / PostgreSQL"]
    Bot <--> DB
    
    API --> UIDService["Referral UID Verifier"]
    UIDService -->|Affiliate API / Manual Queue| Exchanges
```

---

## 3. Структура репозитория

```text
TradeRadar/
├── docs/
│   ├── TZ.md                     # Полное техническое задание
│   └── ARCHITECTURE.md           # Архитектура и схема данных
├── backend/
│   ├── app/
│   │   ├── main.py               # Точка входа FastAPI + запуск фоновых задач
│   │   ├── config.py             # Настройки из .env (Pydantic Settings)
│   │   ├── db/
│   │   │   ├── database.py       # Подключение SQLAlchemy async
│   │   │   └── models.py         # Таблицы: User, Alert, UidVerification, MarketSnapshot
│   │   ├── collectors/
│   │   │   ├── base.py           # Базовый интерфейс биржи
│   │   │   ├── manager.py        # Оркестратор опроса всех бирж
│   │   │   └── analyzer.py       # Расчёт OI-дельт, спредов и фандинга
│   │   ├── alerts/
│   │   │   └── engine.py         # Проверка условий алертов и отправка в TG
│   │   ├── referrals/
│   │   │   └── verifier.py       # Проверка реферальных UID (API + ручной фолбэк)
│   │   ├── bot/
│   │   │   ├── router.py         # Хендлеры команд и кнопок aiogram
│   │   │   └── keyboards.py      # Inline-клавиатуры и кнопка запуска Mini App
│   │   └── api/
│   │       ├── auth.py           # Валидация Telegram Mini App initData
│   │       └── routes.py         # REST API для Mini App (/anomalies, /funding, /spreads, /alerts, /pro)
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/                     # Telegram Mini App (React + Vite + Tailwind)
│   ├── src/
│   │   ├── App.tsx
│   │   ├── api/                  # Клиент к FastAPI
│   │   └── components/           # Вкладки: Anomalies, Funding, Spreads, Alerts, ProModal
│   ├── package.json
│   └── Dockerfile
├── .env.example
├── .gitignore
├── docker-compose.yml
└── README.md
```

---

## 4. Схема базы данных (MVP)

1. **`users`**
   * `id` (PK), `telegram_id` (BigInt, unique), `username`, `first_name`
   * `tier` (`free` | `pro`), `pro_expires_at` (nullable, `NULL` = навсегда)
   * `created_at`, `last_active_at`
2. **`uid_verifications`**
   * `id` (PK), `user_id` (FK -> users)
   * `exchange` (`bybit` | `okx` | `bitget` | `bingx` | `mexc`)
   * `exchange_uid` (String, unique per exchange — защита от мультиаккаунтов на один UID)
   * `status` (`pending` | `approved` | `rejected`)
   * `verified_at`, `created_at`
3. **`alerts`**
   * `id` (PK), `user_id` (FK -> users)
   * `alert_type` (`price` | `oi_spike` | `funding` | `spread` | `combo`)
   * `symbol` (String, nullable для глобальных скринер-алертов типа «любая монета»)
   * `exchange` (String, nullable для всех бирж)
   * `conditions_json` (JSON: пороги, направление `above`/`below`, таймфрейм, мин. объём)
   * `is_active` (Bool), `cooldown_minutes` (Int, по умолчанию 15), `last_triggered_at`
4. **`market_history`** *(компактная кольцевая история за последние 2 часа для расчёта дельт 5м/15м/1ч)*
   * Хранится в памяти (ring buffer `collections.deque` по каждой паре и бирже), чтобы не нагружать диск лишними записями каждые 15 секунд.

---

## 5. Безопасность и авторизация Mini App

* Все запросы из Telegram Mini App к FastAPI передают заголовок `X-Telegram-Init-Data`.
* Бэкенд проверяет криптографическую подпись HMAC-SHA256 с помощью `BOT_TOKEN` (стандарт Telegram WebApp) — подделать `telegram_id` невозможно.
* Уникальность `exchange_uid` на уровне БД гарантирует, что один и тот же реферальный UID нельзя использовать для активации PRO на нескольких Telegram-аккаунтах.
