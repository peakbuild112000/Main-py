import os
from typing import Dict, Any

def extract_text_from_pdf(path: str) -> Dict[str, Any]:
    """Extract text from the PDF at *path*.
    Returns a dict with either {'text': ...} or {'error': ...}.
    """
    if not os.path.isfile(path):
        return {"error": f"File not found: {path}"}
    try:
        import PyPDF2
        with open(path, "rb") as f:
            reader = PyPDF2.PdfReader(f)
            text = ""
            for page in reader.pages:
                page_text = page.extract_text()
                if page_text:
                    text += page_text
        return {"text": text}
    except Exception as e:
        return {"error": str(e)}

# Expose as a skill function
def skill_extract_text_from_pdf(args: dict) -> dict:
    path = args.get("path", "")
    return extract_text_from_pdf(path)
