import os
from typing import Dict, Any

def run(path: str) -> Dict[str, Any]:
    """Return {'lines': n} where n is the number of lines in the file at *path*, or {'error': msg}."""
    if not os.path.isfile(path):
        return {"error": f"File not found: {path}"}
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            line_count = sum(1 for _ in f)
        return {"lines": line_count}
    except Exception as e:
        return {"error": str(e)}

def skill_count_lines_in_file(args: dict) -> dict:
    path = args.get("path", "")
    return run(path)
