#!/bin/bash
# Speakly — запуск двойным кликом
cd "$(dirname "$0")"
source venv/bin/activate
# Загружаем API ключ из .env если есть
if [ -f .env ]; then
    export $(grep -v '^#' .env | xargs)
fi
python3 speakly.py
