import json
import re
from pathlib import Path

BASE_URL = "https://api.avtodproc.com/storage/uploads/exam-test-questions/"
INPUT_DIR = Path("AllTests/parsing")
OUTPUT_ROOT = Path("AllTests")


def extract_test_number(file_path: Path) -> int:
    match = re.search(r"(\d+)", file_path.stem)
    if not match:
        raise ValueError(f"Не удалось определить номер теста из имени файла: {file_path.name}")
    return int(match.group(1))


def extract_next_data(html: str) -> dict:
    match = re.search(r'<script id="__NEXT_DATA__".*?>(.*?)</script>', html, re.DOTALL)
    if not match:
        raise ValueError("JSON __NEXT_DATA__ не найден")
    return json.loads(match.group(1))


def parse_questions_from_html(html: str) -> list[dict]:
    data = extract_next_data(html)

    try:
        questions = data["props"]["pageProps"]["userExamTest"]["exam_test"]["questions"]
    except KeyError as exc:
        raise ValueError("В HTML нет блока userExamTest.exam_test.questions") from exc

    result: list[dict] = []

    for q in questions:
        question_text = q["translation"]["title"].strip()
        image_name = q.get("image")
        image_url = BASE_URL + image_name if image_name else None

        answers: list[str] = []
        correct_index = None

        for i, answer in enumerate(q.get("answers", [])):
            answer_text = answer["translation"]["title"].strip()
            answers.append(answer_text)
            if answer.get("is_right"):
                correct_index = i

        if correct_index is None:
            raise ValueError(f"Не найден правильный ответ для вопроса: {question_text[:60]}")

        result.append(
            {
                "question": question_text,
                "answers": answers,
                "correct": correct_index,
                "image": image_url,
            }
        )

    return result


def parse_file(input_file: Path) -> Path:
    test_number = extract_test_number(input_file)
    output_dir = OUTPUT_ROOT / f"TEST{test_number}"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_file = output_dir / f"test{test_number}.json"

    html = input_file.read_text(encoding="utf-8")
    questions = parse_questions_from_html(html)
    output_file.write_text(json.dumps(questions, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_file


def main() -> None:
    input_files = sorted(
        [
            path
            for path in INPUT_DIR.iterdir()
            if path.is_file() and path.suffix.lower() in {".txt", ".html"}
        ],
        key=extract_test_number,
    )

    if not input_files:
        print("❌ В папке AllTests/parsing нет .txt или .html файлов")
        return

    success_count = 0
    for input_file in input_files:
        try:
            output_file = parse_file(input_file)
            success_count += 1
            print(f"✅ {input_file.name} -> {output_file}")
        except Exception as exc:
            print(f"❌ {input_file.name}: {exc}")

    print(f"\nГотово. Успешно обработано файлов: {success_count}/{len(input_files)}")


if __name__ == "__main__":
    main()