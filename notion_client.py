"""
Модуль работы с Notion.
- Создаёт страницу в целевой базе данных из сгенерированного документа.
- Подстраивается под схему базы: сам находит свойство-заголовок (title),
  а статус и даты использует, если такие свойства в базе есть.

Использует Notion REST API напрямую через requests (без доп. зависимостей).
"""

import os
import re
import requests


# ============================================================
# КОНФИГУРАЦИЯ
# ============================================================

NOTION_API_KEY = os.getenv("NOTION_API_KEY")
NOTION_DATABASE_ID = os.getenv("NOTION_DATABASE_ID")
NOTION_VERSION = "2022-06-28"
API = "https://api.notion.com/v1"


def is_configured() -> bool:
    """True, если в .env заданы ключ и id базы — значит можно создавать страницы."""
    return bool(NOTION_API_KEY and NOTION_DATABASE_ID)


def _headers() -> dict:
    if not NOTION_API_KEY:
        raise RuntimeError("NOTION_API_KEY не задан в .env")
    return {
        "Authorization": f"Bearer {NOTION_API_KEY}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }


# ============================================================
# СХЕМА БАЗЫ
# ============================================================

_schema_cache = None


def get_schema(database_id: str | None = None) -> dict:
    """Возвращает свойства (properties) базы данных. Кешируется."""
    global _schema_cache
    if _schema_cache is None:
        db = database_id or NOTION_DATABASE_ID
        if not db:
            raise RuntimeError("NOTION_DATABASE_ID не задан в .env")
        r = requests.get(f"{API}/databases/{db}", headers=_headers(), timeout=20)
        r.raise_for_status()
        _schema_cache = r.json().get("properties", {})
    return _schema_cache


def _find_prop(props: dict, types: tuple) -> tuple:
    """Возвращает (имя, свойство) первого свойства, чей тип входит в `types`."""
    for name, prop in props.items():
        if prop.get("type") in types:
            return name, prop
    return None, None


def get_status_options() -> list[str]:
    """
    Список доступных статусов базы (для кнопок в боте).
    Берётся из свойства типа status или select. Если такого нет — пустой список.
    """
    props = get_schema()
    name, prop = _find_prop(props, ("status", "select"))
    if not prop:
        return []
    options = prop[prop["type"]].get("options", [])
    return [o["name"] for o in options]


# ============================================================
# MARKDOWN → БЛОКИ NOTION
# ============================================================

def _rich_text(text: str) -> list:
    text = text.replace("**", "")  # убираем markdown-жирность
    return [{"type": "text", "text": {"content": text[:2000]}}]


def _block(block_type: str, text: str) -> dict:
    return {"object": "block", "type": block_type, block_type: {"rich_text": _rich_text(text)}}


def _markdown_to_blocks(markdown: str) -> list:
    """Конвертирует markdown документа в блоки Notion. Notion ограничивает 100 блоков на запрос."""
    blocks = []
    for raw in markdown.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue

        stripped = line.lstrip()
        if line.startswith("### "):
            blocks.append(_block("heading_3", line[4:]))
        elif line.startswith("## "):
            blocks.append(_block("heading_2", line[3:]))
        elif line.startswith("# "):
            blocks.append(_block("heading_1", line[2:]))
        elif stripped.startswith(("- [ ] ", "- [x] ")):
            checked = stripped.startswith("- [x] ")
            text = stripped[6:]
            blocks.append({
                "object": "block", "type": "to_do",
                "to_do": {"rich_text": _rich_text(text), "checked": checked},
            })
        elif stripped.startswith(("- ", "* ")):
            blocks.append({
                "object": "block", "type": "bulleted_list_item",
                "bulleted_list_item": {"rich_text": _rich_text(stripped[2:])},
            })
        else:
            blocks.append(_block("paragraph", line))

    return blocks[:100]


# ============================================================
# СОЗДАНИЕ СТРАНИЦЫ
# ============================================================

def create_page(
    title: str,
    body: str,
    status: str | None = None,
    start_date: str | None = None,
    due_date: str | None = None,
    database_id: str | None = None,
) -> dict:
    """
    Создаёт страницу в базе Notion.
    Возвращает {"url": "...", "id": "..."}
    """
    db = database_id or NOTION_DATABASE_ID
    props = get_schema(db)

    properties = {}

    # Заголовок — в любой базе ровно одно свойство типа title
    title_name, _ = _find_prop(props, ("title",))
    if title_name:
        properties[title_name] = {"title": [{"text": {"content": title[:2000]}}]}

    # Статус — свойство типа status или select
    if status:
        sname, sprop = _find_prop(props, ("status", "select"))
        if sprop:
            properties[sname] = {sprop["type"]: {"name": status}}

    # Даты — кладём в свойство типа date (приоритет полю с именем due/deadline/срок/дедлайн)
    date_props = [(n, p) for n, p in props.items() if p.get("type") == "date"]
    if (start_date or due_date) and date_props:
        due_name = next(
            (n for n, _ in date_props if re.search(r"due|deadline|срок|дедлайн|термін|дата", n, re.I)),
            date_props[0][0],
        )
        if start_date and due_date and start_date != due_date:
            date_value = {"start": start_date, "end": due_date}
        else:
            date_value = {"start": due_date or start_date}
        properties[due_name] = {"date": date_value}

    payload = {
        "parent": {"database_id": db},
        "properties": properties,
        "children": _markdown_to_blocks(body),
    }

    r = requests.post(f"{API}/pages", headers=_headers(), json=payload, timeout=30)
    if r.status_code >= 400:
        # Подробная ошибка Notion помогает понять, что не так со схемой/доступом
        raise RuntimeError(f"Notion API {r.status_code}: {r.text[:400]}")

    data = r.json()
    return {"url": data.get("url", ""), "id": data.get("id", "")}
