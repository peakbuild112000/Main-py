import os, json

def run(folder: str) -> str:
    """Return a JSON-encoded list of filenames in the given folder, or an error message."""
    try:
        files = os.listdir(folder)
        return json.dumps(files)
    except Exception as e:
        return json.dumps({"error": str(e)})
