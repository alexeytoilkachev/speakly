# 🎙 Speakly — Голосовой ввод для Mac

Говори → текст вставляется в любое приложение. Whisper (офлайн) + Claude AI редактура.

## Как работает

1. Зажми **Right Cmd (⌘)** — начинается запись
2. Говори — на экране появляется индикатор
3. Отпусти — текст распознаётся, редактируется AI и вставляется в активное поле

## Возможности

- 🧠 **Whisper** — распознавание речи офлайн (русский, английский, любой язык)
- ✨ **Claude AI** — редактура текста (пунктуация, грамматика, форматирование)
- 🎯 **Мужской род** — AI использует правильные формы
- 🌍 **Английские слова** — бренды и термины остаются латиницей (YouTube, iPhone, Speakly)
- 🔴 **Визуальный индикатор** — плавающее окно показывает статус (слушаю → думаю → готово)
- 🧹 **Убирает слова-паразиты** — эм, ну, короче, типа

## Установка

### 1. Клонируй репо
```bash
git clone https://github.com/alexeytoilkachev/speakly.git
cd speakly
```

### 2. Создай виртуальное окружение и установи зависимости
```bash
python3 -m venv venv
source venv/bin/activate
pip install faster-whisper pyaudio pynput pyobjc httpx numpy
```

### 3. Настрой API ключ Claude (опционально, для AI-редактуры)
```bash
cp .env.example .env
# Отредактируй .env и вставь свой ключ с https://console.anthropic.com/settings/keys
```

### 4. Выдай разрешения
- **System Preferences → Privacy & Security → Accessibility** → добавь Terminal
- **System Preferences → Privacy & Security → Input Monitoring** → добавь Terminal
- **System Preferences → Privacy & Security → Microphone** → добавь Terminal

### 5. Запусти
Двойной клик на `start.command` или:
```bash
source venv/bin/activate
python3 speakly.py
```

## Использование

| Клавиша | Действие |
|---------|----------|
| **Right Cmd (⌘)** зажать | Начать запись |
| **Right Cmd (⌘)** отпустить | Распознать + вставить |
| **Ctrl+C** | Выход |

## Требования

- macOS 12+
- Python 3.9+
- Микрофон

## Без Claude API

Приложение работает и без Claude API ключа — просто без AI-редактуры. Whisper сам расставляет базовую пунктуацию.
