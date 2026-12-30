import os, json, sys

def run(folder: str):
    """Return JSON with most_recent path or error."""
    if not os.path.isdir(folder):
        return json.dumps({"error": f"Folder not found: {folder}"})
    files = [os.path.join(folder, f) for f in os.listdir(folder) if os.path.isfile(os.path.join(folder, f))]
    if not files:
        return json.dumps({"error": "No files in folder"})
    most_recent = max(files, key=os.path.getmtime)
    return json.dumps({"most_recent": most_recent})
