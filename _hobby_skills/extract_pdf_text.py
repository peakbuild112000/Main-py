import subprocess, os

def run(path: str, max_chars: int = 500) -> str:
    """Extract text from a PDF file using pdftotext.
    Returns the first `max_chars` characters of the extracted text.
    If the file does not exist or pdftotext is unavailable, returns an empty string.
    """
    if not os.path.isfile(path):
        return ""
    try:
        # pdftotext reads from file and writes to stdout when output is '-'
        output = subprocess.check_output([
            "pdftotext", "-layout", "-nopgbrk", "-enc", "UTF-8", path, "-"
        ], stderr=subprocess.DEVNULL)
        text = output.decode("utf-8", errors="ignore")
        return text[:max_chars]
    except Exception:
        return ""
