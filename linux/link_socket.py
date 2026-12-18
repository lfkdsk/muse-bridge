"""Chat through an already running, user-authorized musegadget service."""
import asyncio
import contextlib
import json

from musegadget.terminal_chat import MAX_RECORD, _record, _send


class LinkSocket:
    def __init__(self, path):
        self.path = path

    @contextlib.asynccontextmanager
    async def open_chat(self, ident):
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(str(self.path), limit=MAX_RECORD), 10)
        try:
            writer.write(json.dumps({"op": "subscribe_chat", "session_id": ident}).encode() + b"\n")
            await writer.drain()
            ready = await asyncio.wait_for(_record(reader), 90)
            if ready.get("type") != "ready":
                raise ConnectionError("musegadget does not support chat subscriptions")
            yield SocketChat(self.path, ident, reader)
        finally:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()


class SocketChat:
    def __init__(self, path, ident, reader):
        self.path, self.ident, self.reader = path, ident, reader

    async def send_chat(self, message, ident):
        if ident != self.ident or self.reader.at_eof():
            raise ConnectionError("chat subscription closed")
        # The SDK's socket client already extracted the acknowledgement.
        ack = await asyncio.wait_for(_send(self.path, message, ident), 90)
        return {"ok": True, "response": ack}

    async def subscribe_chat(self, ident):
        while ident == self.ident:
            record = await _record(self.reader)
            if record.get("type") != "chat_event" or not isinstance(record.get("event"), dict):
                raise ValueError("invalid Muse chat event")
            yield record["event"]
