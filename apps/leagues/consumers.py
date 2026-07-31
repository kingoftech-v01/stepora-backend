"""
League WebSocket consumer — lightweight passthrough.

Accepts authenticated connections and relays group messages
(leaderboard_update, rank_change, xp_update) sent by Celery Beat
via channel layer.  No inbound message handling needed.
"""

import logging

from channels.generic.websocket import AsyncWebsocketConsumer

logger = logging.getLogger(__name__)


class LeagueConsumer(AsyncWebsocketConsumer):
    """Accept league WS connections and relay group broadcasts."""

    async def connect(self):
        self.user = self.scope.get("user")
        if not self.user or not self.user.is_authenticated:
            await self.close(code=4003)
            return

        self.group_name = "league_updates"
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(
                self.group_name, self.channel_name
            )

    # ── Group message handlers ────────────────────────────────────
    async def leaderboard_update(self, event):
        await self.send(text_data=__import__("json").dumps(event))

    async def rank_change(self, event):
        await self.send(text_data=__import__("json").dumps(event))

    async def xp_update(self, event):
        await self.send(text_data=__import__("json").dumps(event))
