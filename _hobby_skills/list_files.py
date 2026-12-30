import os

def list_files(folder: str, ext: str = "") -> str:
    """Return a newline‑separated list of file names in *folder*.
    If *ext* is provided (e.g., ".txt"), only files ending with that extension are returned.
    Returns an empty string if the folder does not exist or contains no matching files.
    """
    if not os.path.isdir(folder):
        return ""
    try:
        files = os.listdir(folder)
        if ext:
            files = [f for f in files if f.lower().endswith(ext.lower())]
        return "\n".join(files)
    except Exception:
        return ""

def run(folder: str = ".", ext: str = "") -> str:
    """Skill entry point used by the self‑evolve test harness."""
    return list_files(folder, ext)
