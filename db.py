import json
import os
import sqlite3
from datetime import datetime
from typing import Any


DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app_data.db")


class Database:
    """Слой работы с локальной базой данных SQLite для проектов, задач, финансов, заметок и AI."""

    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self.init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    client TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'В работе',
                    budget REAL NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    priority TEXT NOT NULL DEFAULT 'Средний',
                    status TEXT NOT NULL DEFAULT 'В работе',
                    due_date TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS transactions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER,
                    kind TEXT NOT NULL CHECK (kind IN ('income', 'expense')),
                    amount REAL NOT NULL CHECK (amount > 0),
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE SET NULL
                );

                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id INTEGER,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS ai_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            count = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
            if count == 0:
                self._seed_demo_data(conn)

            defaults = {
                "theme_mode": "dark",
                "ai_base_url": "http://localhost:11434/v1/chat/completions",
                "ai_model": "qwen2.5:7b",
                "ai_api_key": "",
            }
            for k, v in defaults.items():
                conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, v))

    def _seed_demo_data(self, conn: sqlite3.Connection) -> None:
        now = datetime.now().strftime("%Y-%m-%d")
        projects = [
            ("Лендинг и бот для сервиса", "SvoiLink", "В работе", 45000, now),
            ("Аналитика продаж (DWH)", "RetailCorp", "В работе", 80000, now),
            ("Портфолио разработчика", "Личный проект", "Готово", 0, now),
        ]
        pid_list = []
        for p in projects:
            cur = conn.execute(
                "INSERT INTO projects (name, client, status, budget, created_at) VALUES (?, ?, ?, ?, ?)",
                p,
            )
            pid_list.append(cur.lastrowid)
        p1, p2, p3 = pid_list

        tasks = [
            (p1, "Настроить оплату и выдачу .docx в боте", "Высокий", "Готово", "2026-12-05", now),
            (p1, "Подключить webhook-уведомления", "Средний", "В работе", "2026-12-08", now),
            (p2, "Построить SQL-витрину выручки", "Высокий", "В работе", "2026-12-10", now),
            (p2, "Добавить автотесты качества данных", "Низкий", "В работе", "2026-12-12", now),
            (p3, "Опубликовать проект на GitHub Pages", "Средний", "Готово", "2026-11-28", now),
        ]
        conn.executemany(
            "INSERT INTO tasks (project_id, title, priority, status, due_date, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            tasks,
        )
        txs = [
            (p1, "income", 22500, "Предоплата 50% по проекту SvoiLink", now),
            (p2, "income", 40000, "Аванс за этап DWH", now),
            (p1, "expense", 1200, "Аренда VPS-сервера на месяц", now),
        ]
        conn.executemany(
            "INSERT INTO transactions (project_id, kind, amount, note, created_at) VALUES (?, ?, ?, ?, ?)",
            txs,
        )
        conn.execute(
            "INSERT INTO notes (project_id, title, body, created_at) VALUES (?, ?, ?, ?)",
            (p1, "Доступы и требования", "Проверить выдачу Политики-Конф.docx и текста оферты в Telegram.", now),
        )

    # ---------- ПРОЕКТЫ ----------
    def get_projects(self, search: str = "", status: str = "Все", sort_by: str = "new") -> list[dict[str, Any]]:
        query = """
            SELECT p.*,
                   COUNT(t.id) AS total_tasks,
                   SUM(CASE WHEN t.status = 'Готово' THEN 1 ELSE 0 END) AS done_tasks
            FROM projects p
            LEFT JOIN tasks t ON t.project_id = p.id
            WHERE 1=1
        """
        params: list[Any] = []
        if search.strip():
            query += " AND (LOWER(p.name) LIKE ? OR LOWER(p.client) LIKE ?)"
            like = f"%{search.strip().lower()}%"
            params.extend([like, like])
        if status != "Все":
            query += " AND p.status = ?"
            params.append(status)
        query += " GROUP BY p.id"
        if sort_by == "budget":
            query += " ORDER BY p.budget DESC, p.id DESC"
        elif sort_by == "name":
            query += " ORDER BY LOWER(p.name) ASC"
        else:
            query += " ORDER BY p.id DESC"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def add_project(self, name: str, client: str, budget: float, status: str = "В работе") -> int:
        now = datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO projects (name, client, status, budget, created_at) VALUES (?, ?, ?, ?, ?)",
                (name.strip(), client.strip(), status, budget, now),
            )
            return int(cur.lastrowid)

    def update_project(self, project_id: int, name: str, client: str, budget: float, status: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE projects SET name = ?, client = ?, budget = ?, status = ? WHERE id = ?",
                (name.strip(), client.strip(), budget, status, project_id),
            )

    def delete_project(self, project_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))

    # ---------- ЗАДАЧИ ----------
    def get_tasks(
        self,
        search: str = "",
        status: str = "Все",
        priority: str = "Все",
        project_id: int | None = None,
        sort_by: str = "active",
    ) -> list[dict[str, Any]]:
        query = """
            SELECT t.*, p.name AS project_name
            FROM tasks t
            JOIN projects p ON p.id = t.project_id
            WHERE 1=1
        """
        params: list[Any] = []
        if search.strip():
            query += " AND (LOWER(t.title) LIKE ? OR LOWER(p.name) LIKE ?)"
            like = f"%{search.strip().lower()}%"
            params.extend([like, like])
        if status != "Все":
            query += " AND t.status = ?"
            params.append(status)
        if priority != "Все":
            query += " AND t.priority = ?"
            params.append(priority)
        if project_id is not None:
            query += " AND t.project_id = ?"
            params.append(project_id)
        if sort_by == "priority":
            query += " ORDER BY CASE t.priority WHEN 'Высокий' THEN 0 WHEN 'Средний' THEN 1 ELSE 2 END, t.id DESC"
        elif sort_by == "due":
            query += " ORDER BY CASE WHEN t.due_date = '' THEN 1 ELSE 0 END, t.due_date ASC, t.id DESC"
        else:
            query += " ORDER BY CASE t.status WHEN 'В работе' THEN 0 ELSE 1 END, t.id DESC"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def add_task(self, project_id: int, title: str, priority: str, due_date: str) -> int:
        now = datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO tasks (project_id, title, priority, status, due_date, created_at) VALUES (?, ?, ?, 'В работе', ?, ?)",
                (project_id, title.strip(), priority, due_date.strip(), now),
            )
            return int(cur.lastrowid)

    def update_task(self, task_id: int, title: str, priority: str, due_date: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE tasks SET title = ?, priority = ?, due_date = ? WHERE id = ?",
                (title.strip(), priority, due_date.strip(), task_id),
            )

    def toggle_task_status(self, task_id: int) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                return
            new_status = "Готово" if row["status"] != "Готово" else "В работе"
            conn.execute("UPDATE tasks SET status = ? WHERE id = ?", (new_status, task_id))

    def delete_task(self, task_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))

    # ---------- ФИНАНСЫ ----------
    def get_transactions(self, kind: str = "Все", project_id: int | None = None, search: str = "") -> list[dict[str, Any]]:
        query = """
            SELECT tr.*, COALESCE(p.name, 'Без проекта') AS project_name
            FROM transactions tr
            LEFT JOIN projects p ON p.id = tr.project_id
            WHERE 1=1
        """
        params: list[Any] = []
        if kind in ("income", "expense"):
            query += " AND tr.kind = ?"
            params.append(kind)
        if project_id is not None:
            query += " AND tr.project_id = ?"
            params.append(project_id)
        if search.strip():
            query += " AND (LOWER(tr.note) LIKE ? OR LOWER(COALESCE(p.name, '')) LIKE ?)"
            like = f"%{search.strip().lower()}%"
            params.extend([like, like])
        query += " ORDER BY tr.id DESC"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def add_transaction(self, project_id: int | None, kind: str, amount: float, note: str) -> int:
        now = datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO transactions (project_id, kind, amount, note, created_at) VALUES (?, ?, ?, ?, ?)",
                (project_id, kind, amount, note.strip(), now),
            )
            return int(cur.lastrowid)

    def delete_transaction(self, tx_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))

    # ---------- ЗАМЕТКИ ----------
    def get_notes(self, project_id: int | None = None) -> list[dict[str, Any]]:
        query = """
            SELECT n.*, COALESCE(p.name, 'Общая') AS project_name
            FROM notes n
            LEFT JOIN projects p ON p.id = n.project_id
            WHERE 1=1
        """
        params: list[Any] = []
        if project_id is not None:
            query += " AND n.project_id = ?"
            params.append(project_id)
        query += " ORDER BY n.id DESC"
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(query, params).fetchall()]

    def add_note(self, project_id: int | None, title: str, body: str) -> int:
        now = datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO notes (project_id, title, body, created_at) VALUES (?, ?, ?, ?)",
                (project_id, title.strip(), body.strip(), now),
            )
            return int(cur.lastrowid)

    def delete_note(self, note_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))

    # ---------- НАСТРОЙКИ И ИСТОРИЯ AI ----------
    def get_setting(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def get_ai_history(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM ai_history ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in reversed(rows)]

    def add_ai_message(self, role: str, content: str) -> None:
        now = datetime.now().strftime("%H:%M")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO ai_history (role, content, created_at) VALUES (?, ?, ?)",
                (role, content, now),
            )

    def clear_ai_history(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM ai_history")

    # ---------- СВОДКА И ЭКСПОРТ ----------
    def get_summary(self) -> dict[str, Any]:
        with self._connect() as conn:
            proj_cnt = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
            task_total = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
            task_done = conn.execute("SELECT COUNT(*) FROM tasks WHERE status = 'Готово'").fetchone()[0]
            income = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE kind = 'income'").fetchone()[0]
            expense = conn.execute("SELECT COALESCE(SUM(amount), 0) FROM transactions WHERE kind = 'expense'").fetchone()[0]
            return {
                "projects": proj_cnt,
                "tasks_total": task_total,
                "tasks_done": task_done,
                "tasks_active": task_total - task_done,
                "income": float(income),
                "expense": float(expense),
                "balance": float(income - expense),
            }

    def export_json(self, target_path: str) -> None:
        data = {
            "exported_at": datetime.now().isoformat(),
            "projects": self.get_projects(),
            "tasks": self.get_tasks(),
            "transactions": self.get_transactions(),
            "notes": self.get_notes(),
        }
        with open(target_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def reset_demo(self) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM notes")
            conn.execute("DELETE FROM transactions")
            conn.execute("DELETE FROM tasks")
            conn.execute("DELETE FROM projects")
            self._seed_demo_data(conn)
