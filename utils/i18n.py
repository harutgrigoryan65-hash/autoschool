from typing import Literal

LangCode = Literal["hy", "ru", "en"]


def normalize_lang(lang_code: str | None) -> LangCode:
    if not lang_code:
        return "hy"

    code = lang_code.lower()
    if code.startswith("ru"):
        return "ru"
    if code.startswith("en"):
        return "en"
    return "hy"


_TRANSLATIONS: dict[str, dict[LangCode, str]] = {
    "menu_random": {
        "hy": "🎲 Պատահական հարցեր",
        "ru": "🎲 Случайные вопросы",
        "en": "🎲 Random questions",
    },
    "menu_exam": {
        "hy": "📝 Քննություն",
        "ru": "📝 Экзамен",
        "en": "📝 Exam",
    },
    "menu_web_exam": {
        "hy": "🚦 Քննություն 3D անիմացիայով",
        "ru": "🚦 Экзамен с 3D-анимацией",
        "en": "🚦 Exam with 3D animation",
    },
    "menu_duel": {
        "hy": "⚔️ 1v1 Մինի խաղ",
        "ru": "⚔️ 1v1 Мини-игра",
        "en": "⚔️ 1v1 Mini game",
    },
    "menu_cabinet": {
        "hy": "👤 Անձնական կաբինետ",
        "ru": "👤 Личный кабинет",
        "en": "👤 Personal Cabinet",
    },
    "menu_settings": {
        "hy": "⚙️ Կարգավորումներ",
        "ru": "⚙️ Настройки",
        "en": "⚙️ Settings",
    },
    "menu_language": {
        "hy": "🌐 Լեզու",
        "ru": "🌐 Язык",
        "en": "🌐 Language",
    },
    "menu_about": {
        "hy": "ℹ️ Մեր մասին",
        "ru": "ℹ️ О НАС",
        "en": "ℹ️ ABOUT",
    },
    "admin_panel": {
        "hy": "🛡️ Ադմին Պանել",
        "ru": "🛡️ Админ Панель",
        "en": "🛡️ Admin Panel",
    },
    "greeting_default": {
        "hy": "Բարև 👋\nՍա վարորդական քննության թեստային բոտ է 🚗\n\nԸնտրեք՝ ինչպես ցանկանում եք անցնել թեստը👇",
        "ru": "Привет 👋\nЭто бот для подготовки к экзамену по вождению 🚗\n\nВыберите режим 👇",
        "en": "Hi 👋\nThis is a driving exam practice bot 🚗\n\nChoose a mode 👇",
    },
    "tests_unavailable": {
        "hy": "Այս բաժինը հասանելի է միայն հայերեն լեզվով։",
        "ru": "🚫 ТЕСТЫ НЕДОСТУПНЫ\nСейчас раздел тестов доступен только на армянском языке.",
        "en": "🚫 TESTS ARE UNAVAILABLE\nThe tests section is currently available only in Armenian.",
    },
    "tests_unavailable_alert": {
        "hy": "Այս բաժինը հասանելի է միայն հայերեն",
        "ru": "ТЕСТЫ НЕДОСТУПНЫ",
        "en": "TESTS ARE UNAVAILABLE",
    },
    "tests_switch_to_hy": {
        "hy": "Խնդրում ենք ընտրել հայերեն լեզուն՝ թեստերը բացելու համար։",
        "ru": "Чтобы открыть тесты, выберите армянский язык.",
        "en": "To open tests, please switch language to Armenian.",
    },
    "cabinet_title": {
        "hy": "👤 <b>Անձնական էջ</b>",
        "ru": "👤 <b>Личный кабинет</b>",
        "en": "👤 <b>Personal cabinet</b>",
    },
    "cabinet_desc": {
        "hy": "Այստեղ երևում է ողջույնը և AI օգնականի մնացած փորձերը։",
        "ru": "Здесь отображаются приветствие и оставшиеся попытки AI-помощника.",
        "en": "This section shows the greeting and remaining AI assistant attempts.",
    },
    "settings_title": {
        "hy": "⚙️ <b>Կարգավորումներ</b>",
        "ru": "⚙️ <b>Настройки</b>",
        "en": "⚙️ <b>Settings</b>",
    },
    "settings_desc": {
        "hy": "Կառավարեք քննության և բոտի աշխատանքային կարգավորումները։",
        "ru": "Управляйте настройками экзамена и поведения бота.",
        "en": "Manage exam settings and bot behavior here.",
    },
    "settings_ai_left": {
        "hy": "🤖 Մնացած AI օգտագործումներ՝ <b>{count}</b>",
        "ru": "🤖 Осталось использований AI: <b>{count}</b>",
        "en": "🤖 AI uses left: <b>{count}</b>",
    },
    "about_default_text": {
        "hy": "ℹ️ <b>Մեր մասին</b>\nՄենք օգնում ենք պատրաստվել վարորդական քննությանը։",
        "ru": "ℹ️ <b>О НАС</b>\nМы помогаем готовиться к экзамену по вождению.",
        "en": "ℹ️ <b>ABOUT</b>\nWe help you prepare for the driving exam.",
    },
    "about_title": {
        "hy": "ℹ️ <b>Մեր մասին</b>",
        "ru": "ℹ️ <b>О НАС</b>",
        "en": "ℹ️ <b>ABOUT</b>",
    },
    "about_contact_dev": {
        "hy": "📩 Կապ մշակողի հետ",
        "ru": "📩 Связаться с разработчиком",
        "en": "📩 Contact developer",
    },
    "about_dev_not_set": {
        "hy": "Մշակողը դեռ սահմանված չէ",
        "ru": "Разработчик пока не назначен",
        "en": "Developer is not configured yet",
    },
    "about_back_to_cabinet": {
        "hy": "⬅️ Վերադառնալ անձնական էջ",
        "ru": "⬅️ Назад в личный кабинет",
        "en": "⬅️ Back to personal cabinet",
    },
    "back_to_main": {
        "hy": "👤 Անձնական էջ",
        "ru": "👤 Личный кабинет",
        "en": "👤 Personal cabinet",
    },
    "cabinet_admin_hint": {
        "hy": "⚙️ Սուպեր-ադմինների համար հասանելի է AI-ի գլոբալ կարգավորումը։",
        "ru": "⚙️ Для супер-админа доступна глобальная настройка AI.",
        "en": "⚙️ Super admins can control global AI settings.",
    },
    "cab_order": {
        "hy": "Հարցերը հերթականությամբ",
        "ru": "Тесты по порядку",
        "en": "Questions in order",
    },
    "cab_auto_next": {
        "hy": "Ավտո-հաջորդ հարց",
        "ru": "Авто-следующий вопрос",
        "en": "Auto next question",
    },
    "cab_ai_after_wrong": {
        "hy": "🤖 AI խորհուրդ սխալից հետո (բոլորի համար)",
        "ru": "🤖 AI совет после ошибки (всем)",
        "en": "🤖 AI hint after wrong answer (global)",
    },
    "cab_language": {
        "hy": "🌐 Լեզու",
        "ru": "🌐 Язык",
        "en": "🌐 Language",
    },
    "cab_select_language": {
        "hy": "🌐 Ընտրիր լեզուն",
        "ru": "🌐 Выберите язык",
        "en": "🌐 Choose language",
    },
    "cab_back_to_settings": {
        "hy": "⬅️ Վերադառնալ կարգավորումներին",
        "ru": "⬅️ Назад к настройкам",
        "en": "⬅️ Back to settings",
    },
    "status_on": {
        "hy": "✅ ՄԻԱՑՎԱԾ",
        "ru": "✅ ВКЛ",
        "en": "✅ ON",
    },
    "status_off": {
        "hy": "❌ ԱՆՋԱՏՎԱԾ",
        "ru": "❌ ВЫКЛ",
        "en": "❌ OFF",
    },
    "back": {
        "hy": "🏠 Հետ",
        "ru": "🏠 Назад",
        "en": "🏠 Back",
    },
    "saved": {
        "hy": "Պահպանված է",
        "ru": "Сохранено",
        "en": "Saved",
    },
    "lang_already_selected": {
        "hy": "Այս լեզուն արդեն ընտրված է",
        "ru": "Этот язык уже выбран",
        "en": "This language is already selected",
    },
    "no_access": {
        "hy": "Մուտքը արգելված է",
        "ru": "Нет доступа",
        "en": "No access",
    },
    "global_ai_off": {
        "hy": "Գլոբալ AI-ը անջատված է",
        "ru": "Глобальный AI выключен",
        "en": "Global AI is disabled",
    },
}


def tr(key: str, lang: str, **kwargs) -> str:
    normalized_lang = normalize_lang(lang)
    value = _TRANSLATIONS.get(key, {}).get(normalized_lang) or _TRANSLATIONS.get(key, {}).get("hy") or key
    if kwargs:
        return value.format(**kwargs)
    return value
