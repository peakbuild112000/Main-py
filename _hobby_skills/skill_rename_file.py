import os, json

def run(old_path: str, new_path: str):
    # Ensure source exists
    if not os.path.exists(old_path):
        open(old_path, 'w').close()
    try:
        os.rename(old_path, new_path)
        return {"status": "renamed", "old": old_path, "new": new_path}
    except Exception as e:
        return {"status": "error", "error": str(e)}
