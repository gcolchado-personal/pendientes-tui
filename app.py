from __future__ import annotations

import csv
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical
from textual.reactive import reactive
from textual.screen import ModalScreen
from textual.validation import Function
from textual.widgets import (
    Button,
    DataTable,
    Footer,
    Header,
    Input,
    Label,
    OptionList,
    Select,
    Static,
)
from textual.widgets.option_list import Option


DB_PATH = Path("pendientes.db")
CSV_PATH = Path("pendientes.csv")

ESTADOS = ("pendiente", "en progreso", "terminado")
SORT_FIELDS = {
    "id": "id",
    "tipo": "tipo",
    "estado": "estado",
    "fecha_vencimiento": "fecha_vencimiento",
}


@dataclass(frozen=True)
class Pendiente:
    id: int
    descripcion: str
    tipo: str
    fecha_creacion: str
    estado: str
    fecha_modificacion: str
    fecha_vencimiento: str | None


class PendienteStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.connection = sqlite3.connect(db_path)
        self.connection.row_factory = sqlite3.Row
        self.setup()

    def setup(self) -> None:
        self.connection.execute(
            """
            CREATE TABLE IF NOT EXISTS pendientes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                descripcion TEXT NOT NULL,
                tipo TEXT NOT NULL,
                fecha_creacion TEXT NOT NULL,
                estado TEXT NOT NULL CHECK (estado IN ('pendiente', 'en progreso', 'terminado')),
                fecha_modificacion TEXT NOT NULL,
                fecha_vencimiento TEXT
            )
            """
        )
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    def create(
        self,
        descripcion: str,
        tipo: str,
        estado: str = "pendiente",
        fecha_vencimiento: str | None = None,
    ) -> None:
        now = timestamp()
        self.connection.execute(
            """
            INSERT INTO pendientes (
                descripcion, tipo, fecha_creacion, estado, fecha_modificacion, fecha_vencimiento
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (descripcion, tipo, now, estado, now, empty_to_none(fecha_vencimiento)),
        )
        self.connection.commit()

    def update(
        self,
        pendiente_id: int,
        descripcion: str,
        tipo: str,
        estado: str,
        fecha_vencimiento: str | None,
    ) -> None:
        self.connection.execute(
            """
            UPDATE pendientes
            SET descripcion = ?,
                tipo = ?,
                estado = ?,
                fecha_vencimiento = ?,
                fecha_modificacion = ?
            WHERE id = ?
            """,
            (
                descripcion,
                tipo,
                estado,
                empty_to_none(fecha_vencimiento),
                timestamp(),
                pendiente_id,
            ),
        )
        self.connection.commit()

    def delete(self, pendiente_id: int) -> None:
        self.connection.execute("DELETE FROM pendientes WHERE id = ?", (pendiente_id,))
        self.connection.commit()

    def get(self, pendiente_id: int) -> Pendiente | None:
        row = self.connection.execute(
            "SELECT * FROM pendientes WHERE id = ?", (pendiente_id,)
        ).fetchone()
        return row_to_pendiente(row) if row else None

    def list(
        self,
        search: str = "",
        tipo: str = "",
        estado: str = "",
        sort_by: str = "id",
        direction: Literal["ASC", "DESC"] = "ASC",
    ) -> list[Pendiente]:
        where: list[str] = []
        params: list[str] = []

        if search:
            where.append("LOWER(descripcion) LIKE ?")
            params.append(f"%{search.lower()}%")
        if tipo:
            where.append("LOWER(tipo) = ?")
            params.append(tipo.lower())
        if estado:
            where.append("estado = ?")
            params.append(estado)

        where_sql = f"WHERE {' AND '.join(where)}" if where else ""
        order_field = SORT_FIELDS.get(sort_by, "id")
        order_direction = "DESC" if direction == "DESC" else "ASC"
        rows = self.connection.execute(
            f"""
            SELECT *
            FROM pendientes
            {where_sql}
            ORDER BY
                CASE WHEN {order_field} IS NULL THEN 1 ELSE 0 END,
                {order_field} COLLATE NOCASE {order_direction}
            """,
            params,
        ).fetchall()
        return [row_to_pendiente(row) for row in rows]

    def tipos(self) -> list[str]:
        rows = self.connection.execute(
            "SELECT DISTINCT tipo FROM pendientes ORDER BY tipo COLLATE NOCASE"
        ).fetchall()
        return [row["tipo"] for row in rows]

    def summary(self) -> dict[str, int]:
        total = self.connection.execute("SELECT COUNT(*) AS count FROM pendientes").fetchone()[
            "count"
        ]
        by_status = {estado: 0 for estado in ESTADOS}
        rows = self.connection.execute(
            "SELECT estado, COUNT(*) AS count FROM pendientes GROUP BY estado"
        ).fetchall()
        for row in rows:
            by_status[row["estado"]] = row["count"]
        vencidos = self.connection.execute(
            """
            SELECT COUNT(*) AS count
            FROM pendientes
            WHERE fecha_vencimiento IS NOT NULL
              AND fecha_vencimiento < ?
              AND estado != 'terminado'
            """,
            (date.today().isoformat(),),
        ).fetchone()["count"]
        return {"total": total, "vencidos": vencidos, **by_status}

    def export_csv(self, csv_path: Path) -> int:
        rows = self.list(sort_by="id")
        with csv_path.open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.writer(file, delimiter=";")
            writer.writerow(
                [
                    "id",
                    "descripcion",
                    "tipo",
                    "fecha_creacion",
                    "estado",
                    "fecha_modificacion",
                    "fecha_vencimiento",
                ]
            )
            for pendiente in rows:
                writer.writerow(
                    [
                        pendiente.id,
                        pendiente.descripcion,
                        pendiente.tipo,
                        pendiente.fecha_creacion,
                        pendiente.estado,
                        pendiente.fecha_modificacion,
                        pendiente.fecha_vencimiento or "",
                    ]
                )
        return len(rows)


class PendienteForm(ModalScreen[dict[str, str] | None]):
    CSS = """
    PendienteForm {
        align: center middle;
    }

    #form {
        width: 70;
        max-width: 90%;
        height: auto;
        border: heavy $primary;
        background: $surface;
        padding: 1 2;
    }

    #form-title {
        text-style: bold;
        margin-bottom: 1;
    }

    .form-row {
        margin-bottom: 1;
    }

    #form-actions {
        height: auto;
        align-horizontal: right;
    }
    """

    def __init__(self, title: str, pendiente: Pendiente | None = None) -> None:
        super().__init__()
        self.title_text = title
        self.pendiente = pendiente

    def compose(self) -> ComposeResult:
        yield Container(
            Label(self.title_text, id="form-title"),
            Label("Descripcion"),
            Input(
                value=self.pendiente.descripcion if self.pendiente else "",
                id="descripcion",
                validators=[Function(bool, "La descripcion es obligatoria")],
            ),
            Label("Tipo"),
            Input(
                value=self.pendiente.tipo if self.pendiente else "",
                id="tipo",
                validators=[Function(bool, "El tipo es obligatorio")],
            ),
            Label("Estado"),
            Select(
                [(estado, estado) for estado in ESTADOS],
                value=self.pendiente.estado if self.pendiente else "pendiente",
                allow_blank=False,
                id="estado",
            ),
            Label("Fecha de vencimiento (YYYY-MM-DD, opcional)"),
            Input(
                value=self.pendiente.fecha_vencimiento or "" if self.pendiente else "",
                placeholder="2026-05-16",
                id="fecha_vencimiento",
            ),
            Horizontal(
                Button("Cancelar", variant="default", id="cancel"),
                Button("Guardar", variant="primary", id="save"),
                id="form-actions",
            ),
            id="form",
        )

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#save")
    def save(self) -> None:
        descripcion = self.query_one("#descripcion", Input).value.strip()
        tipo = self.query_one("#tipo", Input).value.strip()
        estado = str(self.query_one("#estado", Select).value)
        fecha_vencimiento = self.query_one("#fecha_vencimiento", Input).value.strip()

        if not descripcion or not tipo:
            self.notify("Descripcion y tipo son obligatorios", severity="error")
            return
        if fecha_vencimiento and not valid_date(fecha_vencimiento):
            self.notify("Usa fecha de vencimiento con formato YYYY-MM-DD", severity="error")
            return

        self.dismiss(
            {
                "descripcion": descripcion,
                "tipo": tipo,
                "estado": estado,
                "fecha_vencimiento": fecha_vencimiento,
            }
        )


class ConfirmDelete(ModalScreen[bool]):
    CSS = """
    ConfirmDelete {
        align: center middle;
    }

    #dialog {
        width: 58;
        max-width: 90%;
        height: auto;
        border: heavy $error;
        background: $surface;
        padding: 1 2;
    }

    #dialog-actions {
        height: auto;
        align-horizontal: right;
        margin-top: 1;
    }
    """

    def __init__(self, pendiente: Pendiente) -> None:
        super().__init__()
        self.pendiente = pendiente

    def compose(self) -> ComposeResult:
        yield Container(
            Label(f"Eliminar pendiente #{self.pendiente.id}?"),
            Static(self.pendiente.descripcion, classes="muted"),
            Horizontal(
                Button("Cancelar", id="cancel"),
                Button("Eliminar", variant="error", id="delete"),
                id="dialog-actions",
            ),
            id="dialog",
        )

    @on(Button.Pressed, "#cancel")
    def cancel(self) -> None:
        self.dismiss(False)

    @on(Button.Pressed, "#delete")
    def delete(self) -> None:
        self.dismiss(True)


class Dashboard(Static):
    def update_summary(self, summary: dict[str, int]) -> None:
        self.update(
            "\n".join(
                [
                    f"Total: {summary['total']}",
                    f"Pendientes: {summary['pendiente']}",
                    f"En progreso: {summary['en progreso']}",
                    f"Terminados: {summary['terminado']}",
                    f"Vencidos: {summary['vencidos']}",
                ]
            )
        )


class PendientesApp(App[None]):
    CSS = """
    Screen {
        layout: vertical;
    }

    #body {
        height: 1fr;
    }

    #sidebar {
        width: 30;
        min-width: 28;
        border-right: solid $primary;
        padding: 1;
    }

    #content {
        width: 1fr;
        padding: 1;
    }

    #dashboard {
        height: auto;
        border: round $accent;
        padding: 1;
        margin-bottom: 1;
    }

    #filters {
        height: auto;
        margin-bottom: 1;
    }

    #filters Input {
        width: 1fr;
    }

    #filters Select {
        width: 24;
    }

    #actions {
        height: auto;
        margin-top: 1;
    }

    OptionList {
        height: 12;
        margin-bottom: 1;
    }

    DataTable {
        height: 1fr;
    }

    .sidebar-title {
        text-style: bold;
        margin-bottom: 1;
    }
    """

    BINDINGS = [
        Binding("n", "new", "Nuevo"),
        Binding("e", "edit", "Editar"),
        Binding("delete", "delete", "Eliminar"),
        Binding("r", "refresh", "Actualizar"),
        Binding("x", "export_csv", "CSV"),
        Binding("q", "quit", "Salir"),
    ]

    search = reactive("")
    filter_tipo = reactive("")
    filter_estado = reactive("")
    sort_by = reactive("id")
    sort_direction = reactive("ASC")

    def __init__(self) -> None:
        super().__init__()
        self.store = PendienteStore(DB_PATH)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield Horizontal(
            Vertical(
                Label("Dashboard", classes="sidebar-title"),
                Dashboard(id="dashboard"),
                Label("Ordenar por", classes="sidebar-title"),
                OptionList(
                    Option("ID", id="sort-id"),
                    Option("Tipo", id="sort-tipo"),
                    Option("Estado", id="sort-estado"),
                    Option("Fecha vencimiento", id="sort-fecha_vencimiento"),
                    id="sort-options",
                ),
                Label("Direccion", classes="sidebar-title"),
                Select(
                    [("Ascendente", "ASC"), ("Descendente", "DESC")],
                    value="ASC",
                    allow_blank=False,
                    id="direction",
                ),
                Button("Exportar CSV", variant="success", id="export"),
                id="sidebar",
            ),
            Vertical(
                Horizontal(
                    Input(placeholder="Buscar por descripcion", id="search"),
                    Select([("Todos los tipos", "")], value="", id="tipo-filter"),
                    Select(
                        [("Todos los estados", ""), *[(estado.title(), estado) for estado in ESTADOS]],
                        value="",
                        id="estado-filter",
                    ),
                    id="filters",
                ),
                DataTable(id="table", cursor_type="row"),
                Horizontal(
                    Button("Crear", variant="primary", id="new"),
                    Button("Modificar", id="edit"),
                    Button("Eliminar", variant="error", id="delete"),
                    id="actions",
                ),
                id="content",
            ),
            id="body",
        )
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#table", DataTable)
        table.add_columns(
            "ID",
            "Descripcion",
            "Tipo",
            "Creacion",
            "Estado",
            "Modificacion",
            "Vencimiento",
        )
        self.query_one("#sort-options", OptionList).highlighted = 0
        self.refresh_all()

    def on_unmount(self) -> None:
        self.store.close()

    @on(Input.Changed, "#search")
    def search_changed(self, event: Input.Changed) -> None:
        self.search = event.value.strip()
        self.refresh_table()

    @on(Select.Changed, "#tipo-filter")
    def tipo_changed(self, event: Select.Changed) -> None:
        self.filter_tipo = "" if event.value == Select.BLANK else str(event.value)
        self.refresh_table()

    @on(Select.Changed, "#estado-filter")
    def estado_changed(self, event: Select.Changed) -> None:
        self.filter_estado = "" if event.value == Select.BLANK else str(event.value)
        self.refresh_table()

    @on(Select.Changed, "#direction")
    def direction_changed(self, event: Select.Changed) -> None:
        self.sort_direction = "DESC" if event.value == "DESC" else "ASC"
        self.refresh_table()

    @on(OptionList.OptionSelected, "#sort-options")
    def sort_selected(self, event: OptionList.OptionSelected) -> None:
        option_id = str(event.option.id).replace("sort-", "")
        self.sort_by = option_id
        self.refresh_table()

    @on(Button.Pressed, "#new")
    def button_new(self) -> None:
        self.action_new()

    @on(Button.Pressed, "#edit")
    def button_edit(self) -> None:
        self.action_edit()

    @on(Button.Pressed, "#delete")
    def button_delete(self) -> None:
        self.action_delete()

    @on(Button.Pressed, "#export")
    def button_export(self) -> None:
        self.action_export_csv()

    def action_refresh(self) -> None:
        self.refresh_all()
        self.notify("Datos actualizados")

    def action_new(self) -> None:
        def handle(result: dict[str, str] | None) -> None:
            if result is None:
                return
            self.store.create(**result)
            self.refresh_all()
            self.notify("Pendiente creado")

        self.push_screen(PendienteForm("Crear pendiente"), handle)

    def action_edit(self) -> None:
        pendiente = self.selected_pendiente()
        if pendiente is None:
            self.notify("Selecciona un pendiente para modificar", severity="warning")
            return

        def handle(result: dict[str, str] | None) -> None:
            if result is None:
                return
            self.store.update(pendiente.id, **result)
            self.refresh_all()
            self.notify("Pendiente modificado")

        self.push_screen(PendienteForm(f"Modificar pendiente #{pendiente.id}", pendiente), handle)

    def action_delete(self) -> None:
        pendiente = self.selected_pendiente()
        if pendiente is None:
            self.notify("Selecciona un pendiente para eliminar", severity="warning")
            return

        def handle(confirmed: bool) -> None:
            if confirmed:
                self.store.delete(pendiente.id)
                self.refresh_all()
                self.notify("Pendiente eliminado")

        self.push_screen(ConfirmDelete(pendiente), handle)

    def action_export_csv(self) -> None:
        count = self.store.export_csv(CSV_PATH)
        self.notify(f"{count} pendientes exportados a {CSV_PATH}")

    def selected_pendiente(self) -> Pendiente | None:
        table = self.query_one("#table", DataTable)
        if table.cursor_row < 0 or table.cursor_row >= table.row_count:
            return None
        row_key = table.get_row_at(table.cursor_row)[0]
        try:
            return self.store.get(int(row_key))
        except (TypeError, ValueError):
            return None

    def refresh_all(self) -> None:
        self.refresh_tipo_filter()
        self.refresh_dashboard()
        self.refresh_table()

    def refresh_dashboard(self) -> None:
        self.query_one(Dashboard).update_summary(self.store.summary())

    def refresh_tipo_filter(self) -> None:
        select = self.query_one("#tipo-filter", Select)
        options = [("Todos los tipos", ""), *[(tipo, tipo) for tipo in self.store.tipos()]]
        current = self.filter_tipo if self.filter_tipo in {value for _, value in options} else ""
        select.set_options(options)
        select.value = current
        self.filter_tipo = current

    def refresh_table(self) -> None:
        table = self.query_one("#table", DataTable)
        rows = self.store.list(
            search=self.search,
            tipo=self.filter_tipo,
            estado=self.filter_estado,
            sort_by=self.sort_by,
            direction=self.sort_direction,
        )
        table.clear()
        for pendiente in rows:
            table.add_row(
                str(pendiente.id),
                pendiente.descripcion,
                pendiente.tipo,
                pendiente.fecha_creacion,
                pendiente.estado,
                pendiente.fecha_modificacion,
                pendiente.fecha_vencimiento or "",
                key=str(pendiente.id),
            )


def row_to_pendiente(row: sqlite3.Row) -> Pendiente:
    return Pendiente(
        id=row["id"],
        descripcion=row["descripcion"],
        tipo=row["tipo"],
        fecha_creacion=row["fecha_creacion"],
        estado=row["estado"],
        fecha_modificacion=row["fecha_modificacion"],
        fecha_vencimiento=row["fecha_vencimiento"],
    )


def timestamp() -> str:
    return datetime.now().replace(microsecond=0).isoformat(sep=" ")


def empty_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def valid_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


if __name__ == "__main__":
    PendientesApp().run()
