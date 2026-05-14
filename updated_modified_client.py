import socket
import threading
import struct
import tkinter as tk
from tkinter import scrolledtext, messagebox, filedialog
import time
import os

# OPTIONAL: encryption helpers
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
from cryptography.fernet import Fernet
import base64

# ======== Configurable defaults ========
SERVER_HOST = '0.tcp.in.ngrok.io'
SERVER_PORT = 24120
LOGS_DIR = os.path.join(os.path.expanduser("~"), "chat_logs")
os.makedirs(LOGS_DIR, exist_ok=True)

# ======== Encryption helpers ========
FIXED_SALT = b'static_salt_12345'  # for demo only; change in production and use proper key exchange

def derive_key_from_password(password: str, salt: bytes = FIXED_SALT) -> bytes:
    password_bytes = password.encode('utf-8')
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=390000)
    key = base64.urlsafe_b64encode(kdf.derive(password_bytes))
    return key

def encrypt_bytes(token: bytes, data: bytes) -> bytes:
    f = Fernet(token)
    return f.encrypt(data)

def decrypt_bytes(token: bytes, data: bytes) -> bytes:
    f = Fernet(token)
    return f.decrypt(data)

# ======== Networking helpers (message framing) ========
# Format:
# 1 byte flag | 2 bytes uname_len | 4 bytes payload_len | uname_bytes | payload_bytes
# flag: 0 plaintext, 1 encrypted

def pack_message(username: str, payload_bytes: bytes, encrypted: bool) -> bytes:
    flag = b'\x01' if encrypted else b'\x00'
    uname_b = username.encode('utf-8')
    uname_len = struct.pack('!H', len(uname_b))
    payload_len = struct.pack('!I', len(payload_bytes))
    return flag + uname_len + payload_len + uname_b + payload_bytes

def recv_all(conn, n):
    data = b''
    while len(data) < n:
        chunk = conn.recv(n - len(data))
        if not chunk:
            return None
        data += chunk
    return data

# ======== GUI Client ========
class ChatClient:
    def __init__(self, root):
        self.root = root
        self.root.title("Secure E2EE Chat Application")
        self.sock = None
        self.running = False
        self.receive_thread = None
        self.log_file = None

        # encryption
        self.use_encryption = tk.BooleanVar(value=False)
        self.password_var = tk.StringVar(value="")
        self.fernet_token = None

        self._build_gui()

    def _build_gui(self):
        top = tk.Frame(self.root)
        top.pack(padx=10, pady=5, fill=tk.X)

        tk.Label(top, text="Username:").grid(row=0, column=0, sticky="e")

        self.username_entry = tk.Entry(top, width=20)
        self.username_entry.grid(row=0, column=1, padx=5)

        self.connect_btn = tk.Button(top, text="Connect", command=self.connect)
        self.connect_btn.grid(row=0, column=2, padx=5)

        self.disconnect_btn = tk.Button(top, text="Disconnect", command=self.disconnect, state=tk.DISABLED)
        self.disconnect_btn.grid(row=0, column=3, padx=5)

        # Encryption controls
        enc_frame = tk.Frame(self.root)
        enc_frame.pack(padx=10, pady=2, fill=tk.X)

        tk.Checkbutton(
            enc_frame,
            text="Enable End-to-End Encryption (shared password)",
            variable=self.use_encryption
        ).pack(side=tk.LEFT)

        tk.Label(enc_frame, text="Password:").pack(side=tk.LEFT, padx=(10, 2))

        self.pw_entry = tk.Entry(enc_frame, textvariable=self.password_var, show="*")
        self.pw_entry.pack(side=tk.LEFT, padx=(0, 8))

        tk.Button(enc_frame, text="Set Password", command=self.set_password).pack(side=tk.LEFT)

        # Main content frame
        main_frame = tk.Frame(self.root)
        main_frame.pack(padx=10, pady=5, fill=tk.BOTH, expand=True)

        # Chat frame
        chat_frame = tk.Frame(main_frame)
        chat_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        # Users frame
        users_frame = tk.Frame(main_frame, width=180, bd=1, relief=tk.SOLID)
        users_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(10, 0))

        # Chat display
        self.chat_area = scrolledtext.ScrolledText(
            chat_frame,
            state='disabled',
            width=80,
            height=20,
            wrap=tk.WORD
        )
        self.chat_area.pack(fill=tk.BOTH, expand=True)

        # Online users title
        users_title = tk.Label(
            users_frame,
            text="Online Users",
            font=("Arial", 11, "bold")
        )
        users_title.pack(pady=5)

        # Online users list
        self.users_listbox = tk.Listbox(
            users_frame,
            width=22,
            height=20
        )
        self.users_listbox.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        # Bottom input
        bottom = tk.Frame(self.root)
        bottom.pack(padx=10, pady=5, fill=tk.X)

        self.msg_entry = tk.Entry(bottom, width=60)
        self.msg_entry.pack(side=tk.LEFT, padx=(0, 5), expand=True, fill=tk.X)

        self.msg_entry.bind("<Return>", lambda e: self.send_message())

        tk.Button(bottom, text="Send", command=self.send_message).pack(side=tk.LEFT, padx=5)

        tk.Button(bottom, text="Save Chat Log", command=self.save_log).pack(side=tk.LEFT, padx=5)

    def log(self, text):
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] {text}\n"

        self.chat_area['state'] = 'normal'
        self.chat_area.insert(tk.END, line)
        self.chat_area.yview(tk.END)
        self.chat_area['state'] = 'disabled'

        if self.log_file:
            try:
                self.log_file.write(line)
                self.log_file.flush()
            except Exception:
                pass


    def update_users_list(self, users):
        self.users_listbox.delete(0, tk.END)

        for user in users:
            if user.strip():
                self.users_listbox.insert(tk.END, user)

    def set_password(self):
        pw = self.password_var.get().strip()

        if not pw:
            messagebox.showwarning("Password", "Enter a password to derive encryption key.")
            return

        try:
            token = derive_key_from_password(pw)
            Fernet(token)

            self.fernet_token = token

            messagebox.showinfo(
                "Encryption",
                "Password set successfully. E2E encryption enabled."
            )

        except Exception as e:
            messagebox.showerror("Error", f"Failed to set password: {e}")

    def connect(self):
        server = SERVER_HOST
        port = SERVER_PORT

        username = self.username_entry.get().strip()

        if not username:
            messagebox.showwarning("Username", "Please enter a username.")
            return

        if SERVER_HOST == 'YOUR_SERVER_IP':
            messagebox.showwarning(
                "Server IP Missing",
                "Replace YOUR_SERVER_IP in client.py with your cloud server IP before running."
            )
            return

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

        try:
            self.sock.connect((server, port))

        except Exception as e:
            messagebox.showerror(
                "Connection Error",
                f"Could not connect to server:\n{e}"
            )
            return

        # Open log file
        safe_name = "".join(
            c for c in username
            if c.isalnum() or c in (' ', '-', '_')
        ).rstrip()

        log_path = os.path.join(
            LOGS_DIR,
            f"{safe_name}_{int(time.time())}.log"
        )

        self.log_file = open(log_path, "a", encoding='utf-8')

        self.running = True
        self.username = username

        # Start receive thread
        self.receive_thread = threading.Thread(
            target=self.receive_loop,
            daemon=True
        )
        self.receive_thread.start()

        self.connect_btn['state'] = tk.DISABLED
        self.disconnect_btn['state'] = tk.NORMAL

        self.log(f"Secure connection established as {username}")

    def disconnect(self):
        self.running = False

        try:
            if self.sock:
                self.sock.shutdown(socket.SHUT_RDWR)
                self.sock.close()

        except Exception:
            pass

        self.sock = None

        if self.log_file:
            try:
                self.log_file.close()
            except Exception:
                pass

            self.log_file = None

        self.connect_btn['state'] = tk.NORMAL
        self.disconnect_btn['state'] = tk.DISABLED

        self.log("Disconnected.")

    def receive_loop(self):
        conn = self.sock

        try:
            while self.running:
                header = recv_all(conn, 1 + 2 + 4)

                if not header:
                    break

                flag = header[0]
                uname_len = struct.unpack('!H', header[1:3])[0]
                payload_len = struct.unpack('!I', header[3:7])[0]

                uname_b = recv_all(conn, uname_len)

                if uname_b is None:
                    break

                sender = uname_b.decode('utf-8', errors='replace')

                payload = recv_all(conn, payload_len)

                if payload is None:
                    break

                # Handle online users update
                if sender == 'SERVER':
                    try:
                        text_payload = payload.decode('utf-8', errors='replace')

                        if text_payload.startswith('__USERS__:'):
                            users_raw = text_payload.replace('__USERS__:', '')

                            users = []

                            if users_raw.strip():
                                users = users_raw.split(',')

                            self.root.after(0, self.update_users_list, users)

                            continue

                    except Exception:
                        pass

                # Handle encrypted/plain
                if flag == 1:
                    if not self.fernet_token:
                        display = f"[Encrypted message from {sender} - cannot decrypt]"
                    else:
                        try:
                            plain = decrypt_bytes(self.fernet_token, payload)

                            display = (
                                f"{sender} (encrypted): "
                                f"{plain.decode('utf-8', errors='replace')}"
                            )

                        except Exception:
                            display = (
                                f"[Encrypted message from {sender} "
                                f"- decryption failed]"
                            )

                else:
                    display = f"{sender}: {payload.decode('utf-8', errors='replace')}"

                self.log(display)

        except Exception:
            pass

        finally:
            self.running = False

            try:
                if self.sock:
                    self.sock.close()

            except Exception:
                pass

            self.log("Receiver thread ended.")

            self.root.after(0, lambda: self.disconnect())

    def send_message(self):
        if not self.sock or not self.running:
            messagebox.showwarning(
                "Not connected",
                "Connect to the server first."
            )
            return

        text = self.msg_entry.get().strip()

        if not text:
            return

        self.msg_entry.delete(0, tk.END)

        encrypted_flag = 1 if self.use_encryption.get() else 0

        payload_bytes = text.encode('utf-8')

        if encrypted_flag:
            if not self.fernet_token:
                messagebox.showwarning(
                    "Encryption",
                    "Set a password first for encryption."
                )
                return

            try:
                payload_bytes = encrypt_bytes(
                    self.fernet_token,
                    payload_bytes
                )

            except Exception as e:
                messagebox.showerror(
                    "Encryption Error",
                    f"Failed to encrypt message:\n{e}"
                )
                return

        packet = pack_message(
            self.username,
            payload_bytes,
            encrypted=(encrypted_flag == 1)
        )

        try:
            self.sock.sendall(packet)

            if encrypted_flag:
                self.log(f"You (encrypted): {text}")
            else:
                self.log(f"You: {text}")

        except Exception as e:
            messagebox.showerror(
                "Send Error",
                f"Failed to send message:\n{e}"
            )

    def save_log(self):
        if not self.log_file:
            messagebox.showwarning(
                "No log",
                "Start a connection first to create logs."
            )
            return

        self.log_file.flush()

        src = self.log_file.name

        dst = filedialog.asksaveasfilename(
            defaultextension=".log",
            initialfile=os.path.basename(src)
        )

        if dst:
            try:
                with open(src, "r", encoding='utf-8') as fsrc:
                    with open(dst, "w", encoding='utf-8') as fdst:
                        fdst.write(fsrc.read())

                messagebox.showinfo(
                    "Saved",
                    f"Log saved to:\n{dst}"
                )

            except Exception as e:
                messagebox.showerror(
                    "Error",
                    f"Could not save log:\n{e}"
                )

def main():
    root = tk.Tk()

    app = ChatClient(root)

    root.protocol(
        "WM_DELETE_WINDOW",
        lambda: (app.disconnect(), root.destroy())
    )

    root.mainloop()

if __name__ == '__main__':
    main()
