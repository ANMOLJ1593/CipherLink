import socket
import threading
import struct

HOST = '0.0.0.0'
PORT = 5000

clients = []  # list of (conn, addr)
usernames = {}

lock = threading.Lock()


def recv_all(conn, n):
    data = b''

    while len(data) < n:
        chunk = conn.recv(n - len(data))

        if not chunk:
            return None

        data += chunk

    return data


def send_user_list():
    users = list(usernames.values())

    payload = ('__USERS__:' + ','.join(users)).encode('utf-8')

    uname_b = b'SERVER'

    flag = b'\x00'
    uname_len = struct.pack('!H', len(uname_b))
    payload_len = struct.pack('!I', len(payload))

    packet = flag + uname_len + payload_len + uname_b + payload

    with lock:
        for c, a in clients:
            try:
                c.sendall(packet)

            except Exception:
                pass


def handle_client(conn, addr):
    print(f"[+] Client connected: {addr}")

    try:
        while True:
            header = recv_all(conn, 1 + 2 + 4)

            if not header:
                break

            flag = header[0]
            uname_len = struct.unpack('!H', header[1:3])[0]
            payload_len = struct.unpack('!I', header[3:7])[0]

            uname_bytes = recv_all(conn, uname_len)

            if uname_bytes is None:
                break

            uname = uname_bytes.decode('utf-8', errors='replace')

            if conn not in usernames:
                usernames[conn] = uname
                send_user_list()

            payload = recv_all(conn, payload_len)

            if payload is None:
                break

            print(f"[MESSAGE] {uname}")

            packet = header + uname_bytes + payload

            with lock:
                for c, a in clients:
                    if c is not conn:
                        try:
                            c.sendall(packet)

                        except Exception:
                            pass

    except Exception as e:
        print(f"[!] Exception for {addr}: {e}")

    finally:
        with lock:
            for i, (c, a) in enumerate(clients):
                if c is conn:
                    clients.pop(i)
                    break

        if conn in usernames:
            print(f"[-] Removing user: {usernames[conn]}")
            del usernames[conn]

        send_user_list()

        conn.close()

        print(f"[-] Client disconnected: {addr}")


def accept_loop(server_sock):
    while True:
        conn, addr = server_sock.accept()

        with lock:
            clients.append((conn, addr))

        t = threading.Thread(
            target=handle_client,
            args=(conn, addr),
            daemon=True
        )

        t.start()


def main():
    print(f"Starting secure chat server on {HOST}:{PORT}")

    server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)

    server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

    server_sock.bind((HOST, PORT))

    server_sock.listen(100)

    accept_loop(server_sock)


if __name__ == '__main__':
    main()
