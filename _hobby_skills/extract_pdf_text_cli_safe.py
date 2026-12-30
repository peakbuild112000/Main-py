import os, shutil, subprocess, tempfile, json

def run(path: str, max_chars: int = 500):
    """Extract text from PDF at *path* using pdftotext.
    Returns a dict with key 'text' containing up to *max_chars* characters, or an 'error' key.
    """
    if not os.path.isfile(path):
        return {"error": f"File not found: {path}"}
    if shutil.which("pdftotext") is None:
        return {"error": "pdftotext command not found. Install poppler-utils."}
    # Create temporary file for output
    with tempfile.NamedTemporaryFile(delete=False, suffix=".txt") as tmp:
        txt_path = tmp.name
    try:
        # Run pdftotext; -layout preserves layout
        result = subprocess.run(["pdftotext", "-layout", path, txt_path], capture_output=True, text=True)
        if result.returncode != 0:
            return {"error": f"pdftotext failed: {result.stderr.strip()}"}
        with open(txt_path, "r", encoding="utf-8", errors="ignore") as f:
            text = f.read()
        if max_chars is not None:
            text = text[:max_chars]
        return {"text": text}
    finally:
        try:
            os.remove(txt_path)
        except OSError:
            pass