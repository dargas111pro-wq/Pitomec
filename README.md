# Telegram Business Pet Bot + Mini App

Бот-питомец для Telegram Business, который:
- читает переписки в чатах, где владелец подключил его через Business Mode;
- хранит все сообщения в SQLite (`pets.db`);
- отдаёт Mini App для просмотра переписок владельцем.

## Переменные окружения

| Переменная | Обязательна | Описание |
|---|---|---|
| `BOT_TOKEN` | да | токен из @BotFather |
| `PUBLIC_URL` | да (для Mini App) | HTTPS-адрес бота на Bothost, напр. `https://xxx.bothost.ru` |
| `PORT` | да (для Mini App) | порт HTTP-сервера; Bothost задаёт сам |
| `PET_DB` | нет | путь к базе, по умолчанию `/app/data/pets.db` на Bothost |
| `IMAGE_API_KEY` | нет | ключ Pollinations для ИИ-картинок |
| `TZ_HOURS` | нет | часовой пояс, по умолчанию `3` |

## Настройка бота в @BotFather

1. `/newbot` → получить `BOT_TOKEN`.
2. `/mybots` → выбрать бота → `Bot Settings` → `Business Mode` → включить.
3. `Bot Settings` → `Menu Button` → выключить (у нас своя кнопка).
4. `Group Privacy` → `Disable` (нужно, если планируешь добавлять в группы).

## Деплой на Bothost

1. Форкни/клонируй репозиторий в свой GitHub.
2. В панели Bothost создай приложение → укажи репозиторий и `main.py` как точку входа.
3. В `Environment Variables` задай:
   - `BOT_TOKEN` — из @BotFather
   - `PUBLIC_URL` — URL, который выдал Bothost (например, `https://mybot.bothost.ru`)
   - опционально `IMAGE_API_KEY`, `TZ_HOURS`, `PET_DB`
4. Bothost автоматически задаст `PORT` — HTTP-сервер стартует на нём.
5. После деплоя проверь: `https://<PUBLIC_URL>/health` → должен вернуть `{"ok": true}`.

## Как пользоваться

- В личке с ботом: `/browser` → кнопка «📱 Открыть переписки» → Mini App.
- Mini App показывает только те чаты, где ты — владелец бизнес-подключения.
- Для чатов без бизнес-подключения Mini App пуст — там нечего показывать.

## Как выгрузить данные вне Mini App

Файл `data/pets.db` — обычный SQLite. Можно забрать через панель Bothost или локально:
```bash
sqlite3 data/pets.db "SELECT * FROM biz_chats WHERE owner_id=YOUR_ID;"
sqlite3 data/pets.db "SELECT * FROM biz_messages WHERE chat_id=CHAT_ID ORDER BY date;"
