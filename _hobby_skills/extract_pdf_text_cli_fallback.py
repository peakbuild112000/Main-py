import subprocess, os, json, sys, shlex

def run(path: str, max_chars: int = 5000):
    """Extract text from PDF at *path* using pdftotext.
    Returns first *max_chars* characters of the extracted text.
    """
    if not os.path.isfile(path):
        return f"Error: File not found: {path}"
    # Check if pdftotext is available
    try:
        subprocess.run(["pdftotext", "-v"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    except Exception:
        return "Error: 'pdftotext' command not found. Install poppler-utils."
    try:
        # Run pdftotext, output to stdout
        result = subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True, text=True, check=True)
        text = result.stdout
        if max_chars and len(text) > max_chars:
            text = text[:max_chars]
        return text
    except subprocess.CalledProcessError as e:
        return f"Error extracting PDF: {e}"