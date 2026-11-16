import json
from pathlib import Path


def load_questions(path: str | Path = "all_questions.json") -> list[dict]:
    file_path = Path(path)
    with file_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, list):
        raise ValueError("all_questions.json должен содержать список")

    return data
