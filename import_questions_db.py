import json
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv

load_dotenv()

QUESTIONS_FILE = Path("all_questions.json")


def get_connection() -> psycopg.Connection:
    host = os.getenv("DB_HOST")
    port = os.getenv("DB_PORT")
    dbname = os.getenv("DB_NAME")
    if not all([host, port, dbname, os.getenv("DB_USER"), os.getenv("DB_PASSWORD")]):
        raise RuntimeError("Заполните DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD в .env")
    return psycopg.connect(
        host=host,
        port=port,
        dbname=dbname,
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        connect_timeout=15,
    )


def load_questions() -> list[dict]:
    with QUESTIONS_FILE.open("r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, list):
        raise ValueError("all_questions.json должен содержать список вопросов")

    return data


def import_data() -> None:
    print("Загрузка all_questions.json …", flush=True)
    questions = load_questions()
    print(f"Вопросов в файле: {len(questions)}", flush=True)
    print("Подключение к PostgreSQL …", flush=True)

    with get_connection() as conn:
        with conn.cursor() as cur:
            test_numbers = sorted({int(q["test"]) for q in questions})

            for test_number in test_numbers:
                cur.execute(
                    """
                    INSERT INTO tests (test_number)
                    VALUES (%s)
                    ON CONFLICT (test_number) DO NOTHING
                    """,
                    (test_number,),
                )

            cur.execute("SELECT id, test_number FROM tests")
            test_map = {test_number: test_id for test_id, test_number in cur.fetchall()}

            inserted_or_updated = 0
            for q in questions:
                test_id = test_map[int(q["test"])]
                cur.execute(
                    """
                    INSERT INTO questions (id, test_id, question, answers, correct, image)
                    VALUES (%s, %s, %s, %s::jsonb, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        test_id = EXCLUDED.test_id,
                        question = EXCLUDED.question,
                        answers = EXCLUDED.answers,
                        correct = EXCLUDED.correct,
                        image = EXCLUDED.image,
                        updated_at = NOW()
                    """,
                    (
                        int(q["id"]),
                        test_id,
                        q["question"],
                        json.dumps(q["answers"], ensure_ascii=False),
                        int(q["correct"]),
                        q.get("image"),
                    ),
                )
                inserted_or_updated += 1

            conn.commit()

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM tests")
            tests_count = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM questions")
            questions_count = cur.fetchone()[0]

    print(f"✅ Импорт завершен. Обработано вопросов: {inserted_or_updated}")
    print(f"📚 В БД тестов: {tests_count}")
    print(f"❓ В БД вопросов: {questions_count}")


if __name__ == "__main__":
    import_data()
