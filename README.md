# ChatApp

A network chat application built with **Python** — multi-threaded TCP server
and a graphical client built with **Tkinter**. All text in this project is
English.

## ✨ Features

- 🔌 Line-based **JSON protocol** (no lost or glued messages)
- 👤 Username registration + duplicate-name rejection
- 📢 Automatic join/leave announcements and a live online-user list
- 🔒 Private messages via `/pm <username> <text>` or by selecting a user
- ⏰ Timestamp on every message + color-coded message types
- 🧵 Full Tkinter thread safety (queue + `root.after`, no direct thread access)
- 🛡️ Robust error handling: garbage data, sudden disconnects, handshake
  timeout, clean shutdown
- 🧪 Automated integration tests (`test_server.py`)

## 📁 Project structure

| File | Description |
|---|---|
| `protocol.py` | Shared protocol: JSON-line encoding, `LineReader`, validation |
| `server.py` | Multi-threaded TCP chat server |
| `client.py` | Tkinter GUI client |
| `test_server.py` | Integration tests (no GUI required) |

## 🚀 Getting started

Requires Python 3.8+ (Tkinter ships with the standard CPython installer).

```bash
# 1. Start the server (default port 5500)
python server.py

# Optionally override host/port:
python server.py --host 0.0.0.0 --port 5500 -v

# 2. Start one client per user (on any machine that can reach the server)
python client.py

# 3. Run the automated tests
python test_server.py
```

## 💬 In-app commands

| Command | Action |
|---|---|
| `/pm <user> <text>` | Send a private message |
| `/list` | Refresh the online-user list |
| `/quit` | Leave the chat |
| `Enter` | Send message · `Shift+Enter` = new line |

You can also select a user in the online list and press **Send PM** to
pre-fill a private message.

## 🧬 Protocol reference

Each message is one JSON object per line, terminated by `\n`.

**Client → server:** `join`, `msg`, `pm`, `leave`
**Server → client:** `welcome`, `joined`, `left`, `msg`, `pm`, `error`

See the docstring at the top of `protocol.py` for exact field layouts.

## 🛠️ Design notes

- The server sets `SO_REUSEADDR`, applies a 15-second handshake timeout to
  reject stalled connections, and shuts down cleanly on `Ctrl+C` / SIGTERM.
- User registry mutations are guarded by a lock; each connection has its own
  send lock so concurrent broadcasts never interleave partial writes.
- The GUI never touches widgets from the network thread: events go through a
  `queue.Queue` drained by `root.after(50, ...)`.
- Message length is capped (1000 chars) and usernames are validated
  (2–24 letters/digits/`_-.`) on both sides before hitting the wire.

## 📄 License

MIT — see [LICENSE](LICENSE).
