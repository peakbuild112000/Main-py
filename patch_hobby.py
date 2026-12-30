import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"c:\Users\PC\Downloads")
MAIN_PY = ROOT / "Main.py"
SKILLS_DIR = ROOT / "_hobby_skills"
GENS_DIR = ROOT / "_hobby_generations"
DISABLED_DIR = ROOT / "_hobby_skills_disabled"
SETTINGS_FILE = ROOT / "_hobby_settings.json"

def main() -> None:
    if not MAIN_PY.exists():
        print("Missing:", MAIN_PY)
        sys.exit(1)

    # 1. Stop stray python processes except this one
    my_pid = os.getpid()
    ps_kill = (
        f"Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        f"Where-Object {{ $_.ProcessId -ne {my_pid} -and $_.CommandLine -like '*Main*' }} | "
        f"ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_kill], check=False)

    # 2. Backup Main.py once
    bak = ROOT / "Main.py.bak"
    if not bak.exists():
        shutil.copy2(MAIN_PY, bak)

    src = MAIN_PY.read_text(encoding="utf-8")

    # 3. Anchor ROOT_DIR on Downloads even from _hobby_generations
    old_paths = (
        'BASE_DIR = os.path.dirname(os.path.abspath(__file__))\n'
        'SETTINGS_PATH = os.path.join(BASE_DIR, "_hobby_settings.json")\n'
        'MEMORY_PY_PATH = os.path.join(BASE_DIR, "_hobby_memory.py")\n'
        'AUDIT_LOG_PATH = os.path.join(BASE_DIR, "_hobby_audit.jsonl")\n'
        'SKILLS_DIR = os.path.join(BASE_DIR, "_hobby_skills")\n'
        'GENERATIONS_DIR = os.path.join(BASE_DIR, "_hobby_generations")'
    )
    new_paths = (
        'BASE_DIR = os.path.dirname(os.path.abspath(__file__))\n'
        '_root_path = Path(r"c:\\Users\\PC\\Downloads")\n'
        'SETTINGS_PATH = str(_root_path / "_hobby_settings.json")\n'
        'MEMORY_PY_PATH = str(_root_path / "_hobby_memory.py")\n'
        'AUDIT_LOG_PATH = str(_root_path / "_hobby_audit.jsonl")\n'
        'SKILLS_DIR = str(_root_path / "_hobby_skills")\n'
        'GENERATIONS_DIR = str(_root_path / "_hobby_generations")'
    )
    if old_paths in src:
        src = src.replace(old_paths, new_paths, 1)

    # 4. Sync settings into _hobby_generations if present
    GENS_DIR.mkdir(parents=True, exist_ok=True)
    if SETTINGS_FILE.exists():
        shutil.copy2(SETTINGS_FILE, GENS_DIR / "_hobby_settings.json")
        cfg = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        cfg["auto_evolve_enabled"] = False
        SETTINGS_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")

    # 5. Move broken PyPDF2 skill out of active skills dirs
    DISABLED_DIR.mkdir(parents=True, exist_ok=True)
    for folder in (SKILLS_DIR, GENS_DIR / "_hobby_skills"):
        bad = folder / "extract_pdf_text.py"
        if bad.exists():
            shutil.move(str(bad), str(DISABLED_DIR / "extract_pdf_text.py"))

    # 6. Prevent key rotation on transient errors
    marker = "current_key_index += 1"
    guard = (
        'err_s = str(e).lower()\n'
        '            is_key_err = any(t in err_s for t in ("401", "invalid_api_key", "quota", "429", "resource_exhausted", "rate_limit"))\n'
        '            if not is_key_err:\n'
        '                time.sleep(2.0)\n'
        '                continue\n'
        '            current_key_index += 1'
    )
    if marker in src and "is_key_err" not in src:
        src = src.replace(marker, guard, 1)

    MAIN_PY.write_text(src, encoding="utf-8")

    # 7. Compile check
    chk = subprocess.run([sys.executable, "-m", "py_compile", str(MAIN_PY)], capture_output=True, text=True)
    if chk.returncode != 0:
        print("COMPILE_FAIL:", chk.stderr)
        sys.exit(1)

    # 8. Check loaded skills
    test = subprocess.run(
        [sys.executable, "-c", "import sys; sys.path.insert(0, r'c:\\Users\\PC\\Downloads'); import Main; print('SKILLS:', Main.load_skills_from_dir())"],
        capture_output=True, text=True,
    )
    print(test.stdout.strip())
    if test.stderr.strip():
        print(test.stderr.strip())

    # 9. Launch clean Main.py
    subprocess.Popen([sys.executable, str(MAIN_PY)], cwd=str(ROOT))
    print("LAUNCHED:", MAIN_PY)

if __name__ == "__main__":
    main()