"""
Модуль работы с Jira.
- Получает эпики из проекта
- Парсит даты из блока jira_meta
- Создаёт задачи с привязкой к эпику, статусом и датами
"""

import os
import re
from datetime import date, timedelta
from difflib import SequenceMatcher
from jira import JIRA


# ============================================================
# КОНФИГУРАЦИЯ
# ============================================================

JIRA_URL = os.getenv("JIRA_URL")
JIRA_EMAIL = os.getenv("JIRA_EMAIL")
JIRA_TOKEN = os.getenv("JIRA_API_TOKEN")
JIRA_PROJECT = os.getenv("JIRA_DEFAULT_PROJECT", "EDU")

# Карта: код статуса → реальное название в Jira (как в колонках доски)
STATUSES = {
    "backlog":   "Backlog",
    "design":    "Дизайн",
    "in_review": "В процессе проверки",
}

# Техническое имя кастомного поля "Start date" в твоей Jira
START_DATE_FIELD = "customfield_10015"


def is_configured() -> bool:
    """True, если в .env заданы URL, email и токен — значит можно работать с Jira."""
    return bool(JIRA_URL and JIRA_EMAIL and JIRA_TOKEN)


# ============================================================
# ПОДКЛЮЧЕНИЕ
# ============================================================

_client = None

def get_client() -> JIRA:
    global _client
    if _client is None:
        if not all([JIRA_URL, JIRA_EMAIL, JIRA_TOKEN]):
            raise RuntimeError("Не заданы JIRA_URL / JIRA_EMAIL / JIRA_API_TOKEN в .env")
        _client = JIRA(
            server=JIRA_URL,
            basic_auth=(JIRA_EMAIL, JIRA_TOKEN),
        )
    return _client


# ============================================================
# ЭПИКИ
# ============================================================

def fetch_epics(project_key: str = None) -> list[dict]:
    project = project_key or JIRA_PROJECT
    jql = f'project = {project} AND issuetype = Epic ORDER BY updated DESC'

    client = get_client()
    issues = client.search_issues(jql, maxResults=100, fields="summary,status")

    epics = []
    for issue in issues:
        epics.append({
            "key": issue.key,
            "name": issue.fields.summary,
            "id": issue.id,
        })
    return epics


# ============================================================
# МАТЧИНГ КЛИЕНТА
# ============================================================

def normalize(text: str) -> str:
    return re.sub(r"[^\w\s]", " ", text.lower()).strip()


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, normalize(a), normalize(b)).ratio()


def find_matching_epic(transcription: str, epics: list[dict], threshold: float = 0.65) -> dict | None:
    text = normalize(transcription)
    best = None
    best_score = 0.0

    for epic in epics:
        name_norm = normalize(epic["name"])
        if not name_norm:
            continue

        if name_norm in text:
            return epic

        words = name_norm.split()
        for word in words:
            if len(word) >= 4 and word in text:
                return epic

        for chunk_word in text.split():
            score = similarity(name_norm, chunk_word)
            if score > best_score:
                best_score = score
                best = epic

    if best_score >= threshold:
        return best
    return None


# ============================================================
# ДЕТЕКТ СРОЧНОСТИ
# ============================================================

URGENCY_KEYWORDS = [
    "срочно", "срочная", "горит", "горящ", "асап", "asap",
    "на сегодня", "сегодня надо", "сейчас надо", "прям сейчас",
    "быстро нужно", "быстренько", "скорее", "не терпит",
    "терміново", "негайно",
]


def detect_urgency(text: str) -> bool:
    t = text.lower()
    return any(k in t for k in URGENCY_KEYWORDS)


# ============================================================
# ПАРСИНГ jira_meta БЛОКА
# ============================================================

def parse_jira_meta(markdown: str) -> dict:
    """
    Извлекает блок jira_meta из markdown.
    Возвращает {"start_date": "YYYY-MM-DD", "due_date": "YYYY-MM-DD", "confidence": "high|medium|low"}
    Если блока нет — возвращает дефолтные значения.
    """
    result = {
        "start_date": date.today().isoformat(),
        "due_date": (date.today() + timedelta(days=7)).isoformat(),
        "confidence": "low",
    }

    match = re.search(
        r"<!--\s*jira_meta\s*-->(.*?)<!--\s*/jira_meta\s*-->",
        markdown,
        re.DOTALL,
    )
    if not match:
        return result

    block = match.group(1)
    for line in block.splitlines():
        line = line.strip()
        if line.startswith("start_date:"):
            value = line.split(":", 1)[1].strip()
            if re.match(r"\d{4}-\d{2}-\d{2}", value):
                result["start_date"] = value
        elif line.startswith("due_date:"):
            value = line.split(":", 1)[1].strip()
            if re.match(r"\d{4}-\d{2}-\d{2}", value):
                result["due_date"] = value
        elif line.startswith("confidence:"):
            value = line.split(":", 1)[1].strip().lower()
            if value in ("high", "medium", "low"):
                result["confidence"] = value

    return result


def remove_jira_meta(markdown: str) -> str:
    """Убирает блок jira_meta из markdown — чтобы он не попал в PDF / в задачу."""
    return re.sub(
        r"\s*<!--\s*jira_meta\s*-->.*?<!--\s*/jira_meta\s*-->\s*",
        "\n",
        markdown,
        flags=re.DOTALL,
    ).strip()


# ============================================================
# КНОПКИ ДАТ (ДЛЯ РУЧНОГО ВЫБОРА)
# ============================================================

def start_date_options() -> list[tuple[str, str]]:
    today = date.today()
    return [
        ("Сегодня",     today.isoformat()),
        ("Завтра",      (today + timedelta(days=1)).isoformat()),
        ("Послезавтра", (today + timedelta(days=2)).isoformat()),
    ]


def due_date_options(start_iso: str) -> list[tuple[str, str]]:
    from datetime import date as _date
    start = _date.fromisoformat(start_iso)
    return [
        ("1 день",    (start + timedelta(days=1)).isoformat()),
        ("3 дня",     (start + timedelta(days=3)).isoformat()),
        ("Неделя",    (start + timedelta(days=7)).isoformat()),
        ("2 недели",  (start + timedelta(days=14)).isoformat()),
        ("Месяц",     (start + timedelta(days=30)).isoformat()),
    ]


# ============================================================
# СОЗДАНИЕ ЗАДАЧИ
# ============================================================

def create_issue(
    summary: str,
    description: str,
    status: str = "backlog",
    epic_key: str | None = None,
    assignee_email: str | None = None,
    project_key: str | None = None,
    start_date: str | None = None,
    due_date: str | None = None,
) -> dict:
    """
    Создаёт задачу в Jira.
    Возвращает {"key": "EDU-1234", "url": "..."}
    """
    client = get_client()
    project = project_key or JIRA_PROJECT

    fields = {
        "project": {"key": project},
        "summary": summary[:250],
        "description": description,
        "issuetype": {"name": "Task"},
    }

    if epic_key:
        fields["parent"] = {"key": epic_key}

    if start_date:
        fields[START_DATE_FIELD] = start_date
    if due_date:
        fields["duedate"] = due_date

    email = assignee_email or JIRA_EMAIL
    if email:
        try:
            users = client.search_users(query=email, maxResults=1)
            if users:
                fields["assignee"] = {"accountId": users[0].accountId}
        except Exception:
            pass

    issue = client.create_issue(fields=fields)

    # Переводим в нужный статус — ищем транзицию ПО ЦЕЛЕВОМУ СТАТУСУ (to), а не по имени транзиции
    target_status = STATUSES.get(status, STATUSES["backlog"])
    current_status = str(getattr(issue.fields.status, "name", "")).strip()

    if current_status.lower() != target_status.lower():
        try:
            transitions = client.transitions(issue)
            for t in transitions:
                to_status = t.get("to", {}).get("name", "")
                if to_status.lower().strip() == target_status.lower().strip():
                    client.transition_issue(issue, t["id"])
                    break
        except Exception:
            pass

    return {
        "key": issue.key,
        "url": f"{JIRA_URL}/browse/{issue.key}",
    }


# ============================================================
# ИЗВЛЕЧЕНИЕ ЗАГОЛОВКА
# ============================================================

def extract_title_and_body(markdown: str) -> tuple[str, str]:
    cleaned = remove_jira_meta(markdown)

    lines = cleaned.split("\n")
    title = "Задача из Voice to Task"
    body_start = 0

    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("# ") and not stripped.startswith("## "):
            title = stripped[2:].strip()
            body_start = i + 1
            break

    body = "\n".join(lines[body_start:]).strip()
    return title, body
