# Hobby AI — `Main.py`

Agent de bureau automatisé en Python (interface Tkinter) capable d'interagir avec l'écran, le clavier, la souris, les fenêtres et des serveurs MCP, via Groq ou Google Gemini.

- **Démo / présentation :** https://peakbuild112000.github.io/Main-py/
- **Code source :** `Main.py` (point d'entrée unique)

## Contenu du dépôt

| Fichier | Rôle |
| --- | --- |
| `Main.py` | Application principale (interface + logique de l'agent) |
| `Main.py.bak` | Sauvegarde de la version précédente |
| `patch_hobby.py` | Script de patch |
| `_hobby_memory.py` | État des discussions sauvegardées |
| `_hobby_settings.example.json` | Modèle de configuration **sans clé API** |
| `_hobby_skills/` | Modules de compétences de l'agent |
| `docs/index.html` | Page de présentation (GitHub Pages) |

Les fichiers `_hobby_settings.json` (clés API), `_hobby_audit.jsonl` (journal local) et le reste du dossier `Downloads` sont volontairement ignorés par `.gitignore`.

## Installation

```powershell
pip install google-genai groq mss pillow pyautogui
```

Copie `_hobby_settings.example.json` vers `_hobby_settings.json`, puis ajoute ta clé API dans `"api_keys"` :

```json
"api_keys": ["gsk_..."]
```

> ⚠️ Ne commite jamais `_hobby_settings.json` : il contient tes clés API en clair.

## Lancement

```powershell
python Main.py
```

## Fonctionnalités principales

- Interface graphique Tkinter (thème personnalisable, profils *Dev / Focus / Safe*)
- Pilotage du bureau : capture d'écran, souris, clavier, gestion des fenêtres
- Macros configurables et minuteur de travail
- Intégration Groq / Google Gemini, serveurs MCP, discussions sauvegardées
- Mode `dry_run` et approbation manuelle pour les actions sensibles
