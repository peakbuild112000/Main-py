import os, re, json

def run(directory: str, pattern: str):
    """Search for regex pattern in text files under directory.
    Returns a list of matches, each as a dict with 'file', 'line', 'content'."""
    compiled = re.compile(pattern)
    matches = []
    for root, _, files in os.walk(directory):
        for fname in files:
            if fname.lower().endswith(('.txt', '.py', '.md', '.json', '.csv', '.log')):
                path = os.path.join(root, fname)
                try:
                    with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                        for i, line in enumerate(f, 1):
                            if compiled.search(line):
                                matches.append({
                                    'file': path,
                                    'line': i,
                                    'content': line.rstrip('\n')
                                })
                except Exception:
                    continue
    return matches
