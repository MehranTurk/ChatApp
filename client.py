"""ChatApp GUI client (Tkinter).

Features:
- Line-based JSON protocol shared with the server (protocol.py)
- Thread safety: every UI update goes through root.after / a queue,
  never directly from the reader thread
- Login screen -> chat screen, live online-user list, /pm support
- Connection error handling, clean disconnect, Enter to send
"""

import queue
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, scrolledtext

import protocol
from protocol import LineReader, encode

BG_DARK = "#1e1e2e"
BG_PANEL = "#181825"
FG_MAIN = "#cdd6f4"
FG_DIM = "#a6adc8"
ACCENT = "#89b4fa"
GREEN = "#a6e3a1"
PINK = "#f5c2e7"
RED = "#f38ba8"
YELLOW = "#f9e2af"


class ChatClient:
    """Network layer: owns the socket and a background reader thread."""

    def __init__(self, host, port, username, on_event, on_closed):
        self.host, self.port, self.username = host, port, username
        self.on_event = on_event      # called in the UI thread via root.after
        self.on_closed = on_closed
        self.sock = None
        self.reader = None
        self._thread = None
        self._closed = False

    def start(self):
        self.sock = protocol.connect(self.host, self.port)
        self.reader = LineReader(self.sock)
        self.sock.sendall(encode({"type": "join", "username": self.username}))
        self._thread = threading.Thread(target=self._recv_loop, daemon=True)
        self._thread.start()

    def _recv_loop(self):
        try:
            while not self._closed:
                msg = self.reader.read_json()
                if msg is None:
                    break
                if msg:
                    self.on_event(msg)
        except OSError:
            pass
        finally:
            self.close()
            self.on_closed()

    def send_text(self, text):
        text = text.strip()[:protocol.MAX_MESSAGE_CHARS]
        if not text:
            return
        if text.startswith("/pm "):
            rest = text[4:].strip()
            parts = rest.split(maxsplit=1)
            if len(parts) == 2:
                self._raw({"type": "pm", "to": parts[0], "text": parts[1]})
            else:
                self.on_event({"type": "error",
                               "reason": "usage: /pm <user> <message>"})
        elif text == "/me":
            self._raw({"type": "msg", "text": f"* {self.username}"})
        elif text == "/list":
            self.on_event({"type": "synclist",
                           "online": self.online_cache})
        elif text == "/quit":
            self.leave()
        else:
            self._raw({"type": "msg", "text": text})

    online_cache = []

    def _raw(self, obj):
        if self._closed:
            return
        try:
            self.sock.sendall(encode(obj))
        except OSError:
            self.close()
            self.on_closed()

    def leave(self):
        self._raw({"type": "leave"})
        self.close()

    def close(self):
        self._closed = True
        if self.sock:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("ChatApp")
        self.configure(bg=BG_DARK)
        self.geometry("760x540")
        self.minsize(560, 400)

        self.base_font = tkfont.Font(family="Segoe UI", size=11)
        self.bold_font = tkfont.Font(family="Segoe UI", size=11, weight="bold")
        self.small_font = tkfont.Font(family="Segoe UI", size=9)

        self.client = None
        self.events = queue.Queue()   # network thread -> UI thread
        self._build_login()
        self.after(50, self._poll_events)

    # ---------------- event pump (UI-thread safe) ----------------

    def _poll_events(self):
        try:
            while True:
                payload = self.events.get_nowait()
                kind, data = payload
                if kind == "event":
                    self._handle_server_event(data)
                elif kind == "closed":
                    self._on_disconnected()
        except queue.Empty:
            pass
        self.after(50, self._poll_events)

    def _post(self, kind, data=None):
        self.events.put((kind, data))

    # ---------------- login screen ----------------

    def _build_login(self):
        for w in list(self.winfo_children()):
            w.destroy()
        frame = tk.Frame(self, bg=BG_DARK)
        frame.place(relx=0.5, rely=0.5, anchor="center")

        tk.Label(frame, text="ChatApp", bg=BG_DARK, fg=ACCENT,
                 font=tkfont.Font(family="Segoe UI", size=26,
                                  weight="bold")).pack(pady=(0, 20))

        row_host = tk.Frame(frame, bg=BG_DARK)
        row_host.pack(fill="x", pady=4)
        tk.Label(row_host, text="Server:", bg=BG_DARK, fg=FG_DIM, width=10,
                 anchor="e").pack(side="left")
        self.host_var = tk.StringVar(value=protocol.DEFAULT_HOST)
        tk.Entry(row_host, textvariable=self.host_var, width=16,
                 bg=BG_PANEL, fg=FG_MAIN, insertbackground=FG_MAIN,
                 relief="flat", font=self.base_font).pack(side="left", padx=6)
        tk.Label(row_host, text="Port:", bg=BG_DARK, fg=FG_DIM).pack(side="left")
        self.port_var = tk.StringVar(value=str(protocol.DEFAULT_PORT))
        tk.Entry(row_host, textvariable=self.port_var, width=7,
                 bg=BG_PANEL, fg=FG_MAIN, insertbackground=FG_MAIN,
                 relief="flat", font=self.base_font).pack(side="left", padx=6)

        row_user = tk.Frame(frame, bg=BG_DARK)
        row_user.pack(fill="x", pady=4)
        tk.Label(row_user, text="Username:", bg=BG_DARK, fg=FG_DIM, width=10,
                 anchor="e").pack(side="left")
        self.user_var = tk.StringVar()
        self.user_entry = tk.Entry(row_user, textvariable=self.user_var,
                                   bg=BG_PANEL, fg=FG_MAIN,
                                   insertbackground=FG_MAIN, relief="flat",
                                   font=self.base_font)
        self.user_entry.pack(side="left", fill="x", expand=True, padx=6)
        self.user_entry.focus_set()

        self.login_btn = tk.Button(frame, text="Join chat", command=self.connect,
                                   bg=ACCENT, fg="#11111b", width=14,
                                   activebackground=GREEN, relief="flat",
                                   font=self.bold_font)
        self.login_btn.pack(pady=(18, 0))
        self.status_lbl = tk.Label(frame, text="", bg=BG_DARK, fg=YELLOW,
                                   font=self.small_font)
        self.status_lbl.pack(pady=(8, 0))

        self.user_entry.bind("<Return>", lambda e: self.connect())
        self.bind_class("Entry", "<Return>", lambda e: self.connect())

    # ---------------- connect / chat screen ----------------

    def connect(self):
        username = self.user_var.get().strip()
        if not protocol.valid_username(username):
            self.status_lbl.config(
                fg=RED,
                text="Invalid username: 2-24 letters/digits/unicode/_-.")
            return
        try:
            port = int(self.port_var.get())
        except ValueError:
            self.status_lbl.config(fg=RED, text="Port must be a number")
            return

        self.login_btn.config(state="disabled")
        self.status_lbl.config(fg=YELLOW, text="Connecting...")
        try:
            self.client = ChatClient(self.host_var.get().strip() or
                                     protocol.DEFAULT_HOST,
                                     port, username,
                                     on_event=lambda m: self._post("event", m),
                                     on_closed=lambda: self._post("closed"))
            self.client.start()
        except OSError as exc:
            self.client = None
            self.login_btn.config(state="normal")
            self.status_lbl.config(fg=RED, text=f"Connection failed: {exc}")
            return

        self._build_chat(username)

    def _build_chat(self, username):
        for w in list(self.winfo_children()):
            w.destroy()
        self.chat_id = id(self.client)

        header = tk.Frame(self, bg=BG_PANEL)
        header.pack(fill="x")
        tk.Label(header, text=f"ChatApp - {username}", bg=BG_PANEL, fg=ACCENT,
                 font=self.bold_font).pack(side="left", padx=10, pady=6)
        self.count_lbl = tk.Label(header, text="", bg=BG_PANEL, fg=FG_DIM,
                                  font=self.small_font)
        self.count_lbl.pack(side="right", padx=10)

        body = tk.Frame(self, bg=BG_DARK)
        body.pack(fill="both", expand=True)

        side = tk.Frame(body, bg=BG_PANEL, width=150)
        side.pack(side="right", fill="y")
        tk.Label(side, text="Online", bg=BG_PANEL, fg=GREEN,
                 font=self.bold_font).pack(pady=(8, 4))
        self.online_list = tk.Listbox(side, bg=BG_PANEL, fg=FG_MAIN,
                                      selectbackground=ACCENT,
                                      highlightthickness=0, bd=0,
                                      font=self.base_font)
        self.online_list.pack(fill="both", expand=True, padx=6, pady=(0, 6))
        tk.Button(side, text="Send PM", command=self._pm_selected,
                  bg=ACCENT, fg="#11111b", relief="flat",
                  font=self.small_font).pack(pady=(0, 8))

        self.log = scrolledtext.ScrolledText(
            body, bg=BG_DARK, fg=FG_MAIN, insertbackground=FG_MAIN,
            state="disabled", wrap="word", font=self.base_font, bd=0)
        self.log.pack(side="left", fill="both", expand=True, padx=(6, 0))
        self.log.tag_config("sys", foreground=FG_DIM, font=self.small_font)
        self.log.tag_config("me", foreground=GREEN, font=self.bold_font)
        self.log.tag_config("other", foreground=ACCENT, font=self.bold_font)
        self.log.tag_config("pm_out", foreground=PINK, font=self.bold_font)
        self.log.tag_config("pm_in", foreground=PINK, font=self.bold_font)
        self.log.tag_config("err", foreground=RED)

        footer = tk.Frame(self, bg=BG_DARK)
        footer.pack(fill="x", padx=6, pady=6)
        self.input = tk.Text(footer, height=2, bg=BG_PANEL, fg=FG_MAIN,
                             insertbackground=FG_MAIN, relief="flat",
                             font=self.base_font, wrap="word")
        self.input.pack(side="left", fill="x", expand=True)
        self.input.focus_set()
        btns = tk.Frame(footer, bg=BG_DARK)
        btns.pack(side="left", padx=6)
        tk.Button(btns, text="Send", command=self.send, bg=GREEN,
                  fg="#11111b", relief="flat", width=8,
                  font=self.bold_font).pack(pady=(0, 3))
        tk.Button(btns, text="Leave", command=self.quit_chat, bg=RED,
                  fg="#11111b", relief="flat", width=8,
                  font=self.bold_font).pack()
        self.input.bind("<Return>", lambda e: (self.send(), "break"))
        self.input.bind("<Shift-Return>", lambda e: "continue")

        self._append_sys(f"Connected to {self.client.host}:{self.client.port}. "
                         f"Commands: /pm <user> <text>, /list, /quit")

    # ---------------- server events ----------------

    def _handle_server_event(self, msg):
        if id(self.client) != getattr(self, "chat_id", None):
            return
        mtype = msg.get("type")
        if mtype == "welcome":
            self._set_online(msg.get("online", []))
            self._append_sys(f"Welcome, {msg.get('you')}!")
        elif mtype == "joined":
            self._set_online(msg.get("online", []))
            self._append_sys(f"{msg.get('who')} joined")
        elif mtype == "left":
            self._set_online(msg.get("online", []))
            self._append_sys(f"{msg.get('who')} left")
        elif mtype == "msg":
            self._append_chat(msg, public=True)
        elif mtype == "pm":
            self._append_chat(msg, public=False)
        elif mtype == "synclist":
            self._set_online(msg.get("online", []))
        elif mtype == "error":
            reason = str(msg.get("reason", "unknown error"))
            self._log_line(f"[error] {reason}\n", "err")
            if reason in ("username already taken",
                          "invalid username (2-24 letters/digits/_-.)",
                          "expected a join message"):
                messagebox.showerror("Login rejected", reason)
                self._teardown_client()
                self._build_login()
                self.status_lbl.config(fg=RED, text=reason)

    def _on_disconnected(self):
        if self.client is None:
            return
        was_connected = getattr(self, "chat_id", None) == id(self.client)
        self._teardown_client()
        if was_connected:
            self._append_sys("Disconnected from the server.")
            self.after(800, self._build_login)

    def _teardown_client(self):
        if self.client:
            self.client.close()
            self.client = None

    # ---------------- sending / rendering ----------------

    def send(self):
        if not self.client:
            return
        text = self.input.get("1.0", "end").strip()
        if text:
            self.input.delete("1.0", "end")
            self.client.send_text(text)

    def _pm_selected(self):
        sel = self.online_list.curselection()
        if not sel:
            messagebox.showinfo("Private message", "Select a user first")
            return
        who = self.online_list.get(sel[0])
        self.input.insert("1.0", f"/pm {who} ")
        self.input.focus_set()

    def _set_online(self, names):
        if self.client:
            self.client.online_cache = list(names)
        if hasattr(self, "online_list"):
            self.online_list.delete(0, "end")
            for n in names:
                self.online_list.insert("end", n)
            if hasattr(self, "count_lbl"):
                self.count_lbl.config(text=f"{len(names)} online")

    def _fmt_time(self, ts):
        try:
            return time.strftime("%H:%M:%S", time.localtime(float(ts)))
        except (TypeError, ValueError):
            return "--:--:--"

    def _append_chat(self, msg, public):
        sender = msg.get("from", "?")
        text = str(msg.get("text", ""))
        stamp = self._fmt_time(msg.get("ts"))
        me = self.client.username if self.client else ""
        if public:
            tag = "me" if sender == me else "other"
            self._log_line(f"[{stamp}] {sender}: ", tag)
            self._log_line(f"{text}\n", None)
        else:
            if sender == me:
                self._log_line(f"[{stamp}] PM -> {msg.get('to')}: ", "pm_out")
            else:
                self._log_line(f"[{stamp}] PM <- {sender}: ", "pm_in")
            self._log_line(f"{text}\n", None)
        self.log.see("end")

    def _append_sys(self, line):
        self._log_line(f"* {line}\n", "sys")
        self.log.see("end")

    def _log_line(self, text, tag):
        if not hasattr(self, "log"):
            return
        self.log.config(state="normal")
        self.log.insert("end", text, tag) if tag else \
            self.log.insert("end", text)
        self.log.config(state="disabled")

    def quit_chat(self):
        if self.client:
            self.client.leave()
        self._teardown_client()
        self.destroy()


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    sys.exit(main())
