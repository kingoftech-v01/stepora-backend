"""
Celery tasks for the Chat app.

AI-related tasks (transcription, summarization, memory extraction)
are in apps.ai.tasks.
"""

import logging
from datetime import timedelta

from celery import shared_task
from django.db.models import Q
from django.utils import timezone

logger = logging.getLogger(__name__)


@shared_task(name="chat.send_missed_message_notifications")
def send_missed_message_notifications():
    """
    Send push notifications for unread friend/buddy chat messages
    that are older than 1 hour. Runs periodically via Celery Beat.

    Only notifies if the recipient has no MessageReadStatus entry
    that covers the message.
    """
    from apps.chat.models import ChatConversation, ChatMessage, MessageReadStatus
    from apps.notifications.services import NotificationService

    threshold = timezone.now() - timedelta(hours=1)

    # Find conversations with recent messages
    conversations = ChatConversation.objects.filter(
        is_active=True,
        messages__created_at__lte=threshold,
        messages__created_at__gte=threshold - timedelta(hours=24),
    ).distinct()

    notified_count = 0

    for conv in conversations:
        # Get the participants
        participants = set()
        if conv.user_id:
            participants.add(conv.user_id)
        if conv.target_user_id:
            participants.add(conv.target_user_id)

        for participant_id in participants:
            # Check if they have unread messages from others
            read_status = MessageReadStatus.objects.filter(
                user_id=participant_id,
                conversation=conv,
            ).first()

            unread_filter = Q(conversation=conv) & ~Q(
                metadata__sender_id=str(participant_id)
            )

            if read_status and read_status.last_read_message:
                unread_filter &= Q(
                    created_at__gt=read_status.last_read_message.created_at
                )

            unread_count = (
                ChatMessage.objects.filter(unread_filter)
                .filter(created_at__lte=threshold)
                .count()
            )

            if unread_count > 0:
                try:
                    from apps.users.models import User

                    user = User.objects.get(id=participant_id)
                    NotificationService.create(
                        user=user,
                        notification_type="chat_message",
                        title="Unread messages",
                        body=f"You have {unread_count} unread message{'s' if unread_count > 1 else ''}.",
                        data={
                            "type": "chat_message",
                            "conversation_id": str(conv.id),
                        },
                    )
                    notified_count += 1
                except Exception:
                    logger.warning(
                        "Failed to send missed message notification",
                        exc_info=True,
                    )

    logger.info(f"Sent {notified_count} missed message notifications")
    return notified_count


@shared_task(name="chat.cleanup_stale_conversations")
def cleanup_stale_conversations():
    """
    Deactivate empty conversations that have had no messages
    and no activity for 30+ days.
    """
    from apps.chat.models import ChatConversation

    threshold = timezone.now() - timedelta(days=30)

    stale = ChatConversation.objects.filter(
        is_active=True,
        total_messages=0,
        updated_at__lte=threshold,
    )

    count = stale.update(is_active=False)
    logger.info(f"Deactivated {count} stale conversations")
    return count
