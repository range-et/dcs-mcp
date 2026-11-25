# SPDX-License-Identifier: GPL-3.0-or-later
"""Small Tk desktop companion. Network/model work stays off the Tk event loop."""

from __future__ import annotations

import sqlite3
import threading
import tkinter as tk
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from tkinter import messagebox, scrolledtext, ttk

from dcsctl.adapters.app_icon import prepare_taskbar, set_window_icon
from dcsctl.adapters.chat_backend import NativeMailbox, respond
from dcsctl.adapters.chat_store import ChatStore
from dcsctl.core.chat import ChatSettings


class ChatWindow:
    def __init__(self, store: ChatStore, dcs_dir: Path | None) -> None:
        self.store = store
        if dcs_dir is not None:
            store.save_settings(store.settings().model_copy(update={"dcs_dir": str(dcs_dir)}))
        prepare_taskbar()
        self.root = tk.Tk()
        self.icon = set_window_icon(self.root)
        self.root.title("Joker 2")
        self.root.geometry("760x540")
        self.root.minsize(540, 350)
        self.api_key = ""
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.stop = threading.Event()
        self.jobs: list[tuple[Future[str], str, str | None]] = []
        profile = dcs_dir or (Path(store.settings().dcs_dir) if store.settings().dcs_dir else None)
        self.mailbox = NativeMailbox(profile) if profile else None
        self.native_chat: str | None = None
        self.chat_ids: list[str] = []
        self.active = ""
        self._layout()
        self._refresh()
        if self.chat_ids:
            self.active = self.chat_ids[0]
        else:
            self.active = self.store.new_chat()
        self._refresh()
        self._render()
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.bind("<Escape>", lambda _event: self.root.iconify())
        self.root.after(400, self._poll)

    def _layout(self) -> None:
        sidebar = ttk.Frame(self.root, padding=8)
        sidebar.pack(side="left", fill="y")
        ttk.Button(sidebar, text="+ New chat", command=self._new).pack(fill="x")
        self.history = tk.Listbox(sidebar, width=23, exportselection=False)
        self.history.pack(fill="both", expand=True, pady=8)
        self.history.bind("<<ListboxSelect>>", self._select)
        ttk.Button(sidebar, text="Delete chat", command=self._delete).pack(fill="x")
        ttk.Button(sidebar, text="Settings", command=self._settings).pack(fill="x", pady=6)
        main = ttk.Frame(self.root, padding=8)
        main.pack(side="right", fill="both", expand=True)
        ttk.Label(main, text="Joker 2", font=("Segoe UI", 15, "bold")).pack(anchor="w")
        ttk.Label(
            main, text="Chat · type 'commands' to browse aircraft controls", wraplength=450
        ).pack(anchor="w", pady=(2, 8))
        self.transcript = scrolledtext.ScrolledText(
            main, wrap="word", state="disabled", font=("Segoe UI", 10), padx=12, pady=12
        )
        self.status = tk.StringVar(value=self._ready_status())
        bottom = ttk.Frame(main)
        bottom.pack(side="bottom", fill="x")
        self.entry = ttk.Entry(bottom)
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Return>", lambda _event: self._send())
        ttk.Button(bottom, text="Send", command=self._send).pack(side="right", padx=(6, 0))
        ttk.Label(main, textvariable=self.status, wraplength=460).pack(
            side="bottom", fill="x", pady=6
        )
        self.transcript.pack(fill="both", expand=True)

    def _refresh(self) -> None:
        chats = self.store.chats()
        self.chat_ids = [row["id"] for row in chats]
        self.history.delete(0, "end")
        for row in chats:
            self.history.insert("end", row["title"])
        if self.active in self.chat_ids:
            self.history.selection_set(self.chat_ids.index(self.active))

    def _ready_status(self) -> str:
        if self.store.settings().router == "needle":
            if self.store.settings().backend == "openrouter" and self.api_key.strip():
                return "Ready · Needle local commands + OpenRouter fallback."
            return "Ready · Needle local commands; unclear requests ask for clarification."
        if self.store.settings().backend == "openrouter":
            return "Ready · OpenRouter (enter a session API key in Settings)."
        return "Ready · supervised relay; the assistant must monitor pending requests."

    def _render(self) -> None:
        self.transcript.configure(state="normal")
        self.transcript.delete("1.0", "end")
        for message in self.store.messages(self.active):
            self.transcript.insert("end", f"{message['role'].title()}\n{message['text']}\n\n")
        self.transcript.configure(state="disabled")
        self.transcript.see("end")

    def _select(self, _event: tk.Event[tk.Listbox]) -> None:
        selected = self.history.curselection()  # type: ignore[no-untyped-call]
        if selected:
            self.active = self.chat_ids[selected[0]]
            self._render()

    def _new(self) -> None:
        try:
            self.active = self.store.new_chat()
            self._refresh()
            self._render()
        except (ValueError, OSError, sqlite3.Error) as exc:
            self.status.set(str(exc))

    def _delete(self) -> None:
        if any(chat == self.active for _, chat, _ in self.jobs):
            self.status.set("Wait for this chat's pending reply before deleting it.")
            return
        if messagebox.askyesno(
            "Delete history", "Delete this local chat history?", parent=self.root
        ):
            self.store.delete(self.active)
            if self.native_chat == self.active:
                self.native_chat = None
            self.active = ""
            self._refresh()
            if self.chat_ids:
                self.active = self.chat_ids[0]
            else:
                self.active = self.store.new_chat()
            self._refresh()
            self._render()

    def _submit(self, chat: str, text: str, native_id: str | None = None) -> None:
        self.store.append(chat, "user", text)
        future = self.pool.submit(respond, self.store, chat, text, self.stop, self.api_key)
        self.jobs.append((future, chat, native_id))
        self.status.set("Pending · processing local command or chat…")
        self._refresh()
        self._render()

    def _send(self) -> None:
        text = self.entry.get().strip()
        if not text:
            return
        if any(chat == self.active for _, chat, _ in self.jobs) or len(self.jobs) >= 2:
            self.status.set("Wait for the pending reply before sending another message.")
            return
        try:
            self._submit(self.active, text)
            self.entry.delete(0, "end")
            self.entry.focus_set()
        except (ValueError, OSError, sqlite3.Error) as exc:
            self.status.set(str(exc))

    def _poll(self) -> None:
        for job in self.jobs[:]:
            future, chat, native_id = job
            if not future.done():
                continue
            try:
                text = future.result()
            except Exception as exc:  # UI boundary: display worker failure, keep event loop alive.
                text = f"Unavailable: {type(exc).__name__}: {exc}"
            try:
                self.store.append(chat, "assistant", text[:8000])
                if native_id and self.mailbox:
                    self.mailbox.write(native_id, text)
                self.status.set("Reply received." if not text.startswith("Unavailable:") else text)
            except Exception as exc:  # UI boundary: storage failures must not kill polling.
                self.status.set(f"Could not save reply: {exc}")
            self.jobs.remove(job)
            self._render()
        self._poll_native()
        self.root.after(400, self._poll)

    def _poll_native(self) -> None:
        if not self.mailbox or len(self.jobs) >= 2 or any(n for _, _, n in self.jobs):
            return
        try:
            request = self.mailbox.read()
            if request:
                ident, text = request
                if self.native_chat is None:
                    self.native_chat = self.store.new_chat("In-game chat")
                self._submit(self.native_chat, text, ident)
        except (ValueError, OSError, sqlite3.Error) as exc:
            self.status.set(f"Native mailbox unavailable: {exc}")

    def _settings(self) -> None:
        window = tk.Toplevel(self.root)
        window.title("Joker 2 settings")
        window.geometry("510x490")
        form = ttk.Frame(window, padding=16)
        form.pack(fill="both", expand=True)
        settings = self.store.settings()
        backend = tk.StringVar(value=settings.backend)
        ttk.Label(form, text="Chat backend").pack(anchor="w")
        ttk.Combobox(
            form, textvariable=backend, values=("relay", "openrouter"), state="readonly"
        ).pack(fill="x", pady=5)
        router = tk.StringVar(value=settings.router)
        ttk.Label(form, text="Local command routing (cloud chat never executes actions)").pack(
            anchor="w"
        )
        ttk.Combobox(
            form, textvariable=router, values=("relay", "deterministic", "needle"), state="readonly"
        ).pack(fill="x", pady=5)
        allow_gear = tk.BooleanVar(value=settings.allow_gear)
        ttk.Checkbutton(
            form, text="Allow F-15C gear commands (single-player)", variable=allow_gear
        ).pack(anchor="w", pady=5)
        allow_commands = tk.BooleanVar(value=settings.allow_commands)
        ttk.Checkbutton(
            form,
            text="Allow FC3, P-51 and F-14 aircraft commands (single-player)",
            variable=allow_commands,
        ).pack(anchor="w", pady=5)
        fields: list[ttk.Entry] = []
        for label, value in (
            ("OpenRouter model", settings.cloud_model),
            ("API key (memory only; unused by relay)", self.api_key),
            (
                "DCS Saved Games profile (optional)",
                str(self.mailbox.folder.parent.parent) if self.mailbox else "",
            ),
        ):
            ttk.Label(form, text=label).pack(anchor="w")
            entry = ttk.Entry(form, show="*" if "API key" in label else "")
            entry.insert(0, value)
            entry.pack(fill="x", pady=(0, 5))
            fields.append(entry)

        def save() -> None:
            if any(native for _, _, native in self.jobs):
                messagebox.showinfo(
                    "Pending request", "Wait for the in-game reply first.", parent=window
                )
                return
            try:
                updated = ChatSettings.model_validate(
                    {
                        "router": router.get(),
                        "backend": backend.get(),
                        "cloud_model": fields[0].get(),
                        "dcs_dir": fields[2].get().strip(),
                        "allow_gear": allow_gear.get(),
                        "allow_commands": allow_commands.get(),
                    }
                )
                self.store.save_settings(updated)
            except (ValueError, OSError, sqlite3.Error) as exc:
                messagebox.showerror("Cannot save settings", str(exc), parent=window)
                return
            self.api_key = fields[1].get()
            if not updated.dcs_dir:
                self.mailbox = None
            else:
                mailbox = NativeMailbox(Path(updated.dcs_dir))
                # Keep the consumed request ID when changing only backend/model/key.
                if not self.mailbox or self.mailbox.folder.resolve() != mailbox.folder.resolve():
                    self.mailbox = mailbox
            self.status.set(self._ready_status())
            window.destroy()

        ttk.Button(form, text="Save", command=save).pack(anchor="e", pady=6)

    def _close(self) -> None:
        self.stop.set()
        self.api_key = ""
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.root.destroy()


def launch(store: ChatStore, dcs_dir: Path | None = None) -> None:
    ChatWindow(store, dcs_dir).root.mainloop()
