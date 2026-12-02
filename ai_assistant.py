import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from typing import Any


def build_db_context(db) -> str:
    """Формирует компактный срез базы SQLite для системного промпта нейросети."""
    s = db.get_summary()
    projects = db.get_projects()
    active_tasks = db.get_tasks(status="В работе")[:12]

    proj_lines = [
        f"- {p['name']} (клиент: {p['client']}, бюджет: {p['budget']} ₽, задач: {p['done_tasks'] or 0}/{p['total_tasks'] or 0})"
        for p in projects
    ]
    task_lines = [
        f"- [{t['priority']}] {t['title']} (проект: {t['project_name']}, дедлайн: {t['due_date'] or 'нет'})"
        for t in active_tasks
    ]
    return (
        f"Сводка БД: проектов={s['projects']}, активных задач={s['tasks_active']}, выполнено={s['tasks_done']}, "
        f"доходы={s['income']} ₽, расходы={s['expense']} ₽, баланс={s['balance']} ₽.\n"
        f"Проекты:\n" + ("\n".join(proj_lines) or "нет") + "\n"
        f"Активные задачи:\n" + ("\n".join(task_lines) or "нет")
    )


def call_llm(
    prompt: str,
    db,
    base_url: str,
    model: str,
    api_key: str,
    system_extra: str = "",
) -> tuple[str, str]:
    """
    Отправляет запрос в OpenAI-совместимый API (OpenAI, DeepSeek, Groq, Ollama).
    Возвращает (текст_ответа, режим: 'llm' | 'offline').
    Если API недоступен или не настроен — автоматически переключается на умный офлайн-анализ по SQLite.
    """
    context_text = build_db_context(db)
    system_prompt = (
        "Ты — встроенный AI-ассистент в приложении управления проектами и финансами PulseFlow.\n"
        "Отвечай кратко, по делу, на русском языке.\n\n"
        f"Текущие данные из базы SQLite пользователя:\n{context_text}\n{system_extra}"
    )

    is_local = "localhost" in base_url or "127.0.0.1" in base_url
    if base_url.strip() and (api_key.strip() or is_local):
        payload = {
            "model": model.strip() or "gpt-4o-mini",
            "temperature": 0.3,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if api_key.strip():
            headers["Authorization"] = f"Bearer {api_key.strip()}"

        req = urllib.request.Request(
            base_url.strip(),
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=18) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                answer = data["choices"][0]["message"]["content"].strip()
                return answer, "llm"
        except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError):
            pass

    return offline_advisor(prompt, db), "offline"


def offline_advisor(prompt: str, db) -> str:
    """Локальный интеллектуальный разбор по данным SQLite, если внешний LLM не подключён."""
    s = db.get_summary()
    projects = db.get_projects()
    active_tasks = db.get_tasks(status="В работе")
    high_tasks = [t for t in active_tasks if t["priority"] == "Высокий"]
    q = prompt.lower()

    if any(w in q for w in ("финанс", "деньг", "бюджет", "баланс", "доход", "расход")):
        margin = (s["balance"] / s["income"] * 100) if s["income"] > 0 else 0
        total_budget = sum(p["budget"] for p in projects)
        return (
            f"[Офлайн AI-анализ финансов]\n"
            f"• Доходы: {s['income']:,.0f} ₽ | Расходы: {s['expense']:,.0f} ₽ | Чистый баланс: {s['balance']:,.0f} ₽ (маржа {margin:.1f}%).\n"
            f"• Суммарный бюджет всех проектов: {total_budget:,.0f} ₽ (недополучено ~{max(0, total_budget - s['income']):,.0f} ₽).\n"
            f"• Рекомендация: зафиксируйте оставшиеся поступления по проектам с активными задачами и отслеживайте долю расходов."
        ).replace(",", " ")

    if any(w in q for w in ("план", "приоритет", "что делать", "задач", "риск")):
        top = "\n".join(f"  {i+1}. {t['title']} ({t['project_name']}, до {t['due_date'] or 'без срока'})" for i, t in enumerate(high_tasks[:4]))
        if not top:
            top = "\n".join(f"  {i+1}. {t['title']} ({t['project_name']})" for i, t in enumerate(active_tasks[:4]))
        return (
            f"[Офлайн AI-планировщик]\n"
            f"Сейчас в работе {s['tasks_active']} задач (высокий приоритет: {len(high_tasks)}).\n"
            f"Рекомендуемый фокус на сегодня:\n{top or '  Активных задач нет — можно взять новый проект!'}"
        )

    return (
        f"[Локальный режим без API-ключа]\n"
        f"Вижу в вашей базе {s['projects']} проектов, {s['tasks_active']} активных задач и баланс {s['balance']:,.0f} ₽.\n"
        f"Спросите меня про «план на сегодня», «финансы и риски» или введите API-ключ / запустите Ollama в настройках AI ниже для полноценного диалога с LLM."
    ).replace(",", " ")


def decompose_goal(goal: str, db, base_url: str, model: str, api_key: str) -> tuple[list[dict[str, Any]], str]:
    """Разбивает цель на 4 конкретные задачи (через LLM JSON или локальный планировщик)."""
    today = datetime.now()
    fallback = [
        {"title": f"Собрать требования и структуру: {goal[:45]}", "priority": "Высокий", "due_date": (today + timedelta(days=2)).strftime("%Y-%m-%d")},
        {"title": f"Реализовать основной функционал: {goal[:42]}", "priority": "Высокий", "due_date": (today + timedelta(days=5)).strftime("%Y-%m-%d")},
        {"title": f"Провести тестирование и исправить ошибки ({goal[:30]})", "priority": "Средний", "due_date": (today + timedelta(days=7)).strftime("%Y-%m-%d")},
        {"title": f"Подготовить релиз и документацию ({goal[:32]})", "priority": "Низкий", "due_date": (today + timedelta(days=9)).strftime("%Y-%m-%d")},
    ]

    is_local = "localhost" in base_url or "127.0.0.1" in base_url
    if base_url.strip() and (api_key.strip() or is_local):
        sys_msg = (
            "Разбей цель пользователя на 4 конкретные задачи. "
            "Верни ТОЛЬКО валидный JSON-массив объектов с полями: "
            'title (строка), priority ("Высокий" | "Средний" | "Низкий"), due_date ("YYYY-MM-DD").'
        )
        payload = {
            "model": model.strip() or "gpt-4o-mini",
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": f"Цель: {goal}. Сегодня: {today.strftime('%Y-%m-%d')}"},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if api_key.strip():
            headers["Authorization"] = f"Bearer {api_key.strip()}"
        req = urllib.request.Request(base_url.strip(), data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=18) as resp:
                raw = json.loads(resp.read().decode("utf-8"))["choices"][0]["message"]["content"].strip()
                if raw.startswith("```"):
                    raw = raw.strip("`").lstrip("json").strip()
                parsed = json.loads(raw)
                if isinstance(parsed, list) and parsed:
                    return parsed[:6], "llm"
        except Exception:
            pass

    return fallback, "offline"
