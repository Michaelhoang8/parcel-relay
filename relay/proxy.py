"""Single-association loopback proxy; observes bounded DIMSE command PDVs.

It never implements C-STORE. DCMTK performs both protocol endpoints. The one
authored fault suppresses an observed successful C-STORE response before it
reaches the sender, making the sender's result deliberately uncertain.
"""

from __future__ import annotations

import socket
import struct
import threading
import time


def exact(sock, length):
    parts = bytearray()
    while len(parts) < length:
        chunk = sock.recv(length - len(parts))
        if not chunk:
            raise EOFError()
        parts.extend(chunk)
    return bytes(parts)


def command_fields(raw):
    offset, fields = 0, {}
    while offset < len(raw):
        if len(raw) - offset < 8:
            raise ValueError("Truncated command element")
        group, element, length = struct.unpack_from("<HHI", raw, offset)
        offset += 8
        if group != 0 or length > len(raw) - offset:
            raise ValueError("Invalid command element")
        tag = (group, element)
        if tag in fields:
            raise ValueError("Duplicate command element")
        fields[tag] = raw[offset : offset + length]
        offset += length

    def ushort(tag):
        value = fields.get(tag)
        return (
            struct.unpack("<H", value)[0]
            if value is not None and len(value) == 2
            else None
        )

    return ushort((0, 0x0100)), ushort((0, 0x0900)), ushort((0, 0x0120))


class AssociationProxy:
    def __init__(self, target_port, drop=False):
        self.target_port, self.drop = target_port, drop
        self.socket = socket.socket()
        self.socket.bind(("127.0.0.1", 0))
        self.socket.listen(1)
        self.socket.settimeout(0.1)
        self.port = self.socket.getsockname()[1]
        self.stop = threading.Event()
        self.connections = []
        self.lock = threading.Lock()
        self.observations = []
        self.response_observed = False
        self.response_forwarded = False
        self.status = None
        self.error = None
        self.started = time.monotonic()
        self.thread = threading.Thread(target=self._serve, daemon=False)
        self.thread.start()

    def _record(self, direction, kind, length):
        with self.lock:
            if len(self.observations) >= 200:
                raise ValueError("PDU trace budget exceeded")
            self.observations.append(
                {
                    "direction": direction,
                    "pdu_type": kind,
                    "bytes": length + 6,
                    "elapsed_ms": round((time.monotonic() - self.started) * 1000, 3),
                }
            )

    def _pump(self, source, destination, direction):
        command = bytearray()
        try:
            while not self.stop.is_set():
                header = exact(source, 6)
                kind, reserved, length = struct.unpack(">BBI", header)
                if reserved != 0 or length > 1_048_576 or kind not in range(1, 8):
                    raise ValueError("Unsupported or oversized PDU")
                body = exact(source, length)
                self._record(direction, kind, length)
                suppress = False
                if direction == "receiver-to-sender" and kind == 4:
                    offset = 0
                    while offset < len(body):
                        if len(body) - offset < 6:
                            raise ValueError("Truncated PDV")
                        size = struct.unpack_from(">I", body, offset)[0]
                        if size < 2 or size > len(body) - offset - 4:
                            raise ValueError("Invalid PDV size")
                        control = body[offset + 5]
                        payload = body[offset + 6 : offset + 4 + size]
                        if control & 1:
                            command.extend(payload)
                            if len(command) > 65536:
                                raise ValueError("Command budget exceeded")
                            if control & 2:
                                field, status, message = command_fields(command)
                                command.clear()
                                if field == 0x8001:
                                    self.response_observed, self.status = True, status
                                    suppress = self.drop and status == 0
                                    with self.lock:
                                        self.observations.append(
                                            {
                                                "kind": "C-STORE-RSP",
                                                "status": status,
                                                "message_id": message,
                                                "forwarded": not suppress,
                                                "elapsed_ms": round(
                                                    (time.monotonic() - self.started)
                                                    * 1000,
                                                    3,
                                                ),
                                            }
                                        )
                        offset += size + 4
                if suppress:
                    self.stop.set()
                    self._shutdown()
                    return
                destination.sendall(header + body)
                if (
                    direction == "receiver-to-sender"
                    and self.response_observed
                    and kind == 4
                ):
                    self.response_forwarded = True
        except (OSError, EOFError, ValueError) as exc:
            if not isinstance(exc, EOFError) and not self.stop.is_set():
                self.error = str(exc)
        finally:
            self.stop.set()
            self._shutdown()

    def _serve(self):
        peer = None
        try:
            while not self.stop.is_set():
                try:
                    client, address = self.socket.accept()
                    break
                except TimeoutError:
                    continue
            else:
                return
            client.settimeout(6)
            self.connections.append(client)
            upstream = socket.create_connection(
                ("127.0.0.1", self.target_port), timeout=3
            )
            upstream.settimeout(6)
            self.connections.append(upstream)
            peer = threading.Thread(
                target=self._pump,
                args=(client, upstream, "sender-to-receiver"),
                daemon=False,
            )
            peer.start()
            self._pump(upstream, client, "receiver-to-sender")
        except OSError as exc:
            self.error = str(exc)
            self._shutdown()
        finally:
            if peer:
                peer.join(timeout=7)
            self.socket.close()

    def _shutdown(self):
        for connection in list(self.connections):
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            connection.close()

    def close(self):
        self.stop.set()
        self._shutdown()
        self.thread.join(timeout=8)
        if self.thread.is_alive():
            raise RuntimeError("Owned association proxy failed to stop")

    def result(self):
        return {
            "response_observed": self.response_observed,
            "response_forwarded": self.response_forwarded,
            "status": self.status,
            "proxy_error": self.error,
            "trace": list(self.observations),
        }
