import asyncio
import html
import json
import random
import re
import time
from urllib import error, request

import config


def _normalize_model_name(model: str) -> str:
    name = (model or "").strip()
    if name.startswith("models/"):
        name = name[len("models/") :]
    return name or "gemini-2.5-flash"


def _extract_http_error_message(exc: error.HTTPError) -> str:
    try:
        raw = exc.read().decode("utf-8")
        payload = json.loads(raw)
        return payload.get("error", {}).get("message", raw)
    except Exception:
        return ""


# Глобальный лимит одновременных AI-запросов в одном процессе бота.
_AI_SEMAPHORE = asyncio.Semaphore(config.GEMINI_MAX_CONCURRENCY)


_MD_BOLD = re.compile(r"\*\*([^\n*]+?)\*\*")
_MD_ITALIC = re.compile(r"(?<![\w*])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![\w*])")
_MD_BULLET = re.compile(r"^[ \t]*[*-][ \t]+", re.M)


def format_advice_html(text: str) -> str:
    """Ответ Gemini (Markdown) → HTML для сообщений бота (parse_mode=HTML)."""
    out = html.escape((text or "").strip(), quote=False)
    out = _MD_BOLD.sub(r"<b>\1</b>", out)
    out = _MD_ITALIC.sub(r"<i>\1</i>", out)
    return _MD_BULLET.sub("• ", out)


def format_advice_plain(text: str) -> str:
    """Ответ Gemini без Markdown-звёздочек — для .txt файла."""
    out = _MD_BOLD.sub(r"\1", (text or "").strip())
    out = _MD_ITALIC.sub(r"\1", out)
    return _MD_BULLET.sub("• ", out)


def _thinking_config(model_name: str) -> dict | None:
    """Ограничить «размышление» модели.

    У Gemini 2.5 / 3.x токены размышления считаются внутри maxOutputTokens:
    без ограничения модель тратит почти весь лимит на размышление,
    и ответ обрывается на середине (finishReason = MAX_TOKENS).
    """
    name = model_name.lower()
    if name.startswith("gemini-3"):
        return {"thinkingLevel": config.GEMINI_THINKING_LEVEL}
    if name.startswith("gemini-2.5"):
        # 2.5 Pro нельзя полностью отключить размышление, минимум — 128
        return {"thinkingBudget": 128 if "pro" in name else 0}
    return None


def _should_retry_http(code: int) -> bool:
    return code == 429 or 500 <= code < 600


def _sleep_backoff(attempt: int) -> None:
    base = 0.45 * (2 ** max(0, attempt - 1))
    jitter = random.uniform(0.0, 0.25)
    time.sleep(base + jitter)


def _normalize_line(text: str) -> str:
    cleaned = text.strip().lower()
    cleaned = cleaned.strip("«»\"'`.,:;!?()-[]{} ։ ")
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned


def _remove_standalone_answer_repeat(text: str, answers: list[str]) -> str:
    lines = text.splitlines()
    non_empty_indexes = [i for i, line in enumerate(lines) if line.strip()]
    if len(non_empty_indexes) < 2:
        return text

    first_i = non_empty_indexes[0]
    second_i = non_empty_indexes[1]
    first_line = lines[first_i].strip()
    second_line = lines[second_i].strip()

    starts_with_first_item = bool(re.match(r"^1\s*[\)\.-]", second_line))
    if not starts_with_first_item:
        return text

    normalized_first = _normalize_line(first_line)
    normalized_answers = {_normalize_line(a) for a in answers}
    short_generic_answers = {"այո", "ոչ", "yes", "no"}

    if normalized_first in normalized_answers or normalized_first in short_generic_answers:
        lines[first_i] = ""
        # Если после удалённой строки были пустые строки — оставляем максимум одну.
        i = first_i + 1
        seen_blank = False
        while i < len(lines) and not lines[i].strip():
            if seen_blank:
                lines[i] = ""
            seen_blank = True
            i += 1

        cleaned = "\n".join(lines).lstrip("\n")
        return cleaned

    return text


def _force_start_from_first_item(text: str) -> str:
    lines = text.splitlines()
    for idx, line in enumerate(lines):
        if re.match(r"^\s*1\s*[\)\.-]", line):
            return "\n".join(lines[idx:]).lstrip("\n")
    return text


def _ask_gemini_advice_sync(api_key: str, model: str, question_text: str, answers: list[str], correct_index: int | None = None) -> str:
    answers_text = "\n".join([
        f"{i + 1}) {'✅ ' if i == correct_index else ''}{a}"
        for i, a in enumerate(answers)
    ])

    if correct_index is not None and 0 <= correct_index < len(answers):
        correct_note = (
            f"Ճիշտ պատասխանն է՝ «{answers[correct_index]}» (տարբերակ {correct_index + 1})։ "
        )
    else:
        correct_note = ""

    prompt = (
        "Դու վարորդական քննության AI օգնական ես։ "
        "ՊԱՏԱՍԽԱՆԸ ԳՐԻՐ ՄԻԱՅՆ ՀԱՅԵՐԵՆ։ "
        f"{correct_note}"
        "Բացատրիր՝ ինչու է հենց այդ տարբերակը ճիշտ, և ինչու մյուսները սխալ են։ "
        "Պատասխանը ձևավորիր գեղեցիկ ու կարճ՝ emoji-ներով և 3-5 կետով։ "
        "Պարտադիր կառուցվածք՝ "
        "1) ✅ Ճիշտ տարբերակը, "
        "2) 📘 Կարճ կանոն, "
        "3) ⚠️ Բացառություն (եթե կա), "
        "4) 🛣 Օրինակ իրավիճակ (1 նախադասություն)։ "
        "Մի գրիր առանձին տողով միայն ճիշտ պատասխանի բառը (օր.` «Ոչ»)՝ կետերից առաջ։ "
        "Պատասխանը ՊԱՐՏԱԴԻՐ սկսիր հենց «1)» կետից և ոչ մի նախադասություն մի գրիր դրանից առաջ։ "
        "Եղիր կոնկրետ, հետաքրքիր, առանց երկար ջրի։ Առավելագույնը՝ մոտ 700 նիշ։\n\n"
        f"Հարց՝ {question_text}\n"
        "Տարբերակներ՝\n"
        + answers_text
    )

    def make_body(prompt_text: str, max_tokens: int, model_name: str) -> dict:
        generation_config = {
            "temperature": config.GEMINI_TEMPERATURE,
            "maxOutputTokens": max_tokens,
        }
        thinking = _thinking_config(model_name)
        if thinking:
            generation_config["thinkingConfig"] = thinking
        return {
            "contents": [
                {
                    "parts": [
                        {"text": prompt_text}
                    ]
                }
            ],
            "generationConfig": generation_config,
        }

    requested_model = _normalize_model_name(model)
    fallback_models = [
        requested_model,
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-2.0-flash",
        "gemini-2.0-flash-lite",
    ]
    # убираем дубли, сохраняя порядок
    seen = set()
    fallback_models = [m for m in fallback_models if not (m in seen or seen.add(m))]

    last_http_code = None
    last_http_message = ""
    short_result = ""

    base_tokens = config.GEMINI_MAX_OUTPUT_TOKENS
    for api_version in ("v1beta", "v1"):
        for model_name in fallback_models:
            for body in (
                make_body(prompt, base_tokens, model_name),
                # повтор: с вдвое большим лимитом на случай обрыва по MAX_TOKENS
                make_body(prompt + "\n\nՊատասխանը տուր ավելի պարզ, կառուցվածքային և ընթեռնելի ձևով՝ կետերով։", base_tokens * 2, model_name),
            ):
                url = (
                    f"https://generativelanguage.googleapis.com/{api_version}/"
                    f"models/{model_name}:generateContent?key={api_key}"
                )
                request_payload = json.dumps(body).encode("utf-8")
                for attempt in range(1, 4):
                    req = request.Request(
                        url,
                        data=request_payload,
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )

                    try:
                        with request.urlopen(req, timeout=config.GEMINI_TIMEOUT) as resp:
                            payload = json.loads(resp.read().decode("utf-8"))
                        candidates = payload.get("candidates") or []
                        if not candidates:
                            break

                        finish_reason = candidates[0].get("finishReason")
                        parts = candidates[0].get("content", {}).get("parts", [])
                        text_parts = [p.get("text", "") for p in parts if p.get("text") and not p.get("thought")]
                        result = "\n".join(text_parts).strip()
                        if not result:
                            break

                        result = _remove_standalone_answer_repeat(result, answers)
                        result = _force_start_from_first_item(result)

                        # Обрезанный по лимиту ответ не принимаем — пробуем дальше с большим лимитом
                        if finish_reason == "MAX_TOKENS" or len(result) < 100:
                            if len(result) > len(short_result):
                                short_result = result
                            break

                        return result
                    except error.HTTPError as exc:
                        last_http_code = exc.code
                        last_http_message = _extract_http_error_message(exc)
                        # Модель не поддерживает thinkingConfig — повторяем без него
                        gen_cfg = body["generationConfig"]
                        if exc.code == 400 and "thinkingConfig" in gen_cfg:
                            gen_cfg.pop("thinkingConfig")
                            request_payload = json.dumps(body).encode("utf-8")
                            continue
                        if attempt < 3 and _should_retry_http(exc.code):
                            _sleep_backoff(attempt)
                            continue
                        break
                    except Exception:
                        if attempt < 3:
                            _sleep_backoff(attempt)
                            continue
                        break

    if short_result:
        return short_result
    if last_http_code:
        suffix = f" | {last_http_message}" if last_http_message else ""
        return f"❌ Gemini HTTP error: {last_http_code}{suffix}"
    return "❌ Не удалось получить ответ от Gemini"


async def ask_gemini_advice(
    api_key: str,
    model: str,
    question_text: str,
    answers: list[str],
    correct_index: int | None = None,
) -> str:
    async with _AI_SEMAPHORE:
        return await asyncio.to_thread(
            _ask_gemini_advice_sync,
            api_key,
            model,
            question_text,
            answers,
            correct_index,
        )
