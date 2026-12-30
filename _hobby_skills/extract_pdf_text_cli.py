import subprocess, os

def run(path: str, max_chars: int = 5000):
    """Extract text from *path* PDF using `pdftotext`.
    Returns a dict with key 'text' on success or 'error' on failure.
    """
    if not os.path.isfile(path):
        return {"error": f"File not found: {path}"}
    try:
        # pdftotext reads from file and writes to stdout when output file is '-'
        result = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True, timeout=10)
    except FileNotFoundError:
        return {"error": "pdftotext command not found on this system"}
    if result.returncode != 0:
        return {"error": f"pdftotext failed: {result.stderr.strip()}"}
    text = result.stdout
    if max_chars and len(text) > max_chars:
        text = text[:max_chars]
    return {"text": text}
