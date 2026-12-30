from __future__ import annotations

import base64
import ctypes
import faulthandler
import io
import json
import math
import os
import subprocess
import threading
import time
import tkinter as tk
from tkinter import colorchooser
from tkinter import filedialog
from tkinter import messagebox
import webbrowser
from typing import Any, Callable, Optional

from google import genai
from google.genai import types
from google.genai.errors import APIError
from groq import APIError as GroqAPIError
from groq import Groq
import mss
from PIL import Image, ImageGrab
import pyautogui

faulthandler.enable()

# =====================================================================
# CONSTANTES ET CHEMINS LOCAUX
# =====================================================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS_PATH = os.path.join(BASE_DIR, "_hobby_settings.json")
MEMORY_PY_PATH = os.path.join(BASE_DIR, "_hobby_memory.py")
AUDIT_LOG_PATH = os.path.join(BASE_DIR, "_hobby_audit.jsonl")
SHOTS_DIR = os.path.join(os.path.expanduser("~"), "Desktop", "HobbyShots")

DEFAULT_KEYS: list[str] = []

DEFAULT_MACROS: dict[str, list[dict[str, Any]]] = {
    "Focus Setup": [
        {"tool": "volume_control", "args": {"action": "mute"}},
        {"tool": "start_timer", "args": {"minutes": 25, "label": "Focus sprint"}},
    ],
    "Desk Snapshot": [
        {"tool": "snap_screenshot_file", "args": {}},
        {"tool": "network_status", "args": {}},
    ],
}

PROFILES: dict[str, dict[str, Any]] = {
    "Dev": {"dry_run": False, "dnd_mode": False, "work_minutes": 0.0, "read_screen_as_text": True},
    "Focus": {"dry_run": False, "dnd_mode": True, "work_minutes": 25.0, "read_screen_as_text": False},
    "Safe": {"dry_run": True, "dnd_mode": False, "work_minutes": 0.0, "read_screen_as_text": False},
}

DEFAULT_SETTINGS: dict[str, Any] = {
    "api_keys": list(DEFAULT_KEYS),
    "theme_name": "Cyan",
    "custom_colors": ["#0ea5e9", "#38bdf8", "#7dd3fc"],
    "sleep_timeout": 18.0,
    "max_steps": 20,
    "pyautogui_pause": 0.15,
    "dnd_mode": False,
    "dry_run": False,
    "summon_vk": 0x20,
    "enable_ctrl_m_stop": True,
    "auto_mute_on_timer": False,
    "active_window_crop": False,
    "edge_snap": True,
    "active_profile": "Dev",
    "max_message_chars": 3500,
    "warn_long_messages": True,
    "mcp_servers": {},
    "mcp_timeout_sec": 15.0,
    "macros": dict(DEFAULT_MACROS),
    "monitor_index": 1,
    "token_saver_crop": False,
    "read_screen_as_text": False,
}

MOUSE_TOOLS = {
    "click_at",
    "right_click_at",
    "double_click_at",
    "move_mouse",
    "scroll_screen",
}

BLOCKED_BROWSERS = (
    "chrome",
    "chrome.exe",
    "msedge",
    "msedge.exe",
    "edge",
    "firefox",
    "firefox.exe",
    "brave",
    "brave.exe",
    "opera",
    "opera.exe",
    "vivaldi",
    "vivaldi.exe",
    "iexplore.exe",
)

SYSTEM_RULES = (
    "You are Hobby, an OpenCode-style desktop automation agent. "
    "For casual chat, greetings, or simple questions that do not require inspecting the computer, answer directly in plain text without calling tools. "
    "Always prefer run_terminal, read_file, list_dir_files, and read_screen_text over GUI/mouse actions. "
    "Never use mouse tools (click_at, right_click_at, double_click_at, move_mouse, scroll_screen) "
    "unless a terminal command cannot solve the task; the user is prompted to approve every mouse action. "
    "When clicking is required, use a normalized 0 to 1000 grid (0,0 = top-left; 1000,1000 = bottom-right). "
    "CRITICAL LANGUAGE RULE: Always detect the exact language of the user's latest prompt and reply ONLY in that same language."
)

AUDIT_LOCK = threading.Lock()
STATE_LOCK = threading.Lock()
MCP_LOCK = threading.Lock()

ACTIVE_UI_INSTANCE: Optional["InteractiveRobotUI"] = None
LAST_REGION_SHOT: Optional[Image.Image] = None
USE_NEXT_REGION_SHOT = False

current_key_index = 0
google_client: Optional[genai.Client] = None
google_chat: Any = None
groq_client: Optional[Groq] = None
groq_history: list[dict[str, Any]] = []
active_model_name = "No API key"
MODEL_REGISTRY: dict[str, str] = {}

# =====================================================================
# JOURNALISATION, CONFIGURATION ET FENETRES WIN32
# =====================================================================

def load_settings_from_disk() -> dict[str, Any]:
    loaded_config = json.loads(json.dumps(DEFAULT_SETTINGS))
    if not os.path.exists(SETTINGS_PATH):
        return loaded_config

    try:
        with open(SETTINGS_PATH, "r", encoding="utf-8") as handle:
            raw_data = json.load(handle)
        if isinstance(raw_data, dict):
            for key, value in raw_data.items():
                if key in loaded_config:
                    loaded_config[key] = value
            if not isinstance(loaded_config.get("api_keys"), list):
                loaded_config["api_keys"] = []
            if not isinstance(loaded_config.get("macros"), dict):
                loaded_config["macros"] = dict(DEFAULT_MACROS)
            if not isinstance(loaded_config.get("mcp_servers"), dict):
                loaded_config["mcp_servers"] = {}
    except Exception as exc:
        print("Erreur chargement configuration:", exc)

    return loaded_config


def save_settings_to_disk(config_data: dict[str, Any]) -> None:
    try:
        with open(SETTINGS_PATH, "w", encoding="utf-8") as handle:
            json.dump(config_data, handle, indent=2, ensure_ascii=False)
    except Exception as exc:
        print("Erreur sauvegarde configuration:", exc)


SETTINGS = load_settings_from_disk()
API_KEYS: list[str] = list(SETTINGS["api_keys"])

pyautogui.PAUSE = float(SETTINGS.get("pyautogui_pause", 0.15))
pyautogui.FAILSAFE = True
SCREEN_WIDTH, SCREEN_HEIGHT = pyautogui.size()


def write_audit_log(tool_name: str, status_label: str, detail_text: str) -> None:
    record = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "tool": tool_name,
        "status": status_label,
        "detail": detail_text[:400],
    }
    with AUDIT_LOCK:
        try:
            with open(AUDIT_LOG_PATH, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception:
            pass


def notify_long_message(
    source_name: str,
    message_text: str,
    char_limit: int = 3500,
    ui_instance: Optional["InteractiveRobotUI"] = None,
) -> bool:
    total_chars = len(message_text)
    if total_chars <= char_limit:
        return False

    warning_text = f"Message trop long ({source_name}) : {total_chars} / {char_limit} caractères."
    write_audit_log("long_message_warning", "WARN", f"{source_name}:{total_chars}/{char_limit}")

    if ui_instance is not None:
        ui_instance.update_status(f"Long ({total_chars}c)", "#f9e2af")
        if not ui_instance.is_chat_open and not ui_instance.dnd_mode:
            ui_instance.root.after(0, lambda msg=warning_text: ui_instance.show_speech_bubble(msg))

    return True


def force_win32_topmost(widget: Optional[tk.Misc]) -> None:
    if widget is None:
        return
    try:
        if hasattr(widget, "winfo_exists") and not widget.winfo_exists():
            return
        handle_id = widget.winfo_id()
        if not handle_id:
            return

        user32 = ctypes.windll.user32
        ancestor_root = 2
        root_hwnd = user32.GetAncestor(handle_id, ancestor_root)
        if not root_hwnd:
            root_hwnd = handle_id

        hwnd_topmost = -1
        swp_nomove = 0x0002
        swp_nosize = 0x0001
        swp_noactivate = 0x0010
        gwl_exstyle = -20
        ws_ex_topmost = 0x00000008

        get_style_fn = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_style_fn = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)

        current_style = get_style_fn(root_hwnd, gwl_exstyle)
        if not (current_style & ws_ex_topmost):
            set_style_fn(root_hwnd, gwl_exstyle, current_style | ws_ex_topmost)

        user32.SetWindowPos(
            root_hwnd,
            hwnd_topmost,
            0,
            0,
            0,
            0,
            swp_nomove | swp_nosize | swp_noactivate,
        )
    except Exception:
        pass


def get_foreground_window_title() -> str:
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return "Unknown"
        text_len = user32.GetWindowTextLengthW(hwnd)
        if text_len <= 0:
            return "Untitled"
        buffer = ctypes.create_unicode_buffer(text_len + 1)
        user32.GetWindowTextW(hwnd, buffer, text_len + 1)
        cleaned = buffer.value.strip()
        return cleaned if cleaned else "Untitled"
    except Exception:
        return "Unknown"


def get_foreground_window_rect() -> Optional[dict[str, int]]:
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        width = int(rect.right - rect.left)
        height = int(rect.bottom - rect.top)
        if width < 80 or height < 80:
            return None
        return {
            "left": int(rect.left),
            "top": int(rect.top),
            "width": width,
            "height": height,
        }
    except Exception:
        return None


def get_visible_windows_list() -> list[str]:
    found_titles: list[str] = []
    try:
        user32 = ctypes.windll.user32
        enum_proc_type = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

        def callback(hwnd: Any, _lparam: Any) -> bool:
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buffer = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buffer, length + 1)
                    title = buffer.value.strip()
                    if title and title not in found_titles:
                        found_titles.append(title)
            return True

        user32.EnumWindows(enum_proc_type(callback), 0)
    except Exception:
        pass
    return found_titles[:25]


def get_monitor_count() -> int:
    try:
        with mss.mss() as capture_ctx:
            total = len(capture_ctx.monitors) - 1
            return total if total > 1 else 1
    except Exception:
        return 1


def resolve_active_monitor_index() -> int:
    if ACTIVE_UI_INSTANCE is not None:
        idx = int(ACTIVE_UI_INSTANCE.monitor_index)
        return idx if idx > 1 else 1
    idx = int(SETTINGS.get("monitor_index", 1))
    return idx if idx > 1 else 1


def get_monitor_bounds(monitor_index: Optional[int] = None) -> dict[str, int]:
    target_index = int(monitor_index) if monitor_index is not None else resolve_active_monitor_index()
    if target_index < 1:
        target_index = 1

    try:
        with mss.mss() as capture_ctx:
            if target_index < len(capture_ctx.monitors):
                mon = capture_ctx.monitors[target_index]
            elif len(capture_ctx.monitors) > 1:
                mon = capture_ctx.monitors[1]
            else:
                mon = capture_ctx.monitors[0]
            return {
                "left": int(mon["left"]),
                "top": int(mon["top"]),
                "width": int(mon["width"]),
                "height": int(mon["height"]),
            }
    except Exception:
        return {
            "left": 0,
            "top": 0,
            "width": int(SCREEN_WIDTH),
            "height": int(SCREEN_HEIGHT),
        }


def extract_text_from_image(image: Image.Image) -> str:
    try:
        import pytesseract  # type: ignore[import-not-found]

        candidate_paths = [
            r"C:\Program Files\Tesseract-OCR\tesseract.exe",
            r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            os.path.join(os.path.expanduser("~"), r"AppData\Local\Programs\Tesseract-OCR\tesseract.exe"),
        ]
        for exe_path in candidate_paths:
            if os.path.exists(exe_path):
                pytesseract.pytesseract.tesseract_cmd = exe_path
                break
        extracted = pytesseract.image_to_string(image)
        return (extracted or "").strip()
    except Exception as exc:
        print("[OCR error]:", exc)
        return ""


def read_screen_text(region_only: bool = False) -> str:
    global LAST_REGION_SHOT
    captured_image: Optional[Image.Image] = None

    if region_only and LAST_REGION_SHOT is not None:
        captured_image = LAST_REGION_SHOT
    else:
        try:
            bounds = get_monitor_bounds()
            with mss.mss() as capture_ctx:
                raw_frame = capture_ctx.grab(bounds)
                captured_image = Image.frombytes(
                    "RGB",
                    raw_frame.size,
                    raw_frame.bgra,
                    "raw",
                    "BGRX",
                )
        except Exception:
            captured_image = None

    active_title = get_foreground_window_title()
    open_windows = get_visible_windows_list()
    ocr_text = extract_text_from_image(captured_image) if captured_image is not None else ""

    lines = [f"Active window: {active_title}"]
    if open_windows:
        lines.append("Open windows: " + " | ".join(open_windows[:12]))
    if ocr_text:
        lines.append("Screen text (OCR):\n" + ocr_text[:4500])
    else:
        lines.append("(Tip: install pytesseract + Tesseract OCR for full pixel-to-text reading.)")
    return "\n".join(lines)


# =====================================================================
# PRESSE-PAPIERS ET MEMOIRE DE CONVERSATION
# =====================================================================

def clipboard_set_text(text_value: str) -> None:
    try:
        temp_root = tk.Tk()
        temp_root.withdraw()
        temp_root.clipboard_clear()
        temp_root.clipboard_append(text_value)
        temp_root.update()
        temp_root.destroy()
    except Exception:
        pass


def clipboard_get_text() -> str:
    try:
        temp_root = tk.Tk()
        temp_root.withdraw()
        try:
            content = temp_root.clipboard_get()
        except Exception:
            content = ""
        temp_root.destroy()
        return str(content)
    except Exception:
        return ""


def clipboard_get_image() -> Optional[Image.Image]:
    try:
        grabbed = ImageGrab.grabclipboard()
        if isinstance(grabbed, Image.Image):
            return grabbed.convert("RGB")
    except Exception:
        pass
    return None


def load_saved_threads() -> dict[str, Any]:
    if os.path.exists(MEMORY_PY_PATH):
        try:
            with open(MEMORY_PY_PATH, "r", encoding="utf-8") as handle:
                raw_source = handle.read()
            namespace: dict[str, Any] = {}
            exec(raw_source, namespace)
            saved = namespace.get("SAVED_THREADS")
            if isinstance(saved, dict) and saved.get("threads"):
                return saved
        except Exception:
            pass

    default_thread_id = str(int(time.time()))
    return {
        "active_id": default_thread_id,
        "threads": {
            default_thread_id: {"title": "New Chat", "messages": []},
        },
    }


def save_threads_to_disk(store: dict[str, Any]) -> None:
    try:
        with open(MEMORY_PY_PATH, "w", encoding="utf-8") as handle:
            handle.write("# Auto-generated by Hobby\n")
            handle.write(f"SAVED_THREADS = {repr(store)}\n")
    except Exception:
        pass


# =====================================================================
# OUTILS AGENT ET CLIENT MCP STDIO
# =====================================================================

def work_mode_remaining_seconds() -> float:
    if ACTIVE_UI_INSTANCE is None:
        return 0.0
    remaining = ACTIVE_UI_INSTANCE.work_mode_until - time.time()
    return remaining if remaining > 0.0 else 0.0


def work_mode_status() -> str:
    remaining = work_mode_remaining_seconds()
    if remaining <= 0.0:
        return "Work Mode is OFF."
    minutes_left = math.ceil(remaining / 60.0)
    return f"Work Mode is ON: ~{minutes_left} min remaining. Browsers are blocked."


def is_dry_run_blocked(action_description: str) -> bool:
    if ACTIVE_UI_INSTANCE is not None and ACTIVE_UI_INSTANCE.dry_run:
        ACTIVE_UI_INSTANCE.update_status(f"Dry-run: {action_description[:28]}", "#f9e2af")
        return True
    return False


def request_mouse_approval(action_name: str, detail_text: str) -> bool:
    ui = ACTIVE_UI_INSTANCE
    if ui is None:
        return False
    if ui.dry_run:
        ui.update_status(f"Dry-run mouse: {detail_text[:24]}", "#f9e2af")
        write_audit_log(action_name, "DRY-RUN", detail_text)
        return False

    decision = {"allowed": False}
    finished_event = threading.Event()

    def ask_on_main_thread() -> None:
        try:
            ui.wake_up()
            prompt_message = (
                f"Hobby wants to use the mouse:\n\n"
                f"{action_name}({detail_text})\n\n"
                f"Allow this GUI action?"
            )
            answer = messagebox.askyesno(
                "Hobby — Mouse Approval",
                prompt_message,
                parent=ui.root,
            )
            decision["allowed"] = bool(answer)
        except Exception:
            decision["allowed"] = False
        finally:
            finished_event.set()

    ui.root.after(0, ask_on_main_thread)
    finished_event.wait(timeout=120)
    status_label = "OK" if decision["allowed"] else "DENIED"
    write_audit_log(action_name, status_label, detail_text)
    return decision["allowed"]


def run_terminal(command: str, timeout_sec: int = 20) -> str:
    lower_cmd = command.lower()
    if work_mode_remaining_seconds() > 0.0:
        blocked_names = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "iexplore")
        if any(browser in lower_cmd for browser in blocked_names):
            minutes_left = math.ceil(work_mode_remaining_seconds() / 60.0)
            write_audit_log("run_terminal", "DENIED", command)
            return f"Blocked by Work Mode ({minutes_left} min left): terminal browser launch denied."

    if is_dry_run_blocked(f"cmd {command[:24]}"):
        write_audit_log("run_terminal", "DRY-RUN", command)
        return f"[DRY-RUN] Would run: {command}"

    clamped_timeout = max(1, min(int(timeout_sec), 120))
    try:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=clamped_timeout,
        )
        combined_output = proc.stdout or ""
        if proc.stderr:
            combined_output = combined_output + "\nSTDERR:\n" + proc.stderr
        combined_output = combined_output.strip() or "(no output)"

        if proc.returncode != 0 and ACTIVE_UI_INSTANCE is not None:
            ui = ACTIVE_UI_INSTANCE
            ui.root.after(0, ui.trigger_error_reaction)

        status = "OK" if proc.returncode == 0 else f"EXIT_{proc.returncode}"
        write_audit_log("run_terminal", status, command)
        return f"[exit {proc.returncode}]\n{combined_output[:6000]}"
    except subprocess.TimeoutExpired:
        write_audit_log("run_terminal", "TIMEOUT", command)
        return f"Terminal command timed out after {timeout_sec}s."
    except Exception as exc:
        write_audit_log("run_terminal", "ERROR", f"{command} -> {exc}")
        return f"Terminal error: {exc}"


def read_file(path: str, max_chars: int = 8000) -> str:
    cleaned_path = os.path.expanduser(path.strip().strip('"').strip("'"))
    if not os.path.isabs(cleaned_path):
        local_candidate = os.path.join(BASE_DIR, cleaned_path)
        if os.path.exists(local_candidate):
            cleaned_path = local_candidate
    if not os.path.exists(cleaned_path):
        return f"File not found: {cleaned_path}"

    extension = os.path.splitext(cleaned_path)[1].lower()
    bounded_chars = max(500, min(int(max_chars), 30000))

    if extension == ".docx":
        try:
            import importlib

            docx_mod = importlib.import_module("docx")
            document = docx_mod.Document(cleaned_path)
            paragraph_lines = [p.text for p in document.paragraphs if p.text.strip()]
            joined_text = "\n".join(paragraph_lines)
            return f"[{os.path.basename(cleaned_path)}]\n{joined_text[:bounded_chars]}"
        except Exception as exc:
            return f"DOCX read error (install python-docx): {exc}"

    if extension == ".pdf":
        try:
            from pypdf import PdfReader  # type: ignore[import-not-found]

            reader = PdfReader(cleaned_path)
            extracted_pages = [page.extract_text() or "" for page in reader.pages[:15]]
            joined_text = "\n".join(extracted_pages)
            return f"[{os.path.basename(cleaned_path)}]\n{joined_text[:bounded_chars]}"
        except Exception as exc:
            return f"PDF read error (install pypdf): {exc}"

    try:
        with open(cleaned_path, "r", encoding="utf-8", errors="replace") as handle:
            content = handle.read(bounded_chars)
        return f"[{os.path.basename(cleaned_path)}]\n{content}"
    except Exception as exc:
        return f"Read error: {exc}"


def list_dir_files(folder: str = ".") -> str:
    expanded = os.path.expanduser(folder.strip())
    if not os.path.isabs(expanded):
        expanded = os.path.join(BASE_DIR, expanded)
    if not os.path.isdir(expanded):
        return f"Folder not found: {expanded}"
    entries = sorted(os.listdir(expanded))[:60]
    return f"{expanded}:\n" + "\n".join(entries)


def open_system_item(target: str) -> str:
    home_dir = os.path.expanduser("~")
    folder_aliases = {
        "desktop": os.path.join(home_dir, "Desktop"),
        "bureau": os.path.join(home_dir, "Desktop"),
        "downloads": os.path.join(home_dir, "Downloads"),
        "telechargements": os.path.join(home_dir, "Downloads"),
        "documents": os.path.join(home_dir, "Documents"),
    }
    normalized_target = target.lower().strip()

    if work_mode_remaining_seconds() > 0.0:
        is_browser = normalized_target in BLOCKED_BROWSERS or any(
            name in normalized_target for name in ("chrome", "edge", "firefox", "brave", "opera")
        )
        if is_browser:
            minutes_left = math.ceil(work_mode_remaining_seconds() / 60.0)
            write_audit_log("open_system_item", "DENIED", target)
            return f"Blocked by Work Mode ({minutes_left} min left): cannot open browser '{target}'."

    resolved_target = folder_aliases.get(normalized_target, target)
    if is_dry_run_blocked(f"open {target}"):
        write_audit_log("open_system_item", "DRY-RUN", target)
        return f"[DRY-RUN] Would open: {target}"

    try:
        os.startfile(resolved_target)
    except Exception:
        subprocess.Popen(resolved_target, shell=True)

    write_audit_log("open_system_item", "OK", target)
    return f"Opened: {target}"


def open_url(url: str) -> str:
    if work_mode_remaining_seconds() > 0.0:
        minutes_left = math.ceil(work_mode_remaining_seconds() / 60.0)
        write_audit_log("open_url", "DENIED", url)
        return f"Blocked by Work Mode ({minutes_left} min left): cannot open URL '{url}'."

    final_url = url if url.startswith(("http://", "https://")) else "https://" + url
    if is_dry_run_blocked(f"url {final_url}"):
        write_audit_log("open_url", "DRY-RUN", final_url)
        return f"[DRY-RUN] Would open URL: {final_url}"

    webbrowser.open(final_url)
    write_audit_log("open_url", "OK", final_url)
    return f"Opened URL: {final_url}"


def volume_control(action: str, steps: int = 5) -> str:
    normalized = action.lower().strip()
    if is_dry_run_blocked(f"vol {normalized}"):
        return f"[DRY-RUN] Volume {normalized}."
    if normalized == "mute":
        pyautogui.press("volumemute")
        return "Audio muted/unmuted."

    key_name = "volumeup" if normalized == "up" else "volumedown"
    bounded_steps = min(max(1, int(steps)), 25)
    for _ in range(bounded_steps):
        pyautogui.press(key_name)
    return f"Volume {normalized} ({bounded_steps} steps)."


def show_desktop() -> str:
    if is_dry_run_blocked("show_desktop"):
        return "[DRY-RUN] Show desktop."
    pyautogui.hotkey("win", "d")
    return "Desktop shown."


def window_manager(action: str) -> str:
    normalized = action.lower().strip()
    if is_dry_run_blocked(f"win {normalized}"):
        return f"[DRY-RUN] Window {normalized}."

    shortcuts = {
        "snap_left": ("win", "left"),
        "snap_right": ("win", "right"),
        "maximize": ("win", "up"),
        "minimize": ("win", "down"),
        "next_screen": ("win", "shift", "right"),
        "close": ("alt", "f4"),
    }
    keys = shortcuts.get(normalized)
    if keys is None:
        return f"Unknown window action: {action}"
    pyautogui.hotkey(*keys)
    return f"Window action: {normalized}"


def toggle_focus_mode(action: str = "toggle") -> str:
    if is_dry_run_blocked("focus_mode"):
        return "[DRY-RUN] Focus mode."
    pyautogui.press("volumemute")
    pyautogui.hotkey("win", "n")
    return f"Focus mode ({action}) toggled."


def save_note(content: str, title: str = "Note") -> str:
    notes_file = os.path.join(os.path.expanduser("~"), "Desktop", "hobby_notes.txt")
    stamp = time.strftime("%Y-%m-%d %H:%M")
    with open(notes_file, "a", encoding="utf-8") as handle:
        handle.write(f"\n[{stamp}] --- {title} ---\n{content}\n")
    return f"Note '{title}' saved to Desktop/hobby_notes.txt."


def read_notes() -> str:
    notes_file = os.path.join(os.path.expanduser("~"), "Desktop", "hobby_notes.txt")
    if not os.path.exists(notes_file):
        return "No notes found yet."
    with open(notes_file, "r", encoding="utf-8") as handle:
        raw_text = handle.read()
    return f"Recent notes:\n{raw_text[-1200:]}"


def network_status() -> str:
    try:
        ping_output = subprocess.check_output(["ping", "-n", "1", "8.8.8.8"], timeout=3, text=True)
        latency_line = "Connected"
        for line in ping_output.splitlines():
            lower_line = line.lower()
            if "temps=" in lower_line or "time=" in lower_line:
                latency_line = line.strip()
                break
    except Exception:
        return "Offline: no internet connection."

    ssid_value = "Connected"
    try:
        wifi_output = subprocess.check_output(
            ["netsh", "wlan", "show", "interfaces"],
            timeout=3,
            text=True,
            errors="ignore",
        )
        for line in wifi_output.splitlines():
            if "SSID" in line and "BSSID" not in line:
                ssid_value = line.split(":", 1)[1].strip()
                break
    except Exception:
        pass

    return f"Online ({ssid_value}) - {latency_line}"


def system_stats() -> str:
    bounds = get_monitor_bounds()
    return (
        f"Screen: {bounds['width']}x{bounds['height']} | "
        f"Monitor: {resolve_active_monitor_index()} | "
        f"PID: {os.getpid()} | "
        f"Time: {time.strftime('%H:%M:%S')}"
    )


def snap_screenshot_file() -> str:
    os.makedirs(SHOTS_DIR, exist_ok=True)
    file_path = os.path.join(SHOTS_DIR, f"shot_{int(time.time())}.png")
    bounds = get_monitor_bounds()
    with mss.mss() as capture_ctx:
        raw = capture_ctx.grab(bounds)
        image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        image.save(file_path)
    return f"Screenshot saved: {file_path}"


def capture_region(x1: int, y1: int, x2: int, y2: int) -> str:
    global LAST_REGION_SHOT, USE_NEXT_REGION_SHOT
    bounds = get_monitor_bounds()
    mon_w = bounds["width"]
    mon_h = bounds["height"]
    mon_left = bounds["left"]
    mon_top = bounds["top"]

    left = mon_left + max(0, min(mon_w - 1, int((min(x1, x2) / 1000) * mon_w)))
    top = mon_top + max(0, min(mon_h - 1, int((min(y1, y2) / 1000) * mon_h)))
    right = mon_left + max(left - mon_left + 10, min(mon_w, int((max(x1, x2) / 1000) * mon_w)))
    bottom = mon_top + max(top - mon_top + 10, min(mon_h, int((max(y1, y2) / 1000) * mon_h)))

    with mss.mss() as capture_ctx:
        raw = capture_ctx.grab({"left": left, "top": top, "width": right - left, "height": bottom - top})
        image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

    with STATE_LOCK:
        LAST_REGION_SHOT = image
        if ACTIVE_UI_INSTANCE is not None and ACTIVE_UI_INSTANCE.token_saver_crop:
            USE_NEXT_REGION_SHOT = True
            return f"Region captured ({right - left}x{bottom - top}) -> queued for next step vision context."

    os.makedirs(SHOTS_DIR, exist_ok=True)
    file_path = os.path.join(SHOTS_DIR, f"crop_{int(time.time())}.png")
    image.save(file_path)
    return f"Region captured ({right - left}x{bottom - top}) -> {file_path}"


def start_timer(minutes: float, label: str = "Break reminder!") -> str:
    seconds = max(1, int(minutes * 60))
    if ACTIVE_UI_INSTANCE is not None:
        ui = ACTIVE_UI_INSTANCE
        ui.root.after(0, lambda: ui.schedule_reminder(seconds, label))
    return f"Timer set for {minutes} min: '{label}'."


def normalize_screen_xy(x: int, y: int) -> tuple[int, int]:
    bounds = get_monitor_bounds()
    real_x = bounds["left"] + int((x / 1000) * bounds["width"])
    real_y = bounds["top"] + int((y / 1000) * bounds["height"])
    if ACTIVE_UI_INSTANCE is not None:
        ui = ACTIVE_UI_INSTANCE
        ui.root.after(0, lambda px=real_x, py=real_y: ui.set_eye_target(px, py))
    return real_x, real_y


def click_at(x: int, y: int) -> str:
    real_x, real_y = normalize_screen_xy(x, y)
    if not request_mouse_approval("click_at", f"x={x}, y={y}"):
        return "Mouse action denied by user. Prefer run_terminal or file tools instead."
    pyautogui.click(real_x, real_y)
    return f"Left click at ({real_x}, {real_y})."


def right_click_at(x: int, y: int) -> str:
    real_x, real_y = normalize_screen_xy(x, y)
    if not request_mouse_approval("right_click_at", f"x={x}, y={y}"):
        return "Mouse action denied by user. Prefer run_terminal or file tools instead."
    pyautogui.rightClick(real_x, real_y)
    return f"Right click at ({real_x}, {real_y})."


def double_click_at(x: int, y: int) -> str:
    real_x, real_y = normalize_screen_xy(x, y)
    if not request_mouse_approval("double_click_at", f"x={x}, y={y}"):
        return "Mouse action denied by user. Prefer run_terminal or file tools instead."
    pyautogui.doubleClick(real_x, real_y)
    return f"Double click at ({real_x}, {real_y})."


def move_mouse(x: int, y: int) -> str:
    real_x, real_y = normalize_screen_xy(x, y)
    if not request_mouse_approval("move_mouse", f"x={x}, y={y}"):
        return "Mouse action denied by user. Prefer run_terminal or file tools instead."
    pyautogui.moveTo(real_x, real_y, duration=0.15)
    return f"Mouse moved to ({real_x}, {real_y})."


def scroll_screen(direction: str, amount: int = 500) -> str:
    if not request_mouse_approval("scroll_screen", f"direction={direction}, amount={amount}"):
        return "Mouse action denied by user. Prefer run_terminal or file tools instead."
    clicks = abs(amount) if direction.lower() == "up" else -abs(amount)
    pyautogui.scroll(clicks)
    return f"Scrolled {direction} by {abs(amount)}."


def type_text(text: str, press_enter: bool = False) -> str:
    if is_dry_run_blocked(f"type {text[:18]}"):
        return f"[DRY-RUN] Typed: {text}"
    if text.isascii():
        pyautogui.write(text, interval=0.01)
    else:
        clipboard_set_text(text)
        pyautogui.hotkey("ctrl", "v")
    if press_enter:
        pyautogui.press("enter")
    return f"Typed: {text}"


def press_key(key: str) -> str:
    if is_dry_run_blocked(f"key {key}"):
        return f"[DRY-RUN] Pressed: {key}"
    pyautogui.press(key)
    return f"Pressed: {key}"


def hotkey(keys: list[str]) -> str:
    if is_dry_run_blocked(f"hotkey {'+'.join(keys)}"):
        return f"[DRY-RUN] Hotkey: {'+'.join(keys)}"
    pyautogui.hotkey(*keys)
    return f"Hotkey: {'+'.join(keys)}"


def read_clipboard() -> str:
    return f"Clipboard: {clipboard_get_text()[:500]}"


def write_clipboard(text: str) -> str:
    clipboard_set_text(text)
    return "Clipboard updated."


def wait_seconds(seconds: float = 2.0) -> str:
    bounded = min(max(0.0, float(seconds)), 10.0)
    time.sleep(bounded)
    return f"Waited {seconds}s."


ALL_TOOLS: list[Callable[..., Any]] = [
    run_terminal,
    read_screen_text,
    read_file,
    list_dir_files,
    click_at,
    right_click_at,
    double_click_at,
    move_mouse,
    scroll_screen,
    type_text,
    press_key,
    hotkey,
    read_clipboard,
    write_clipboard,
    wait_seconds,
    open_system_item,
    open_url,
    volume_control,
    show_desktop,
    window_manager,
    toggle_focus_mode,
    save_note,
    read_notes,
    capture_region,
    work_mode_status,
    network_status,
    system_stats,
    snap_screenshot_file,
    start_timer,
]

TOOLS_MAP: dict[str, Callable[..., Any]] = {tool_fn.__name__: tool_fn for tool_fn in ALL_TOOLS}

GROQ_TOOLS: list[dict[str, Any]] = [
    {"type": "function", "function": {"name": "run_terminal", "description": "PREFERRED: Run a shell/terminal command.", "parameters": {"type": "object", "properties": {"command": {"type": "string"}, "timeout_sec": {"type": "integer"}}, "required": ["command"]}}},
    {"type": "function", "function": {"name": "read_screen_text", "description": "Read text visible on screen (OCR + open window titles) without saving a picture.", "parameters": {"type": "object", "properties": {"region_only": {"type": "boolean"}}}}},
    {"type": "function", "function": {"name": "read_file", "description": "Read a local file.", "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "max_chars": {"type": "integer"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "list_dir_files", "description": "List files inside a folder.", "parameters": {"type": "object", "properties": {"folder": {"type": "string"}}, "required": ["folder"]}}},
    {"type": "function", "function": {"name": "click_at", "description": "Mouse only (requires user approval).", "parameters": {"type": "object", "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}}, "required": ["x", "y"]}}},
    {"type": "function", "function": {"name": "right_click_at", "description": "Mouse only (requires user approval).", "parameters": {"type": "object", "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}}, "required": ["x", "y"]}}},
    {"type": "function", "function": {"name": "double_click_at", "description": "Mouse only (requires user approval).", "parameters": {"type": "object", "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}}, "required": ["x", "y"]}}},
    {"type": "function", "function": {"name": "move_mouse", "description": "Mouse only (requires user approval).", "parameters": {"type": "object", "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}}, "required": ["x", "y"]}}},
    {"type": "function", "function": {"name": "scroll_screen", "description": "Mouse only (requires user approval).", "parameters": {"type": "object", "properties": {"direction": {"type": "string", "enum": ["up", "down"]}, "amount": {"type": "integer"}}, "required": ["direction"]}}},
    {"type": "function", "function": {"name": "type_text", "description": "Type text.", "parameters": {"type": "object", "properties": {"text": {"type": "string"}, "press_enter": {"type": "boolean"}}, "required": ["text"]}}},
    {"type": "function", "function": {"name": "press_key", "description": "Press single key.", "parameters": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]}}},
    {"type": "function", "function": {"name": "hotkey", "description": "Keyboard shortcut.", "parameters": {"type": "object", "properties": {"keys": {"type": "array", "items": {"type": "string"}}}, "required": ["keys"]}}},
    {"type": "function", "function": {"name": "read_clipboard", "description": "Read clipboard.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "write_clipboard", "description": "Copy text to clipboard.", "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}},
    {"type": "function", "function": {"name": "wait_seconds", "description": "Wait seconds.", "parameters": {"type": "object", "properties": {"seconds": {"type": "number"}}, "required": ["seconds"]}}},
    {"type": "function", "function": {"name": "open_system_item", "description": "Open folder or app.", "parameters": {"type": "object", "properties": {"target": {"type": "string"}}, "required": ["target"]}}},
    {"type": "function", "function": {"name": "open_url", "description": "Open URL in browser.", "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}}},
    {"type": "function", "function": {"name": "volume_control", "description": "Control volume.", "parameters": {"type": "object", "properties": {"action": {"type": "string", "enum": ["up", "down", "mute"]}, "steps": {"type": "integer"}}, "required": ["action"]}}},
    {"type": "function", "function": {"name": "show_desktop", "description": "Show Windows desktop.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "window_manager", "description": "Manage active window.", "parameters": {"type": "object", "properties": {"action": {"type": "string", "enum": ["snap_left", "snap_right", "maximize", "minimize", "next_screen", "close"]}}, "required": ["action"]}}},
    {"type": "function", "function": {"name": "toggle_focus_mode", "description": "Toggle Focus mode.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "save_note", "description": "Save a note.", "parameters": {"type": "object", "properties": {"content": {"type": "string"}, "title": {"type": "string"}}, "required": ["content"]}}},
    {"type": "function", "function": {"name": "read_notes", "description": "Read saved notes.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "capture_region", "description": "Capture a screen crop.", "parameters": {"type": "object", "properties": {"x1": {"type": "integer"}, "y1": {"type": "integer"}, "x2": {"type": "integer"}, "y2": {"type": "integer"}}, "required": ["x1", "y1", "x2", "y2"]}}},
    {"type": "function", "function": {"name": "work_mode_status", "description": "Check Work Mode status.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "network_status", "description": "Check Wi-Fi and Internet latency.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "system_stats", "description": "Check screen resolution and process info.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "snap_screenshot_file", "description": "Save a screenshot.", "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "start_timer", "description": "Start a timer.", "parameters": {"type": "object", "properties": {"minutes": {"type": "number"}, "label": {"type": "string"}}, "required": ["minutes"]}}},
]


class MCPStdioClient:
    def __init__(self, name: str, command: str, args: Optional[list[str]] = None) -> None:
        self.name = name
        self.command = command
        self.args = list(args) if args is not None else []
        self.proc: Optional[subprocess.Popen[str]] = None
        self._req_id = 0
        self._io_lock = threading.Lock()

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    def _rpc(self, method: str, params: Optional[dict[str, Any]] = None, timeout: float = 15.0) -> dict[str, Any]:
        if self.proc is None or self.proc.poll() is not None or self.proc.stdin is None or self.proc.stdout is None:
            raise RuntimeError(f"MCP server '{self.name}' is not running.")

        request_id = self._next_id()
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            payload["params"] = params

        with self._io_lock:
            self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
            deadline = time.time() + timeout
            while time.time() < deadline:
                raw_line = self.proc.stdout.readline()
                if not raw_line:
                    break
                cleaned_line = raw_line.strip()
                if not cleaned_line:
                    continue
                try:
                    message = json.loads(cleaned_line)
                except Exception:
                    continue
                if message.get("id") == request_id:
                    if "error" in message:
                        raise RuntimeError(str(message["error"]))
                    result = message.get("result")
                    return result if isinstance(result, dict) else {}

        raise TimeoutError(f"MCP timeout on '{self.name}.{method}'")

    def _notify(self, method: str, params: Optional[dict[str, Any]] = None) -> None:
        if self.proc is None or self.proc.poll() is not None or self.proc.stdin is None:
            return
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        with self._io_lock:
            self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()

    def start_and_list_tools(self, timeout: float = 15.0) -> list[dict[str, Any]]:
        command_argv = [self.command, *self.args]
        self.proc = subprocess.Popen(
            command_argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self._rpc(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "HobbyAI", "version": "1.0"},
            },
            timeout=timeout,
        )
        self._notify("notifications/initialized")
        response = self._rpc("tools/list", {}, timeout=timeout)
        tools_list = response.get("tools") or []
        return [item for item in tools_list if isinstance(item, dict) and item.get("name")]

    def call_tool(self, tool_name: str, arguments: dict[str, Any], timeout: float = 20.0) -> str:
        response = self._rpc("tools/call", {"name": tool_name, "arguments": arguments}, timeout=timeout)
        content = response.get("content")
        if isinstance(content, list):
            chunks: list[str] = []
            for entry in content:
                if isinstance(entry, dict) and entry.get("type") == "text":
                    chunks.append(str(entry.get("text", "")))
                else:
                    chunks.append(json.dumps(entry, ensure_ascii=False))
            return "\n".join(chunks).strip() or "OK."
        return json.dumps(response, ensure_ascii=False)

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=2)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None


class MCPManager:
    def __init__(self) -> None:
        self.clients: dict[str, MCPStdioClient] = {}
        self.registered_names: list[str] = []

    def stop_all(self) -> None:
        for client in self.clients.values():
            client.stop()
        self.clients.clear()

    def reload_from_settings(self, config_data: dict[str, Any]) -> list[str]:
        with MCP_LOCK:
            self.stop_all()

            for old_name in self.registered_names:
                TOOLS_MAP.pop(old_name, None)
                GROQ_TOOLS[:] = [
                    entry for entry in GROQ_TOOLS
                    if entry.get("function", {}).get("name") != old_name
                ]
                ALL_TOOLS[:] = [
                    fn for fn in ALL_TOOLS
                    if getattr(fn, "__name__", "") != old_name
                ]
            self.registered_names.clear()

            servers = config_data.get("mcp_servers") or {}
            timeout_value = float(config_data.get("mcp_timeout_sec", 15.0))
            loaded_labels: list[str] = []

            for server_name, server_cfg in servers.items():
                if not isinstance(server_cfg, dict) or not server_cfg.get("enabled", True):
                    continue
                executable = str(server_cfg.get("command", "")).strip()
                argv_list = [str(arg) for arg in (server_cfg.get("args") or [])]
                if not executable:
                    continue

                try:
                    client = MCPStdioClient(server_name, executable, argv_list)
                    discovered_tools = client.start_and_list_tools(timeout=timeout_value)
                    self.clients[server_name] = client

                    for tool_definition in discovered_tools:
                        raw_name = str(tool_definition["name"])
                        registered_name = f"mcp_{server_name}_{raw_name}"
                        input_schema = tool_definition.get("inputSchema") or {"type": "object", "properties": {}}
                        description = str(tool_definition.get("description") or f"MCP tool {server_name}.{raw_name}")
                        wrapper = self._build_wrapper(client, raw_name, registered_name, description, timeout_value)
                        TOOLS_MAP[registered_name] = wrapper
                        ALL_TOOLS.append(wrapper)
                        GROQ_TOOLS.append(
                            {
                                "type": "function",
                                "function": {
                                    "name": registered_name,
                                    "description": f"[MCP:{server_name}] {description}",
                                    "parameters": input_schema,
                                },
                            }
                        )
                        self.registered_names.append(registered_name)
                        loaded_labels.append(registered_name)
                except Exception as exc:
                    write_audit_log("mcp_load", "ERROR", f"{server_name}: {exc}")
                    print(f"[MCP {server_name} error]:", exc)

            return loaded_labels

    def _build_wrapper(
        self,
        client: MCPStdioClient,
        raw_tool_name: str,
        registered_name: str,
        description: str,
        timeout_value: float,
    ) -> Callable[..., str]:
        def mcp_tool_callable(**kwargs: Any) -> str:
            if is_dry_run_blocked(f"mcp {registered_name}"):
                write_audit_log(registered_name, "DRY-RUN", json.dumps(kwargs, ensure_ascii=False))
                return f"[DRY-RUN] Would call {registered_name}"
            try:
                call_timeout = timeout_value if timeout_value > 10.0 else 10.0
                output = client.call_tool(raw_tool_name, kwargs, timeout=call_timeout)
                write_audit_log(registered_name, "OK", raw_tool_name)
                return output[:6000]
            except Exception as exc:
                write_audit_log(registered_name, "ERROR", f"{raw_tool_name}: {exc}")
                return f"MCP error ({registered_name}): {exc}"

        mcp_tool_callable.__name__ = registered_name
        mcp_tool_callable.__doc__ = description
        return mcp_tool_callable


MCP_MANAGER = MCPManager()

# =====================================================================
# FOURNISSEURS LLM (GOOGLE GENAI + GROQ)
# =====================================================================

def discover_all_models() -> None:
    global MODEL_REGISTRY
    discovered: dict[str, str] = {}

    if not API_KEYS:
        with STATE_LOCK:
            MODEL_REGISTRY.clear()
        return

    groq_api_key = next((candidate for candidate in API_KEYS if candidate.startswith("gsk_")), None)
    if groq_api_key:
        try:
            temp_groq = Groq(api_key=groq_api_key)
            model_items = sorted(temp_groq.models.list().data, key=lambda item: item.id)
            excluded_tokens = ("whisper", "tts", "guard", "orpheus", "playai", "safeguard")
            for item in model_items:
                lower_id = item.id.lower()
                if not any(token in lower_id for token in excluded_tokens):
                    discovered[f"groq:{item.id}"] = "groq"
        except Exception:
            discovered["groq:meta-llama/llama-4-scout-17b-16e-instruct"] = "groq"
            discovered["groq:openai/gpt-oss-120b"] = "groq"

    google_api_key = next((candidate for candidate in API_KEYS if not candidate.startswith("gsk_")), None)
    if google_api_key:
        try:
            is_vertex_key = google_api_key.startswith("AQ.")
            temp_google = genai.Client(vertexai=is_vertex_key, api_key=google_api_key)
            excluded_google = ("embedding", "imagen", "veo", "tts", "audio", "robotics", "computer-use")
            for model_info in temp_google.models.list():
                supported = model_info.supported_actions or []
                if model_info.name and "gemini" in model_info.name and "generateContent" in supported:
                    clean_name = model_info.name.replace("models/", "")
                    if not any(token in clean_name for token in excluded_google):
                        discovered[f"google:{clean_name}"] = "google"
        except Exception:
            discovered["google:gemini-2.5-flash"] = "google"
            discovered["google:gemini-2.5-pro"] = "google"

    with STATE_LOCK:
        MODEL_REGISTRY.clear()
        MODEL_REGISTRY.update(discovered)


def init_provider(api_key: str, forced_model: Optional[str] = None) -> None:
    global google_client, google_chat, groq_client, groq_history, active_model_name

    with STATE_LOCK:
        if api_key.startswith("gsk_"):
            groq_client = Groq(api_key=api_key)
            if forced_model:
                active_model_name = forced_model
            else:
                try:
                    available_ids = [item.id for item in groq_client.models.list().data]
                except Exception:
                    available_ids = []
                preferred_models = [
                    "meta-llama/llama-4-scout-17b-16e-instruct",
                    "openai/gpt-oss-120b",
                ]
                chosen_model = next((m for m in preferred_models if m in available_ids), None)
                if chosen_model is None:
                    chosen_model = available_ids[0] if available_ids else "meta-llama/llama-4-scout-17b-16e-instruct"
                active_model_name = chosen_model
            groq_history = [{"role": "system", "content": SYSTEM_RULES}]
        else:
            is_vertex_key = api_key.startswith("AQ.")
            google_client = genai.Client(vertexai=is_vertex_key, api_key=api_key)
            if forced_model:
                active_model_name = forced_model
            else:
                candidate_models: list[str] = []
                try:
                    for model_info in google_client.models.list():
                        supported = model_info.supported_actions or []
                        if model_info.name and "gemini" in model_info.name and "generateContent" in supported:
                            clean_name = model_info.name.replace("models/", "")
                            if not any(t in clean_name for t in ("embedding", "imagen", "veo", "tts", "audio")):
                                candidate_models.append(clean_name)
                    candidate_models.sort(key=lambda name: ("flash" in name, name), reverse=True)
                except Exception:
                    candidate_models = ["gemini-2.5-flash", "gemini-2.0-flash"]
                active_model_name = candidate_models[0] if candidate_models else "gemini-2.5-flash"

            gen_config = types.GenerateContentConfig(
                system_instruction=SYSTEM_RULES,
                tools=ALL_TOOLS,
                temperature=0.1,
            )
            google_chat = google_client.chats.create(model=active_model_name, config=gen_config)


def select_manual_model(registry_label: str) -> None:
    global current_key_index
    with STATE_LOCK:
        provider_kind = MODEL_REGISTRY.get(registry_label)
    if not provider_kind or ":" not in registry_label:
        return

    raw_model_name = registry_label.split(":", 1)[1]
    for index, api_key in enumerate(API_KEYS):
        if provider_kind == "groq" and api_key.startswith("gsk_"):
            current_key_index = index
            init_provider(api_key, forced_model=raw_model_name)
            return
        if provider_kind == "google" and not api_key.startswith("gsk_"):
            current_key_index = index
            init_provider(api_key, forced_model=raw_model_name)
            return


def reset_memory() -> None:
    if API_KEYS:
        bounded_index = min(current_key_index, len(API_KEYS) - 1)
        init_provider(API_KEYS[bounded_index], forced_model=active_model_name)


def image_to_base64(image: Image.Image) -> str:
    working_copy = image.copy()
    working_copy.thumbnail((1280, 720))
    buffer = io.BytesIO()
    working_copy.save(buffer, format="JPEG", quality=60)
    return base64.b64encode(buffer.getvalue()).decode("utf-8")


def extract_google_text(response: Any) -> str:
    direct_text = (getattr(response, "text", None) or "").strip()
    if direct_text:
        return direct_text

    collected_parts: list[str] = []
    for candidate in getattr(response, "candidates", None) or []:
        content = getattr(candidate, "content", None)
        for part in getattr(content, "parts", None) or []:
            part_text = getattr(part, "text", None)
            if part_text:
                collected_parts.append(part_text)
    return "\n".join(collected_parts).strip()


def run_groq_turn(
    screenshot: Optional[Image.Image],
    prompt: str,
    allow_tools: bool = True,
) -> Optional[str]:
    global groq_history
    if groq_client is None:
        raise RuntimeError("Groq client not initialized.")

    supports_vision = screenshot is not None and (
        "vision" in active_model_name.lower() or "llama-4" in active_model_name.lower()
    )
    if supports_vision and screenshot is not None:
        encoded_jpg = image_to_base64(screenshot)
        user_payload: Any = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded_jpg}"}},
        ]
    else:
        user_payload = prompt

    with STATE_LOCK:
        groq_history.append({"role": "user", "content": user_payload})
        groq_history = groq_history[:1] + groq_history[-24:]

    for _round in range(6):
        with STATE_LOCK:
            snapshot_messages = list(groq_history)
            snapshot_model = active_model_name

        request_kwargs: dict[str, Any] = {
            "model": snapshot_model,
            "messages": snapshot_messages,
            "temperature": 0.1,
        }
        if allow_tools:
            request_kwargs["tools"] = GROQ_TOOLS
            request_kwargs["tool_choice"] = "auto"

        completion = groq_client.chat.completions.create(**request_kwargs)
        assistant_msg = completion.choices[0].message

        if allow_tools and assistant_msg.tool_calls:
            serialized_calls = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.function.name, "arguments": call.function.arguments},
                }
                for call in assistant_msg.tool_calls
            ]
            with STATE_LOCK:
                groq_history.append(
                    {"role": "assistant", "content": assistant_msg.content or "", "tool_calls": serialized_calls}
                )

            for call in assistant_msg.tool_calls:
                func_name = call.function.name
                try:
                    parsed_args = json.loads(call.function.arguments or "{}")
                except Exception:
                    parsed_args = {}

                target_fn = TOOLS_MAP.get(func_name)
                if target_fn is None:
                    tool_result = f"Unknown tool: {func_name}"
                else:
                    try:
                        tool_result = target_fn(**parsed_args)
                    except TypeError:
                        tool_result = target_fn()
                    except Exception as tool_exc:
                        tool_result = f"Tool error: {tool_exc}"

                with STATE_LOCK:
                    groq_history.append(
                        {"role": "tool", "tool_call_id": call.id, "name": func_name, "content": str(tool_result)}
                    )
            continue

        reply_text = (assistant_msg.content or "").strip()
        if not reply_text:
            with STATE_LOCK:
                summary_messages = list(groq_history) + [
                    {"role": "user", "content": "Give a short final answer now without calling more tools."}
                ]
            summary_completion = groq_client.chat.completions.create(
                model=snapshot_model,
                messages=summary_messages,  # type: ignore[arg-type]
                temperature=0.2,
            )
            reply_text = (summary_completion.choices[0].message.content or "Done.").strip()

        with STATE_LOCK:
            groq_history.append({"role": "assistant", "content": reply_text})
        return reply_text

    with STATE_LOCK:
        final_messages = list(groq_history) + [
            {"role": "user", "content": "Summarize what was done in one short message."}
        ]
    final_completion = groq_client.chat.completions.create(
        model=active_model_name,
        messages=final_messages,  # type: ignore[arg-type]
        temperature=0.2,
    )
    final_reply = (final_completion.choices[0].message.content or "Done.").strip()
    with STATE_LOCK:
        groq_history.append({"role": "assistant", "content": final_reply})
    return final_reply


def send_with_fallback(
    screenshot: Optional[Image.Image],
    prompt: str,
    status_callback: Callable[[str, str], None],
    sync_ui_callback: Optional[Callable[[], None]] = None,
    allow_tools: bool = True,
) -> Optional[str]:
    global current_key_index
    if not API_KEYS:
        raise RuntimeError("No API keys configured.")

    while current_key_index < len(API_KEYS):
        key = API_KEYS[current_key_index]
        try:
            if key.startswith("gsk_"):
                return run_groq_turn(screenshot, prompt, allow_tools=allow_tools)

            if google_chat is None:
                raise RuntimeError("Google chat not initialized.")

            payload: Any = [screenshot, prompt] if screenshot is not None else prompt
            if allow_tools:
                response = google_chat.send_message(payload)
            else:
                if google_client is None:
                    raise RuntimeError("Google client not initialized.")
                config = types.GenerateContentConfig(system_instruction=SYSTEM_RULES, temperature=0.2)
                response = google_client.models.generate_content(
                    model=active_model_name,
                    contents=payload,
                    config=config,
                )

            text_reply = extract_google_text(response)
            if text_reply:
                return text_reply

            if allow_tools:
                followup = google_chat.send_message("Give a short direct text reply now.")
                followup_text = extract_google_text(followup)
                if followup_text:
                    return followup_text

            return "OK."
        except (APIError, GroqAPIError, Exception) as exc:
            print(f"[Key #{current_key_index + 1} Error]: {exc}")
            if ACTIVE_UI_INSTANCE is not None:
                ui = ACTIVE_UI_INSTANCE
                ui.root.after(0, ui.trigger_error_reaction)

            current_key_index += 1
            if current_key_index >= len(API_KEYS):
                raise RuntimeError("All API keys exhausted.")

            status_callback(f"Switching -> Key #{current_key_index + 1}...", "#fbbf24")
            init_provider(API_KEYS[current_key_index])
            if sync_ui_callback is not None:
                sync_ui_callback()

    return None


def boot_background_services() -> None:
    global active_model_name
    try:
        MCP_MANAGER.reload_from_settings(SETTINGS)
        discover_all_models()
        if API_KEYS:
            init_provider(API_KEYS[0])
        else:
            with STATE_LOCK:
                active_model_name = "No API key"
        if ACTIVE_UI_INSTANCE is not None:
            ACTIVE_UI_INSTANCE.sync_model_dropdown()
    except Exception as exc:
        print("Boot error:", exc)


threading.Thread(target=boot_background_services, daemon=True).start()

# =====================================================================
# INTERFACE ROBOT FLOTTANT
# =====================================================================

class InteractiveRobotUI:
    def __init__(self) -> None:
        global ACTIVE_UI_INSTANCE
        ACTIVE_UI_INSTANCE = self

        self._initialize_window_and_geometry()
        self._initialize_state_variables()
        self._initialize_themes_and_threads()
        self._build_robot_canvas()
        self._build_control_bar()
        self._init_floor_shadow_window()

        self._enforce_all_topmost()
        threading.Thread(target=self.register_global_hotkey, daemon=True).start()
        self.animate_loop()

    def _initialize_window_and_geometry(self) -> None:
        self.root = tk.Tk()
        self.root.title("Hobby AI")
        self.root.attributes("-topmost", True)
        self.root.overrideredirect(True)

        self.trans_color = "#010101"
        self.root.configure(bg=self.trans_color)
        self.root.attributes("-transparentcolor", self.trans_color)

        self.robot_w = 152
        self.robot_h = 136
        self.bar_w = 740
        self.bar_h = 114

        self.monitor_index = max(1, int(SETTINGS.get("monitor_index", 1)))
        monitor_bounds = get_monitor_bounds(self.monitor_index)
        start_x = monitor_bounds["left"] + max(50, monitor_bounds["width"] - self.robot_w - 40)
        start_y = monitor_bounds["top"] + max(50, monitor_bounds["height"] - self.robot_h - 60)
        self.root.geometry(f"{self.robot_w}x{self.robot_h}+{start_x}+{start_y}")

    def _initialize_state_variables(self) -> None:
        self.last_mouse_pos: tuple[int, int] = tuple(self.root.winfo_pointerxy())
        self.last_mouse_move_time = time.time()
        self.cached_caret_pos: Optional[tuple[int, int]] = None
        self.last_typing_time = 0.0
        self._anim_after_id: Optional[str] = None
        self._eye_target: Optional[tuple[int, int]] = None
        self._eye_target_until = 0.0
        self._topmost_tick = 0.0
        self._next_yawn_at = time.time() + 35.0

        self.is_expanded = False
        self.is_running = False
        self.is_paused = False
        self.stop_requested = False
        self.current_step = 0
        self.is_hovered = False
        self.dragged = False
        self.scale = 1.0
        self.target_scale = 1.0
        self.rotation_angle = 0.0
        self.anim_tick = 0.0

        self.wave_timer = 0.0
        self.is_hanging = False
        self.hang_swing = 0.0
        self.is_grounded = False
        self.hover_offset = 0.0
        self.error_flash_timer = 0.0

        self.dnd_mode = bool(SETTINGS.get("dnd_mode", False))
        self.dry_run = bool(SETTINGS.get("dry_run", False))
        self.summon_vk = int(SETTINGS.get("summon_vk", 0x20))
        self.enable_ctrl_m_stop = bool(SETTINGS.get("enable_ctrl_m_stop", True))
        self.auto_mute_on_timer = bool(SETTINGS.get("auto_mute_on_timer", False))
        self.active_window_crop = bool(SETTINGS.get("active_window_crop", False))
        self.edge_snap = bool(SETTINGS.get("edge_snap", True))
        self.active_profile = str(SETTINGS.get("active_profile", "Dev"))
        self.max_message_chars = int(SETTINGS.get("max_message_chars", 3500))
        self.warn_long_message = bool(SETTINGS.get("warn_long_messages", True))
        self.macros: dict[str, list[dict[str, Any]]] = dict(SETTINGS.get("macros", DEFAULT_MACROS))
        self.token_saver_crop = bool(SETTINGS.get("token_saver_crop", False))
        self.read_screen_as_text = bool(SETTINGS.get("read_screen_as_text", False))
        self.work_mode_until = 0.0
        self._work_status_tick = 0.0
        self._work_enforce_tick = 0.0

        self.last_interaction = time.time()
        self.sleep_timeout = float(SETTINGS.get("sleep_timeout", 18.0))
        self.max_steps = int(SETTINGS.get("max_steps", 20))
        self.is_sleeping = False
        self.sleeping_on_chat = False
        self.sleeping_on_bar = False
        self.bar_sleep_progress = 0.0
        self.yawn_timer = 0.0
        self.shake_energy = 0.0
        self.dizzy_timer = 0.0
        self.snap_shake_timer = 0.0
        self.head_turn_3d = 0.0
        self.head_pitch_3d = 0.0
        self.impact_stars: list[dict[str, Any]] = []
        self.last_wall_hit = 0.0
        self.zzz_particles: list[dict[str, Any]] = []
        self._zzz_spawn_accum = 0.0

        self.cmd_history: list[str] = []
        self.history_idx = -1
        self.speech_bubble: Optional[tk.Toplevel] = None
        self.settings_win: Optional[tk.Toplevel] = None
        self.mcp_win: Optional[tk.Toplevel] = None
        self.grid_win: Optional[tk.Toplevel] = None
        self.chat_search_var: Optional[tk.StringVar] = None
        self.chat_role_var: Optional[tk.StringVar] = None
        self.chat_date_var: Optional[tk.StringVar] = None
        self.start_x = 0
        self.start_y = 0
        self.last_drag_x = 0
        self.last_drag_y = 0
        self.shadow_win: Optional[tk.Toplevel] = None
        self.shadow_canvas: Optional[tk.Canvas] = None
        self.chat_win: Optional[tk.Toplevel] = None
        self.is_chat_open = False
        self.work_btn: Optional[tk.Button] = None

    def _initialize_themes_and_threads(self) -> None:
        custom_palette = SETTINGS.get("custom_colors", ["#0ea5e9", "#38bdf8", "#7dd3fc"])
        self.themes: dict[str, tuple[str, str, str]] = {
            "Cyan": ("#0ea5e9", "#38bdf8", "#7dd3fc"),
            "Emerald": ("#10b981", "#34d399", "#6ee7b7"),
            "Purple": ("#8b5cf6", "#a78bfa", "#c4b5fd"),
            "Sunset": ("#f43f5e", "#fb7185", "#fda4af"),
            "Custom": (custom_palette[0], custom_palette[1], custom_palette[2]),
        }
        chosen_theme = str(SETTINGS.get("theme_name", "Cyan"))
        self.current_theme = chosen_theme if chosen_theme in self.themes else "Cyan"
        self.thread_store = load_saved_threads()

    def _build_robot_canvas(self) -> None:
        self.canvas = tk.Canvas(
            self.root,
            width=self.robot_w,
            height=self.robot_h,
            bg=self.trans_color,
            highlightthickness=0,
            cursor="hand2",
        )
        self.canvas.pack(fill="both", expand=True)

        self.canvas.bind("<Enter>", self.on_enter)
        self.canvas.bind("<Leave>", self.on_leave)
        self.canvas.bind("<ButtonPress-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Button-3>", self.on_right_click)
        self.root.bind("<Map>", lambda _e: self._enforce_all_topmost())
        self.root.bind("<FocusIn>", lambda _e: self._enforce_all_topmost())

    def _build_control_bar(self) -> None:
        _, hover_color, _ = self.themes[self.current_theme]
        self.bar_win = tk.Toplevel(self.root)
        self.bar_win.attributes("-topmost", True)
        self.bar_win.overrideredirect(True)
        self.bar_win.configure(bg=hover_color)
        self.bar_win.withdraw()

        self.panel = tk.Frame(self.bar_win, bg="#1e1e2e")
        self.panel.pack(fill="both", expand=True, padx=1, pady=1)

        top_row = tk.Frame(self.panel, bg="#181825")
        top_row.pack(fill="x", side="top")

        self.status_label = tk.Label(top_row, text="Ready", fg="#a6e3a1", bg="#181825", font=("Segoe UI", 8, "bold"))
        self.status_label.pack(side="left", padx=(8, 6), pady=2)

        self.mon_btn = tk.Button(
            top_row,
            text=f"M{self.monitor_index}",
            command=self.cycle_monitor,
            bg="#313244",
            fg="#f9e2af",
            activebackground="#45475a",
            activeforeground="#ffffff",
            bd=0,
            padx=6,
            pady=1,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.mon_btn.pack(side="left", padx=2, pady=2)

        self.model_btn = tk.Button(
            top_row,
            text=self.get_short_model_label(),
            command=self.open_model_menu,
            bg="#313244",
            fg="#cdd6f4",
            activebackground="#45475a",
            activeforeground="#ffffff",
            bd=0,
            padx=8,
            pady=1,
            font=("Segoe UI", 8),
            cursor="hand2",
        )
        self.model_btn.pack(side="left", padx=2, pady=2)

        self.profile_btn = tk.Button(
            top_row,
            text=self.active_profile,
            command=self.cycle_profile,
            bg="#313244",
            fg="#a6e3a1",
            activebackground="#45475a",
            activeforeground="#ffffff",
            bd=0,
            padx=6,
            pady=1,
            font=("Segoe UI", 8, "bold"),
            cursor="hand2",
        )
        self.profile_btn.pack(side="left", padx=2, pady=2)

        tk.Button(top_row, text="↻", command=self.on_refresh_models, bg="#181825", fg="#a6e3a1", bd=0, font=("Segoe UI", 9, "bold"), cursor="hand2").pack(side="left", padx=3)
        tk.Button(top_row, text="Prefs", command=self.open_settings_window, bg="#313244", fg="#f9e2af", bd=0, padx=6, pady=1, font=("Segoe UI", 8, "bold"), cursor="hand2").pack(side="left", padx=3)
        tk.Button(top_row, text="🔌 MCP", command=self.open_mcp_manager_window, bg="#313244", fg="#cba6f7", bd=0, padx=6, pady=1, font=("Segoe UI", 8, "bold"), cursor="hand2").pack(side="left", padx=3)
        tk.Button(top_row, text="💬 Chat", command=self.toggle_chat_window, bg="#313244", fg="#89b4fa", bd=0, padx=6, pady=1, font=("Segoe UI", 8, "bold"), cursor="hand2").pack(side="left", padx=4)
        tk.Button(top_row, text="X", command=self.quit_app, bg="#181825", fg="#f38ba8", bd=0, font=("Segoe UI", 8, "bold"), cursor="hand2").pack(side="right", padx=6)
        tk.Button(top_row, text="Reset", command=self.on_reset_memory, bg="#181825", fg="#89b4fa", bd=0, font=("Segoe UI", 8), cursor="hand2").pack(side="right", padx=4)

        bottom_row = tk.Frame(self.panel, bg="#1e1e2e")
        bottom_row.pack(fill="both", expand=True, padx=6, pady=(6, 4))

        self.entry = tk.Entry(bottom_row, bg="#313244", fg="#cdd6f4", insertbackground="white", font=("Segoe UI", 10), relief="flat")
        self.entry.pack(side="left", fill="both", expand=True, ipady=4, padx=(0, 6))
        self.entry.bind("<Return>", lambda _e: self.on_send())
        self.entry.bind("<Escape>", lambda _e: self.emergency_stop())
        self.entry.bind("<Key>", lambda _e: self.wake_up())
        self.entry.bind("<Up>", self.history_up)
        self.entry.bind("<Down>", self.history_down)

        self.pause_btn = tk.Button(bottom_row, text="Pause", command=self.toggle_pause, bg="#313244", fg="#f9e2af", font=("Segoe UI", 9, "bold"), relief="flat", padx=8, cursor="hand2")
        self.pause_btn.pack(side="right", fill="y", padx=(0, 4))

        self.action_btn = tk.Button(bottom_row, text="Go", command=self.on_action_btn, bg=hover_color, fg="#11111b", font=("Segoe UI", 10, "bold"), relief="flat", padx=12, cursor="hand2")
        self.action_btn.pack(side="right", fill="y")

        quick_row = tk.Frame(self.panel, bg="#1e1e2e")
        quick_row.pack(fill="x", padx=6, pady=(0, 5))

        quick_buttons: list[tuple[str, Callable[[], None], Optional[str]]] = [
            ("🎯 Work", self.open_work_mode_dialog, "work"),
            ("📖 Read", self.quick_read_screen, None),
            ("📋 Clip", self.send_clipboard_to_chat, None),
            ("📄 File", self.pick_and_read_file, None),
            ("⚡ Macros", self.open_macros_menu, None),
            ("# Grid", self.show_grid_overlay, None),
            ("5m", lambda: self.start_preset_timer(5), None),
            ("15m", lambda: self.start_preset_timer(15), None),
            ("45m", lambda: self.start_preset_timer(45), None),
            ("🔇 Mute", lambda: self.run_quick_command("Mute audio"), None),
        ]
        for label, handler, tag in quick_buttons:
            btn = tk.Button(quick_row, text=label, command=handler, bg="#313244", fg="#bac2de", activebackground="#45475a", activeforeground="#ffffff", bd=0, padx=5, pady=1, font=("Segoe UI", 7, "bold"), cursor="hand2")
            btn.pack(side="left", padx=1)
            if tag == "work":
                self.work_btn = btn

    def _init_floor_shadow_window(self) -> None:
        shadow = tk.Toplevel(self.root)
        shadow.attributes("-topmost", True)
        shadow.overrideredirect(True)
        shadow.configure(bg=self.trans_color)
        shadow.attributes("-transparentcolor", self.trans_color)
        canvas = tk.Canvas(shadow, width=160, height=18, bg=self.trans_color, highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        self.shadow_win = shadow
        self.shadow_canvas = canvas
        self.sync_floor_shadow()

    def sync_floor_shadow(self) -> None:
        if self.shadow_win is None or not self.shadow_win.winfo_exists() or self.shadow_canvas is None:
            return

        mon = get_monitor_bounds(self.monitor_index)
        mleft, mtop, mw, mh = mon["left"], mon["top"], mon["width"], mon["height"]
        rx = self.root.winfo_x() + (self.robot_w // 2) - 80
        ry = mtop + mh - 18
        clamped_x = max(mleft, min(mleft + max(0, mw - 160), rx))
        self.shadow_win.deiconify()
        self.shadow_win.geometry(f"160x18+{clamped_x}+{ry}")
        force_win32_topmost(self.shadow_win)

        distance = max(0.0, (mtop + mh - self.robot_h) - self.root.winfo_y())
        ratio = max(0.25, 1.0 - min(1.0, distance / max(1.0, float(mh))))
        radius_x = (48.0 * ratio + 12.0) * self.scale
        radius_y = (6.0 * ratio + 1.8) * self.scale
        fill_color = "#09090f" if ratio > 0.65 else ("#11111b" if ratio > 0.4 else "#181825")

        self.shadow_canvas.delete("all")
        self.shadow_canvas.create_oval(80 - radius_x, 9 - radius_y, 80 + radius_x, 9 + radius_y, fill=fill_color, outline="")

    def _enforce_all_topmost(self) -> None:
        if self.shadow_win is not None and self.shadow_win.winfo_ismapped():
            force_win32_topmost(self.shadow_win)
        force_win32_topmost(self.root)
        if self.is_expanded:
            force_win32_topmost(self.bar_win)
        if self.is_chat_open and self.chat_win is not None:
            force_win32_topmost(self.chat_win)
        if self.speech_bubble is not None:
            force_win32_topmost(self.speech_bubble)

    def sync_attached_windows(self) -> None:
        mon = get_monitor_bounds(self.monitor_index)
        mleft, mtop, mw, mh = mon["left"], mon["top"], mon["width"], mon["height"]
        mright, mbottom = mleft + mw, mtop + mh

        rx = self.root.winfo_x()
        ry = self.root.winfo_y()

        if self.is_expanded:
            bx = rx - self.bar_w - 8
            if bx < mleft + 10:
                bx = rx + self.robot_w + 8
            bx = max(mleft + 10, min(mright - self.bar_w - 10, bx))
            by = max(mtop + 10, min(mbottom - self.bar_h - 10, ry + (self.robot_h - self.bar_h) // 2))
            self.bar_win.geometry(f"{self.bar_w}x{self.bar_h}+{bx}+{by}")
            force_win32_topmost(self.bar_win)
        else:
            by = ry

        top_anchor = by if self.is_expanded else ry
        bottom_anchor = (by + self.bar_h) if self.is_expanded else (ry + self.robot_h)

        if self.chat_win is not None and self.chat_win.winfo_exists():
            cw, ch = 660, 340
            cx = max(mleft + 10, min(mright - cw - 10, rx + self.robot_w - cw))
            cy = top_anchor - ch - 8
            if cy < mtop + 10:
                cy = min(mbottom - ch - 10, bottom_anchor + 8)
            self.chat_win.geometry(f"{cw}x{ch}+{cx}+{cy}")
            force_win32_topmost(self.chat_win)

        if self.speech_bubble is not None and self.speech_bubble.winfo_exists():
            self.speech_bubble.update_idletasks()
            bw = self.speech_bubble.winfo_reqwidth()
            bh = self.speech_bubble.winfo_reqheight()
            sx = max(mleft + 10, min(mright - bw - 10, rx + self.robot_w - bw))
            sy = top_anchor - bh - 8
            if sy < mtop + 10:
                sy = min(mbottom - bh - 10, bottom_anchor + 8)
            self.speech_bubble.geometry(f"{bw}x{bh}+{sx}+{sy}")
            force_win32_topmost(self.speech_bubble)

    def move_to_monitor(self, monitor_idx: int) -> None:
        mon = get_monitor_bounds(monitor_idx)
        nx = max(mon["left"], min(mon["left"] + mon["width"] - self.robot_w, self.root.winfo_x()))
        ny = max(mon["top"], min(mon["top"] + mon["height"] - self.robot_h, self.root.winfo_y()))
        inside_x = mon["left"] <= nx <= mon["left"] + mon["width"]
        inside_y = mon["top"] <= ny <= mon["top"] + mon["height"]
        if not (inside_x and inside_y):
            nx = mon["left"] + max(40, mon["width"] - self.robot_w - 40)
            ny = mon["top"] + max(40, mon["height"] - self.robot_h - 60)
        self.root.geometry(f"{self.robot_w}x{self.robot_h}+{nx}+{ny}")
        self.sync_attached_windows()
        self.sync_floor_shadow()

    def update_status(self, text: str, color: str = "#a6e3a1") -> None:
        self.root.after(0, lambda: self.status_label.config(text=text, fg=color))

    def set_eye_target(self, px: int, py: int) -> None:
        self._eye_target = (px, py)
        self._eye_target_until = time.time() + 1.2

    def trigger_error_reaction(self) -> None:
        self.error_flash_timer = 1.2
        self.scale = 0.80
        self.snap_shake_timer = max(self.snap_shake_timer, 0.55)

    def wake_up(self) -> None:
        self.last_interaction = time.time()
        self._next_yawn_at = time.time() + 35.0
        if self.is_sleeping or self.sleeping_on_chat or self.sleeping_on_bar:
            self.is_sleeping = False
            self.sleeping_on_chat = False
            self.sleeping_on_bar = False
            self.bar_sleep_progress = 0.0
            self.yawn_timer = 0.85
            self.scale = 1.2

    def emergency_stop(self) -> None:
        if self.is_running:
            self.stop_requested = True
            self.is_paused = False
            self.update_status("Stopping...", "#f38ba8")

    def cycle_monitor(self) -> None:
        total_monitors = get_monitor_count()
        next_idx = (self.monitor_index % total_monitors) + 1
        self.monitor_index = next_idx
        SETTINGS["monitor_index"] = next_idx
        save_settings_to_disk(SETTINGS)
        self.mon_btn.config(text=f"M{next_idx}")
        self.move_to_monitor(next_idx)
        self.update_status(f"Monitor M{next_idx}", "#38bdf8")

    def cycle_profile(self) -> None:
        order = ["Dev", "Focus", "Safe"]
        next_pos = (order.index(self.active_profile) + 1) % len(order) if self.active_profile in order else 0
        self.apply_profile(order[next_pos])

    def apply_profile(self, profile_name: str) -> None:
        profile_cfg = PROFILES.get(profile_name)
        if profile_cfg is None:
            return
        self.active_profile = profile_name
        self.dry_run = bool(profile_cfg["dry_run"])
        self.dnd_mode = bool(profile_cfg["dnd_mode"])
        self.read_screen_as_text = bool(profile_cfg["read_screen_as_text"])
        work_minutes = float(profile_cfg["work_minutes"])
        if work_minutes > 0.0:
            self.work_mode_until = time.time() + work_minutes * 60.0
            if self.work_btn is not None:
                self.work_btn.config(bg="#f59e0b", fg="#11111b", text="🎯 Stop Work")
        else:
            self.work_mode_until = 0.0
            if self.work_btn is not None:
                self.work_btn.config(bg="#313244", fg="#bac2de", text="🎯 Work")
        SETTINGS.update(
            {
                "active_profile": profile_name,
                "dry_run": self.dry_run,
                "dnd_mode": self.dnd_mode,
                "read_screen_as_text": self.read_screen_as_text,
            }
        )
        save_settings_to_disk(SETTINGS)
        self.profile_btn.config(text=profile_name)
        self.update_status(f"Profile: {profile_name}", "#a6e3a1")

    def start_preset_timer(self, minutes: int) -> None:
        self.wake_up()
        if self.auto_mute_on_timer:
            volume_control("mute")
        self.schedule_reminder(minutes * 60, f"{minutes}m timer finished!")
        self.scale = 1.18
        self.update_status(f"Timer {minutes}m", "#fbbf24")

    def schedule_reminder(self, seconds: int, label: str) -> None:
        def trigger_reminder() -> None:
            self.wake_up()
            self.scale = 1.32
            self.rotation_angle = 360.0
            self.update_status("Timer done!", "#fbbf24")
            self.append_chat_message("assistant", f"⏰ {label}")
            if not self.is_chat_open and not self.dnd_mode:
                self.show_speech_bubble(f"⏰ {label}")

        self.root.after(seconds * 1000, trigger_reminder)

    def send_clipboard_to_chat(self) -> None:
        self.wake_up()
        image = clipboard_get_image()
        text = clipboard_get_text().strip()
        if image is not None:
            os.makedirs(SHOTS_DIR, exist_ok=True)
            path = os.path.join(SHOTS_DIR, f"clip_{int(time.time())}.png")
            image.save(path)
            if self.warn_long_message and len(text) > self.max_message_chars:
                notify_long_message("clipboard", text, self.max_message_chars, self)
            combined = f"[Clipboard image saved: {path}]" + (f"\n{text[:1500]}" if text else "")
            self.append_chat_message("user", combined)
            self.update_status("Clip image added", "#a6e3a1")
        elif text:
            if self.warn_long_message and len(text) > self.max_message_chars:
                notify_long_message("clipboard", text, self.max_message_chars, self)
            self.append_chat_message("user", f"[Clipboard]\n{text[:2500]}")
            self.update_status("Clip text added", "#a6e3a1")
        else:
            self.update_status("Clipboard empty", "#f38ba8")

    def quick_read_screen(self) -> None:
        self.wake_up()
        screen_text = read_screen_text(region_only=False)
        self.append_chat_message("assistant", screen_text)
        if not self.is_chat_open and not self.dnd_mode:
            self.show_speech_bubble(screen_text[:1200])
        self.update_status("Screen read", "#a6e3a1")

    def pick_and_read_file(self) -> None:
        self.wake_up()
        file_types = [
            ("Text / Code", "*.txt *.md *.py *.gd *.json *.csv *.log"),
            ("Documents", "*.docx *.pdf"),
            ("All files", "*.*"),
        ]
        chosen_path = filedialog.askopenfilename(title="Select a file to read", filetypes=file_types)
        if not chosen_path:
            return
        file_content = read_file(chosen_path, max_chars=4000)
        self.append_chat_message("user", f"Read file: {chosen_path}")
        self.append_chat_message("assistant", file_content)
        if not self.is_chat_open and not self.dnd_mode:
            self.show_speech_bubble(file_content[:1200])
        self.update_status("File loaded", "#a6e3a1")

    def open_macros_menu(self) -> None:
        self.wake_up()
        menu = tk.Menu(self.root, tearoff=0, bg="#1e1e2e", fg="#cdd6f4", activebackground="#38bdf8", activeforeground="#11111b", font=("Segoe UI", 8))
        for macro_name in self.macros.keys():
            menu.add_command(label=macro_name, command=lambda n=macro_name: self.run_macro(n))
        menu.tk_popup(self.root.winfo_x(), self.root.winfo_y())

    def run_macro(self, macro_name: str) -> None:
        steps = self.macros.get(macro_name, [])
        if not steps:
            return
        self.update_status(f"Macro: {macro_name}", "#38bdf8")

        def worker() -> None:
            for step_item in steps:
                if self.stop_requested:
                    break
                fn = TOOLS_MAP.get(str(step_item.get("tool", "")))
                if fn is not None:
                    try:
                        fn(**(step_item.get("args") or {}))
                    except Exception as exc:
                        print("Macro error:", exc)
            self.update_status("Macro done", "#a6e3a1")

        threading.Thread(target=worker, daemon=True).start()

    def show_grid_overlay(self) -> None:
        if self.grid_win is not None and self.grid_win.winfo_exists():
            self.grid_win.destroy()
        mon = get_monitor_bounds(self.monitor_index)
        overlay = tk.Toplevel(self.root)
        overlay.attributes("-topmost", True)
        overlay.attributes("-alpha", 0.35)
        overlay.overrideredirect(True)
        overlay.geometry(f"{mon['width']}x{mon['height']}+{mon['left']}+{mon['top']}")
        force_win32_topmost(overlay)

        canvas = tk.Canvas(overlay, width=mon["width"], height=mon["height"], bg="#000000", highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        for step in range(1, 10):
            gx = int((step / 10) * mon["width"])
            gy = int((step / 10) * mon["height"])
            canvas.create_line(gx, 0, gx, mon["height"], fill="#38bdf8", width=1)
            canvas.create_line(0, gy, mon["width"], gy, fill="#38bdf8", width=1)
            canvas.create_text(gx + 14, 14, text=str(step * 100), fill="#fde047", font=("Consolas", 8, "bold"))
            canvas.create_text(18, gy + 10, text=str(step * 100), fill="#fde047", font=("Consolas", 8, "bold"))

        self.grid_win = overlay
        overlay.after(1500, lambda: overlay.destroy() if overlay.winfo_exists() else None)

    def _enforce_work_mode_browsers(self) -> None:
        if self.work_mode_until <= time.time():
            return
        for exe in ("chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"):
            try:
                subprocess.run(
                    ["taskkill", "/F", "/IM", exe],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=2,
                    check=False,
                )
            except Exception:
                pass

    def open_work_mode_dialog(self) -> None:
        self.wake_up()
        if self.work_mode_until > time.time():
            self.work_mode_until = 0.0
            if self.work_btn is not None:
                self.work_btn.config(bg="#313244", fg="#bac2de", text="🎯 Work")
            self.update_status("Work Mode OFF", "#a6e3a1")
            return

        _, border_col, _ = self.themes[self.current_theme]
        dialog = tk.Toplevel(self.root)
        dialog.title("Work Mode")
        dialog.attributes("-topmost", True)
        dialog.configure(bg="#181825")
        dialog.geometry("290x150")
        force_win32_topmost(dialog)

        tk.Label(dialog, text="Work Mode (block browsers)", fg=border_col, bg="#181825", font=("Segoe UI", 10, "bold")).pack(pady=(12, 6))
        row = tk.Frame(dialog, bg="#181825")
        row.pack(pady=4)
        tk.Label(row, text="Minutes:", fg="#cdd6f4", bg="#181825", font=("Segoe UI", 9)).pack(side="left", padx=4)
        mins_var = tk.StringVar(value="25")
        entry = tk.Entry(row, textvariable=mins_var, width=8, bg="#313244", fg="#cdd6f4", relief="flat", justify="center")
        entry.pack(side="left", padx=4)
        entry.focus_force()

        def start_work_mode() -> None:
            try:
                minutes = max(0.5, min(480.0, float(mins_var.get().strip())))
            except ValueError:
                minutes = 25.0
            self.work_mode_until = time.time() + minutes * 60.0
            if self.work_btn is not None:
                self.work_btn.config(bg="#f59e0b", fg="#11111b", text="🎯 Stop Work")
            self.update_status(f"Work {int(minutes)}m", "#fbbf24")
            threading.Thread(target=self._enforce_work_mode_browsers, daemon=True).start()
            dialog.destroy()

        tk.Button(dialog, text="Start", command=start_work_mode, bg=border_col, fg="#11111b", font=("Segoe UI", 9, "bold"), relief="flat", padx=16, pady=4, cursor="hand2").pack(pady=10)

    def get_short_model_label(self) -> str:
        if not API_KEYS:
            return "No Key ▾"
        key = API_KEYS[min(current_key_index, len(API_KEYS) - 1)]
        provider_label = "Groq" if key.startswith("gsk_") else "Google"
        short_model = active_model_name.split("/")[-1]
        return f"{provider_label}: {short_model} ▾"

    def sync_model_dropdown(self) -> None:
        self.root.after(0, lambda: self.model_btn.config(text=self.get_short_model_label()))

    def open_model_menu(self) -> None:
        self.wake_up()
        menu = tk.Menu(self.root, tearoff=0, bg="#1e1e2e", fg="#cdd6f4", activebackground="#38bdf8", activeforeground="#11111b", font=("Segoe UI", 8))
        with STATE_LOCK:
            labels = list(MODEL_REGISTRY.keys())
        for label in labels:
            menu.add_command(label=label, command=lambda lbl=label: self.on_model_selected(lbl))
        bx = self.model_btn.winfo_rootx()
        by = self.model_btn.winfo_rooty() + self.model_btn.winfo_height()
        menu.tk_popup(bx, by)

    def on_model_selected(self, chosen_label: str) -> None:
        self.wake_up()
        select_manual_model(chosen_label)
        self.sync_model_dropdown()
        self.rotation_angle = 360.0
        self.scale = 1.18
        self.update_status("Model switched", "#38bdf8")

    def on_refresh_models(self) -> None:
        self.wake_up()
        self.update_status("Refreshing...", "#fbbf24")

        def worker() -> None:
            discover_all_models()
            self.sync_model_dropdown()
            self.update_status("Models updated" if API_KEYS else "No API keys", "#a6e3a1" if API_KEYS else "#f38ba8")

        threading.Thread(target=worker, daemon=True).start()

    def run_quick_command(self, command_text: str) -> None:
        if self.is_running:
            return
        self.entry.delete(0, tk.END)
        self.entry.insert(0, command_text)
        self.on_send()

    def toggle_pause(self) -> None:
        if not self.is_running:
            return
        self.is_paused = not self.is_paused
        if self.is_paused:
            self.pause_btn.config(text="Resume", bg="#a6e3a1", fg="#11111b")
            self.update_status("Paused", "#f9e2af")
        else:
            self.pause_btn.config(text="Pause", bg="#313244", fg="#f9e2af")
            self.update_status("Resumed", "#fbbf24")

    def get_active_thread(self) -> dict[str, Any]:
        thread_id = self.thread_store["active_id"]
        if thread_id not in self.thread_store["threads"]:
            thread_id = next(iter(self.thread_store["threads"]))
            self.thread_store["active_id"] = thread_id
        return self.thread_store["threads"][thread_id]

    def create_new_thread(self) -> None:
        self.wake_up()
        reset_memory()
        new_id = str(int(time.time() * 1000))
        self.thread_store["threads"][new_id] = {"title": "New Chat", "messages": []}
        self.thread_store["active_id"] = new_id
        save_threads_to_disk(self.thread_store)
        self.update_status("New chat", "#38bdf8")
        if self.is_chat_open:
            self.render_chat_ui()
        if self.is_expanded:
            self.entry.focus_force()

    def export_active_thread(self) -> None:
        thread = self.get_active_thread()
        output_path = os.path.join(os.path.expanduser("~"), "Desktop", f"hobby_chat_{int(time.time())}.txt")
        lines = [f"# {thread.get('title', 'Chat')}\n"]
        for message in thread.get("messages", []):
            lines.append(f"[{message.get('time', '')}] {message.get('role', '').upper()}: {message.get('text', '')}\n")
        with open(output_path, "w", encoding="utf-8") as handle:
            handle.writelines(lines)
        self.update_status("Exported to Desktop", "#a6e3a1")

    def switch_thread(self, thread_id: str) -> None:
        if thread_id not in self.thread_store["threads"]:
            return
        self.thread_store["active_id"] = thread_id
        save_threads_to_disk(self.thread_store)
        reset_memory()
        recent_messages = self.get_active_thread()["messages"][-12:]
        if API_KEYS and API_KEYS[min(current_key_index, len(API_KEYS) - 1)].startswith("gsk_"):
            with STATE_LOCK:
                for message in recent_messages:
                    groq_history.append({"role": message["role"], "content": message["text"]})
        if self.is_chat_open:
            self.render_chat_ui()
        if self.is_expanded:
            self.entry.focus_force()

    def delete_thread(self, thread_id: str) -> None:
        threads = self.thread_store["threads"]
        if thread_id in threads:
            del threads[thread_id]
        if not threads:
            self.create_new_thread()
            return
        if self.thread_store["active_id"] == thread_id:
            self.thread_store["active_id"] = list(threads.keys())[-1]
            reset_memory()
        save_threads_to_disk(self.thread_store)
        if self.is_chat_open:
            self.render_chat_ui()

    def append_chat_message(self, role: str, text: str) -> None:
        thread = self.get_active_thread()
        if role == "user" and not thread["messages"]:
            compact_title = text.strip().replace("\n", " ")[:22]
            thread["title"] = compact_title + ("..." if len(text) > 22 else "")
        thread["messages"].append(
            {
                "role": role,
                "text": text,
                "time": time.strftime("%H:%M"),
                "date": time.strftime("%Y-%m-%d"),
            }
        )
        thread["messages"] = thread["messages"][-60:]
        save_threads_to_disk(self.thread_store)
        if self.is_chat_open:
            self.render_chat_ui()

    def toggle_chat_window(self) -> None:
        self.wake_up()
        self.is_chat_open = not self.is_chat_open
        if self.is_chat_open:
            self.close_speech_bubble()
            self.open_chat_window()
        else:
            self.sleeping_on_chat = False
            if self.chat_win is not None and self.chat_win.winfo_exists():
                self.chat_win.destroy()
            self.chat_win = None
        if self.is_expanded:
            self.entry.focus_force()

    def open_chat_window(self) -> None:
        if self.chat_win is not None and self.chat_win.winfo_exists():
            self.chat_win.destroy()

        _, border_col, _ = self.themes[self.current_theme]
        win = tk.Toplevel(self.root)
        win.attributes("-topmost", True)
        win.overrideredirect(True)
        win.configure(bg=border_col)

        container = tk.Frame(win, bg="#181825")
        container.pack(fill="both", expand=True, padx=1, pady=1)

        header = tk.Frame(container, bg="#11111b", pady=5, padx=8)
        header.pack(fill="x")
        tk.Label(header, text="💬 Hobby Discussions", fg=border_col, bg="#11111b", font=("Segoe UI", 9, "bold")).pack(side="left")

        close_lbl = tk.Label(header, text="✕", fg="#f38ba8", bg="#11111b", font=("Segoe UI", 9, "bold"), cursor="hand2")
        close_lbl.pack(side="right")
        close_lbl.bind("<Button-1>", lambda _e: self.toggle_chat_window())

        exp_lbl = tk.Label(header, text="Export", fg="#a6e3a1", bg="#11111b", font=("Segoe UI", 8, "bold"), cursor="hand2")
        exp_lbl.pack(side="right", padx=(0, 10))
        exp_lbl.bind("<Button-1>", lambda _e: self.export_active_thread())

        self.chat_date_var = tk.StringVar()
        self.chat_date_var.trace_add("write", lambda *_: self.render_chat_ui())
        tk.Entry(header, textvariable=self.chat_date_var, width=10, bg="#313244", fg="#cdd6f4", font=("Segoe UI", 8), relief="flat").pack(side="right", padx=(0, 6), ipady=1)

        self.chat_role_var = tk.StringVar(value="all")
        self.chat_role_var.trace_add("write", lambda *_: self.render_chat_ui())
        tk.OptionMenu(header, self.chat_role_var, "all", "user", "assistant").pack(side="right", padx=(0, 6))

        self.chat_search_var = tk.StringVar()
        self.chat_search_var.trace_add("write", lambda *_: self.render_chat_ui())
        tk.Entry(header, textvariable=self.chat_search_var, width=16, bg="#313244", fg="#cdd6f4", font=("Segoe UI", 8), relief="flat").pack(side="right", padx=(0, 8), ipady=1)

        main_split = tk.Frame(container, bg="#181825")
        main_split.pack(fill="both", expand=True)

        sidebar = tk.Frame(main_split, bg="#11111b", width=155)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)

        tk.Button(sidebar, text="+ New Chat", command=self.create_new_thread, bg=border_col, fg="#11111b", font=("Segoe UI", 8, "bold"), relief="flat", pady=4, cursor="hand2").pack(fill="x", padx=6, pady=6)

        self.threads_list_frame = tk.Frame(sidebar, bg="#11111b")
        self.threads_list_frame.pack(fill="both", expand=True, padx=4)

        right_area = tk.Frame(main_split, bg="#181825")
        right_area.pack(side="left", fill="both", expand=True, padx=4, pady=4)

        self.chat_canvas = tk.Canvas(right_area, width=485, height=295, bg="#181825", highlightthickness=0)
        scrollbar = tk.Scrollbar(right_area, orient="vertical", command=self.chat_canvas.yview, width=10)
        self.chat_inner = tk.Frame(self.chat_canvas, bg="#181825")

        self.chat_inner.bind("<Configure>", lambda _e: self.chat_canvas.configure(scrollregion=self.chat_canvas.bbox("all")))
        self.chat_canvas.create_window((0, 0), window=self.chat_inner, anchor="nw", width=480)
        self.chat_canvas.configure(yscrollcommand=scrollbar.set)
        self.chat_canvas.bind("<MouseWheel>", lambda event: self.chat_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units"))

        self.chat_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self.chat_win = win
        self.render_chat_ui()
        self.chat_win.update_idletasks()
        self.sync_attached_windows()

    def render_chat_ui(self) -> None:
        if self.chat_win is None or not self.chat_win.winfo_exists():
            return
        for widget in self.threads_list_frame.winfo_children():
            widget.destroy()

        _, accent_col, _ = self.themes[self.current_theme]
        active_id = self.thread_store["active_id"]

        for tid in reversed(list(self.thread_store["threads"].keys())):
            tdata = self.thread_store["threads"][tid]
            is_active = tid == active_id
            row_bg = "#313244" if is_active else "#181825"
            item_row = tk.Frame(self.threads_list_frame, bg=row_bg)
            item_row.pack(fill="x", pady=2)

            label_font = ("Segoe UI", 8, "bold") if is_active else ("Segoe UI", 8, "normal")
            label_fg = accent_col if is_active else "#cdd6f4"
            lbl = tk.Label(item_row, text=tdata.get("title", "Chat"), fg=label_fg, bg=row_bg, font=label_font, anchor="w", padx=6, pady=4, cursor="hand2")
            lbl.pack(side="left", fill="x", expand=True)
            lbl.bind("<Button-1>", lambda _e, t=tid: self.switch_thread(t))

            del_lbl = tk.Label(item_row, text="×", fg="#7f849c", bg=row_bg, font=("Segoe UI", 8, "bold"), padx=4, cursor="hand2")
            del_lbl.pack(side="right")
            del_lbl.bind("<Button-1>", lambda _e, t=tid: self.delete_thread(t))

        for widget in self.chat_inner.winfo_children():
            widget.destroy()

        query = (self.chat_search_var.get() if self.chat_search_var is not None else "").strip().lower()
        role_filter = (self.chat_role_var.get() if self.chat_role_var is not None else "all").strip().lower()
        date_filter = (self.chat_date_var.get() if self.chat_date_var is not None else "").strip()

        messages = self.get_active_thread()["messages"]
        if role_filter in ("user", "assistant"):
            messages = [m for m in messages if m.get("role") == role_filter]
        if date_filter:
            messages = [m for m in messages if date_filter in str(m.get("date", ""))]
        if query:
            messages = [m for m in messages if query in m.get("text", "").lower()]

        if not messages:
            tk.Label(self.chat_inner, text="No matching messages.", fg="#7f849c", bg="#181825", font=("Segoe UI", 9), justify="center").pack(pady=90)
        else:
            for item in messages:
                is_user = item["role"] == "user"
                row = tk.Frame(self.chat_inner, bg="#181825", pady=4)
                row.pack(fill="x", padx=4)
                bubble_bg = "#313244" if is_user else "#11111b"
                fg_col = accent_col if is_user else "#cdd6f4"
                card = tk.Frame(row, bg=bubble_bg, padx=8, pady=6)
                card.pack(anchor="e" if is_user else "w", fill="x" if not is_user else None)
                top = tk.Frame(card, bg=bubble_bg)
                top.pack(fill="x")
                dt = f"{item.get('date', '')} {item.get('time', '')}".strip()
                sender = f"You • {dt}" if is_user else f"Hobby • {dt}"
                tk.Label(top, text=sender, fg="#7f849c", bg=bubble_bg, font=("Segoe UI", 7, "bold")).pack(side="left")
                if not is_user:
                    cp = tk.Label(top, text="Copy", fg="#89b4fa", bg=bubble_bg, font=("Segoe UI", 7, "bold"), cursor="hand2")
                    cp.pack(side="right", padx=(8, 0))
                    cp.bind("<Button-1>", lambda _e, t=item["text"], lbl_ref=cp: (clipboard_set_text(t), lbl_ref.config(text="Copied!", fg="#a6e3a1")))
                tk.Label(card, text=item["text"], fg=fg_col, bg=bubble_bg, font=("Segoe UI", 8), justify="left", wraplength=440).pack(anchor="w", pady=(2, 0))

        self.chat_canvas.update_idletasks()
        self.chat_canvas.yview_moveto(1.0)

    def show_speech_bubble(self, message: str) -> None:
        self.close_speech_bubble()
        _, border_col, _ = self.themes[self.current_theme]
        bubble = tk.Toplevel(self.root)
        bubble.attributes("-topmost", True)
        bubble.overrideredirect(True)
        bubble.configure(bg=border_col)

        inner = tk.Frame(bubble, bg="#181825", padx=10, pady=8)
        inner.pack(padx=1, pady=1)

        header = tk.Frame(inner, bg="#181825")
        header.pack(fill="x", pady=(0, 4))
        tk.Label(header, text="Hobby", fg=border_col, bg="#181825", font=("Segoe UI", 8, "bold")).pack(side="left")
        close_lbl = tk.Label(header, text="✕", fg="#f38ba8", bg="#181825", font=("Segoe UI", 8, "bold"), cursor="hand2")
        close_lbl.pack(side="right")
        close_lbl.bind("<Button-1>", lambda _e: self.close_speech_bubble())

        text_frame = tk.Frame(inner, bg="#11111b")
        text_frame.pack(fill="both", expand=True)

        lines = message.splitlines() or [message]
        estimated_height = min(14, max(2, sum(max(1, len(line) // 46 + 1) for line in lines)))
        scrollbar = tk.Scrollbar(text_frame, orient="vertical", bg="#313244", troughcolor="#11111b", bd=0, width=10)
        txt_box = tk.Text(text_frame, width=46, height=estimated_height, bg="#11111b", fg="#cdd6f4", font=("Segoe UI", 9), relief="flat", wrap="word", padx=6, pady=4, bd=0, yscrollcommand=scrollbar.set)
        scrollbar.config(command=txt_box.yview)
        txt_box.insert("1.0", message)
        txt_box.config(state="disabled")
        txt_box.pack(side="left", fill="both", expand=True)
        if estimated_height >= 14:
            scrollbar.pack(side="right", fill="y")

        footer = tk.Frame(inner, bg="#181825")
        footer.pack(fill="x", pady=(6, 0))

        def copy_message() -> None:
            clipboard_set_text(message)
            copy_btn.config(text="Copied!", bg="#a6e3a1", fg="#11111b")
            bubble.after(1500, lambda: copy_btn.config(text="Copy", bg="#313244", fg="#cdd6f4") if copy_btn.winfo_exists() else None)

        copy_btn = tk.Button(footer, text="Copy", command=copy_message, bg="#313244", fg="#cdd6f4", bd=0, padx=10, pady=2, font=("Segoe UI", 8, "bold"), cursor="hand2")
        copy_btn.pack(side="right")

        self.speech_bubble = bubble
        self.sync_attached_windows()
        if self.is_expanded:
            self.root.after(50, self.entry.focus_force)

    def close_speech_bubble(self) -> None:
        if self.speech_bubble is not None and self.speech_bubble.winfo_exists():
            self.speech_bubble.destroy()
        self.speech_bubble = None

    def open_mcp_manager_window(self) -> None:
        self.wake_up()
        if self.mcp_win is not None and self.mcp_win.winfo_exists():
            self.mcp_win.lift()
            force_win32_topmost(self.mcp_win)
            return

        _, border_col, _ = self.themes[self.current_theme]
        win = tk.Toplevel(self.root)
        win.title("Hobby MCP Servers")
        win.attributes("-topmost", True)
        win.configure(bg="#181825")
        win.geometry("540x430")
        force_win32_topmost(win)
        self.mcp_win = win

        tk.Label(win, text="MCP Servers (stdio JSON-RPC)", fg=border_col, bg="#181825", font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=12, pady=(10, 4))

        list_frame = tk.LabelFrame(win, text=" Configured Servers ", fg="#cdd6f4", bg="#181825", font=("Segoe UI", 9, "bold"))
        list_frame.pack(fill="both", expand=True, padx=12, pady=4)

        listbox = tk.Listbox(list_frame, bg="#11111b", fg="#cdd6f4", selectbackground="#313244", font=("Consolas", 9), relief="flat")
        listbox.pack(fill="both", expand=True, padx=6, pady=6)

        def refresh_list() -> None:
            listbox.delete(0, tk.END)
            servers = SETTINGS.get("mcp_servers") or {}
            for name, cfg in servers.items():
                state = "ON" if cfg.get("enabled", True) else "OFF"
                args_str = " ".join(cfg.get("args") or [])
                listbox.insert(tk.END, f"[{state}] {name}: {cfg.get('command', '')} {args_str}".strip())

        refresh_list()

        form = tk.LabelFrame(win, text=" Add / Update Server ", fg="#cdd6f4", bg="#181825", font=("Segoe UI", 9, "bold"))
        form.pack(fill="x", padx=12, pady=4)

        tk.Label(form, text="Name:", fg="#cdd6f4", bg="#181825", font=("Segoe UI", 8)).grid(row=0, column=0, padx=6, pady=3, sticky="w")
        name_entry = tk.Entry(form, width=18, bg="#313244", fg="#cdd6f4", relief="flat")
        name_entry.grid(row=0, column=1, padx=4, pady=3)

        tk.Label(form, text="Command:", fg="#cdd6f4", bg="#181825", font=("Segoe UI", 8)).grid(row=0, column=2, padx=6, pady=3, sticky="w")
        cmd_entry = tk.Entry(form, width=22, bg="#313244", fg="#cdd6f4", relief="flat")
        cmd_entry.grid(row=0, column=3, padx=4, pady=3)

        tk.Label(form, text="Args:", fg="#cdd6f4", bg="#181825", font=("Segoe UI", 8)).grid(row=1, column=0, padx=6, pady=3, sticky="w")
        args_entry = tk.Entry(form, width=52, bg="#313244", fg="#cdd6f4", relief="flat")
        args_entry.grid(row=1, column=1, columnspan=3, padx=4, pady=3, sticky="we")

        def add_server() -> None:
            name = name_entry.get().strip()
            cmd = cmd_entry.get().strip()
            if not name or not cmd:
                return
            args_list = [part for part in args_entry.get().strip().split(" ") if part]
            servers = dict(SETTINGS.get("mcp_servers") or {})
            servers[name] = {"command": cmd, "args": args_list, "enabled": True}
            SETTINGS["mcp_servers"] = servers
            save_settings_to_disk(SETTINGS)
            refresh_list()

        def toggle_selected() -> None:
            selection = listbox.curselection()
            if not selection:
                return
            names = list((SETTINGS.get("mcp_servers") or {}).keys())
            name = names[selection[0]]
            servers = dict(SETTINGS.get("mcp_servers") or {})
            servers[name]["enabled"] = not servers[name].get("enabled", True)
            SETTINGS["mcp_servers"] = servers
            save_settings_to_disk(SETTINGS)
            refresh_list()

        def remove_selected() -> None:
            selection = listbox.curselection()
            if not selection:
                return
            names = list((SETTINGS.get("mcp_servers") or {}).keys())
            name = names[selection[0]]
            servers = dict(SETTINGS.get("mcp_servers") or {})
            servers.pop(name, None)
            SETTINGS["mcp_servers"] = servers
            save_settings_to_disk(SETTINGS)
            refresh_list()

        def reload_mcp() -> None:
            self.update_status("Reloading MCP...", "#cba6f7")

            def worker() -> None:
                loaded = MCP_MANAGER.reload_from_settings(SETTINGS)
                reset_memory()
                self.update_status(f"MCP: {len(loaded)} tools", "#a6e3a1")

            threading.Thread(target=worker, daemon=True).start()

        btns = tk.Frame(win, bg="#181825")
        btns.pack(fill="x", padx=12, pady=8)
        tk.Button(btns, text="Add / Save", command=add_server, bg="#313244", fg="#cdd6f4", bd=0, padx=10, pady=3, cursor="hand2").pack(side="left", padx=3)
        tk.Button(btns, text="Toggle ON/OFF", command=toggle_selected, bg="#313244", fg="#f9e2af", bd=0, padx=10, pady=3, cursor="hand2").pack(side="left", padx=3)
        tk.Button(btns, text="Delete", command=remove_selected, bg="#313244", fg="#f38ba8", bd=0, padx=10, pady=3, cursor="hand2").pack(side="left", padx=3)
        tk.Button(btns, text="Reload MCP", command=reload_mcp, bg=border_col, fg="#11111b", font=("Segoe UI", 8, "bold"), bd=0, padx=12, pady=3, cursor="hand2").pack(side="right")

    def open_settings_window(self) -> None:
        self.wake_up()
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.lift()
            force_win32_topmost(self.settings_win)
            return

        _, border_col, _ = self.themes[self.current_theme]
        win = tk.Toplevel(self.root)
        win.title("Hobby Settings")
        win.attributes("-topmost", True)
        win.configure(bg="#181825")
        win.geometry("540x650")
        force_win32_topmost(win)
        self.settings_win = win

        pad = {"padx": 12, "pady": 6}
        tk.Label(win, text="Hobby Settings", fg=border_col, bg="#181825", font=("Segoe UI", 12, "bold")).pack(anchor="w", **pad)

        color_frame = tk.LabelFrame(win, text=" Robot Color ", fg="#cdd6f4", bg="#181825", font=("Segoe UI", 9, "bold"))
        color_frame.pack(fill="x", padx=12, pady=4)

        custom_cols = list(self.themes["Custom"])
        custom_picked = {"value": False}
        swatch_lbl = tk.Label(color_frame, text="  Custom Swatch  ", bg=custom_cols[1], fg="#11111b", font=("Segoe UI", 8, "bold"))
        swatch_lbl.pack(side="left", padx=8, pady=6)

        theme_var = tk.StringVar(value=self.current_theme)

        def pick_color() -> None:
            chosen = colorchooser.askcolor(color=custom_cols[1], title="Pick Robot Accent Color")[1]
            if chosen:
                custom_cols[:] = [chosen, chosen, chosen]
                custom_picked["value"] = True
                theme_var.set("Custom")
                swatch_lbl.config(bg=chosen)

        def done_color() -> None:
            custom_picked["value"] = True
            theme_var.set("Custom")
            swatch_lbl.config(text="  Custom ✓  ", bg=custom_cols[1])

        tk.Button(color_frame, text="Pick Color", command=pick_color, bg="#313244", fg="#cdd6f4", bd=0, padx=10, pady=3, cursor="hand2").pack(side="left", padx=4)
        tk.Button(color_frame, text="Done", command=done_color, bg="#a6e3a1", fg="#11111b", bd=0, padx=10, pady=3, font=("Segoe UI", 8, "bold"), cursor="hand2").pack(side="left", padx=4)
        tk.OptionMenu(color_frame, theme_var, *self.themes.keys()).pack(side="right", padx=8)

        agent_frame = tk.LabelFrame(win, text=" Agent, Display & Vision ", fg="#cdd6f4", bg="#181825", font=("Segoe UI", 9, "bold"))
        agent_frame.pack(fill="x", padx=12, pady=4)

        tk.Label(agent_frame, text="Sleep (s):", fg="#cdd6f4", bg="#181825", font=("Segoe UI", 8)).grid(row=0, column=0, sticky="w", padx=8, pady=4)
        sleep_entry = tk.Entry(agent_frame, width=7, bg="#313244", fg="#cdd6f4", relief="flat")
        sleep_entry.insert(0, str(self.sleep_timeout))
        sleep_entry.grid(row=0, column=1, padx=4)

        tk.Label(agent_frame, text="Max steps:", fg="#cdd6f4", bg="#181825", font=("Segoe UI", 8)).grid(row=0, column=2, sticky="w", padx=8, pady=4)
        steps_entry = tk.Entry(agent_frame, width=7, bg="#313244", fg="#cdd6f4", relief="flat")
        steps_entry.insert(0, str(self.max_steps))
        steps_entry.grid(row=0, column=3, padx=4)

        tk.Label(agent_frame, text="Monitor:", fg="#cdd6f4", bg="#181825", font=("Segoe UI", 8)).grid(row=1, column=0, sticky="w", padx=8, pady=4)
        mon_choices = [str(i) for i in range(1, max(2, get_monitor_count() + 1))]
        default_mon = str(self.monitor_index) if str(self.monitor_index) in mon_choices else mon_choices[0]
        mon_var = tk.StringVar(value=default_mon)
        tk.OptionMenu(agent_frame, mon_var, *mon_choices).grid(row=1, column=1, padx=4)

        tk.Label(agent_frame, text="Summon key:", fg="#cdd6f4", bg="#181825", font=("Segoe UI", 8)).grid(row=1, column=2, sticky="w", padx=8, pady=4)
        vk_map = {"Space": 0x20, "H": 0x48, "K": 0x4B, "Enter": 0x0D}
        cur_vk_name = next((label for label, vk_code in vk_map.items() if vk_code == self.summon_vk), "Space")
        vk_var = tk.StringVar(value=cur_vk_name)
        tk.OptionMenu(agent_frame, vk_var, *vk_map.keys()).grid(row=1, column=3, padx=4)

        tk.Label(agent_frame, text="Max chars:", fg="#cdd6f4", bg="#181825", font=("Segoe UI", 8)).grid(row=2, column=0, sticky="w", padx=8, pady=4)
        max_chars_entry = tk.Entry(agent_frame, width=7, bg="#313244", fg="#cdd6f4", relief="flat")
        max_chars_entry.insert(0, str(self.max_message_chars))
        max_chars_entry.grid(row=2, column=1, padx=4)

        warn_long_var = tk.BooleanVar(value=self.warn_long_message)
        tk.Checkbutton(agent_frame, text="Warn long msg", variable=warn_long_var, bg="#181825", fg="#cdd6f4", selectcolor="#313244", activebackground="#181825", activeforeground="#cdd6f4", font=("Segoe UI", 8)).grid(row=2, column=2, columnspan=2, sticky="w", padx=4)

        crop_var = tk.BooleanVar(value=self.token_saver_crop)
        tk.Checkbutton(agent_frame, text="Token-saver crop", variable=crop_var, bg="#181825", fg="#cdd6f4", selectcolor="#313244", activebackground="#181825", activeforeground="#cdd6f4", font=("Segoe UI", 8)).grid(row=3, column=0, columnspan=2, sticky="w", padx=8)

        text_mode_var = tk.BooleanVar(value=self.read_screen_as_text)
        tk.Checkbutton(agent_frame, text="Read screen as text", variable=text_mode_var, bg="#181825", fg="#cdd6f4", selectcolor="#313244", activebackground="#181825", activeforeground="#cdd6f4", font=("Segoe UI", 8)).grid(row=3, column=2, columnspan=2, sticky="w", padx=4)

        win_crop_var = tk.BooleanVar(value=self.active_window_crop)
        tk.Checkbutton(agent_frame, text="Active window crop", variable=win_crop_var, bg="#181825", fg="#cdd6f4", selectcolor="#313244", activebackground="#181825", activeforeground="#cdd6f4", font=("Segoe UI", 8)).grid(row=4, column=0, columnspan=2, sticky="w", padx=8)

        snap_var = tk.BooleanVar(value=self.edge_snap)
        tk.Checkbutton(agent_frame, text="Edge snap", variable=snap_var, bg="#181825", fg="#cdd6f4", selectcolor="#313244", activebackground="#181825", activeforeground="#cdd6f4", font=("Segoe UI", 8)).grid(row=4, column=2, columnspan=2, sticky="w", padx=4)

        ctrl_m_var = tk.BooleanVar(value=self.enable_ctrl_m_stop)
        tk.Checkbutton(agent_frame, text="Ctrl+M stop", variable=ctrl_m_var, bg="#181825", fg="#cdd6f4", selectcolor="#313244", activebackground="#181825", activeforeground="#cdd6f4", font=("Segoe UI", 8)).grid(row=5, column=0, columnspan=2, sticky="w", padx=8)

        mute_timer_var = tk.BooleanVar(value=self.auto_mute_on_timer)
        tk.Checkbutton(agent_frame, text="Auto-mute timer", variable=mute_timer_var, bg="#181825", fg="#cdd6f4", selectcolor="#313244", activebackground="#181825", activeforeground="#cdd6f4", font=("Segoe UI", 8)).grid(row=5, column=2, columnspan=2, sticky="w", padx=4)

        dry_var = tk.BooleanVar(value=self.dry_run)
        tk.Checkbutton(agent_frame, text="Dry-Run", variable=dry_var, bg="#181825", fg="#cdd6f4", selectcolor="#313244", activebackground="#181825", activeforeground="#cdd6f4", font=("Segoe UI", 8)).grid(row=6, column=0, columnspan=2, sticky="w", padx=8)

        dnd_var = tk.BooleanVar(value=self.dnd_mode)
        tk.Checkbutton(agent_frame, text="DND", variable=dnd_var, bg="#181825", fg="#cdd6f4", selectcolor="#313244", activebackground="#181825", activeforeground="#cdd6f4", font=("Segoe UI", 8)).grid(row=6, column=2, columnspan=2, sticky="w", padx=4)

        tk.Label(win, text="Global Stop: Ctrl+Shift+S / Ctrl+M  |  Summon: Ctrl+<Key>", fg="#7f849c", bg="#181825", font=("Consolas", 8)).pack(anchor="w", padx=14)

        keys_frame = tk.LabelFrame(win, text=" API Keys (1 per line — masked) ", fg="#cdd6f4", bg="#181825", font=("Segoe UI", 9, "bold"))
        keys_frame.pack(fill="both", expand=True, padx=12, pady=4)

        keys_text = tk.Text(keys_frame, height=6, bg="#11111b", fg="#cdd6f4", insertbackground="white", font=("Consolas", 9), relief="flat")
        keys_text.pack(fill="both", expand=True, padx=6, pady=6)

        masked_lines = ["*" * max(8, min(len(k), 24)) for k in API_KEYS]
        keys_text.insert("1.0", "\n".join(masked_lines))

        def apply_settings() -> None:
            global API_KEYS, current_key_index
            raw_lines = [line.strip() for line in keys_text.get("1.0", "end").splitlines() if line.strip()]
            new_keys: list[str] = []
            for idx, line in enumerate(raw_lines):
                if idx < len(masked_lines) and (line == masked_lines[idx] or set(line) == {"*"}):
                    new_keys.append(API_KEYS[idx])
                else:
                    new_keys.append(line)

            try:
                new_sleep = max(3.0, float(sleep_entry.get().strip()))
            except ValueError:
                new_sleep = self.sleep_timeout
            try:
                new_steps = max(1, min(100, int(steps_entry.get().strip())))
            except ValueError:
                new_steps = self.max_steps
            try:
                new_mon = max(1, int(mon_var.get().strip()))
            except ValueError:
                new_mon = self.monitor_index
            try:
                new_max_chars = max(200, min(100000, int(max_chars_entry.get().strip())))
            except ValueError:
                new_max_chars = self.max_message_chars

            monitor_changed = new_mon != self.monitor_index
            self.themes["Custom"] = (custom_cols[0], custom_cols[1], custom_cols[2])
            self.current_theme = "Custom" if custom_picked["value"] else theme_var.get()
            self.sleep_timeout = new_sleep
            self.max_steps = new_steps
            self.monitor_index = new_mon
            self.max_message_chars = new_max_chars
            self.warn_long_message = bool(warn_long_var.get())
            self.token_saver_crop = bool(crop_var.get())
            self.read_screen_as_text = bool(text_mode_var.get())
            self.active_window_crop = bool(win_crop_var.get())
            self.edge_snap = bool(snap_var.get())
            self.enable_ctrl_m_stop = bool(ctrl_m_var.get())
            self.auto_mute_on_timer = bool(mute_timer_var.get())
            self.dry_run = bool(dry_var.get())
            self.dnd_mode = bool(dnd_var.get())
            self.summon_vk = vk_map.get(vk_var.get(), 0x20)

            API_KEYS = new_keys
            current_key_index = 0

            SETTINGS.update(
                {
                    "api_keys": new_keys,
                    "theme_name": self.current_theme,
                    "custom_colors": list(custom_cols),
                    "sleep_timeout": new_sleep,
                    "max_steps": new_steps,
                    "monitor_index": new_mon,
                    "max_message_chars": self.max_message_chars,
                    "warn_long_messages": self.warn_long_message,
                    "token_saver_crop": self.token_saver_crop,
                    "read_screen_as_text": self.read_screen_as_text,
                    "active_window_crop": self.active_window_crop,
                    "edge_snap": self.edge_snap,
                    "enable_ctrl_m_stop": self.enable_ctrl_m_stop,
                    "auto_mute_on_timer": self.auto_mute_on_timer,
                    "dry_run": self.dry_run,
                    "dnd_mode": self.dnd_mode,
                    "summon_vk": self.summon_vk,
                    "macros": self.macros,
                }
            )
            save_settings_to_disk(SETTINGS)

            _, hover_col, _ = self.themes[self.current_theme]
            self.bar_win.configure(bg=hover_col)
            self.action_btn.configure(bg=hover_col)
            self.mon_btn.config(text=f"M{self.monitor_index}")
            if monitor_changed:
                self.move_to_monitor(self.monitor_index)
            if self.is_chat_open:
                self.render_chat_ui()

            def reload_provider() -> None:
                global google_client, google_chat, groq_client, groq_history, active_model_name
                discover_all_models()
                if API_KEYS:
                    init_provider(API_KEYS[0])
                    self.update_status("Settings applied", "#a6e3a1")
                else:
                    with STATE_LOCK:
                        google_client = None
                        google_chat = None
                        groq_client = None
                        groq_history = []
                        active_model_name = "No API key"
                    self.update_status("No API keys", "#f38ba8")
                self.sync_model_dropdown()

            threading.Thread(target=reload_provider, daemon=True).start()
            win.destroy()

        btn_row = tk.Frame(win, bg="#181825")
        btn_row.pack(fill="x", padx=12, pady=8)
        tk.Button(btn_row, text="Save & Apply", command=apply_settings, bg=border_col, fg="#11111b", font=("Segoe UI", 9, "bold"), relief="flat", padx=14, pady=4, cursor="hand2").pack(side="right")
        tk.Button(btn_row, text="Cancel", command=win.destroy, bg="#313244", fg="#cdd6f4", font=("Segoe UI", 9), relief="flat", padx=10, pady=4, cursor="hand2").pack(side="right", padx=6)

    def register_global_hotkey(self) -> None:
        try:
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            user32.RegisterHotKey(None, 1, 0x0002, self.summon_vk)
            user32.RegisterHotKey(None, 2, 0x0002 | 0x0004, 0x53)
            if self.enable_ctrl_m_stop:
                user32.RegisterHotKey(None, 3, 0x0002, 0x4D)
            message = wintypes.MSG()
            while user32.GetMessageA(ctypes.byref(message), None, 0, 0) != 0:
                if message.message == 0x0312:
                    if message.wParam == 1:
                        self.root.after(0, self.summon_robot)
                    elif message.wParam in (2, 3):
                        self.root.after(0, self.emergency_stop)
                user32.TranslateMessage(ctypes.byref(message))
                user32.DispatchMessageA(ctypes.byref(message))
        except Exception:
            pass

    def summon_robot(self) -> None:
        self.wake_up()
        if not self.is_expanded:
            self.toggle_bar()
        else:
            self.entry.focus_force()

    def on_enter(self, _event: Any) -> None:
        self.wake_up()
        self.is_hovered = True
        self.target_scale = 1.10

    def on_leave(self, _event: Any) -> None:
        self.is_hovered = False
        self.target_scale = 1.0

    def on_press(self, event: Any) -> None:
        self.wake_up()
        self.start_x = event.x
        self.start_y = event.y
        self.last_drag_x = event.x
        self.last_drag_y = event.y
        self.dragged = False
        self.scale = 0.90

    def on_drag(self, event: Any) -> None:
        self.wake_up()
        dx = event.x - self.start_x
        dy = event.y - self.start_y
        if abs(dx) > 4 or abs(dy) > 4:
            self.dragged = True
            mon = get_monitor_bounds(self.monitor_index)
            mleft, mtop, mw, mh = mon["left"], mon["top"], mon["width"], mon["height"]
            new_x = self.root.winfo_x() + dx
            new_y = self.root.winfo_y() + dy

            snap_margin = 16 if self.edge_snap else 0
            hit_wall = False
            hit_side = ""
            if new_x <= mleft + snap_margin:
                new_x = mleft
                hit_wall = True
                hit_side = "left"
            elif new_x >= mleft + mw - self.robot_w - snap_margin:
                new_x = mleft + mw - self.robot_w
                hit_wall = True
                hit_side = "right"

            if new_y <= mtop + 6 + snap_margin:
                new_y = mtop + 6
                hit_wall = True
                hit_side = "top"
                self.is_hanging = True
            elif new_y >= mtop + mh - self.robot_h - snap_margin:
                new_y = mtop + mh - self.robot_h
                hit_wall = True
                hit_side = "bottom"
                self.is_hanging = False
            else:
                self.is_hanging = False

            self.root.geometry(f"+{new_x}+{new_y}")
            self.sync_attached_windows()
            self.sync_floor_shadow()

            speed = math.hypot(event.x - self.last_drag_x, event.y - self.last_drag_y)
            if hit_wall and speed > 8 and (time.time() - self.last_wall_hit) > 0.25:
                self.last_wall_hit = time.time()
                self.spawn_impact_stars(hit_side, speed)
                self.scale = 0.84
                if speed > 16:
                    self.dizzy_timer = max(self.dizzy_timer, 2.2)

            if speed > 16:
                self.shake_energy += speed
                if self.shake_energy > 380 and self.dizzy_timer <= 0:
                    self.dizzy_timer = 2.8
                    self.shake_energy = 0.0
        self.last_drag_x = event.x
        self.last_drag_y = event.y

    def spawn_impact_stars(self, side: str, speed: float) -> None:
        cx, cy = 76, 62
        count = min(10, max(5, int(speed // 4)))
        for idx in range(count):
            angle = math.radians((idx * (360 / count)) + (time.time() * 100 % 30))
            if side == "left":
                ox, oy = cx - 32, cy
                vx, vy = abs(math.cos(angle)) * 3.8 + 1.2, math.sin(angle) * 3.2 - 1.2
            elif side == "right":
                ox, oy = cx + 32, cy
                vx, vy = -abs(math.cos(angle)) * 3.8 - 1.2, math.sin(angle) * 3.2 - 1.2
            elif side == "top":
                ox, oy = cx, cy - 30
                vx, vy = math.cos(angle) * 3.4, abs(math.sin(angle)) * 3.2 + 0.8
            else:
                ox, oy = cx, cy + 30
                vx, vy = math.cos(angle) * 3.4, -abs(math.sin(angle)) * 3.5 - 1.5
            self.impact_stars.append(
                {
                    "x": ox,
                    "y": oy,
                    "vx": vx,
                    "vy": vy,
                    "life": 1.0,
                    "size": 9 + (idx % 3) * 3,
                    "color": "#fde047" if idx % 2 == 0 else "#ffffff",
                }
            )

    def on_release(self, _event: Any) -> None:
        self.target_scale = 1.10 if self.is_hovered else 1.0
        if not self.dragged:
            self.toggle_bar()
        self.dragged = False

    def on_right_click(self, _event: Any) -> None:
        self.wake_up()
        self.on_reset_memory()

    def on_reset_memory(self) -> None:
        reset_memory()
        self.get_active_thread()["messages"].clear()
        self.get_active_thread()["title"] = "New Chat"
        save_threads_to_disk(self.thread_store)
        if self.is_chat_open:
            self.render_chat_ui()
        self.rotation_angle = -360.0
        self.update_status("Memory cleared", "#89b4fa")

    def history_up(self, _event: Any) -> None:
        if self.cmd_history and self.history_idx < len(self.cmd_history) - 1:
            self.history_idx += 1
            self.entry.delete(0, tk.END)
            self.entry.insert(0, self.cmd_history[-(self.history_idx + 1)])

    def history_down(self, _event: Any) -> None:
        if self.history_idx > 0:
            self.history_idx -= 1
            self.entry.delete(0, tk.END)
            self.entry.insert(0, self.cmd_history[-(self.history_idx + 1)])
        elif self.history_idx == 0:
            self.history_idx = -1
            self.entry.delete(0, tk.END)

    def toggle_bar(self) -> None:
        self.is_expanded = not self.is_expanded
        self.scale = 1.22
        self.rotation_angle = 360.0 if self.is_expanded else -360.0
        if self.is_expanded:
            self.bar_win.update_idletasks()
            self.sync_attached_windows()
            self.bar_win.deiconify()
            self.bar_win.lift()
            force_win32_topmost(self.bar_win)
            self.entry.focus_force()
        else:
            self.sleeping_on_bar = False
            self.bar_sleep_progress = 0.0
            self.bar_win.withdraw()
            self.sync_attached_windows()
        self.sync_floor_shadow()

    def _spawn_zzz(self, cx: float, cy: float) -> None:
        is_big = len(self.zzz_particles) % 2 == 0
        self.zzz_particles.append(
            {
                "x": cx + 22,
                "y": cy - 18,
                "vx": 0.45,
                "vy": -0.75,
                "life": 1.0,
                "char": "Z" if is_big else "z",
                "size": 10 if is_big else 8,
            }
        )

    def animate_loop(self) -> None:
        if self.stop_requested and not self.root.winfo_exists():
            return
        self.anim_tick += 0.16
        self.scale += (self.target_scale - self.scale) * 0.22
        self.shake_energy = max(0.0, self.shake_energy - 8.0)

        self._topmost_tick += 0.016
        if self._topmost_tick >= 0.15:
            self._topmost_tick = 0.0
            self._enforce_all_topmost()

        idle_time = time.time() - self.last_interaction
        if not self.is_running and self.dizzy_timer <= 0:
            if not self.is_sleeping and (self.sleep_timeout - 1.4) < idle_time < self.sleep_timeout and not self.is_expanded:
                if self.yawn_timer <= 0:
                    self.yawn_timer = 1.0
            elif not self.is_sleeping and time.time() >= self._next_yawn_at and self.yawn_timer <= 0:
                self.yawn_timer = 0.9
                self._next_yawn_at = time.time() + 35.0
            elif idle_time >= self.sleep_timeout:
                self.is_sleeping = True
                if self.is_chat_open and self.chat_win is not None and self.chat_win.winfo_exists():
                    self.sleeping_on_chat = True
                if self.is_expanded:
                    self.sleeping_on_bar = True

        if not self.is_expanded:
            self.sleeping_on_bar = False

        bar_tilting_only = self.sleeping_on_bar and not self.is_running and self.bar_sleep_progress < 0.65
        sleeping_now = (
            (self.is_sleeping or self.sleeping_on_chat or (self.sleeping_on_bar and self.bar_sleep_progress >= 0.65))
            and not bar_tilting_only
        )

        mon = get_monitor_bounds(self.monitor_index)
        self.is_hanging = self.root.winfo_y() <= mon["top"] + 8
        near_floor = (self.root.winfo_y() + self.robot_h) >= (mon["top"] + mon["height"] - 18)
        self.is_grounded = (not self.is_hanging) and near_floor

        if self.is_hanging:
            self.hang_swing = math.sin(self.anim_tick * 0.45) * 6.0
            self.hover_offset += (14.0 - self.hover_offset) * 0.2
        elif self.is_grounded:
            self.hover_offset += (0.0 - self.hover_offset) * 0.25
        else:
            target_hover = -7.0 + math.sin(self.anim_tick * 0.85) * 4.5
            self.hover_offset += (target_hover - self.hover_offset) * 0.18

        self.sync_floor_shadow()

        if self.wave_timer > 0:
            self.wave_timer = max(0.0, self.wave_timer - 0.016)
        if self.error_flash_timer > 0:
            self.error_flash_timer = max(0.0, self.error_flash_timer - 0.016)
        if self.yawn_timer > 0:
            self.yawn_timer = max(0.0, self.yawn_timer - 0.032)

        if self.work_mode_until > 0:
            rem = self.work_mode_until - time.time()
            if rem <= 0:
                self.work_mode_until = 0.0
                if self.work_btn is not None:
                    self.work_btn.config(bg="#313244", fg="#bac2de", text="🎯 Work")
                self.update_status("Work done!", "#a6e3a1")
                self.append_chat_message("assistant", "Work Mode ended — browsers unlocked.")
                if not self.is_chat_open and not self.dnd_mode:
                    self.show_speech_bubble("Work Mode ended!")
            else:
                self._work_status_tick += 0.016
                self._work_enforce_tick += 0.016
                if self._work_status_tick >= 1.0 and not self.is_running:
                    self._work_status_tick = 0.0
                    mins_left = math.ceil(rem / 60.0)
                    self.status_label.config(text=f"Work {mins_left}m", fg="#fbbf24")
                if self._work_enforce_tick >= 3.0:
                    self._work_enforce_tick = 0.0
                    threading.Thread(target=self._enforce_work_mode_browsers, daemon=True).start()

        if self.dizzy_timer > 0:
            self.dizzy_timer = max(0.0, self.dizzy_timer - 0.016)
            self.head_turn_3d = math.sin(self.anim_tick * 1.8) * 0.55
            self.head_pitch_3d = math.cos(self.anim_tick * 2.4) * 0.65
            if self.dizzy_timer == 0.0:
                self.snap_shake_timer = 0.85
        elif self.snap_shake_timer > 0:
            self.snap_shake_timer = max(0.0, self.snap_shake_timer - 0.016)
            decay = self.snap_shake_timer / 0.85
            self.head_turn_3d = math.sin(self.anim_tick * 6.5) * 1.15 * decay
            self.head_pitch_3d = math.sin(self.anim_tick * 9.0) * 0.45 * decay
            self.rotation_angle = math.sin(self.anim_tick * 6.5) * 18.0 * decay
        elif self.sleeping_on_bar and not self.is_running:
            self.bar_sleep_progress = min(1.0, self.bar_sleep_progress + 0.025)
            tilt_factor = min(1.0, self.bar_sleep_progress / 0.65)
            self.head_turn_3d += (0.85 * tilt_factor - self.head_turn_3d) * 0.18
            self.head_pitch_3d += (0.28 * tilt_factor - self.head_pitch_3d) * 0.18
            self.rotation_angle += (-22.0 * tilt_factor - self.rotation_angle) * 0.18
            if self.bar_sleep_progress >= 0.65:
                self.is_sleeping = True
        else:
            self.bar_sleep_progress = max(0.0, self.bar_sleep_progress - 0.06)
            self.head_turn_3d *= 0.80
            self.head_pitch_3d *= 0.80
            self.rotation_angle = self.rotation_angle * 0.84 if abs(self.rotation_angle) > 0.5 else 0.0

        if sleeping_now:
            self._zzz_spawn_accum += 0.016
            if self._zzz_spawn_accum >= 0.85:
                self._zzz_spawn_accum = 0.0
                self._spawn_zzz(76, 62)

        self.zzz_particles = [
            {
                **zp,
                "x": zp["x"] + zp["vx"] + math.sin(self.anim_tick * 0.35 + zp["life"] * 5) * 0.25,
                "y": zp["y"] + zp["vy"],
                "life": zp["life"] - 0.012,
            }
            for zp in self.zzz_particles
            if zp["life"] - 0.012 > 0
        ]

        alive_stars: list[dict[str, Any]] = []
        for star in self.impact_stars:
            star["x"] += star["vx"]
            star["y"] += star["vy"]
            star["vy"] += 0.14
            star["vx"] *= 0.96
            star["life"] -= 0.035
            if star["life"] > 0:
                alive_stars.append(star)
        self.impact_stars = alive_stars

        self.draw_robot(sleeping_now=sleeping_now)
        self._anim_after_id = self.root.after(16, self.animate_loop)

    def draw_robot(self, sleeping_now: Optional[bool] = None) -> None:
        self.canvas.delete("all")
        cx, cy = 76, 64
        if sleeping_now is None:
            sleeping_now = self.is_sleeping or self.sleeping_on_chat

        if self.is_running:
            breathe = 0.0
        else:
            speed = 0.22 if sleeping_now else 0.5
            amplitude = 2.2 if sleeping_now else 1.3
            breathe = math.sin(self.anim_tick * speed) * amplitude

        radius = (34 * self.scale) + breathe
        body_cy = cy + self.hover_offset
        turn_x = self.head_turn_3d * 14.0 * self.scale
        turn_y = self.head_pitch_3d * 10.0 * self.scale

        if self.error_flash_timer > 0:
            neon_color, eye_color = "#f38ba8", "#fda4af"
        elif self.dizzy_timer > 0 or self.snap_shake_timer > 0:
            neon_color, eye_color = "#a3e635", "#bef264"
        elif self.is_running:
            neon_color, eye_color = "#f59e0b", "#fbbf24"
        elif sleeping_now:
            neon_color, eye_color = "#818cf8", "#a5b4fc"
        else:
            base_c, hover_c, eye_c = self.themes[self.current_theme]
            neon_color = hover_c if self.is_hovered else base_c
            eye_color = eye_c

        if self.is_hanging:
            ceiling_y = -float(self.root.winfo_y())
            for side in (-1, 1):
                shoulder_x = cx + side * (radius * 0.72)
                shoulder_y = body_cy - radius * 0.25
                grip_x = cx + side * (36 * self.scale) + self.hang_swing * 0.4
                elbow_x = (shoulder_x + grip_x) * 0.5 + side * 8
                elbow_y = (shoulder_y + ceiling_y) * 0.5
                self.canvas.create_line(shoulder_x, shoulder_y, elbow_x, elbow_y, grip_x, ceiling_y, fill=neon_color, width=3.5, smooth=True, capstyle="round")
                self.canvas.create_oval(grip_x - 5, ceiling_y - 3, grip_x + 5, ceiling_y + 7, fill="#181825", outline=eye_color, width=2)

        if not self.is_hanging and not self.is_grounded:
            mast_top_y = body_cy - radius - 11 * self.scale
            self.canvas.create_line(cx, body_cy - radius + 2, cx, mast_top_y, fill=neon_color, width=2.5)
            spin_speed = 0.85 if sleeping_now else 3.2
            blade_half = abs(math.cos(self.anim_tick * spin_speed)) * (22 * self.scale) + (4 * self.scale)
            self.canvas.create_line(cx - blade_half, mast_top_y, cx + blade_half, mast_top_y, fill=eye_color, width=3.2, capstyle="round")

        if self.is_grounded and not self.is_hanging:
            foot_y = min(self.robot_h - 10, body_cy + radius + 8)
            for side in (-1, 1):
                fx = cx + side * (16 * self.scale)
                self.canvas.create_oval(fx - 11 * self.scale, foot_y - 5.0 * self.scale, fx + 11 * self.scale, foot_y + 5.0 * self.scale, fill="#181825", outline=neon_color, width=2.2)

        if self.is_running:
            start_angle = (self.anim_tick * 45) % 360
            self.canvas.create_arc(cx - radius - 7, body_cy - radius - 7, cx + radius + 7, body_cy + radius + 7, start=start_angle, extent=110, style="arc", outline="#fbbf24", width=3)
            self.canvas.create_arc(cx - radius - 7, body_cy - radius - 7, cx + radius + 7, body_cy + radius + 7, start=(start_angle + 180) % 360, extent=110, style="arc", outline="#38bdf8", width=3)

        rad = math.radians(self.rotation_angle)
        cos_a, sin_a = math.cos(rad), math.sin(rad)

        def rotate_pt(px: float, py: float) -> tuple[float, float]:
            return cx + px * cos_a - py * sin_a, body_cy + px * sin_a + py * cos_a

        ear_h = 11 * self.scale
        for side in (-1, 1):
            depth = max(0.2, 1.0 - (side * self.head_turn_3d * 0.65))
            ew_3d = 5.5 * self.scale * depth
            ed_3d = (radius + 1) - abs(turn_x) * 0.25
            pts = [
                rotate_pt(side * (ed_3d - 2) + turn_x * 0.4, -ear_h - turn_y * 0.3),
                rotate_pt(side * (ed_3d + ew_3d) + turn_x * 0.4, -ear_h - turn_y * 0.3),
                rotate_pt(side * (ed_3d + ew_3d) + turn_x * 0.4, ear_h - turn_y * 0.3),
                rotate_pt(side * (ed_3d - 2) + turn_x * 0.4, ear_h - turn_y * 0.3),
            ]
            self.canvas.create_polygon(pts, fill=neon_color, outline="")

        self.canvas.create_oval(cx - radius, body_cy - radius, cx + radius, body_cy + radius, fill="#181825", outline=neon_color, width=3)
        ant_x, ant_y = rotate_pt(turn_x * 0.7, -radius + (5 * self.scale) + turn_y * 0.6)
        ant_r = 3.2 * self.scale
        self.canvas.create_oval(ant_x - ant_r, ant_y - ant_r, ant_x + ant_r, ant_y + ant_r, fill=eye_color, outline="")

        vw = (24 * self.scale) * max(0.72, 1.0 - abs(self.head_turn_3d) * 0.22)
        vh = (14.5 * self.scale) * max(0.75, 1.0 - abs(self.head_pitch_3d) * 0.18)
        vcx, vcy = cx + turn_x * 0.85, body_cy + turn_y * 0.85
        self.canvas.create_oval(vcx - vw, vcy - vh + 2, vcx + vw, vcy + vh + 2, fill="#0b0b12", outline="#313244", width=1.5)
        eye_sep = (10.5 * self.scale) * max(0.7, 1.0 - abs(self.head_turn_3d) * 0.25)

        if self.dizzy_timer > 0:
            for side in (-1, 1):
                ex, ey = vcx + (side * eye_sep), vcy + 1
                spiral_pts: list[float] = []
                for step in range(18):
                    ang = (step * 0.55) + (self.anim_tick * 3.0 * side)
                    rad_s = (step / 18.0) * (6.2 * self.scale)
                    spiral_pts.extend([ex + math.cos(ang) * rad_s, ey + math.sin(ang) * rad_s])
                self.canvas.create_line(spiral_pts, fill=eye_color, width=2, smooth=True)
        elif self.yawn_timer > 0:
            ew = 5.5 * self.scale
            for side in (-1, 1):
                self.canvas.create_arc(vcx + side * eye_sep - ew, vcy - 5, vcx + side * eye_sep + ew, vcy + 3, start=0, extent=180, style="arc", outline=eye_color, width=2.5)
            yawn_env = math.sin(min(1.0, self.yawn_timer / 1.0) * math.pi)
            mouth_open = yawn_env * (6.0 * self.scale)
            if mouth_open > 0.6:
                self.canvas.create_oval(vcx - 5.0 * self.scale, vcy + 4.5 * self.scale, vcx + 5.0 * self.scale, vcy + 4.5 * self.scale + mouth_open, fill="#f38ba8", outline=eye_color, width=1.4)
        elif sleeping_now:
            ew = 6.0 * self.scale
            for side in (-1, 1):
                self.canvas.create_arc(vcx + side * eye_sep - ew, vcy - 2, vcx + side * eye_sep + ew, vcy + 6, start=180, extent=180, style="arc", outline=eye_color, width=2.5)
        else:
            if self._eye_target is not None and time.time() < self._eye_target_until:
                mx, my = self._eye_target
            else:
                cur_mouse = self.root.winfo_pointerxy()
                if isinstance(cur_mouse, (tuple, list)) and len(cur_mouse) == 2:
                    mx, my = int(cur_mouse[0]), int(cur_mouse[1])
                    if (mx, my) != self.last_mouse_pos:
                        self.last_mouse_pos = (mx, my)
                        self.last_mouse_move_time = time.time()
                else:
                    mx, my = self.last_mouse_pos
            win_cx, win_cy = self.root.winfo_x() + cx, self.root.winfo_y() + body_cy
            ang = math.atan2(my - win_cy, mx - win_cx)
            dist = min(3.2 * self.scale, math.hypot(mx - win_cx, my - win_cy) * 0.015)
            ox, oy = math.cos(ang) * dist, math.sin(ang) * dist
            blink_period = 155 if self.work_mode_until > time.time() else 75
            blink = (int(self.anim_tick * 10) % blink_period) == 0
            ew, eh = 5.2 * self.scale, (1.2 if blink else 6.8) * self.scale
            for side in (-1, 1):
                ex, ey = vcx + (side * eye_sep) + ox, vcy + 1 + oy
                self.canvas.create_oval(ex - ew, ey - eh, ex + ew, ey + eh, fill=eye_color, outline="")

        if not self.is_hanging:
            for side in (-1, 1):
                if sleeping_now:
                    hx, hy = cx + side * (radius * 0.65), body_cy + (radius * 0.65) + breathe * 0.5
                elif self.wave_timer > 0 and side == 1:
                    wave_ang = math.sin(self.anim_tick * 2.4) * 10.0
                    hx = cx + (radius + 16 * self.scale) + math.cos(self.anim_tick * 2.4) * 4.0
                    hy = body_cy - (18 * self.scale) + wave_ang
                elif self.is_running:
                    hx, hy = cx + side * (radius + 12 * self.scale), body_cy + math.sin(self.anim_tick * 2.5 + side) * 6.0 * self.scale
                else:
                    hx, hy = cx + side * (radius + 10 * self.scale) + turn_x * 0.3, body_cy + (8 * self.scale) + math.sin(self.anim_tick * 0.6 + side) * 3.0 * self.scale
                hr = 5.5 * self.scale
                self.canvas.create_oval(hx - hr, hy - hr, hx + hr, hy + hr, fill="#181825", outline=neon_color, width=2.2)

        for zp in self.zzz_particles:
            size = max(6, int(zp["size"] * (0.65 + 0.35 * zp["life"])))
            self.canvas.create_text(zp["x"], zp["y"], text=zp["char"], fill="#c7d2fe", font=("Segoe UI", size, "bold"))

        if self.dizzy_timer > 0:
            for idx in range(3):
                star_ang = (self.anim_tick * 1.6) + (idx * 2.1)
                sx = cx + math.cos(star_ang) * (radius * 0.78)
                sy = body_cy - radius - 8 + math.sin(star_ang) * 4.5
                self.canvas.create_text(sx, sy, text="★", fill="#fde047", font=("Segoe UI", 10, "bold"))

        for star in self.impact_stars:
            size = max(5, int(star["size"] * star["life"]))
            self.canvas.create_text(star["x"], star["y"], text="★", fill=star["color"], font=("Segoe UI", size, "bold"))

        if self.is_running and self.current_step > 0:
            self.canvas.create_text(cx, body_cy + radius - 6, text=f"#{self.current_step}", fill="#fbbf24", font=("Segoe UI", 8, "bold"))

    def capture_clean_screen(self) -> Image.Image:
        global LAST_REGION_SHOT, USE_NEXT_REGION_SHOT
        with STATE_LOCK:
            if USE_NEXT_REGION_SHOT and LAST_REGION_SHOT is not None:
                queued_shot = LAST_REGION_SHOT
                USE_NEXT_REGION_SHOT = False
                return queued_shot

        done_event = threading.Event()

        def hide_overlays() -> None:
            self.root.attributes("-alpha", 0.0)
            if self.shadow_win is not None and self.shadow_win.winfo_exists():
                self.shadow_win.withdraw()
            if self.is_expanded:
                self.bar_win.withdraw()
            if self.is_chat_open and self.chat_win is not None and self.chat_win.winfo_exists():
                self.chat_win.withdraw()
            done_event.set()

        self.root.after(0, hide_overlays)
        done_event.wait(timeout=0.4)
        time.sleep(0.08)

        win_rect = get_foreground_window_rect() if self.active_window_crop else None
        bounds = win_rect if win_rect is not None else get_monitor_bounds(self.monitor_index)
        with mss.mss() as capture_ctx:
            raw = capture_ctx.grab(bounds)
            shot = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")

        def restore_overlays() -> None:
            self.root.attributes("-alpha", 1.0)
            if self.shadow_win is not None and self.shadow_win.winfo_exists():
                self.sync_floor_shadow()
            if self.is_expanded:
                self.bar_win.deiconify()
            if self.is_chat_open and self.chat_win is not None and self.chat_win.winfo_exists():
                self.chat_win.deiconify()
            self._enforce_all_topmost()

        self.root.after(0, restore_overlays)
        return shot

    def on_action_btn(self) -> None:
        if self.is_running:
            self.emergency_stop()
        else:
            self.on_send()

    def on_send(self) -> None:
        goal = self.entry.get().strip()
        if not goal or self.is_running:
            return
        self.wake_up()
        self.close_speech_bubble()
        if self.warn_long_message and len(goal) > self.max_message_chars:
            notify_long_message("input", goal, self.max_message_chars, self)
        self.cmd_history.append(goal)
        self.append_chat_message("user", goal)
        self.history_idx = -1
        self.entry.delete(0, tk.END)

        self.is_running = True
        self.is_paused = False
        self.stop_requested = False
        self.current_step = 0
        self.action_btn.config(text="Stop", bg="#f38ba8")
        self.update_status("Starting...", "#fbbf24")
        threading.Thread(target=self.agent_loop, args=(goal,), daemon=True).start()

    def _is_simple_chat_prompt(self, goal: str) -> bool:
        cleaned = goal.strip().lower().rstrip("!?.")
        greetings = {"hello", "hi", "hey", "yo", "salut", "bonjour", "bonsoir", "coucou", "ok", "merci", "thanks"}
        if cleaned in greetings:
            return True
        action_words = (
            "open", "run", "cmd", "terminal", "file", "folder", "click", "type", "scroll",
            "screen", "window", "volume", "mute", "timer", "note", "clip", "shot", "screenshot",
            "ouvre", "lance", "fichier", "dossier", "ecran", "fenetre", "son", "minuteur", "mcp",
        )
        return len(cleaned) <= 45 and not any(word in cleaned for word in action_words)

    def agent_loop(self, goal: str) -> None:
        final_text: Optional[str] = None
        try:
            simple_chat = self._is_simple_chat_prompt(goal)
            steps_limit = 1 if simple_chat else self.max_steps

            for step_index in range(steps_limit):
                if self.stop_requested:
                    self.update_status("Stopped", "#f38ba8")
                    break
                while self.is_paused and not self.stop_requested:
                    time.sleep(0.2)
                if self.stop_requested:
                    self.update_status("Stopped", "#f38ba8")
                    break

                self.current_step = step_index + 1
                self.update_status(f"Step {self.current_step}...", "#fbbf24")
                active_title = get_foreground_window_title()

                if simple_chat:
                    screenshot = None
                    prompt = goal
                elif self.read_screen_as_text:
                    screen_text = read_screen_text(region_only=False)
                    screenshot = None
                    header = f"[Active window: {active_title} | Monitor: {self.monitor_index} | Mode: TEXT]\n{screen_text}"
                    prompt = f"{header}\n{goal}" if step_index == 0 else f"{header}\nContinue the task or confirm completion."
                else:
                    screenshot = self.capture_clean_screen()
                    scope = "WIN" if self.active_window_crop else "MON"
                    header = f"[Active window: {active_title} | Monitor: {self.monitor_index} | Scope: {scope}]"
                    prompt = f"{header}\n{goal}" if step_index == 0 else f"{header}\nContinue the task or confirm completion."

                final_text = send_with_fallback(
                    screenshot,
                    prompt,
                    self.update_status,
                    sync_ui_callback=self.sync_model_dropdown,
                    allow_tools=not simple_chat,
                )

                if final_text and final_text.strip():
                    if self.warn_long_message and len(final_text) > self.max_message_chars:
                        self.root.after(0, lambda text=final_text: notify_long_message("reply", text, self.max_message_chars, self))
                    self.update_status("Done!", "#a6e3a1")
                    self.root.after(0, lambda text=final_text: self.append_chat_message("assistant", text))
                    if not self.is_chat_open and not self.dnd_mode:
                        self.root.after(0, lambda text=final_text: self.show_speech_bubble(text))
                    break
                time.sleep(0.35)
            else:
                fallback_msg = f"Aucune réponse textuelle après {steps_limit} étapes (vérifie la clé API ou le modèle)."
                self.update_status("No reply", "#f38ba8")
                self.root.after(0, lambda msg=fallback_msg: self.append_chat_message("assistant", msg))
                if not self.is_chat_open and not self.dnd_mode:
                    self.root.after(0, lambda msg=fallback_msg: self.show_speech_bubble(msg))
        except Exception as exc:
            err_msg = f"Error: {str(exc)[:120]}"
            self.update_status(f"Error: {str(exc)[:32]}", "#f38ba8")
            self.root.after(0, lambda msg=err_msg: self.append_chat_message("assistant", msg))
            print("Agent error:", exc)
        finally:
            self.root.after(0, lambda: self.root.attributes("-alpha", 1.0))
            self.is_running = False
            self.is_paused = False
            self.stop_requested = False
            self.current_step = 0
            _, hover_col, _ = self.themes[self.current_theme]
            self.root.after(0, lambda: self.pause_btn.config(text="Pause", bg="#313244", fg="#f9e2af"))
            self.root.after(0, lambda: self.action_btn.config(text="Go", bg=hover_col))
            if self.is_expanded:
                self.root.after(80, self.entry.focus_force)

    def quit_app(self) -> None:
        self.stop_requested = True
        MCP_MANAGER.stop_all()
        if self._anim_after_id is not None:
            try:
                self.root.after_cancel(self._anim_after_id)
            except Exception:
                pass
        self.close_speech_bubble()
        for window in (self.shadow_win, self.grid_win, self.settings_win, self.mcp_win, self.chat_win):
            if window is not None and window.winfo_exists():
                window.destroy()
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    app = InteractiveRobotUI()
    app.run()