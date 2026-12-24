"""Bounded same-origin HTTP/1.1 requests for one paired handheld."""

import asyncio
import hmac
import ipaddress
import json
import re
import ssl

import h11

from ic7200 import require


class Handset:
    def __init__(self, peer, key):
        self.remote_address = peer
        self.key = key
        self.incoming = asyncio.Queue(2)
        self.outgoing = asyncio.Queue(2)
        self.busy = False
        self.task = None

    async def send(self, msg):
        # The handset pulls again after a progress message. A suspended
        # browser needs just one pending notice. Reserve the second slot
        # for the next state and never drop or delay a hold challenge.
        if not self.outgoing.empty() and json.loads(msg).get("op") == "waiting":
            return
        self.outgoing.put_nowait(msg)

    async def recv(self):
        return await self.incoming.get()


class Gateway:
    def __init__(self, panel):
        self.panel = panel
        self.handset = None

    async def post(self, peer, headers, body):
        require(
            headers.get("Host") == self.panel.host
            and headers.get("Origin") == self.panel.origin
            and headers.get("Content-Type") == "application/json",
            "origin",
        )
        key = headers.get("X-Linkwise", "")
        require(re.fullmatch(r"[a-f0-9]{48}", key), "session key")
        msg = json.loads(body)
        require(isinstance(msg, dict), "bad message")
        if msg.get("op") == "pair":
            require(not self.panel.claimed and not self.panel.done.is_set(), "already paired")
            device = Handset(peer, key)
            device.incoming.put_nowait(body.decode())
            device.task = asyncio.create_task(self.panel.handle(device))
            # Wait for authentication or failure before binding this browser.
            first = asyncio.create_task(device.outgoing.get())
            try:
                await asyncio.wait(
                    [device.task, first], timeout=5, return_when=asyncio.FIRST_COMPLETED
                )
                require(first.done() and self.panel.claimed, "pairing refused")
                self.handset = device
                return first.result()
            finally:
                if not first.done():
                    first.cancel()
        d = self.handset
        require(
            d and d.remote_address[0] == peer[0] and hmac.compare_digest(d.key, key), "unpaired"
        )
        if msg.get("op") == "stop":
            d.task.cancel()
            return '{"op":"end","title":"Stop requested"}'
        require(not d.busy and not self.panel.done.is_set(), "parallel or closed request")
        d.busy = True
        try:
            if msg != {"op": "pull"}:
                d.incoming.put_nowait(body.decode())
            return await asyncio.wait_for(d.outgoing.get(), 42)
        finally:
            d.busy = False

    async def request(self, reader, conn):
        req = None
        body = bytearray()
        while True:
            ev = conn.next_event()
            if ev is h11.NEED_DATA:
                data = await reader.read(4096)
                require(data, "EOF")
                conn.receive_data(data)
            elif isinstance(ev, h11.Request):
                req = ev
                require(req.method in (b"GET", b"POST"), "method")
            elif isinstance(ev, h11.Data):
                body.extend(ev.data)
                require(len(body) <= 1024, "body length")
            elif isinstance(ev, h11.EndOfMessage):
                require(req is not None, "bad request")
                return req, bytes(body)
            else:
                raise ValueError("closed")

    async def connection(self, reader, writer):
        peer = writer.get_extra_info("peername")
        conn = h11.Connection(h11.SERVER, max_incomplete_event_size=16384)
        try:
            require(ipaddress.ip_address(peer[0]) in self.panel.net, "outside local subnet")
            while not self.panel.done.is_set():
                req, body = await asyncio.wait_for(self.request(reader, conn), 10)
                head = {}
                for k, v in req.headers:
                    k = k.decode("ascii").title()
                    require(k not in head, "duplicate header")
                    head[k] = v.decode("latin1")
                if req.method == b"GET" and req.target == b"/":
                    status, headers, data = await self.panel.page("/", head)
                elif req.method == b"POST" and req.target == b"/operator":
                    try:
                        data = (await self.post(peer, head, body)).encode()
                        status = 200
                    except (ValueError, asyncio.TimeoutError, asyncio.QueueFull):
                        status, data = 403, b"{}"
                    headers = [("Content-Type", "application/json"), ("Cache-Control", "no-store")]
                else:
                    status, headers, data = 404, [], b""
                headers.append(("Content-Length", str(len(data))))
                writer.write(conn.send(h11.Response(status_code=status, headers=headers)))
                writer.write(conn.send(h11.Data(data=data)))
                writer.write(conn.send(h11.EndOfMessage()))
                await asyncio.wait_for(writer.drain(), 1)
                if conn.our_state is h11.MUST_CLOSE:
                    break
                conn.start_next_cycle()
        except (ValueError, asyncio.TimeoutError, h11.ProtocolError, OSError, ssl.SSLError):
            pass
        finally:
            writer.close()
