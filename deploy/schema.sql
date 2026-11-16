-- Базовые таблицы с тестами и вопросами.
-- Остальные таблицы (настройки, пользователи, история AI и т.д.) бот создаёт сам при старте.
-- После создания таблиц вопросы загружаются скриптом import_questions_db.py.

CREATE TABLE IF NOT EXISTS tests (
    id SERIAL PRIMARY KEY,
    test_number INTEGER NOT NULL UNIQUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY,
    test_id INTEGER NOT NULL REFERENCES tests(id) ON DELETE CASCADE,
    question TEXT NOT NULL,
    answers JSONB NOT NULL,
    correct INTEGER NOT NULL,
    image TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_questions_test_id ON questions(test_id);
