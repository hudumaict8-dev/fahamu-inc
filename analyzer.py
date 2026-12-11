import os
import pandas as pd
from docx import Document


def inspect_docx(file_path: str, target_words: int = 0) -> dict:
    doc = Document(file_path)
    para_words = sum(len(p.text.split()) for p in doc.paragraphs)
    table_words = sum(
        len(cell.text.split())
        for table in doc.tables
        for row in table.rows
        for cell in row.cells
    )
    total_words = para_words + table_words
    completion_pct = round((total_words / target_words) * 100, 1) if target_words > 0 else 0.0

    return {
        "file_type": "DOCX Manuscript",
        "total_words": total_words,
        "paragraph_count": len([p for p in doc.paragraphs if p.text.strip()]),
        "table_count": len(doc.tables),
        "target_words": target_words,
        "completion_percentage": completion_pct,
    }


def inspect_dataset(file_path: str) -> dict:
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".csv":
        df = pd.read_csv(file_path)
    elif ext in [".xlsx", ".xls"]:
        df = pd.read_excel(file_path)
    else:
        raise ValueError(f"Unsupported format: {ext}")

    return {
        "file_type": f"Dataset ({ext.upper()})",
        "sample_size_rows": int(df.shape[0]),
        "variables_columns": int(df.shape[1]),
        "missing_values_count": int(df.isna().sum().sum()),
    }


def analyze_upload(file_path: str, target_words: int = 0) -> dict:
    if not os.path.exists(file_path):
        return {"error": "File not found"}
    ext = os.path.splitext(file_path)[1].lower()
    try:
        if ext == ".docx":
            return inspect_docx(file_path, target_words)
        elif ext in [".csv", ".xlsx", ".xls"]:
            return inspect_dataset(file_path)
    except Exception as e:
        return {"error": str(e)}
    return {"file_type": ext.upper(), "status": "Stored"}
