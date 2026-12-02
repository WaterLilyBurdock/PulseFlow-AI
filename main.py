import asyncio
import os
import flet as ft
from db import Database, DB_PATH
from ai_assistant import call_llm, decompose_goal


def fmt_money(val: float) -> str:
    return f"{val:,.0f} ₽".replace(",", " ")


def main(page: ft.Page) -> None:
    db = Database()

    saved_theme = db.get_setting("theme_mode", "dark")
    page.title = "PulseFlow AI — Проекты, задачи, финансы и нейросеть"
    page.theme_mode = ft.ThemeMode.LIGHT if saved_theme == "light" else ft.ThemeMode.DARK
    page.padding = 0
    page.window.width = 1260
    page.window.height = 820
    page.window.min_width = 340
    page.window.min_height = 540

    state = {
        "user": None,
        "auth_mode": "login",
        "tab": 0,
        "task_view": "list",
        "task_search": "",
        "task_status": "Все",
        "task_priority": "Все",
        "task_project": "all",
        "task_sort": "active",
        "proj_search": "",
        "proj_status": "Все",
        "proj_sort": "new",
        "note_project": "all",
        "tx_kind": "Все",
        "tx_project": "all",
        "tx_search": "",
        "ai_busy": False,
    }

    def uid() -> int:
        return int(state["user"]["id"])

    def is_mobile() -> bool:
        return (page.width or 1000) < 760

    def dlg_width() -> float:
        return min(420, max(260, (page.width or 420) - 56))

    def notify(msg: str, color: str = ft.Colors.INDIGO_400) -> None:
        snack = ft.SnackBar(content=ft.Text(msg, color=ft.Colors.WHITE), bgcolor=color)
        page.show_dialog(snack)

    def animated_card(
        content: ft.Control,
        padding: int = 14,
        radius: int = 14,
        accent: str | None = None,
        col: dict | None = None,
        on_click=None,
    ) -> ft.Container:
        """Карточка с плавной hover-анимацией масштаба и подсветкой границы."""
        base_border = ft.Colors.with_opacity(0.11, ft.Colors.WHITE)
        hover_border = accent or ft.Colors.INDIGO_400

        card = ft.Container(
            col=col,
            padding=padding,
            border_radius=radius,
            border=ft.Border.all(1, base_border),
            bgcolor=ft.Colors.with_opacity(0.04, ft.Colors.WHITE),
            scale=1.0,
            animate=ft.Animation(200, ft.AnimationCurve.EASE_OUT),
            animate_scale=ft.Animation(180, ft.AnimationCurve.EASE_OUT),
            content=content,
            on_click=on_click,
        )

        def on_hover(e):
            if is_mobile():
                return
            is_h = e.data is True or str(e.data).lower() == "true"
            card.scale = 1.012 if is_h else 1.0
            card.border = ft.Border.all(1.3 if is_h else 1, hover_border if is_h else base_border)
            card.bgcolor = ft.Colors.with_opacity(0.07 if is_h else 0.04, ft.Colors.WHITE)
            card.update()

        card.on_hover = on_hover
        return card

    def chip_btn(label: str, active: bool, on_click, accent: str = ft.Colors.INDIGO_400) -> ft.Container:
        return ft.Container(
            padding=ft.Padding.symmetric(horizontal=13, vertical=7),
            border_radius=20,
            bgcolor=accent if active else ft.Colors.with_opacity(0.05, ft.Colors.WHITE),
            border=ft.Border.all(1, accent if active else ft.Colors.with_opacity(0.12, ft.Colors.WHITE)),
            animate=ft.Animation(180, ft.AnimationCurve.EASE_OUT),
            on_click=on_click,
            content=ft.Text(
                label,
                size=12,
                weight=ft.FontWeight.W_600,
                color=ft.Colors.WHITE if active else ft.Colors.GREY_300,
            ),
        )

    tab_switcher = ft.AnimatedSwitcher(
        content=ft.Container(),
        transition=ft.AnimatedSwitcherTransition.FADE,
        duration=250,
        reverse_duration=140,
        switch_in_curve=ft.AnimationCurve.EASE_OUT_CUBIC,
        expand=True,
    )

    content_host = ft.Container(
        expand=True,
        padding=24,
        gradient=ft.LinearGradient(
            begin=ft.Alignment(-1, -1),
            end=ft.Alignment(1, 1),
            colors=[
                ft.Colors.with_opacity(0.08, ft.Colors.INDIGO_900),
                ft.Colors.TRANSPARENT,
                ft.Colors.with_opacity(0.05, ft.Colors.CYAN_900),
            ],
        ),
        content=tab_switcher,
    )

    # ---------- ДИАЛОГИ ПРОФИЛЯ, ПРОЕКТОВ, ЗАДАЧ, ФИНАНСОВ, ЗАМЕТОК ----------
    def open_profile_dialog(_=None) -> None:
        user = state["user"]
        name_f = ft.TextField(label="Отображаемое имя", value=user["full_name"], autofocus=True)
        pass_f = ft.TextField(label="Новый пароль (оставьте пустым, если не меняете)", password=True, can_reveal_password=True)

        def save(_):
            if not (name_f.value or "").strip():
                notify("Имя не может быть пустым", ft.Colors.RED_500)
                return
            db.update_user_profile(uid(), name_f.value, pass_f.value or "")
            state["user"]["full_name"] = name_f.value.strip()
            page.pop_dialog()
            notify("Профиль обновлён", ft.Colors.GREEN_600)
            render(animate_tab=False)

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text(f"Профиль ({user['username']})"),
            content=ft.Column([name_f, pass_f], tight=True, width=dlg_width()),
            actions=[
                ft.TextButton(content="Выйти из аккаунта", on_click=lambda _: (page.pop_dialog(), logout())),
                ft.TextButton(content="Отмена", on_click=lambda _: page.pop_dialog()),
                ft.FilledButton(content="Сохранить", on_click=save),
            ],
        )
        page.show_dialog(dlg)

    def open_project_dialog(existing: dict | None = None) -> None:
        is_edit = existing is not None
        name_f = ft.TextField(label="Название проекта", value=existing["name"] if is_edit else "", autofocus=True)
        client_f = ft.TextField(label="Клиент / Заказчик", value=existing["client"] if is_edit else "")
        budget_f = ft.TextField(
            label="Бюджет (₽)",
            value=str(int(existing["budget"])) if is_edit else "0",
            keyboard_type=ft.KeyboardType.NUMBER,
        )
        status_dd = ft.Dropdown(
            label="Статус",
            value=existing["status"] if is_edit else "В работе",
            options=[ft.dropdown.Option("В работе"), ft.dropdown.Option("Готово"), ft.dropdown.Option("Пауза")],
        )

        def save(_):
            if not (name_f.value or "").strip():
                notify("Введите название проекта", ft.Colors.RED_500)
                return
            try:
                budget = float((budget_f.value or "0").replace(" ", ""))
            except ValueError:
                notify("Некорректный бюджет", ft.Colors.RED_500)
                return
            if is_edit:
                db.update_project(existing["id"], name_f.value, client_f.value or "Без клиента", budget, status_dd.value)
                notify("Проект обновлён", ft.Colors.GREEN_600)
            else:
                db.add_project(uid(), name_f.value, client_f.value or "Без клиента", budget, status_dd.value)
                notify("Проект добавлен в SQLite", ft.Colors.GREEN_600)
            page.pop_dialog()
            render(animate_tab=False)

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("Редактировать проект" if is_edit else "Новый проект"),
            content=ft.Column([name_f, client_f, budget_f, status_dd], tight=True, width=dlg_width()),
            actions=[
                ft.TextButton(content="Отмена", on_click=lambda _: page.pop_dialog()),
                ft.FilledButton(content="Сохранить", on_click=save),
            ],
        )
        page.show_dialog(dlg)

    def open_task_dialog(existing: dict | None = None) -> None:
        is_edit = existing is not None
        projects = db.get_projects(uid())
        if not projects:
            notify("Сначала создайте хотя бы один проект", ft.Colors.AMBER_700)
            return

        default_pid = str(existing["project_id"]) if is_edit else (
            state["task_project"] if state["task_project"] != "all" else str(projects[0]["id"])
        )
        proj_dd = ft.Dropdown(
            label="Проект",
            value=default_pid,
            options=[ft.dropdown.Option(str(p["id"]), p["name"]) for p in projects],
            disabled=is_edit,
        )
        title_f = ft.TextField(label="Название задачи", value=existing["title"] if is_edit else "", autofocus=True)
        prio_dd = ft.Dropdown(
            label="Приоритет",
            value=existing["priority"] if is_edit else "Средний",
            options=[ft.dropdown.Option("Высокий"), ft.dropdown.Option("Средний"), ft.dropdown.Option("Низкий")],
        )
        due_f = ft.TextField(label="Дедлайн (ГГГГ-ММ-ДД)", value=existing["due_date"] if is_edit else "2026-12-15")

        def save(_):
            if not (title_f.value or "").strip():
                notify("Введите название задачи", ft.Colors.RED_500)
                return
            if is_edit:
                db.update_task(existing["id"], title_f.value, prio_dd.value, due_f.value or "")
                notify("Задача обновлена", ft.Colors.GREEN_600)
            else:
                db.add_task(int(proj_dd.value), title_f.value, prio_dd.value, due_f.value or "")
                notify("Задача сохранена в базу", ft.Colors.GREEN_600)
            page.pop_dialog()
            render(animate_tab=False)

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("Редактировать задачу" if is_edit else "Новая задача"),
            content=ft.Column([proj_dd, title_f, prio_dd, due_f], tight=True, width=dlg_width()),
            actions=[
                ft.TextButton(content="Отмена", on_click=lambda _: page.pop_dialog()),
                ft.FilledButton(content="Сохранить", on_click=save),
            ],
        )
        page.show_dialog(dlg)

    def open_ai_decompose_dialog(_=None) -> None:
        projects = db.get_projects(uid())
        if not projects:
            notify("Сначала создайте проект", ft.Colors.AMBER_700)
            return

        proj_dd = ft.Dropdown(
            label="Проект для задач",
            value=str(projects[0]["id"]),
            options=[ft.dropdown.Option(str(p["id"]), p["name"]) for p in projects],
        )
        goal_f = ft.TextField(
            label="Опишите цель (напр. Запустить Telegram-бота)",
            multiline=True,
            min_lines=2,
            autofocus=True,
        )

        async def run_decompose():
            base_url = db.get_setting("ai_base_url", user_id=uid())
            model = db.get_setting("ai_model", user_id=uid())
            api_key = db.get_setting("ai_api_key", user_id=uid())
            pid = int(proj_dd.value)
            goal = goal_f.value.strip()
            tasks_list, mode = await asyncio.to_thread(decompose_goal, goal, db, uid(), base_url, model, api_key)
            for item in tasks_list:
                db.add_task(
                    pid,
                    str(item.get("title", "Новая задача")),
                    str(item.get("priority", "Средний")) if item.get("priority") in ("Высокий", "Средний", "Низкий") else "Средний",
                    str(item.get("due_date", "")),
                )
            src = "нейросеть" if mode == "llm" else "локальный планировщик"
            notify(f"Добавлено {len(tasks_list)} задач ({src})", ft.Colors.GREEN_600)
            render(animate_tab=False)

        def submit(_):
            if not (goal_f.value or "").strip():
                notify("Опишите цель", ft.Colors.RED_500)
                return
            page.pop_dialog()
            notify("Генерирую задачи...", ft.Colors.INDIGO_400)
            page.run_task(run_decompose)

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("Разбить цель на задачи (AI)"),
            content=ft.Column([proj_dd, goal_f], tight=True, width=dlg_width()),
            actions=[
                ft.TextButton(content="Отмена", on_click=lambda _: page.pop_dialog()),
                ft.FilledButton(content="Создать задачи", icon=ft.Icons.AUTO_AWESOME, on_click=submit),
            ],
        )
        page.show_dialog(dlg)

    def open_add_tx_dialog(_=None) -> None:
        projects = db.get_projects(uid())
        proj_opts = [ft.dropdown.Option("none", "Без проекта")] + [
            ft.dropdown.Option(str(p["id"]), p["name"]) for p in projects
        ]
        default_pid = state["tx_project"] if state["tx_project"] != "all" else proj_opts[0].key
        proj_dd = ft.Dropdown(label="Проект", value=default_pid, options=proj_opts)
        kind_dd = ft.Dropdown(
            label="Тип операции",
            value="income",
            options=[
                ft.dropdown.Option("income", "Доход (+)"),
                ft.dropdown.Option("expense", "Расход (-)"),
            ],
        )
        amount_f = ft.TextField(label="Сумма (₽)", keyboard_type=ft.KeyboardType.NUMBER, autofocus=True)
        note_f = ft.TextField(label="Комментарий")

        def save(_):
            try:
                amount = float((amount_f.value or "0").replace(" ", ""))
                if amount <= 0:
                    raise ValueError
            except ValueError:
                notify("Введите сумму больше 0", ft.Colors.RED_500)
                return
            pid = None if proj_dd.value == "none" else int(proj_dd.value)
            db.add_transaction(uid(), pid, kind_dd.value, amount, note_f.value or "")
            page.pop_dialog()
            notify("Операция записана в БД", ft.Colors.GREEN_600)
            render(animate_tab=False)

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("Новая операция"),
            content=ft.Column([kind_dd, proj_dd, amount_f, note_f], tight=True, width=dlg_width()),
            actions=[
                ft.TextButton(content="Отмена", on_click=lambda _: page.pop_dialog()),
                ft.FilledButton(content="Сохранить", on_click=save),
            ],
        )
        page.show_dialog(dlg)

    def open_add_note_dialog(_=None) -> None:
        projects = db.get_projects(uid())
        proj_opts = [ft.dropdown.Option("none", "Общая заметка")] + [
            ft.dropdown.Option(str(p["id"]), p["name"]) for p in projects
        ]
        default_pid = state["note_project"] if state["note_project"] != "all" else proj_opts[0].key
        proj_dd = ft.Dropdown(label="Проект", value=default_pid, options=proj_opts)
        title_f = ft.TextField(label="Заголовок", autofocus=True)
        body_f = ft.TextField(label="Текст заметки", multiline=True, min_lines=3)

        def save(_):
            if not (title_f.value or "").strip():
                notify("Введите заголовок заметки", ft.Colors.RED_500)
                return
            pid = None if proj_dd.value == "none" else int(proj_dd.value)
            db.add_note(uid(), pid, title_f.value, body_f.value or "")
            page.pop_dialog()
            notify("Заметка сохранена", ft.Colors.GREEN_600)
            render(animate_tab=False)

        dlg = ft.AlertDialog(
            modal=True,
            title=ft.Text("Новая заметка"),
            content=ft.Column([proj_dd, title_f, body_f], tight=True, width=dlg_width()),
            actions=[
                ft.TextButton(content="Отмена", on_click=lambda _: page.pop_dialog()),
                ft.FilledButton(content="Сохранить", on_click=save),
            ],
        )
        page.show_dialog(dlg)

    def jump_to_project_tasks(project_id: int) -> None:
        state["task_project"] = str(project_id)
        state["tab"] = 1
        rail.selected_index = 1
        nav_bar.selected_index = 1
        render(animate_tab=True)

    # ---------- РАЗДЕЛ 1: ДАШБОРД ----------
    def build_dashboard() -> ft.Control:
        s = db.get_summary(uid())
        projects = db.get_projects(uid())
        active_tasks = db.get_tasks(uid(), status="В работе")[:6]
        mob = is_mobile()
        user_name = state["user"]["full_name"]

        def kpi_card(title: str, value: str, icon: ft.IconData, accent: str) -> ft.Container:
            return animated_card(
                col={"xs": 6, "md": 3},
                padding=14 if mob else 18,
                accent=accent,
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Text(title, size=12 if mob else 13, color=ft.Colors.GREY_400, weight=ft.FontWeight.W_600),
                                ft.Container(
                                    padding=6 if mob else 8,
                                    border_radius=10,
                                    bgcolor=ft.Colors.with_opacity(0.16, accent),
                                    content=ft.Icon(icon, color=accent, size=16 if mob else 18),
                                ),
                            ],
                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        ),
                        ft.Text(value, size=18 if mob else 24, weight=ft.FontWeight.BOLD),
                    ],
                    spacing=6,
                ),
            )

        proj_bars = []
        for p in projects[:5]:
            total = p["total_tasks"] or 0
            done = p["done_tasks"] or 0
            ratio = (done / total) if total else 0
            proj_bars.append(
                animated_card(
                    padding=12,
                    radius=10,
                    on_click=lambda _, pid=p["id"]: jump_to_project_tasks(pid),
                    content=ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.Text(p["name"], weight=ft.FontWeight.W_600, expand=True),
                                    ft.Row(
                                        [
                                            ft.Text(f"{done}/{total}", size=12, color=ft.Colors.INDIGO_300),
                                            ft.Icon(ft.Icons.ARROW_FORWARD, size=14, color=ft.Colors.INDIGO_300),
                                        ],
                                        spacing=4,
                                    ),
                                ],
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            ),
                            ft.ProgressBar(value=ratio, bar_height=7, border_radius=6, color=ft.Colors.INDIGO_400),
                        ],
                        spacing=6,
                    ),
                )
            )

        task_rows = [
            ft.ListTile(
                leading=ft.Icon(ft.Icons.RADIO_BUTTON_UNCHECKED, color=ft.Colors.AMBER_400, size=18),
                title=ft.Text(t["title"]),
                subtitle=ft.Text(f"{t['project_name']} · {t['priority']} · {t['due_date'] or '—'}"),
                on_click=lambda _, tid=t["id"]: (db.toggle_task_status(tid), render(animate_tab=False)),
            )
            for t in active_tasks
        ] or [ft.Text("Все задачи выполнены.", color=ft.Colors.GREEN_400)]

        return ft.Column(
            [
                ft.Row(
                    [
                        ft.Column(
                            [
                                ft.Text(f"Добро пожаловать, {user_name}", size=22 if mob else 26, weight=ft.FontWeight.BOLD),
                                ft.Text("Клик по проекту открывает его задачи", size=12, color=ft.Colors.GREY_400),
                            ],
                            spacing=2,
                        ),
                        ft.Row(
                            [
                                ft.OutlinedButton(content="Цель (AI)", icon=ft.Icons.AUTO_AWESOME, on_click=open_ai_decompose_dialog),
                                ft.OutlinedButton(content="Проект", icon=ft.Icons.CREATE_NEW_FOLDER_OUTLINED, on_click=lambda _: open_project_dialog()),
                                ft.FilledButton(content="Задача", icon=ft.Icons.ADD, on_click=lambda _: open_task_dialog()),
                            ],
                            wrap=True,
                            spacing=8,
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    wrap=True,
                    run_spacing=10,
                ),
                ft.ResponsiveRow(
                    [
                        kpi_card("Проекты", str(s["projects"]), ft.Icons.FOLDER_OPEN, ft.Colors.BLUE_400),
                        kpi_card("Активные", f"{s['tasks_active']} / {s['tasks_total']}", ft.Icons.CHECK_CIRCLE_OUTLINE, ft.Colors.AMBER_400),
                        kpi_card("Доходы", fmt_money(s["income"]), ft.Icons.TRENDING_UP, ft.Colors.GREEN_400),
                        kpi_card("Баланс", fmt_money(s["balance"]), ft.Icons.ACCOUNT_BALANCE_WALLET, ft.Colors.INDIGO_300),
                    ],
                    spacing=10,
                    run_spacing=10,
                ),
                ft.ResponsiveRow(
                    [
                        ft.Container(
                            col={"xs": 12, "lg": 6},
                            padding=14,
                            border_radius=14,
                            border=ft.Border.all(1, ft.Colors.with_opacity(0.1, ft.Colors.WHITE)),
                            content=ft.Column(
                                [ft.Text("Прогресс по проектам", size=16, weight=ft.FontWeight.BOLD), *proj_bars],
                                spacing=10,
                            ),
                        ),
                        ft.Container(
                            col={"xs": 12, "lg": 6},
                            padding=14,
                            border_radius=14,
                            border=ft.Border.all(1, ft.Colors.with_opacity(0.1, ft.Colors.WHITE)),
                            content=ft.Column(
                                [ft.Text("Ближайшие задачи", size=16, weight=ft.FontWeight.BOLD), *task_rows],
                                spacing=4,
                            ),
                        ),
                    ],
                    spacing=12,
                    run_spacing=12,
                ),
            ],
            spacing=14,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

    # ---------- РАЗДЕЛ 2: ЗАДАЧИ (СПИСОК + КАНБАН-ДОСКА) ----------
    def build_tasks() -> ft.Control:
        projects = db.get_projects(uid())
        pid = None if state["task_project"] == "all" else int(state["task_project"])
        tasks = db.get_tasks(
            uid(),
            search=state["task_search"],
            status=state["task_status"],
            priority=state["task_priority"],
            project_id=pid,
            sort_by=state["task_sort"],
        )
        mob = is_mobile()

        def reset_task_filters(_):
            state["task_search"] = ""
            state["task_status"] = "Все"
            state["task_priority"] = "Все"
            state["task_project"] = "all"
            state["task_sort"] = "active"
            render(animate_tab=False)

        prio_colors = {
            "Высокий": ft.Colors.RED_400,
            "Средний": ft.Colors.AMBER_400,
            "Низкий": ft.Colors.GREEN_400,
        }

        def task_card(t: dict) -> ft.Container:
            done = t["status"] == "Готово"
            p_color = prio_colors.get(t["priority"], ft.Colors.BLUE_400)
            return animated_card(
                padding=10 if mob else 12,
                radius=12,
                accent=p_color,
                content=ft.Row(
                    [
                        ft.Checkbox(
                            value=done,
                            on_change=lambda _, tid=t["id"]: (db.toggle_task_status(tid), render(animate_tab=False)),
                        ),
                        ft.Column(
                            [
                                ft.Text(
                                    t["title"],
                                    weight=ft.FontWeight.W_600,
                                    style=ft.TextStyle(decoration=ft.TextDecoration.LINE_THROUGH if done else None),
                                    color=ft.Colors.GREY_500 if done else None,
                                ),
                                ft.Text(f"{t['project_name']} · {t['due_date'] or '—'}", size=12, color=ft.Colors.GREY_400),
                            ],
                            expand=True,
                            spacing=2,
                        ),
                        ft.Container(
                            padding=ft.Padding.symmetric(horizontal=8, vertical=3),
                            border_radius=20,
                            bgcolor=ft.Colors.with_opacity(0.15, p_color),
                            content=ft.Text(t["priority"], size=11, color=p_color),
                        ),
                        ft.IconButton(
                            icon=ft.Icons.EDIT_OUTLINED,
                            tooltip="Редактировать",
                            on_click=lambda _, task_obj=t: open_task_dialog(task_obj),
                        ),
                        ft.IconButton(
                            icon=ft.Icons.DELETE_OUTLINE,
                            icon_color=ft.Colors.RED_300,
                            tooltip="Удалить",
                            on_click=lambda _, tid=t["id"]: (db.delete_task(tid), notify("Задача удалена", ft.Colors.RED_500), render(animate_tab=False)),
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
            )

        if state["task_view"] == "kanban":
            todo_cards = [task_card(t) for t in tasks if t["status"] != "Готово"]
            done_cards = [task_card(t) for t in tasks if t["status"] == "Готово"]
            body_control = ft.ResponsiveRow(
                [
                    ft.Container(
                        col={"xs": 12, "lg": 6},
                        padding=12,
                        border_radius=14,
                        border=ft.Border.all(1, ft.Colors.with_opacity(0.12, ft.Colors.AMBER_400)),
                        content=ft.Column(
                            [
                                ft.Row([ft.Icon(ft.Icons.PENDING_ACTIONS, color=ft.Colors.AMBER_400, size=18), ft.Text(f"В работе ({len(todo_cards)})", weight=ft.FontWeight.BOLD)]),
                                *(todo_cards or [ft.Text("Нет активных задач", color=ft.Colors.GREY_400)]),
                            ],
                            spacing=8,
                        ),
                    ),
                    ft.Container(
                        col={"xs": 12, "lg": 6},
                        padding=12,
                        border_radius=14,
                        border=ft.Border.all(1, ft.Colors.with_opacity(0.12, ft.Colors.GREEN_400)),
                        content=ft.Column(
                            [
                                ft.Row([ft.Icon(ft.Icons.TASK_ALT, color=ft.Colors.GREEN_400, size=18), ft.Text(f"Готово ({len(done_cards)})", weight=ft.FontWeight.BOLD)]),
                                *(done_cards or [ft.Text("Пока пусто", color=ft.Colors.GREY_400)]),
                            ],
                            spacing=8,
                        ),
                    ),
                ],
                spacing=12,
                run_spacing=12,
            )
            body_wrap = ft.Column([body_control], scroll=ft.ScrollMode.AUTO, expand=True)
        else:
            items = [task_card(t) for t in tasks]
            body_wrap = ft.Column(items or [ft.Text("Задачи по фильтру не найдены.", color=ft.Colors.GREY_400)], spacing=8, scroll=ft.ScrollMode.AUTO, expand=True)

        proj_options = [ft.dropdown.Option("all", "Все проекты")] + [
            ft.dropdown.Option(str(p["id"]), p["name"]) for p in projects
        ]

        return ft.Column(
            [
                ft.Row(
                    [
                        ft.Column(
                            [
                                ft.Text("Задачи", size=22 if mob else 26, weight=ft.FontWeight.BOLD),
                                ft.Text(f"Найдено: {len(tasks)}", size=12, color=ft.Colors.GREY_400),
                            ],
                            spacing=2,
                        ),
                        ft.Row(
                            [
                                chip_btn("Список", state["task_view"] == "list", lambda _: (state.__setitem__("task_view", "list"), render(animate_tab=False))),
                                chip_btn("Канбан", state["task_view"] == "kanban", lambda _: (state.__setitem__("task_view", "kanban"), render(animate_tab=False))),
                                ft.TextButton(content="Сбросить", on_click=reset_task_filters),
                                ft.OutlinedButton(content="Цель (AI)", icon=ft.Icons.AUTO_AWESOME, on_click=open_ai_decompose_dialog),
                                ft.FilledButton(content="Задача", icon=ft.Icons.ADD, on_click=lambda _: open_task_dialog()),
                            ],
                            wrap=True,
                            spacing=6,
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    wrap=True,
                    run_spacing=8,
                ),
                ft.ResponsiveRow(
                    [
                        ft.TextField(
                            col={"xs": 12, "md": 4},
                            hint_text="Поиск по задаче или проекту...",
                            value=state["task_search"],
                            on_change=lambda e: (state.__setitem__("task_search", e.control.value or ""), render(animate_tab=False)),
                            prefix_icon=ft.Icons.SEARCH,
                        ),
                        ft.Dropdown(
                            col={"xs": 6, "md": 2},
                            label="Проект",
                            value=state["task_project"],
                            on_select=lambda e: (state.__setitem__("task_project", e.control.value), render(animate_tab=False)),
                            options=proj_options,
                        ),
                        ft.Dropdown(
                            col={"xs": 6, "md": 2},
                            label="Статус",
                            value=state["task_status"],
                            on_select=lambda e: (state.__setitem__("task_status", e.control.value), render(animate_tab=False)),
                            options=[ft.dropdown.Option("Все"), ft.dropdown.Option("В работе"), ft.dropdown.Option("Готово")],
                        ),
                        ft.Dropdown(
                            col={"xs": 6, "md": 2},
                            label="Приоритет",
                            value=state["task_priority"],
                            on_select=lambda e: (state.__setitem__("task_priority", e.control.value), render(animate_tab=False)),
                            options=[ft.dropdown.Option("Все"), ft.dropdown.Option("Высокий"), ft.dropdown.Option("Средний"), ft.dropdown.Option("Низкий")],
                        ),
                        ft.Dropdown(
                            col={"xs": 6, "md": 2},
                            label="Сортировка",
                            value=state["task_sort"],
                            on_select=lambda e: (state.__setitem__("task_sort", e.control.value), render(animate_tab=False)),
                            options=[
                                ft.dropdown.Option("active", "Активные"),
                                ft.dropdown.Option("priority", "Приоритет"),
                                ft.dropdown.Option("due", "Дедлайн"),
                            ],
                        ),
                    ],
                    spacing=8,
                    run_spacing=8,
                ),
                body_wrap,
            ],
            spacing=12,
            expand=True,
        )

    # ---------- РАЗДЕЛ 3: ПРОЕКТЫ И ЗАМЕТКИ ----------
    def build_projects() -> ft.Control:
        all_projects = db.get_projects(uid())
        projects = db.get_projects(
            uid(),
            search=state["proj_search"],
            status=state["proj_status"],
            sort_by=state["proj_sort"],
        )
        note_pid = None if state["note_project"] == "all" else int(state["note_project"])
        notes = db.get_notes(uid(), project_id=note_pid)
        mob = is_mobile()

        status_colors = {
            "В работе": ft.Colors.INDIGO_400,
            "Готово": ft.Colors.GREEN_400,
            "Пауза": ft.Colors.AMBER_400,
        }

        cards = []
        for p in projects:
            total = p["total_tasks"] or 0
            done = p["done_tasks"] or 0
            ratio = (done / total) if total else 0
            st_col = status_colors.get(p["status"], ft.Colors.BLUE_400)
            cards.append(
                animated_card(
                    padding=14,
                    accent=st_col,
                    content=ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.Column(
                                        [
                                            ft.Row(
                                                [
                                                    ft.Text(p["name"], size=16, weight=ft.FontWeight.BOLD),
                                                    ft.Container(
                                                        padding=ft.Padding.symmetric(horizontal=9, vertical=3),
                                                        border_radius=12,
                                                        bgcolor=ft.Colors.with_opacity(0.16, st_col),
                                                        content=ft.Text(p["status"], size=11, color=st_col, weight=ft.FontWeight.W_600),
                                                    ),
                                                ],
                                                spacing=8,
                                                wrap=True,
                                            ),
                                            ft.Text(f"Клиент: {p['client']} · Бюджет: {fmt_money(p['budget'])}", color=ft.Colors.GREY_400, size=13),
                                        ],
                                        expand=True,
                                        spacing=4,
                                    ),
                                    ft.Row(
                                        [
                                            ft.OutlinedButton(
                                                content=f"Задачи ({total})",
                                                icon=ft.Icons.ARROW_FORWARD,
                                                on_click=lambda _, pid=p["id"]: jump_to_project_tasks(pid),
                                            ),
                                            ft.IconButton(
                                                icon=ft.Icons.EDIT_OUTLINED,
                                                tooltip="Редактировать",
                                                on_click=lambda _, proj_obj=p: open_project_dialog(proj_obj),
                                            ),
                                            ft.IconButton(
                                                icon=ft.Icons.DELETE_OUTLINE,
                                                icon_color=ft.Colors.RED_300,
                                                tooltip="Удалить",
                                                on_click=lambda _, pid=p["id"]: (db.delete_project(pid), notify("Проект удалён", ft.Colors.RED_500), render(animate_tab=False)),
                                            ),
                                        ],
                                        spacing=4,
                                    ),
                                ],
                                wrap=True,
                                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                            ),
                            ft.ProgressBar(value=ratio, bar_height=6, border_radius=6, color=st_col),
                            ft.Text(f"Выполнено задач: {done} из {total} · {p['created_at']}", color=ft.Colors.GREY_400, size=11),
                        ],
                        spacing=8,
                    ),
                )
            )

        note_cards = [
            animated_card(
                padding=12,
                radius=10,
                content=ft.Row(
                    [
                        ft.Column(
                            [
                                ft.Text(n["title"], weight=ft.FontWeight.BOLD),
                                ft.Text(n["body"], size=13, color=ft.Colors.GREY_300),
                                ft.Text(f"{n['project_name']} · {n['created_at']}", size=11, color=ft.Colors.GREY_500),
                            ],
                            expand=True,
                            spacing=3,
                        ),
                        ft.IconButton(
                            icon=ft.Icons.DELETE_OUTLINE,
                            icon_color=ft.Colors.RED_300,
                            on_click=lambda _, nid=n["id"]: (db.delete_note(nid), render(animate_tab=False)),
                        ),
                    ]
                ),
            )
            for n in notes
        ]

        status_chips = ft.Row(
            [
                chip_btn(
                    st,
                    state["proj_status"] == st,
                    lambda _, s=st: (state.__setitem__("proj_status", s), render(animate_tab=False)),
                    accent=status_colors.get(st, ft.Colors.INDIGO_400),
                )
                for st in ("Все", "В работе", "Готово", "Пауза")
            ],
            spacing=8,
            wrap=True,
        )

        note_proj_opts = [ft.dropdown.Option("all", "Все заметки")] + [
            ft.dropdown.Option(str(p["id"]), p["name"]) for p in all_projects
        ]

        return ft.Column(
            [
                ft.Row(
                    [
                        ft.Column(
                            [
                                ft.Text("Проекты и заметки", size=22 if mob else 26, weight=ft.FontWeight.BOLD),
                                ft.Text(f"Показано: {len(projects)} из {len(all_projects)}", size=12, color=ft.Colors.GREY_400),
                            ],
                            spacing=2,
                        ),
                        ft.Row(
                            [
                                ft.OutlinedButton(content="Заметка", icon=ft.Icons.NOTE_ADD_OUTLINED, on_click=open_add_note_dialog),
                                ft.FilledButton(content="Проект", icon=ft.Icons.ADD, on_click=lambda _: open_project_dialog()),
                            ],
                            wrap=True,
                            spacing=8,
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    wrap=True,
                    run_spacing=8,
                ),
                ft.ResponsiveRow(
                    [
                        ft.TextField(
                            col={"xs": 12, "md": 5},
                            hint_text="Поиск по проекту или клиенту...",
                            value=state["proj_search"],
                            on_change=lambda e: (state.__setitem__("proj_search", e.control.value or ""), render(animate_tab=False)),
                            prefix_icon=ft.Icons.SEARCH,
                        ),
                        ft.Container(col={"xs": 12, "md": 4}, content=status_chips),
                        ft.Dropdown(
                            col={"xs": 12, "md": 3},
                            label="Сортировка",
                            value=state["proj_sort"],
                            on_select=lambda e: (state.__setitem__("proj_sort", e.control.value), render(animate_tab=False)),
                            options=[
                                ft.dropdown.Option("new", "Сначала новые"),
                                ft.dropdown.Option("budget", "По бюджету ↓"),
                                ft.dropdown.Option("name", "По названию A–Z"),
                            ],
                        ),
                    ],
                    spacing=10,
                    run_spacing=10,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.ResponsiveRow(
                    [
                        ft.Column(col={"xs": 12, "lg": 7}, controls=cards or [ft.Text("Проекты по фильтру не найдены.", color=ft.Colors.GREY_400)], spacing=10),
                        ft.Container(
                            col={"xs": 12, "lg": 5},
                            padding=14,
                            border_radius=14,
                            border=ft.Border.all(1, ft.Colors.with_opacity(0.1, ft.Colors.WHITE)),
                            content=ft.Column(
                                [
                                    ft.Row(
                                        [
                                            ft.Text("Заметки", size=16, weight=ft.FontWeight.BOLD),
                                            ft.Dropdown(
                                                width=165,
                                                value=state["note_project"],
                                                on_select=lambda e: (state.__setitem__("note_project", e.control.value), render(animate_tab=False)),
                                                options=note_proj_opts,
                                            ),
                                        ],
                                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                    ),
                                    *(note_cards or [ft.Text("Заметок нет.", color=ft.Colors.GREY_400)]),
                                ],
                                spacing=8,
                            ),
                        ),
                    ],
                    spacing=12,
                    run_spacing=12,
                ),
            ],
            spacing=12,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

    # ---------- РАЗДЕЛ 4: ФИНАНСЫ И БД ----------
    def build_finance() -> ft.Control:
        projects = db.get_projects(uid())
        tx_pid = None if state["tx_project"] == "all" else int(state["tx_project"])
        txs = db.get_transactions(uid(), kind=state["tx_kind"], project_id=tx_pid, search=state["tx_search"])
        mob = is_mobile()

        filtered_inc = sum(t["amount"] for t in txs if t["kind"] == "income")
        filtered_exp = sum(t["amount"] for t in txs if t["kind"] == "expense")
        filtered_bal = filtered_inc - filtered_exp
        total_flow = filtered_inc + filtered_exp
        inc_ratio = (filtered_inc / total_flow) if total_flow > 0 else 0.5

        def export_db(_):
            out_path = os.path.join(os.path.dirname(DB_PATH), "backup.json")
            db.export_json(uid(), out_path)
            notify(f"Экспортировано в {os.path.basename(out_path)}", ft.Colors.GREEN_600)

        def reset_db(_):
            db.reset_demo(uid())
            notify("Демо-данные SQLite восстановлены", ft.Colors.INDIGO_400)
            render(animate_tab=False)

        rows = []
        for tr in txs:
            is_inc = tr["kind"] == "income"
            col = ft.Colors.GREEN_400 if is_inc else ft.Colors.RED_400
            rows.append(
                animated_card(
                    padding=12,
                    radius=10,
                    accent=col,
                    content=ft.Row(
                        [
                            ft.Container(
                                padding=8,
                                border_radius=8,
                                bgcolor=ft.Colors.with_opacity(0.14, col),
                                content=ft.Icon(ft.Icons.ARROW_UPWARD if is_inc else ft.Icons.ARROW_DOWNWARD, color=col, size=18),
                            ),
                            ft.Column(
                                [
                                    ft.Text(tr["note"] or ("Поступление" if is_inc else "Расход"), weight=ft.FontWeight.W_600),
                                    ft.Text(f"{tr['project_name']} · {tr['created_at']}", size=12, color=ft.Colors.GREY_400),
                                ],
                                expand=True,
                                spacing=2,
                            ),
                            ft.Text(f"{'+' if is_inc else '-'}{fmt_money(tr['amount'])}", weight=ft.FontWeight.BOLD, color=col),
                            ft.IconButton(
                                icon=ft.Icons.DELETE_OUTLINE,
                                icon_color=ft.Colors.RED_300,
                                on_click=lambda _, tid=tr["id"]: (db.delete_transaction(tid), render(animate_tab=False)),
                            ),
                        ]
                    ),
                )
            )

        tx_proj_opts = [ft.dropdown.Option("all", "Все проекты")] + [
            ft.dropdown.Option(str(p["id"]), p["name"]) for p in projects
        ]

        return ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("Финансы и БД", size=22 if mob else 26, weight=ft.FontWeight.BOLD),
                        ft.Row(
                            [
                                ft.OutlinedButton(content="Экспорт", icon=ft.Icons.DOWNLOAD, on_click=export_db),
                                ft.OutlinedButton(content="Сброс", icon=ft.Icons.RESTART_ALT, on_click=reset_db),
                                ft.FilledButton(content="Операция", icon=ft.Icons.ADD, on_click=open_add_tx_dialog),
                            ],
                            wrap=True,
                            spacing=6,
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    wrap=True,
                    run_spacing=8,
                ),
                ft.ResponsiveRow(
                    [
                        ft.TextField(
                            col={"xs": 12, "md": 5},
                            hint_text="Поиск по комментарию...",
                            value=state["tx_search"],
                            on_change=lambda e: (state.__setitem__("tx_search", e.control.value or ""), render(animate_tab=False)),
                            prefix_icon=ft.Icons.SEARCH,
                        ),
                        ft.Dropdown(
                            col={"xs": 6, "md": 4},
                            label="Проект",
                            value=state["tx_project"],
                            on_select=lambda e: (state.__setitem__("tx_project", e.control.value), render(animate_tab=False)),
                            options=tx_proj_opts,
                        ),
                        ft.Dropdown(
                            col={"xs": 6, "md": 3},
                            label="Тип",
                            value=state["tx_kind"],
                            on_select=lambda e: (state.__setitem__("tx_kind", e.control.value), render(animate_tab=False)),
                            options=[
                                ft.dropdown.Option("Все", "Все операции"),
                                ft.dropdown.Option("income", "Доходы"),
                                ft.dropdown.Option("expense", "Расходы"),
                            ],
                        ),
                    ],
                    spacing=8,
                    run_spacing=8,
                ),
                ft.Container(
                    padding=14,
                    border_radius=12,
                    border=ft.Border.all(1, ft.Colors.with_opacity(0.1, ft.Colors.WHITE)),
                    content=ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.Text(f"Доходы: {fmt_money(filtered_inc)}", color=ft.Colors.GREEN_400, weight=ft.FontWeight.BOLD),
                                    ft.Text(f"Расходы: {fmt_money(filtered_exp)}", color=ft.Colors.RED_400, weight=ft.FontWeight.BOLD),
                                    ft.Text(f"Баланс: {fmt_money(filtered_bal)}", weight=ft.FontWeight.BOLD),
                                    ft.Text(f"Записей: {len(txs)}", size=12, color=ft.Colors.GREY_400),
                                ],
                                spacing=14,
                                wrap=True,
                            ),
                            ft.ProgressBar(value=inc_ratio, bar_height=8, border_radius=6, color=ft.Colors.GREEN_400, bgcolor=ft.Colors.RED_400),
                        ],
                        spacing=10,
                    ),
                ),
                ft.Column(rows or [ft.Text("Операций по фильтру нет.", color=ft.Colors.GREY_400)], spacing=8, scroll=ft.ScrollMode.AUTO, expand=True),
            ],
            spacing=12,
            expand=True,
        )

    # ---------- РАЗДЕЛ 5: AI-АССИСТЕНТ ----------
    def build_ai() -> ft.Control:
        history = db.get_ai_history(uid())
        mob = is_mobile()
        url_f = ft.TextField(col={"xs": 12, "md": 5}, label="API Endpoint", value=db.get_setting("ai_base_url", user_id=uid()))
        model_f = ft.TextField(col={"xs": 6, "md": 3}, label="Модель", value=db.get_setting("ai_model", user_id=uid()))
        key_f = ft.TextField(col={"xs": 6, "md": 4}, label="API Key", value=db.get_setting("ai_api_key", user_id=uid()), password=True, can_reveal_password=True)
        prompt_f = ft.TextField(hint_text="Спросите нейросеть о проектах, задачах...", expand=True, disabled=state["ai_busy"])

        def apply_preset(url: str, mdl: str) -> None:
            url_f.value = url
            model_f.value = mdl
            db.set_setting("ai_base_url", url, user_id=uid())
            db.set_setting("ai_model", mdl, user_id=uid())
            notify(f"Выбран пресет: {mdl}", ft.Colors.INDIGO_400)
            page.update()

        def save_ai_settings(_):
            db.set_setting("ai_base_url", url_f.value or "", user_id=uid())
            db.set_setting("ai_model", model_f.value or "", user_id=uid())
            db.set_setting("ai_api_key", key_f.value or "", user_id=uid())
            notify("Настройки нейросети сохранены", ft.Colors.GREEN_600)

        async def ask_async(question: str) -> None:
            db.add_ai_message(uid(), "user", question)
            state["ai_busy"] = True
            render(animate_tab=False)

            answer, mode = await asyncio.to_thread(
                call_llm,
                question,
                db,
                uid(),
                db.get_setting("ai_base_url", user_id=uid()),
                db.get_setting("ai_model", user_id=uid()),
                db.get_setting("ai_api_key", user_id=uid()),
            )
            tag = "LLM" if mode == "llm" else "Локальный AI"
            db.add_ai_message(uid(), "assistant", f"[{tag}]\n{answer}")
            state["ai_busy"] = False
            render(animate_tab=False)

        def send_question(text: str | None = None) -> None:
            q = (text if text is not None else (prompt_f.value or "")).strip()
            if not q or state["ai_busy"]:
                return
            page.run_task(ask_async, q)

        prompt_f.on_submit = lambda _: send_question()

        bubble_w = min(680, max(230, (page.width or 420) - 80)) if mob else 680
        bubbles = []
        for m in history:
            is_user = m["role"] == "user"
            bubbles.append(
                ft.Row(
                    [
                        ft.Container(
                            padding=12,
                            border_radius=12,
                            bgcolor=ft.Colors.INDIGO_700 if is_user else ft.Colors.with_opacity(0.06, ft.Colors.WHITE),
                            border=None if is_user else ft.Border.all(1, ft.Colors.with_opacity(0.1, ft.Colors.WHITE)),
                            width=bubble_w,
                            content=ft.Column(
                                [
                                    ft.Text("Вы" if is_user else "PulseFlow AI", size=11, weight=ft.FontWeight.BOLD, color=ft.Colors.INDIGO_200 if is_user else ft.Colors.AMBER_300),
                                    ft.Text(m["content"], selectable=True),
                                ],
                                spacing=3,
                            ),
                        )
                    ],
                    alignment=ft.MainAxisAlignment.END if is_user else ft.MainAxisAlignment.START,
                )
            )

        if not bubbles:
            bubbles.append(
                ft.Container(
                    padding=14,
                    border_radius=12,
                    border=ft.Border.all(1, ft.Colors.with_opacity(0.1, ft.Colors.WHITE)),
                    content=ft.Text(
                        "Ассистент видит ваши проекты, задачи и финансы из SQLite.\n"
                        "Выберите быстрый вопрос ниже или напишите свой — работает и локально без ключа, и с OpenAI / DeepSeek / Ollama.",
                        color=ft.Colors.GREY_300,
                    ),
                )
            )

        return ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("AI-Ассистент", size=22 if mob else 26, weight=ft.FontWeight.BOLD),
                        ft.Row(
                            [
                                ft.OutlinedButton(content="Цель в задачи", icon=ft.Icons.AUTO_AWESOME, on_click=open_ai_decompose_dialog),
                                ft.OutlinedButton(content="Очистить", icon=ft.Icons.DELETE_SWEEP_OUTLINED, on_click=lambda _: (db.clear_ai_history(uid()), render(animate_tab=False))),
                            ],
                            wrap=True,
                            spacing=6,
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    wrap=True,
                    run_spacing=8,
                ),
                ft.ExpansionTile(
                    title=ft.Text("Настройки нейросети (Ollama / OpenAI / DeepSeek)", size=13, weight=ft.FontWeight.W_600),
                    initially_expanded=not mob,
                    controls=[
                        ft.Container(
                            padding=10,
                            content=ft.Column(
                                [
                                    ft.ResponsiveRow([url_f, model_f, key_f], spacing=8, run_spacing=8),
                                    ft.Row(
                                        [
                                            ft.TextButton(content="Ollama", on_click=lambda _: apply_preset("http://localhost:11434/v1/chat/completions", "qwen2.5:7b")),
                                            ft.TextButton(content="OpenAI", on_click=lambda _: apply_preset("https://api.openai.com/v1/chat/completions", "gpt-4o-mini")),
                                            ft.TextButton(content="DeepSeek", on_click=lambda _: apply_preset("https://api.deepseek.com/v1/chat/completions", "deepseek-chat")),
                                            ft.FilledButton(content="Сохранить", on_click=save_ai_settings),
                                        ],
                                        wrap=True,
                                        spacing=6,
                                    ),
                                ],
                                spacing=8,
                            ),
                        )
                    ],
                ),
                ft.Row(
                    [
                        ft.OutlinedButton(content="План на сегодня", on_click=lambda _: send_question("Составь план на сегодня по моим активным задачам и приоритетам")),
                        ft.OutlinedButton(content="Финансы", on_click=lambda _: send_question("Проанализируй мои финансы, доходы, расходы и бюджеты")),
                        ft.OutlinedButton(content="Риски", on_click=lambda _: send_question("Какие риски есть по текущим проектам и задачам?")),
                    ],
                    wrap=True,
                    spacing=6,
                ),
                ft.Container(
                    expand=True,
                    padding=10,
                    border_radius=12,
                    border=ft.Border.all(1, ft.Colors.with_opacity(0.08, ft.Colors.WHITE)),
                    content=ft.Column(bubbles, spacing=10, scroll=ft.ScrollMode.AUTO, expand=True),
                ),
                ft.Row(
                    [
                        prompt_f,
                        ft.FilledButton(
                            content="Ожидание" if state["ai_busy"] else ("Отправить" if not mob else None),
                            icon=ft.Icons.SEND,
                            disabled=state["ai_busy"],
                            on_click=lambda _: send_question(),
                        ),
                    ],
                    spacing=8,
                ),
            ],
            spacing=10,
            expand=True,
        )

    # ---------- ЭКРАН АВТОРИЗАЦИИ И РЕГИСТРАЦИИ ----------
    def build_auth_screen() -> ft.Control:
        is_reg = state["auth_mode"] == "register"
        uname_f = ft.TextField(label="Логин", prefix_icon=ft.Icons.PERSON_OUTLINE, autofocus=True)
        fname_f = ft.TextField(label="Имя", prefix_icon=ft.Icons.BADGE_OUTLINED)
        pass_f = ft.TextField(label="Пароль", prefix_icon=ft.Icons.LOCK_OUTLINE, password=True, can_reveal_password=True)

        def do_submit(_=None):
            u = uname_f.value or ""
            p = pass_f.value or ""
            if is_reg:
                ok, msg, user = db.register_user(u, p, fname_f.value or "")
                if not ok:
                    notify(msg, ft.Colors.RED_500)
                    return
                state["user"] = user
                notify("Аккаунт создан, вход выполнен", ft.Colors.GREEN_600)
            else:
                user = db.authenticate_user(u, p)
                if not user:
                    notify("Неверный логин или пароль", ft.Colors.RED_500)
                    return
                state["user"] = user
                notify(f"Добро пожаловать, {user['full_name']}", ft.Colors.GREEN_600)
            mount_app_shell()

        def demo_login(_):
            user = db.authenticate_user("admin", "admin123")
            if user:
                state["user"] = user
                notify(f"Вход выполнен: {user['full_name']}", ft.Colors.GREEN_600)
                mount_app_shell()

        pass_f.on_submit = do_submit

        fields = [uname_f] + ([fname_f] if is_reg else []) + [pass_f]
        card = ft.Container(
            width=min(420, max(290, (page.width or 420) - 32)),
            padding=28,
            border_radius=18,
            border=ft.Border.all(1, ft.Colors.with_opacity(0.14, ft.Colors.WHITE)),
            bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.WHITE),
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Container(
                                padding=10,
                                border_radius=12,
                                bgcolor=ft.Colors.INDIGO_600,
                                content=ft.Icon(ft.Icons.BOLT, color=ft.Colors.WHITE, size=24),
                            ),
                            ft.Column(
                                [
                                    ft.Text("PulseFlow AI", size=22, weight=ft.FontWeight.BOLD),
                                    ft.Text("Проекты, задачи, финансы и AI", size=12, color=ft.Colors.GREY_400),
                                ],
                                spacing=1,
                            ),
                        ],
                        spacing=12,
                    ),
                    ft.Row(
                        [
                            chip_btn("Вход", not is_reg, lambda _: (state.__setitem__("auth_mode", "login"), mount_auth_screen())),
                            chip_btn("Регистрация", is_reg, lambda _: (state.__setitem__("auth_mode", "register"), mount_auth_screen())),
                        ],
                        spacing=8,
                    ),
                    *fields,
                    ft.FilledButton(
                        content="Создать аккаунт" if is_reg else "Войти",
                        icon=ft.Icons.LOGIN,
                        on_click=do_submit,
                        width=400,
                    ),
                    ft.OutlinedButton(
                        content="Демо-вход (admin / admin123)",
                        icon=ft.Icons.PERSON_PIN_OUTLINED,
                        on_click=demo_login,
                        width=400,
                    ),
                ],
                spacing=14,
                tight=True,
            ),
        )

        return ft.Container(
            expand=True,
            alignment=ft.Alignment(0, 0),
            gradient=ft.LinearGradient(
                begin=ft.Alignment(-1, -1),
                end=ft.Alignment(1, 1),
                colors=[
                    ft.Colors.with_opacity(0.14, ft.Colors.INDIGO_900),
                    ft.Colors.TRANSPARENT,
                    ft.Colors.with_opacity(0.1, ft.Colors.CYAN_900),
                ],
            ),
            content=card,
        )

    # ---------- НАВИГАЦИЯ И ОБОЛОЧКА ----------
    def render(animate_tab: bool = True) -> None:
        if not state["user"]:
            return
        builders = [build_dashboard, build_tasks, build_projects, build_finance, build_ai]
        content_host.padding = 12 if is_mobile() else 24
        tab_switcher.content = builders[state["tab"]]()
        page.update()

    def on_nav_change(e) -> None:
        idx = e.control.selected_index
        state["tab"] = idx
        rail.selected_index = idx
        nav_bar.selected_index = idx
        render(animate_tab=True)

    def toggle_theme(_) -> None:
        is_light = page.theme_mode == ft.ThemeMode.LIGHT
        page.theme_mode = ft.ThemeMode.DARK if is_light else ft.ThemeMode.LIGHT
        db.set_setting("theme_mode", "dark" if is_light else "light", user_id=state["user"]["id"] if state["user"] else None)
        page.update()

    def logout() -> None:
        state["user"] = None
        state["tab"] = 0
        state["task_project"] = "all"
        state["tx_project"] = "all"
        state["note_project"] = "all"
        page.navigation_bar = None
        page.appbar = None
        mount_auth_screen()

    rail = ft.NavigationRail(
        selected_index=0,
        label_type=ft.NavigationRailLabelType.ALL,
        min_width=92,
        leading=ft.Container(
            padding=ft.Padding.only(top=10, bottom=6),
            content=ft.Column(
                [
                    ft.Icon(ft.Icons.BOLT, color=ft.Colors.INDIGO_400, size=28),
                    ft.Text("PulseFlow", size=11, weight=ft.FontWeight.BOLD),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=2,
            ),
        ),
        trailing=ft.Column(
            [
                ft.IconButton(icon=ft.Icons.PERSON_OUTLINE, tooltip="Профиль", on_click=open_profile_dialog),
                ft.IconButton(icon=ft.Icons.DARK_MODE_OUTLINED, tooltip="Сменить тему", on_click=toggle_theme),
                ft.IconButton(icon=ft.Icons.LOGOUT, tooltip="Выйти", on_click=lambda _: logout()),
            ],
            spacing=2,
        ),
        destinations=[
            ft.NavigationRailDestination(icon=ft.Icons.DASHBOARD_OUTLINED, selected_icon=ft.Icons.DASHBOARD, label="Обзор"),
            ft.NavigationRailDestination(icon=ft.Icons.CHECK_BOX_OUTLINED, selected_icon=ft.Icons.CHECK_BOX, label="Задачи"),
            ft.NavigationRailDestination(icon=ft.Icons.FOLDER_OUTLINED, selected_icon=ft.Icons.FOLDER, label="Проекты"),
            ft.NavigationRailDestination(icon=ft.Icons.ACCOUNT_BALANCE_WALLET_OUTLINED, selected_icon=ft.Icons.ACCOUNT_BALANCE_WALLET, label="Финансы"),
            ft.NavigationRailDestination(icon=ft.Icons.AUTO_AWESOME_OUTLINED, selected_icon=ft.Icons.AUTO_AWESOME, label="AI"),
        ],
        on_change=on_nav_change,
    )

    rail_div = ft.VerticalDivider(width=1)

    nav_bar = ft.NavigationBar(
        selected_index=0,
        on_change=on_nav_change,
        destinations=[
            ft.NavigationBarDestination(icon=ft.Icons.DASHBOARD_OUTLINED, selected_icon=ft.Icons.DASHBOARD, label="Обзор"),
            ft.NavigationBarDestination(icon=ft.Icons.CHECK_BOX_OUTLINED, selected_icon=ft.Icons.CHECK_BOX, label="Задачи"),
            ft.NavigationBarDestination(icon=ft.Icons.FOLDER_OUTLINED, selected_icon=ft.Icons.FOLDER, label="Проекты"),
            ft.NavigationBarDestination(icon=ft.Icons.ACCOUNT_BALANCE_WALLET_OUTLINED, selected_icon=ft.Icons.ACCOUNT_BALANCE_WALLET, label="Финансы"),
            ft.NavigationBarDestination(icon=ft.Icons.AUTO_AWESOME_OUTLINED, selected_icon=ft.Icons.AUTO_AWESOME, label="AI"),
        ],
    )

    mobile_appbar = ft.AppBar(
        leading=ft.Icon(ft.Icons.BOLT, color=ft.Colors.INDIGO_400),
        title=ft.Text("PulseFlow AI", weight=ft.FontWeight.BOLD, size=18),
        actions=[
            ft.IconButton(icon=ft.Icons.PERSON_OUTLINE, on_click=open_profile_dialog),
            ft.IconButton(icon=ft.Icons.DARK_MODE_OUTLINED, on_click=toggle_theme),
        ],
    )

    def sync_layout() -> None:
        if not state["user"]:
            return
        mob = is_mobile()
        rail.visible = not mob
        rail_div.visible = not mob
        page.navigation_bar = nav_bar if mob else None
        page.appbar = mobile_appbar if mob else None

    def mount_auth_screen() -> None:
        page.controls.clear()
        page.controls.append(build_auth_screen())
        page.update()

    def mount_app_shell() -> None:
        user_theme = db.get_setting("theme_mode", "dark", user_id=uid())
        page.theme_mode = ft.ThemeMode.LIGHT if user_theme == "light" else ft.ThemeMode.DARK
        rail.selected_index = state["tab"]
        nav_bar.selected_index = state["tab"]
        sync_layout()
        page.controls.clear()
        page.controls.append(
            ft.Row(
                [rail, rail_div, content_host],
                expand=True,
                spacing=0,
            )
        )
        render(animate_tab=True)

    def on_resize(_):
        if state["user"]:
            sync_layout()
            render(animate_tab=False)
        else:
            mount_auth_screen()

    page.on_resize = on_resize
    mount_auth_screen()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "0"))
    if port:
        ft.run(main, host="0.0.0.0", port=port, view=ft.AppView.WEB_BROWSER)
    else:
        ft.run(main)
