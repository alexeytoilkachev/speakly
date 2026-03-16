#!/usr/bin/env python3
"""
Speakly — голосовой ввод текста в любое приложение на Mac.
Whisper (офлайн) + Claude AI редактура.
"""

import threading
import time
import os
import re
import sys
import math

import numpy as np
import pyaudio
from faster_whisper import WhisperModel
from pynput import keyboard

import AppKit
from AppKit import (
    NSApplication, NSWindow, NSView, NSColor, NSFont,
    NSTextField, NSBezierPath,
    NSScreen, NSTimer,
    NSWindowStyleMaskBorderless, NSBackingStoreBuffered,
    NSFloatingWindowLevel, NSPasteboard, NSPasteboardTypeString,
    NSApplicationActivationPolicyAccessory,
)
from Quartz import (
    CGEventCreateKeyboardEvent, CGEventSetFlags, CGEventPost,
    kCGHIDEventTap, kCGEventFlagMaskCommand,
)
import objc

# ─── Настройки ────────────────────────────────────────────────
WHISPER_MODEL = "base"   # base = быстро (~1-2с), small = качественнее (~4-5с)
LANGUAGE = None          # Auto-detect (RU/EN/любой)
SAMPLE_RATE = 16000
CHUNK_SIZE = 1024

CLAUDE_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
USE_AI_POLISH = bool(CLAUDE_API_KEY)

FILLER_WORDS = [
    r'\bэм+\b', r'\bам+\b', r'\bну\b', r'\bкороче\b', r'\bтипа\b',
    r'\bкак бы\b', r'\bтак сказать\b', r'\bв общем\b',
    r'\bзначит\b', r'\bэто самое\b', r'\bкак его\b',
    r'\bum+\b', r'\buh+\b', r'\bahh*\b',
]

PILL_WIDTH = 340
PILL_HEIGHT = 50
# ──────────────────────────────────────────────────────────────


def ai_polish(text):
    if not CLAUDE_API_KEY:
        return text
    try:
        import httpx
        response = httpx.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": CLAUDE_API_KEY,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json={
                "model": "claude-haiku-4-5-20251001",
                "max_tokens": 2048,
                "messages": [{"role": "user", "content": f"""Ты — редактор голосового ввода. Говорящий — мужчина. Отредактируй транскрипцию речи:
- Используй МУЖСКОЙ род (он, сделал, написал, поставил — НЕ она/сделала/написала)
- Исправь грамматику и пунктуацию
- Убери слова-паразиты (эм, ну, короче, типа, как бы)
- Английские слова, бренды и термины ВСЕГДА пиши латиницей (Speakly, YouTube, iPhone, app — НЕ кириллицей)
- Если слово звучит как английское — пиши его на английском
- Вместо длинного тире (—) используй короткое тире (-)
- Букву ё заменяй на е (всегда пиши е вместо ё)
- Сохрани смысл и стиль речи
- Не добавляй ничего от себя
- Верни ТОЛЬКО отредактированный текст, без пояснений

Транскрипция: {text}"""}],
            },
            timeout=30.0,
        )
        if response.status_code == 200:
            data = response.json()
            return data["content"][0]["text"].strip()
    except Exception as e:
        print(f"\n  ⚠️  AI polish failed: {e}", flush=True)
    return text


# ─── Плавающее окно-индикатор ─────────────────────────────────

class PillView(NSView):
    def initWithFrame_(self, frame):
        self = objc.super(PillView, self).initWithFrame_(frame)
        if self is None:
            return None
        self._state = "idle"
        self._pulse = 0.0
        return self

    def drawRect_(self, rect):
        path = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            self.bounds(), 25, 25
        )
        if self._state == "listening":
            alpha = 0.85 + 0.1 * math.sin(self._pulse)
            NSColor.colorWithRed_green_blue_alpha_(0.9, 0.2, 0.2, alpha).setFill()
        elif self._state == "thinking":
            NSColor.colorWithRed_green_blue_alpha_(0.2, 0.2, 0.2, 0.9).setFill()
        elif self._state == "done":
            NSColor.colorWithRed_green_blue_alpha_(0.15, 0.7, 0.3, 0.9).setFill()
        else:
            NSColor.colorWithRed_green_blue_alpha_(0.2, 0.2, 0.2, 0.85).setFill()
        path.fill()

    def setState_(self, state):
        self._state = state
        self.setNeedsDisplay_(True)


class OverlayWindow:
    def __init__(self):
        screen = NSScreen.mainScreen().frame()
        x = (screen.size.width - PILL_WIDTH) / 2
        y = screen.size.height - PILL_HEIGHT - 80
        frame = ((x, y), (PILL_WIDTH, PILL_HEIGHT))

        self.window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            frame, NSWindowStyleMaskBorderless, NSBackingStoreBuffered, False,
        )
        self.window.setLevel_(NSFloatingWindowLevel + 1)
        self.window.setOpaque_(False)
        self.window.setBackgroundColor_(NSColor.clearColor())
        self.window.setHasShadow_(True)
        self.window.setIgnoresMouseEvents_(True)
        self.window.setCollectionBehavior_(1 << 0 | 1 << 4)

        content_frame = ((0, 0), (PILL_WIDTH, PILL_HEIGHT))
        self.pill = PillView.alloc().initWithFrame_(content_frame)
        self.window.contentView().addSubview_(self.pill)

        label_frame = ((15, 8), (PILL_WIDTH - 30, PILL_HEIGHT - 16))
        self.label = NSTextField.alloc().initWithFrame_(label_frame)
        self.label.setBezeled_(False)
        self.label.setDrawsBackground_(False)
        self.label.setEditable_(False)
        self.label.setSelectable_(False)
        self.label.setTextColor_(NSColor.whiteColor())
        self.label.setFont_(NSFont.systemFontOfSize_weight_(13, 0.3))
        self.label.setAlignment_(1)
        self.window.contentView().addSubview_(self.label)

        self._timer = None
        self._pulse = 0

    def show_listening(self):
        self.pill.setState_("listening")
        self.label.setStringValue_("🎙  Слушаю...")
        self.window.setAlphaValue_(1.0)
        self.window.orderFrontRegardless()
        self._start_animation()

    def show_thinking(self):
        self._stop_animation()
        self.pill.setState_("thinking")
        self.label.setStringValue_("🧠  Распознаю...")
        self.pill.setNeedsDisplay_(True)

    def show_ai_polish(self):
        self.pill.setState_("thinking")
        self.label.setStringValue_("✨  AI редактура...")
        self.pill.setNeedsDisplay_(True)

    def show_done(self, text=""):
        self._stop_animation()
        self.pill.setState_("done")
        display = text[:30] + "..." if len(text) > 30 else text
        self.label.setStringValue_(f"✅  {display}")
        self.pill.setNeedsDisplay_(True)
        def hide():
            time.sleep(1.5)
            self._perform_on_main(self._hide)
        threading.Thread(target=hide, daemon=True).start()

    def show_error(self, msg="Ошибка"):
        self._stop_animation()
        self.pill.setState_("listening")
        self.label.setStringValue_(f"❌  {msg}")
        self.pill.setNeedsDisplay_(True)
        def hide():
            time.sleep(2.0)
            self._perform_on_main(self._hide)
        threading.Thread(target=hide, daemon=True).start()

    def _hide(self):
        self.window.orderOut_(None)

    def _start_animation(self):
        self._pulse = 0
        self._timer = NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
            0.05, self, objc.selector(self._animate_, signature=b'v@:@'), None, True
        )

    def _stop_animation(self):
        if self._timer:
            self._timer.invalidate()
            self._timer = None

    @objc.typedSelector(b'v@:@')
    def _animate_(self, timer):
        self._pulse += 0.15
        self.pill._pulse = self._pulse
        self.pill.setNeedsDisplay_(True)
        dots = "." * (int(self._pulse / 1.5) % 4)
        self.label.setStringValue_(f"🎙  Слушаю{dots}")

    def _perform_on_main(self, func):
        from PyObjCTools import AppHelper
        AppHelper.callAfter(func)

    def update_on_main(self, method_name, *args):
        def do():
            getattr(self, method_name)(*args)
        self._perform_on_main(do)


# ─── Основное приложение ──────────────────────────────────────

class Speakly:
    def __init__(self, overlay):
        self.overlay = overlay

        print("🎙  Speakly запускается...")
        print(f"   Загружаю Whisper ({WHISPER_MODEL})...")
        self.model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
        print("   Модель загружена!")

        if USE_AI_POLISH:
            print("   ✨ Claude AI-редактура включена")

        self.pa = pyaudio.PyAudio()
        self.is_recording = False
        self.clean_mode = False
        self.audio_frames = []
        self.record_thread = None
        self.lock = threading.Lock()
        self.session_id = 0

        print("   Готово!\n")
        self._print_instructions()

    def _print_instructions(self):
        print("=" * 55)
        print("  SPEAKLY — Голосовой ввод")
        print("=" * 55)
        print()
        print("  Right Cmd (⌘)     → зажми и говори, отпусти — вставка")
        print()
        print("  Whisper + Claude AI редактура")
        print("  Ctrl+C → выход")
        print("=" * 55)
        print()

    def start_recording(self, clean=False):
        with self.lock:
            if self.is_recording:
                return
            self.is_recording = True

        self.clean_mode = clean
        self.audio_frames = []
        self.overlay.update_on_main("show_listening")

        mode = "⌘ REC+AI" if clean else "⌥ REC"
        print(f"\r  {mode}...", end="", flush=True)

        self.record_thread = threading.Thread(target=self._record_loop, daemon=True)
        self.record_thread.start()

    def _record_loop(self):
        try:
            stream = self.pa.open(
                format=pyaudio.paInt16, channels=1,
                rate=SAMPLE_RATE, input=True,
                frames_per_buffer=CHUNK_SIZE,
            )
            while self.is_recording:
                data = stream.read(CHUNK_SIZE, exception_on_overflow=False)
                self.audio_frames.append(data)
            stream.stop_stream()
            stream.close()
        except Exception as e:
            print(f"\r  ❌ Ошибка записи: {e}", flush=True)

    def stop_recording(self):
        with self.lock:
            if not self.is_recording:
                return
            self.is_recording = False

        if self.record_thread:
            self.record_thread.join(timeout=2)

        if not self.audio_frames:
            self.overlay.update_on_main("show_error", "Нет аудио")
            print("\r  ❌ Нет аудио                    ", flush=True)
            return

        frames = self.audio_frames[:]
        clean = self.clean_mode

        self.session_id += 1
        current_session = self.session_id

        self.overlay.update_on_main("show_thinking")
        duration = len(frames) * CHUNK_SIZE / SAMPLE_RATE
        print(f"\r  ⏳ ({duration:.1f}с аудио)...           ", end="", flush=True)

        threading.Thread(
            target=self._recognize_and_paste,
            args=(frames, clean, current_session),
            daemon=True,
        ).start()

    def _recognize_and_paste(self, frames, clean, session_id):
        try:
            t0 = time.time()
            raw = b"".join(frames)
            audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

            # Whisper распознавание
            segments, info = self.model.transcribe(
                audio,
                language=LANGUAGE,
                beam_size=3,         # Быстрее чем 5
                vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=300, speech_pad_ms=200),
            )

            parts = [seg.text.strip() for seg in segments]
            text = " ".join(parts).strip()
            t_whisper = time.time() - t0

            if not text:
                self.overlay.update_on_main("show_error", "Не распознал")
                print(f"\r  ❌ Не распознал ({t_whisper:.1f}с)      ", flush=True)
                return

            if session_id != self.session_id:
                print(f"\r  ⏭  Пропущено", flush=True)
                return

            lang = info.language or "?"
            print(f"\r  ⏳ [{lang}] {t_whisper:.1f}с ", end="", flush=True)

            # Очистка филлеров (локальная, быстрая)
            for pattern in FILLER_WORDS:
                text = re.sub(pattern, '', text, flags=re.IGNORECASE)

            # AI-редактура (только Right Cmd)
            if clean and USE_AI_POLISH:
                self.overlay.update_on_main("show_ai_polish")
                print("→ AI...", end="", flush=True)
                text = ai_polish(text)

            text = re.sub(r'\s+', ' ', text).strip()

            if not text:
                self.overlay.update_on_main("show_error", "Пустой текст")
                return

            if session_id != self.session_id:
                print(f"\r  ⏭  Пропущено", flush=True)
                return

            total = time.time() - t0
            display = text[:65] + "..." if len(text) > 65 else text
            print(f"\r  ✅ ({total:.1f}с) {display}", flush=True)

            # Вставка текста
            self.overlay.update_on_main("show_done", text)
            self._paste_text(text)

        except Exception as e:
            self.overlay.update_on_main("show_error", str(e)[:30])
            print(f"\r  ❌ Ошибка: {e}", flush=True)
            import traceback
            traceback.print_exc()

    def _paste_text(self, text):
        """Вставка текста — clipboard и Cmd+V на главном потоке."""
        from PyObjCTools import AppHelper

        def set_clipboard():
            pb = NSPasteboard.generalPasteboard()
            pb.clearContents()
            pb.setString_forType_(text, NSPasteboardTypeString)
            print(f"  📋 Буфер установлен", flush=True)

        def send_cmd_v():
            event_down = CGEventCreateKeyboardEvent(None, 0x09, True)
            CGEventSetFlags(event_down, kCGEventFlagMaskCommand)
            CGEventPost(kCGHIDEventTap, event_down)
            time.sleep(0.05)
            event_up = CGEventCreateKeyboardEvent(None, 0x09, False)
            CGEventSetFlags(event_up, 0)
            CGEventPost(kCGHIDEventTap, event_up)
            print(f"  ⌨️  Cmd+V отправлен", flush=True)

        def delayed_paste():
            time.sleep(0.5)
            AppHelper.callAfter(send_cmd_v)

        # 1. Clipboard на главном потоке
        AppHelper.callAfter(set_clipboard)
        # 2. Через 0.5с Cmd+V тоже на главном потоке
        threading.Thread(target=delayed_paste, daemon=True).start()

    def cleanup(self):
        self.is_recording = False
        self.pa.terminate()

    def start_keyboard_listener(self):
        right_cmd_pressed = False
        speakly = self

        def on_press(key):
            nonlocal right_cmd_pressed
            try:
                if key == keyboard.Key.cmd_r and not right_cmd_pressed:
                    right_cmd_pressed = True
                    speakly.start_recording(clean=True)
            except AttributeError:
                pass

        def on_release(key):
            nonlocal right_cmd_pressed
            try:
                if key == keyboard.Key.cmd_r:
                    right_cmd_pressed = False
                    speakly.stop_recording()
            except AttributeError:
                pass

        listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        listener.daemon = True
        listener.start()


def main():
    # Проверяем Accessibility
    import ApplicationServices
    if not ApplicationServices.AXIsProcessTrusted():
        print("=" * 55)
        print("  ⚠️  НУЖНО РАЗРЕШЕНИЕ ACCESSIBILITY!")
        print("=" * 55)
        print()
        print("  Terminal не добавлен в Accessibility.")
        print("  Без этого текст НЕ будет вставляться.")
        print()
        print("  → System Preferences → Privacy & Security")
        print("    → Accessibility → добавь Terminal")
        print()
        print("  После этого перезапусти start.command")
        print("=" * 55)
        # Пробуем открыть настройки автоматически
        import subprocess
        subprocess.run(['open', 'x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility'])
        sys.exit(1)

    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)

    overlay = OverlayWindow()
    speakly = Speakly(overlay)
    speakly.start_keyboard_listener()

    from PyObjCTools import AppHelper
    print("  🟢 Speakly работает!\n")

    try:
        AppHelper.runEventLoop(installInterrupt=True)
    except KeyboardInterrupt:
        speakly.cleanup()
        print("\n\n  👋 Speakly выключен!")
        sys.exit(0)


if __name__ == "__main__":
    main()
