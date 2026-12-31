# Hobby AI — `Main.py`

A Python desktop automation agent with a Tkinter interface. It can interact with the screen, keyboard, mouse, windows and MCP servers through Groq or Google Gemini.

- **Demo / showcase:** https://peakbuild112000.github.io/Main-py/
- **Source code:** `Main.py` (single entry point)

## Repository contents

| File | Purpose |
| --- | --- |
| `Main.py` | Main application (GUI + agent logic) |
| `Main.py.bak` | Backup of the previous version |
| `patch_hobby.py` | Patch helper script |
| `_hobby_memory.py` | Saved chat threads state |
| `_hobby_settings.example.json` | Configuration template **without API keys** |
| `_hobby_skills/` | Agent skill modules |
| `docs/index.html` | Showcase page (GitHub Pages) |

`_hobby_settings.json` (API keys), `_hobby_audit.jsonl` (local log) and everything else in the `Downloads` folder are intentionally excluded via `.gitignore`.

## Installation

```powershell
pip install google-genai groq mss pillow pyautogui
```

Copy `_hobby_settings.example.json` to `_hobby_settings.json` and add your API key under `"api_keys"`:

```json
"api_keys": ["gsk_..."]
```

> ⚠️ Never commit `_hobby_settings.json`: it stores your API keys in plain text.

## Run

```powershell
python Main.py
```

## Key features

- Tkinter GUI with customizable themes and *Dev / Focus / Safe* profiles
- Desktop control: screen capture, mouse, keyboard, window management
- Configurable macros, work timer and do-not-disturb mode
- Groq / Google Gemini integration (with Vertex AI support), MCP servers, saved conversations
- `dry_run` mode and manual approval for sensitive actions
