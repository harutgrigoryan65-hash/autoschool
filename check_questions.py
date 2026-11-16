import json

FILE_PATH = "all_questions.json"


def load_questions(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, list):
        raise ValueError("Файл должен содержать список вопросов")

    required = {"id", "test", "question", "answers", "correct", "image"}

    for i, q in enumerate(data, start=1):
        missing = required - q.keys()
        if missing:
            raise ValueError(f"Вопрос #{i}: отсутствуют поля {sorted(missing)}")

        if not isinstance(q["id"], int):
            raise ValueError(f"Вопрос #{i}: id должен быть int")

        if not isinstance(q["test"], int):
            raise ValueError(f"Вопрос #{i}: test должен быть int")

        if not isinstance(q["question"], str) or not q["question"].strip():
            raise ValueError(f"Вопрос #{i}: question должен быть непустой строкой")

        if not isinstance(q["answers"], list) or len(q["answers"]) < 2:
            raise ValueError(f"Вопрос #{i}: answers должен быть списком (минимум 2 ответа)")

        if not isinstance(q["correct"], int) or not (0 <= q["correct"] < len(q["answers"])):
            raise ValueError(f"Вопрос #{i}: correct вне диапазона ответов")

        if q["image"] is not None and not isinstance(q["image"], str):
            raise ValueError(f"Вопрос #{i}: image должен быть строкой или null")

    return data


if __name__ == "__main__":
    questions = load_questions(FILE_PATH)
    print(f"✅ Успешно загружено вопросов: {len(questions)}")
    print("Пример первого вопроса:")
    print({
        "id": questions[0]["id"],
        "test": questions[0]["test"],
        "question": questions[0]["question"][:80] + ("..." if len(questions[0]["question"]) > 80 else ""),
        "answers_count": len(questions[0]["answers"]),
        "correct": questions[0]["correct"],
        "has_image": questions[0]["image"] is not None,
    })
