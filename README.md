# OpenTG
# OpenTG

**Open-source Telegram moderation bot built with Python and aiogram 3.**

OpenTG is a multilingual moderation bot designed to help Telegram community administrators manage their groups.

## Features

- Member moderation: ban, kick and mute.
- Warning system with automatic restrictions.
- Anti-spam protection.
- Link filtering and domain whitelist.
- Moderation logs.
- Welcome messages.
- Anti-raid notifications.
- Interactive moderation panel.
- Russian and Uzbek language support.
- SQLite database for persistent settings and records.

## Requirements

- Python 3.10 or newer
- aiogram 3
- python-dotenv

## Installation

Clone the repository:

```bash
git clone https://github.com/shakhnozik75-spec/OpenTG.git
cd OpenTG
```

Install dependencies:

```bash
pip install aiogram python-dotenv
```

Create a `.env` file:

```env
BOT_TOKEN=YOUR_TELEGRAM_BOT_TOKEN
```

Start the bot:

```bash
python bot.py
```

## Security

- Never publish your Telegram bot token.
- Keep `.env` private.
- Do not upload database files containing private group information.

## Project status

Current version: **0.7.0 FINAL**

OpenTG is an independent project under development.

## Author

Created and maintained by [shakhnozik75-spec](https://github.com/shakhnozik75-spec).

## Contributions

Suggestions, bug reports and contributions are welcome through GitHub Issues and Pull Requests.
