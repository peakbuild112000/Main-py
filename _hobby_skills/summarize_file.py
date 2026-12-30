import os

def summarize_file(path: str, max_chars: int = 500) -> str:
    """Return the first max_chars characters of the file at *path*.
    If the file does not exist or cannot be read, returns an error message.
    """
    if not os.path.isfile(path):
        return f"Error: File not found: {path}"
    try:
        with open(path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read(max_chars)
            if len(content) == max_chars:
                return content + "..."
            return content
    except Exception as e:
        return f"Error reading file: {e}"

def run(path: str, max_chars: int = 500) -> str:
    """Skill entry point.
    Parameters
    ----------
    path: str
        Path to the file to summarize.
    max_chars: int, optional
        Maximum number of characters to return (default 500).
    """
    return summarize_file(path, max_chars)
