import subprocess, json, shlex, os

def _grep(pattern: str, path: str = '.') -> str:
    """Run grep recursively to find pattern in files under path.
    Returns a string of matches formatted as 'file:line_number:line_content'.
    """
    # Ensure path exists
    if not os.path.isdir(path):
        return f"Error: Path '{path}' is not a directory."
    # Build command safely
    cmd = ['grep', '-R', '--line-number', '--exclude-dir=.git', '--exclude=*.pyc', pattern, path]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        output = result.stdout.strip()
        if not output:
            return "No matches found."
        return output
    except Exception as e:
        return f"Error executing grep: {e}"

def run(pattern: str, path: str = '.') -> str:
    """Entry point for the skill.
    Args:
        pattern: The text pattern to search for (plain string, not regex).
        path: Directory to start the recursive search (default current directory).
    Returns:
        Matching lines with file and line numbers, or a message if none.
    """
    return _grep(pattern, path)

if __name__ == "__main__":
    import argparse, sys
    parser = argparse.ArgumentParser()
    parser.add_argument('pattern')
    parser.add_argument('path', nargs='?', default='.')
    args = parser.parse_args()
    print(run(args.pattern, args.path))