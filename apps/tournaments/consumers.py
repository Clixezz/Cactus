import json
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from .models import TournamentLobby, TournamentMessage
from .views import serialize_lobby


class TournamentLobbyConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.code = self.scope["url_route"]["kwargs"]["code"].upper()
        self.group_name = f"lobby_{self.code}"
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

        state = await self._get_lobby_state()
        if state:
            await self.send(text_data=json.dumps({"type": "lobby_snapshot", "lobby": state}))

    async def disconnect(self, _close_code):
        await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        if not text_data:
            return
        payload = json.loads(text_data)
        event_kind = payload.get("action")
        if event_kind == "chat":
            sender = payload.get("sender", "Agent")
            content = str(payload.get("content", "")).strip()
            if content:
                state = await self._append_chat(sender, content)
                if state:
                    await self.channel_layer.group_send(
                        self.group_name,
                        {"type": "broadcast_lobby", "lobby": state},
                    )

    async def broadcast_lobby(self, event):
        await self.send(text_data=json.dumps({"type": "lobby_update", "lobby": event["lobby"]}))

    @database_sync_to_async
    def _get_lobby_state(self):
        lobby = TournamentLobby.objects.filter(code=self.code).first()
        user = self.scope.get("user")
        uname = getattr(user, "username", "") if user and user.is_authenticated else ""
        return serialize_lobby(lobby, viewer_username=uname) if lobby else None

    @database_sync_to_async
    def _append_chat(self, sender: str, content: str):
        lobby = TournamentLobby.objects.filter(code=self.code).first()
        if not lobby:
            return None
        TournamentMessage.objects.create(lobby=lobby, sender_name=sender, content=content[:300])
        return serialize_lobby(lobby, viewer_username="")
