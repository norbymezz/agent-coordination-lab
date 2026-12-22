"""Tkinter interface for exercising the local interaction HTTP API."""

from __future__ import annotations

import json
import tkinter as tk
from tkinter import messagebox, ttk
from datetime import datetime
from interaction_testbench.client import InteractionApiClient


def _pretty(value) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def _same_value(left, right) -> bool:
    return left == right


def _parameter_source(
    name: str,
    value,
    interpretation: dict | None,
    resolution_context: dict | None,
) -> str:
    explicit = (interpretation or {}).get("parameters", {})
    if name in explicit and _same_value(explicit[name], value):
        return "Expresado por el usuario"

    context = resolution_context or {}
    for item in context.get("resolved_information", []):
        if _same_value(item.get("value"), value):
            reference = item.get("resource_reference")
            if reference:
                return f"Resolución automática ({reference.get('resource_type', 'recurso')})"
            return "Resuelto; origen no determinado"

    if isinstance(value, dict) and "$ref" in value:
        return "Resultado de otra operación"

    return "Origen no determinado"


class InteractionTestbench:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Agent Coordination — Interaction Testbench")
        self.root.geometry("1120x850")
        self.root.minsize(900, 650)

        self.client: InteractionApiClient | None = None
        self.session_id: str | None = None
        self.request_id: str | None = None
        self.approved_request_id: str | None = None
        self.request_data: dict | None = None
        self.consents: list[dict] = []
        self.consent_history: list[dict] = []

        self.base_url_var = tk.StringVar(value="http://127.0.0.1:8780")
        self.token_var = tk.StringVar()
        self.connection_var = tk.StringVar(value="Desconectado")
        self.session_var = tk.StringVar(value="Sesión: —")
        self.request_var = tk.StringVar(value="Solicitud: —")
        self.status_var = tk.StringVar(value="Estado: —")
        self.operation_var = tk.StringVar(value="Operación: —")
        self.question_var = tk.StringVar(value="")
        self.last_refresh_var = tk.StringVar(
            value="Estado todavía no consultado."
        )

        self._build_ui()
        self._set_action_states()

    def _build_ui(self) -> None:
        container = ttk.Frame(self.root)
        container.pack(fill="both", expand=True)

        canvas = tk.Canvas(container, highlightthickness=0)
        scrollbar = ttk.Scrollbar(
            container,
            orient="vertical",
            command=canvas.yview,
        )
        canvas.configure(yscrollcommand=scrollbar.set)

        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        outer = ttk.Frame(canvas, padding=10)
        content_window = canvas.create_window(
            (0, 0),
            window=outer,
            anchor="nw",
        )

        outer.bind(
            "<Configure>",
            lambda event: canvas.configure(
                scrollregion=canvas.bbox("all")
            ),
        )
        canvas.bind(
            "<Configure>",
            lambda event: canvas.itemconfigure(
                content_window,
                width=event.width,
            ),
        )

        connection = ttk.LabelFrame(outer, text="Conexión HTTP", padding=8)
        connection.pack(fill="x")

        ttk.Label(connection, text="URL").grid(row=0, column=0, sticky="w")
        ttk.Entry(connection, textvariable=self.base_url_var, width=38).grid(
            row=0, column=1, sticky="ew", padx=(5, 12)
        )
        ttk.Label(connection, text="Token Bearer").grid(row=0, column=2, sticky="w")
        ttk.Entry(connection, textvariable=self.token_var, show="•", width=38).grid(
            row=0, column=3, sticky="ew", padx=5
        )
        ttk.Button(connection, text="Conectar / nueva sesión", command=self.connect).grid(
            row=0, column=4, padx=(8, 0)
        )
        ttk.Label(connection, textvariable=self.connection_var).grid(
            row=1, column=0, columnspan=5, sticky="w", pady=(6, 0)
        )
        connection.columnconfigure(1, weight=1)
        connection.columnconfigure(3, weight=1)

        request_frame = ttk.LabelFrame(outer, text="Nueva solicitud", padding=8)
        request_frame.pack(fill="x", pady=(8, 0))
        self.request_input = tk.Text(request_frame, height=3, wrap="word")
        self.request_input.pack(side="left", fill="x", expand=True)
        ttk.Button(request_frame, text="Enviar solicitud", command=self.submit).pack(
            side="left", padx=(8, 0), fill="y"
        )

        summary = ttk.LabelFrame(outer, text="Interacción actual", padding=8)
        summary.pack(fill="x", pady=(8, 0))
        for variable in (
            self.session_var,
            self.request_var,
            self.status_var,
            self.operation_var,
        ):
            ttk.Label(summary, textvariable=variable).pack(anchor="w")
        ttk.Label(summary, textvariable=self.question_var, foreground="#8a4b08").pack(
            anchor="w", pady=(3, 0)
        )

        middle = ttk.Panedwindow(outer, orient="horizontal")
        middle.pack(fill="both", expand=True, pady=(8, 0))

        left = ttk.Frame(middle, padding=(0, 0, 5, 0))
        right = ttk.Frame(middle, padding=(5, 0, 0, 0))
        middle.add(left, weight=3)
        middle.add(right, weight=2)

        params_frame = ttk.LabelFrame(left, text="Parámetros del plan y procedencia", padding=6)
        params_frame.pack(fill="both", expand=True)
        columns = ("operation", "parameter", "value", "source")
        self.parameters = ttk.Treeview(
            params_frame, columns=columns, show="headings", height=8
        )
        for key, heading, width in (
            ("operation", "Operación", 175),
            ("parameter", "Parámetro", 105),
            ("value", "Valor", 260),
            ("source", "Procedencia", 190),
        ):
            self.parameters.heading(key, text=heading)
            self.parameters.column(key, width=width, anchor="w")
        self.parameters.pack(fill="both", expand=True)

        plan_frame = ttk.LabelFrame(left, text="Plan", padding=6)
        plan_frame.pack(fill="both", expand=True, pady=(8, 0))
        self.plan_text = self._text_area(plan_frame, height=9)

        evidence_frame = ttk.LabelFrame(
            right,
            text="Interpretación, resolución y ejecución",
            padding=6,
        )
        evidence_frame.pack(fill="both", expand=True)

        ttk.Button(
            evidence_frame,
            text="Copiar JSON",
            command=self.copy_evidence,
        ).pack(anchor="e", pady=(0, 5))

        self.evidence_text = self._text_area(evidence_frame, height=13)

        consent_frame = ttk.LabelFrame(
            right,
            text="Consentimientos",
            padding=6,
        )
        consent_frame.pack(fill="both", expand=True, pady=(8, 0))

        ttk.Label(consent_frame, text="Pendientes").pack(anchor="w")

        self.consent_list = tk.Listbox(
            consent_frame,
            height=4,
            exportselection=False,
        )
        self.consent_list.pack(fill="both", expand=True)

        consent_buttons = ttk.Frame(consent_frame)
        consent_buttons.pack(fill="x", pady=(5, 8))

        ttk.Button(
            consent_buttons,
            text="Autorizar",
            command=lambda: self.answer_consent("approved"),
        ).pack(side="left")

        ttk.Button(
            consent_buttons,
            text="Denegar",
            command=lambda: self.answer_consent("denied"),
        ).pack(side="left", padx=(6, 0))

        ttk.Separator(consent_frame).pack(fill="x", pady=5)

        ttk.Label(consent_frame, text="Historial").pack(anchor="w")

        self.consent_history_list = tk.Listbox(
            consent_frame,
            height=6,
            exportselection=False,
        )
        self.consent_history_list.pack(fill="both", expand=True)

        response_frame = ttk.LabelFrame(outer, text="Respuesta a parámetros", padding=8)
        response_frame.pack(fill="x", pady=(8, 0))
        self.response_input = tk.Text(response_frame, height=2, wrap="word")
        self.response_input.pack(side="left", fill="x", expand=True)
        ttk.Button(response_frame, text="Enviar respuesta", command=self.respond).pack(
            side="left", padx=(8, 0), fill="y"
        )

        actions = ttk.LabelFrame(outer, text="Acciones explícitas", padding=8)
        actions.pack(fill="x", pady=(8, 0))
        ttk.Label(
            actions,
            textvariable=self.last_refresh_var,
        ).pack(anchor="w")

        ttk.Label(
            actions,
            text=(
                "Actualice durante una ejecución o después de responder "
                "un consentimiento. No hay actualización automática."
            ),
        ).pack(anchor="w", pady=(0, 5))
        self.approve_button = ttk.Button(actions, text="Aprobar plan", command=self.approve)
        self.reject_button = ttk.Button(actions, text="Rechazar plan", command=self.reject)
        self.execute_button = ttk.Button(actions, text="Ejecutar plan aprobado", command=self.execute)
        self.cancel_button = ttk.Button(actions, text="Cancelar ejecución", command=self.cancel)
        self.refresh_button = ttk.Button(actions, text="Actualizar estado", command=self.refresh)
        for button in (
            self.approve_button,
            self.reject_button,
            self.execute_button,
            self.cancel_button,
            self.refresh_button,
        ):
            button.pack(side="left", padx=(0, 6))

        log_frame = ttk.LabelFrame(outer, text="Registro HTTP", padding=6)
        log_frame.pack(fill="both", expand=True, pady=(8, 0))
        self.log_text = self._text_area(log_frame, height=6)

    @staticmethod
    def _text_area(parent, *, height: int) -> tk.Text:
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        widget = tk.Text(frame, height=height, wrap="word", state="disabled")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=widget.yview)
        widget.configure(yscrollcommand=scroll.set)
        widget.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        return widget

    @staticmethod
    def _replace_text(widget: tk.Text, value: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", value)
        widget.configure(state="disabled")

    def copy_evidence(self) -> None:
        content = self.evidence_text.get("1.0", "end-1c")
        self.root.clipboard_clear()
        self.root.clipboard_append(content)
        self._log("Evidencia JSON copiada al portapapeles.")

    def _log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", message.rstrip() + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _call(self, label: str, callback):
        try:
            result, elapsed_ms = callback()
            self._log(f"{label}: OK ({elapsed_ms:.1f} ms)")
            return result
        except Exception as error:
            self._log(f"{label}: ERROR — {error}")
            messagebox.showerror("Error de interacción", str(error), parent=self.root)
            return None

    def connect(self) -> None:
        try:
            client = InteractionApiClient(
                self.base_url_var.get(),
                self.token_var.get(),
            )
        except Exception as error:
            messagebox.showerror("Configuración inválida", str(error), parent=self.root)
            return

        self.client = client
        health = self._call("GET /health", client.health)
        if health is None:
            self.client = None
            return
        if health.get("status") != "ok":
            self.client = None
            messagebox.showerror("Servidor no disponible", "Respuesta inesperada de /health.")
            return

        session = self._call("POST /v1/sessions", client.create_session)
        if session is None:
            self.client = None
            return

        self.session_id = session["session_id"]
        self.request_id = None
        self.request_data = None
        self.approved_request_id = None
        self.session_var.set(f"Sesión: {self.session_id}")
        self.request_var.set("Solicitud: —")
        self.connection_var.set("Conectado")
        self._clear_interaction()
        self._set_action_states()

    def _clear_interaction(self) -> None:
        self.status_var.set("Estado: —")
        self.operation_var.set("Operación: —")
        self.question_var.set("")
        for item in self.parameters.get_children():
            self.parameters.delete(item)
        self._replace_text(self.plan_text, "")
        self._replace_text(self.evidence_text, "")
        self.consent_list.delete(0, "end")
        self.consent_history_list.delete(0, "end")
        self.consents = []
        self.consent_history = []
        self.last_refresh_var.set("Estado todavía no consultado.")

    def submit(self) -> None:
        if not self.client or not self.session_id:
            messagebox.showwarning(
                "Sin conexión",
                "Conecte primero con el servidor.",
                parent=self.root,
            )
            return

        text = self.request_input.get("1.0", "end").strip()
        if not text:
            messagebox.showwarning(
                "Solicitud vacía",
                "Ingrese el texto de la solicitud.",
                parent=self.root,
            )
            return
        result = self._call(
            "POST solicitud",
            lambda: self.client.submit_request(self.session_id, text),
        )
        if result is None:
            return
        self.request_input.delete("1.0", "end")
        self.request_id = result["request_id"]
        self.approved_request_id = None
        self._show_request(result)
        self._refresh_consents()

    def respond(self) -> None:
        if not self._ready():
            return
        text = self.response_input.get("1.0", "end").strip()
        if not text:
            return
        result = self._call(
            "POST respuesta",
            lambda: self.client.respond(self.session_id, self.request_id, text),
        )
        if result is not None:
            self.response_input.delete("1.0", "end")
            self.approved_request_id = None
            self._show_request(result)
            self._refresh_consents()

    def approve(self) -> None:
        if not self._ready():
            return
        result = self._call(
            "POST aprobación",
            lambda: self.client.approve(self.session_id, self.request_id),
        )
        if result is not None:
            self.approved_request_id = self.request_id
            self._log(
                "Plan aprobado: "
                f"revision={result.get('approved_revision')} "
                f"digest={result.get('digest')}"
            )
            self.refresh()

    def reject(self) -> None:
        if not self._ready():
            return
        if not messagebox.askyesno("Rechazar plan", "¿Rechazar el plan pendiente?"):
            return
        result = self._call(
            "POST rechazo",
            lambda: self.client.reject(self.session_id, self.request_id),
        )
        if result is not None:
            self.approved_request_id = None
            self._show_request(result)

    def execute(self) -> None:
        if not self._ready():
            return
        if self.approved_request_id != self.request_id:
            messagebox.showwarning(
                "Aprobación requerida",
                "Primero debe aprobarse explícitamente el plan vigente.",
            )
            return
        result = self._call(
            "POST ejecución",
            lambda: self.client.start_execution(self.session_id, self.request_id),
        )
        if result is not None:
            self._log(f"Ejecución aceptada: {result}")
            self.refresh()

    def cancel(self) -> None:
        if not self._ready():
            return
        if not messagebox.askyesno("Cancelar ejecución", "¿Solicitar la cancelación de la ejecución activa?"):
            return
        result = self._call(
            "POST cancelación",
            lambda: self.client.cancel_execution(self.session_id, self.request_id),
        )
        if result is not None:
            self._log(f"Cancelación: {result}")
            self.refresh()

    def refresh(self) -> None:
        if not self._ready():
            return
        result = self._call(
            "GET solicitud",
            lambda: self.client.get_request(self.session_id, self.request_id),
        )
        if result is None:
            return
        self.last_refresh_var.set(
            "Última consulta de estado: "
            + datetime.now().astimezone().strftime("%H:%M:%S")
        )
        if result.get("run_id"):
            execution = self._call(
                "GET ejecución",
                lambda: self.client.get_execution(self.session_id, self.request_id),
            )
            if execution is not None:
                result = execution
        self._show_request(result)
        self._refresh_consents()

    def _refresh_consents(self) -> None:
        if not self.client or not self.session_id:
            return

        result = self._call(
            "GET consentimientos",
            lambda: self.client.get_consents(self.session_id),
        )
        if result is None:
            return

        self.consents = result.get("consents", [])
        self.consent_history = result.get("history", [])

        self.consent_list.delete(0, "end")
        for item in self.consents:
            self.consent_list.insert(
                "end",
                f"{item.get('operation_id')} — "
                f"{item.get('requirement_description')}",
            )

        self.consent_history_list.delete(0, "end")
        for item in self.consent_history:
            created = item.get("created_at") or "fecha desconocida"
            resolved = item.get("resolved_at") or "—"

            self.consent_history_list.insert(
                "end",
                f"{item.get('operation_id')} — "
                f"{item.get('status')} | "
                f"creado: {created} | resuelto: {resolved}",
            )

    def answer_consent(self, decision: str) -> None:
        if not self._ready():
            return
        selection = self.consent_list.curselection()
        if not selection:
            messagebox.showinfo("Consentimiento", "Seleccione un consentimiento pendiente.")
            return
        prompt = self.consents[selection[0]]
        label = "autorizar" if decision == "approved" else "denegar"
        if not messagebox.askyesno(
            "Confirmar consentimiento",
            f"¿Confirma {label} este efecto?\n\n"
            f"{prompt.get('requirement_description')}\n"
            + "\n".join(
                f"• {effect.get('description')} [{effect.get('scope')}]"
                for effect in prompt.get("effects", [])
            ),
        ):
            return
        result = self._call(
            f"POST consentimiento {decision}",
            lambda: self.client.respond_consent(
                self.session_id,
                prompt["consent_request_id"],
                decision,
            ),
        )
        if result is not None:
            self._log(f"Respuesta de consentimiento: {result}")
            self.refresh()

    def _show_request(self, data: dict) -> None:
        self.request_data = data
        self.request_id = data.get("request_id", self.request_id)
        self.request_var.set(f"Solicitud: {self.request_id or '—'}")
        self.status_var.set(
            f"Estado: {data.get('status', '—')} "
            f"| error: {data.get('error_code') or '—'}"
        )
        interpretation = data.get("interpretation") or {}
        self.operation_var.set(
            f"Operación reconocida: {interpretation.get('operation_id') or 'no reconocida'}"
        )
        self.question_var.set(f"Pregunta pendiente: {data.get('question') or '—'}")

        for item in self.parameters.get_children():
            self.parameters.delete(item)
        context = data.get("resolution_context") or {}
        for operation in (data.get("plan") or {}).get("operations", []):
            for name, value in operation.get("parameters", {}).items():
                source = _parameter_source(
                    name, value, interpretation, context
                )
                self.parameters.insert(
                    "",
                    "end",
                    values=(
                        operation.get("operation"),
                        name,
                        _pretty(value) if isinstance(value, (dict, list)) else str(value),
                        source,
                    ),
                )

        self._replace_text(
            self.plan_text,
            _pretty({
                "plan": data.get("plan"),
                "plan_description": data.get("plan_description"),
            }),
        )
        self._replace_text(
            self.evidence_text,
            _pretty({
                "interpretation": data.get("interpretation"),
                "resolution_context": data.get("resolution_context"),
                "execution": data.get("execution"),
                "responses": data.get("responses", []),
            }),
        )
        self._set_action_states()

    def _set_action_states(self) -> None:
        status = (self.request_data or {}).get("status")
        has_request = bool(self.request_id and self.session_id and self.client)
        self.approve_button.configure(
            state="normal" if has_request and status == "awaiting_approval" else "disabled"
        )
        self.reject_button.configure(
            state="normal" if has_request and status == "awaiting_approval" else "disabled"
        )
        self.execute_button.configure(
            state=(
                "normal"
                if has_request
                and status == "awaiting_approval"
                and self.approved_request_id == self.request_id
                else "disabled"
            )
        )
        self.cancel_button.configure(
            state="normal" if has_request and status == "executing" else "disabled"
        )
        self.refresh_button.configure(state="normal" if has_request else "disabled")

    def _ready(self) -> bool:
        if not self.client or not self.session_id:
            messagebox.showwarning("Sin conexión", "Conecte primero con el servidor.")
            return False
        if not self.request_id:
            messagebox.showwarning("Sin solicitud", "Envíe primero una solicitud.")
            return False
        return True


def main() -> None:
    root = tk.Tk()
    InteractionTestbench(root)
    root.mainloop()


if __name__ == "__main__":
    main()
