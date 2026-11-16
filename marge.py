import json
import os
import re

BASE_DIR = "AllTests"  # папка где TEST1, TEST2...
OUTPUT_FILE = "all_questions.json"


def extract_test_number(folder_name: str) -> int:
    match = re.search(r"(\d+)$", folder_name)
    return int(match.group(1)) if match else 0


all_questions = []
question_id = 1

test_folders = [
    folder
    for folder in os.listdir(BASE_DIR)
    if os.path.isdir(os.path.join(BASE_DIR, folder)) and folder.upper().startswith("TEST")
]
test_folders.sort(key=extract_test_number)

for folder in test_folders:
    folder_path = os.path.join(BASE_DIR, folder)
    test_number = extract_test_number(folder)

    json_files = [f for f in os.listdir(folder_path) if f.endswith(".json")]
    json_files.sort()

    for file_name in json_files:
        file_path = os.path.join(folder_path, file_name)

        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        for q in data:
            all_questions.append(
                {
                    "id": question_id,
                    "test": test_number,
                    "question": q.get("question", ""),
                    "answers": q.get("answers", []),
                    "correct": q.get("correct"),
                    "image": q.get("image"),
                }
            )
            question_id += 1

with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
    json.dump(all_questions, f, ensure_ascii=False, indent=2)

print(f"✅ Готово: {OUTPUT_FILE}")
print(f"📊 Всего вопросов: {len(all_questions)}")