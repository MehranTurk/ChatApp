"""
کلاینت چت ChatApp (رابط گرافیکی Tkinter)

ویژگی‌ها:
- پروتکل خط‌محور JSON مشترک با سرور (protocol.py)
- ایمنی Thread: تمام به‌روزرسانی‌های UI از طریق root.after انجام می‌شود
- صفحه ورود -> صفحه چت، لیست کاربران آنلاین، پیام خصوصی با /pm
- مدیریت خطای اتصال، قطع تمیز، Enter برای ارسال
"""

import queue
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, scrolledtext

from protocol import LineReader, MAX_MESSAGE_CHARS, encode, sanitize_username

HOST = "127.0.0.1"
PORT = 5500

BG_DARK = "#1e3d59"
BG_LIGHT = "#f4f7f2"
ACCENT = "#41b3a3"
SEND_COLOR = "#f8961e"
FONT = ("Segoe UI", 11)


class ChatApplication:
    def __init__(self, root: tk.Tk, host: str, port: int):
        self.root = root
        self.host = host
        self.port = port
        self.sock: socket.socket | None = None
        self.username: str | None = None
        self.connected = False
        self._ui_queue: "queue.Queue[dict]" = queue.Queue()

        root.title("ChatApp")
        root.configure(bg=BG_DARK)
        root.geometry("640x520")
        root.minsize(520, 420)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self._build_login_frame()
        self._drain_ui_queue()

    # ================= رابط کاربری =================
    def _build_login_frame(self):
        frame = tk.Frame(self.root, bg=BG_DARK)
        frame.place(relx=0.5, rely=0.5, anchor="center")

        tk.Label(frame, text="💬 ChatApp", bg=BG_DARK, fg="white",
                 font=("Segoe UI", 22, "bold")).grid(row=0, column=0,
                                                     columnspan=2, pady=(0, 20))
        tk.Label(frame, text=f"سرور: {self.host}:{self.port}", bg=BG_DARK,
                 fg="#9fb3c8", font=("Segoe UI", 9)).grid(row=1, column=0,
                                                           columnspan=2, pady=(0, 15))
        tk.Label(frame, text="نام کاربری:", bg=BG_DARK, fg="white",
                 font=FONT).grid(row=2, column=0, padx=8, pady=6, sticky="e")
        self.username_entry = tk.Entry(frame, width=24, font=FONT)
        self.username_entry.grid(row=2, column=1, padx=8, pady=6)
        self.username_entry.focus_set()
        self.username_entry.bind("<Return>", lambda _e: self.connect())

        tk.Button(frame, text="ورود به چت", command=self.connect,
                  bg=ACCENT, fg="white", activebackground="#35998b",
                  font=("Segoe UI", 11, "bold"), relief="flat",
                  padx=16, pady=4).grid(row=3, column=0, columnspan=2,
                                        pady=(14, 0))
        self.login_frame = frame

    def _build_chat_frame(self):
        for w in self.root.winfo_children():
            w.destroy()

        body = tk.Frame(self.root, bg=BG_LIGHT)
        body.pack(fill="both", expand=True, padx=8, pady=8)

        # --- ناحیه گفتگو (چپ) ---
        left = tk.Frame(body, bg=BG_LIGHT)
        left.pack(side="left", fill="both", expand=True)

        self.chat_box = scrolledtext.ScrolledText(
            left, wrap="word", bg="white", font=FONT, relief="flat",
            state="disabled", padx=8, pady=8)
        self.chat_box.pack(fill="both", expand=True)

        # برچسب‌های رنگی
        self.chat_box.tag_config("me", foreground="#0b7285", font=(FONT[0], FONT[1], "bold"))
        self.chat_box.tag_config("other", foreground="#2b8a3e", font=(FONT[0], FONT[1], "bold"))
        self.chat_box.tag_config("system", foreground="#868e96", font=(FONT[0], FONT[1], "italic"))
        self.chat_box.tag_config("pm", foreground="#b0520a")
        self.chat_box.tag_config("time", foreground="#adb5bd", font=("Segoe UI", 8))
        self.chat_box.tag_config("body", foreground="#212529")

        # --- نوار کناری کاربران (راست) ---
        right = tk.Frame(body, bg=BG_DARK, width=150)
        right.pack(side="right", fill="y", padx=(8, 0))
        right.pack_propagate(False)

        tk.Label(right, text="آنلاین", bg=BG_DARK, fg="white",
                 font=("Segoe UI", 11, "bold")).pack(pady=(10, 4))
        self.users_list = tk.Listbox(right, bg="#16324a", fg="#d8e2ec",
                                     relief="flat", font=FONT, highlightthickness=0,
                                     activestyle="none", exportselection=False)
        self.users_list.pack(fill="both", expand=True, padx=8, pady=4)

        tk.Button(right, text="پیام خصوصی", command=self.pm_selected,
                  bg=ACCENT, fg="white", relief="flat", font=FONT,
                  pady=3).pack(fill="x", padx=8, pady=4)
        tk.Button(right, text="خروج", command=self.on_close,
                  bg="#c92a2a", fg="white", relief="flat", font=FONT,
                  pady=3).pack(fill="x", padx=8, pady=(0, 10))

        # --- ناحیه ارسال پیام (پایین) ---
        bottom = tk.Frame(self.root, bg=BG_DARK)
        bottom.pack(fill="x", padx=8, pady=(0, 8))

        self.entry_field = tk.Entry(bottom, font=FONT, bg="white", relief="flat")
        self.entry_field.pack(side="left", fill="x", expand=True, ipady=6, padx=(0, 8))
        self.entry_field.bind("<Return>", lambda _e: self.send_message())
        self.entry_field.focus_set()

        tk.Button(bottom, text="ارسال ➤", command=self.send_message,
                  bg=SEND_COLOR, fg="white", relief="flat",
                  font=("Segoe UI", 11, "bold"), padx=18,
                  pady=3).pack(side="right")

        hint = tk.Label(self.root, text="راهنما:  /pm <کاربر> <متن>  برای پیام خصوصی  •  Enter برای ارسال",
                        bg=BG_DARK, fg="#9fb3c8", font=("Segoe UI", 9))
        hint.pack(fill="x", padx=10, pady=(0, 6))

    # ================= ارتباط شبکه =================
    def connect(self):
        name = sanitize_username(self.username_entry.get())
        if not name:
            messagebox.showwarning("ChatApp", "نام کاربری معتبر وارد کنید (۱ تا ۲۴ نویسه).")
            return

        try:
            self.sock = socket.create_connection((self.host, self.port), timeout=5)
            self.sock.sendall(encode({"type": "join", "username": name}))
        except OSError as exc:
            messagebox.showerror("ChatApp", f"اتصال به سرور برقرار نشد:\n{exc}")
            if self.sock:
                self.sock.close()
                self.sock = None
            return

        self.username = name
        self.connected = True
        threading.Thread(target=self._receive_loop, daemon=True,
                         name="chat-receive").start()

    def send_message(self):
        if not self.connected or not self.sock:
            return
        raw = self.entry_field.get().strip()
        if not raw:
            return
        self.entry_field.delete(0, "end")

        if raw.startswith("/pm "):
            rest = raw[4:].split(maxsplit=1)
            if len(rest) != 2 or not rest[1].strip():
                self._append_system("⚠️ قالب: /pm <نام‌کاربری> <متن>")
                return
            target, text = rest[0], rest[1][:MAX_MESSAGE_CHARS]
            packet = {"type": "pm", "to": target, "text": text}
        else:
            packet = {"type": "msg", "text": raw[:MAX_MESSAGE_CHARS]}

        try:
            self.sock.sendall(encode(packet))
        except OSError:
            self._on_disconnect("ارسال پیام ناموفق بود (اتصال قطع است).")

    def pm_selected(self):
        sel = self.users_list.curselection()
        if not sel:
            self._append_system("ابتدا یک کاربر را از لیست انتخاب کنید.")
            return
        target = self.users_list.get(sel[0])
        self.entry_field.delete(0, "end")
        self.entry_field.insert(0, f"/pm {target} ")
        self.entry_field.icursor("end")
        self.entry_field.focus_set()

    def _receive_loop(self):
        reader = LineReader(self.sock)
        while True:
            data = reader.read_json()
            if data is None:
                break
            if data:
                self._ui_queue.put(data)
        self._ui_queue.put({"type": "_closed"})

    # ================= پل Thread → UI =================
    def _drain_ui_queue(self):
        try:
            while True:
                self._handle_packet(self._ui_queue.get_nowait())
        except queue.Empty:
            pass
        finally:
            self.root.after(80, self._drain_ui_queue)   # حلقه امن Tkinter

    def _handle_packet(self, data: dict):
        mtype = data.get("type")

        if mtype == "welcome":
            self._build_chat_frame()
            self._append_system(f"✅ به ChatApp خوش آمدید، {data.get('you')}!")
            self._set_users(data.get("users", []))

        elif mtype == "chat":
            sender = data.get("from", "?")
            text = data.get("text", "")
            ts = data.get("ts")
            stamp = time.strftime("%H:%M", time.localtime(ts)) if ts else ""
            tag_me = "me" if sender == self.username else "other"
            prefix = f"{data.get('note', '')} " if data.get("note") else ""
            self._insert(sender + ": ", tag_me)
            self._insert(prefix + text, "pm" if data.get("pm") else "body")
            self._insert(f"  {stamp}\n", "time")

        elif mtype == "system":
            self._append_system(data.get("text", ""))

        elif mtype == "users":
            self._set_users(data.get("users", []))

        elif mtype == "error":
            messagebox.showerror("ChatApp", data.get("text", "خطای ناشناخته"))
            self._cleanup_socket()
            self._exit_to_login()

        elif mtype == "_closed":
            if self.connected:
                self._on_disconnect("ارتباط با سرور قطع شد.")

    # ---------- کمک‌UI ----------
    def _insert(self, text: str, tag: str = None):
        self.chat_box.configure(state="normal")
        self.chat_box.insert("end", text, tag)
        self.chat_box.configure(state="disabled")
        self.chat_box.see("end")

    def _append_system(self, text: str):
        if hasattr(self, "chat_box"):
            self._insert(f"{text}\n", "system")

    def _set_users(self, users: list):
        if not hasattr(self, "users_list"):
            return
        self.users_list.delete(0, "end")
        for u in users:
            suffix = " (شما)" if u == self.username else ""
            self.users_list.insert("end", f"🟢 {u}{suffix}")

    # ---------- قطع و خروج ----------
    def _on_disconnect(self, reason: str):
        was_connected = self.connected
        self._cleanup_socket()
        if was_connected and hasattr(self, "chat_box"):
            self._append_system(f"❌ {reason}")
        self._exit_to_login()

    def _cleanup_socket(self):
        self.connected = False
        if self.sock:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.sock.close()
            finally:
                self.sock = None

    def _exit_to_login(self):
        for w in self.root.winfo_children():
            w.destroy()
        self._build_login_frame()

    def on_close(self):
        if self.sock:
            try:
                self.sock.close()      # سرور خروج بقیه را اعلام می‌کند
            except OSError:
                pass
        self.connected = False
        self.root.destroy()


def main():
    host = sys.argv[1] if len(sys.argv) > 1 else HOST
    port = int(sys.argv[2]) if len(sys.argv) > 2 else PORT
    root = tk.Tk()
    ChatApplication(root, host, port)
    root.mainloop()


if __name__ == "__main__":
    main()
