"""
Tests for users app.
"""

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.test import APIRequestFactory

from core.authentication import ExpiringTokenAuthentication

from .models import GamificationProfile, User


class TestUserModel:
    """Test User model"""

    def test_create_user(self, db, user_data):
        """Test creating a user"""
        user = User.objects.create(**user_data)
        assert user.email == user_data["email"]
        assert user.display_name == user_data["display_name"]
        assert user.subscription == "free"
        assert user.xp == 0
        assert user.level == 1
        assert user.streak_days == 0

    def test_user_str(self, user):
        """Test user string representation"""
        expected = f"{user.email} ({user.display_name or 'No name'})"
        assert str(user) == expected

    def test_is_premium(self, user, premium_user):
        """Test is_premium method"""
        assert not user.is_premium()
        assert premium_user.is_premium()

    def test_is_premium_expired(self, user, db):
        """Test is_premium checks the Subscription table plan, not expiry."""
        from apps.subscriptions.models import Subscription, SubscriptionPlan

        premium_plan = SubscriptionPlan.objects.filter(slug="premium").first()
        if not premium_plan:
            pytest.skip("No premium plan in DB")
        sub, _ = Subscription.objects.get_or_create(
            user=user, defaults={"plan": premium_plan, "status": "active"}
        )
        sub.plan = premium_plan
        sub.status = "active"
        sub.save()
        user.subscription_ends = timezone.now() - timedelta(days=1)
        user.save(update_fields=["subscription_ends"])
        if hasattr(user, "_cached_plan"):
            del user._cached_plan
        # is_premium() reads from Subscription table, not User.subscription
        assert user.is_premium()

    def test_update_activity(self, user):
        """Test update_activity sets last_activity to now"""
        old_activity = user.last_activity
        user.update_activity()
        user.refresh_from_db()
        assert user.last_activity >= old_activity

    def test_add_xp(self, user):
        """Test adding XP"""
        initial_xp = user.xp

        user.add_xp(100)

        assert user.xp == initial_xp + 100

    def test_add_xp_level_up(self, user):
        """Test level up when XP threshold reached"""
        user.xp = 0
        user.level = 1
        user.save()

        # Add enough XP to level up (100 XP per level)
        user.add_xp(150)

        assert user.level == 2
        assert user.xp == 150

    def test_level_up_calculation(self, user):
        """Test level calculation based on XP"""
        user.xp = 0
        assert user.level == 1

        user.xp = 100
        user.save()
        user.refresh_from_db()
        # Level should be recalculated in save method or property


class TestGamificationProfile:
    """Test GamificationProfile model"""

    def test_create_gamification_profile(self, db, user):
        """Test creating gamification profile"""
        profile = GamificationProfile.objects.create(
            user=user,
            health_xp=50,
            career_xp=30,
            relationships_xp=20,
            personal_growth_xp=10,
            finance_xp=0,
            hobbies_xp=15,
        )

        assert profile.user == user
        assert profile.health_xp == 50
        assert profile.career_xp == 30
        assert profile.relationships_xp == 20
        assert profile.personal_growth_xp == 10
        assert profile.finance_xp == 0
        assert profile.hobbies_xp == 15
        assert profile.badges == []
        assert profile.achievements == []
        assert profile.streak_jokers == 3

    def test_update_attribute(self, gamification_profile):
        """Test updating gamification attribute XP fields"""
        initial_health = gamification_profile.health_xp

        gamification_profile.health_xp = initial_health + 10
        gamification_profile.save()

        gamification_profile.refresh_from_db()
        assert gamification_profile.health_xp == initial_health + 10


class TestTokenAuthentication:
    """Test Token authentication backend"""

    def test_token_auth_success(self, db, user):
        """Test successful Token authentication with 'Token' keyword"""
        token = Token.objects.create(user=user)
        authenticator = ExpiringTokenAuthentication()

        factory = APIRequestFactory()
        request = factory.get("/", HTTP_AUTHORIZATION=f"Token {token.key}")

        authenticated_user, auth_token = authenticator.authenticate(request)

        assert authenticated_user == user
        assert auth_token == token

    def test_bearer_keyword_auth(self, db, user):
        """Test ExpiringTokenAuthentication converts 'Bearer' to 'Token' and authenticates"""
        token = Token.objects.create(user=user)
        authenticator = ExpiringTokenAuthentication()

        factory = APIRequestFactory()
        request = factory.get("/", HTTP_AUTHORIZATION=f"Bearer {token.key}")

        authenticated_user, auth_token = authenticator.authenticate(request)

        assert authenticated_user == user
        assert auth_token == token

    def test_missing_token_returns_none(self, db):
        """Test missing auth header returns None"""
        authenticator = ExpiringTokenAuthentication()

        factory = APIRequestFactory()
        request = factory.get("/")

        result = authenticator.authenticate(request)
        assert result is None

    def test_invalid_token_raises_error(self, db):
        """Test invalid token raises AuthenticationFailed"""
        from rest_framework.exceptions import AuthenticationFailed

        authenticator = ExpiringTokenAuthentication()

        factory = APIRequestFactory()
        request = factory.get("/", HTTP_AUTHORIZATION="Token invalidtokenkey123")

        with pytest.raises(AuthenticationFailed):
            authenticator.authenticate(request)


class TestUserViewSet:
    """Test User API endpoints"""

    def test_get_current_user(self, authenticated_client, user):
        """Test GET /api/users/me/"""
        response = authenticated_client.get("/api/users/me/")

        assert response.status_code == status.HTTP_200_OK
        assert response.data["email"] == user.email
        assert response.data["display_name"] == user.display_name

    def test_update_current_user(self, authenticated_client, user):
        """Test PUT /api/users/update_profile/"""
        data = {"display_name": "Updated Name", "timezone": "America/New_York"}

        response = authenticated_client.put(
            "/api/users/update_profile/", data, format="json"
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.data["display_name"] == "Updated Name"

        user.refresh_from_db()
        assert user.display_name == "Updated Name"
        assert user.timezone == "America/New_York"

    def test_partial_update_current_user(self, authenticated_client, user):
        """Test PATCH /api/users/update_profile/"""
        data = {"display_name": "Partial Update"}

        response = authenticated_client.patch(
            "/api/users/update_profile/", data, format="json"
        )

        assert response.status_code == status.HTTP_200_OK
        user.refresh_from_db()
        assert user.display_name == "Partial Update"

    def test_update_preferences(self, authenticated_client, user):
        """Test PUT /api/users/notification-preferences/"""
        data = {"push_enabled": True, "weekly_summary": True, "dream_reminders": False}

        response = authenticated_client.put(
            "/api/users/notification-preferences/", data, format="json"
        )

        assert response.status_code == status.HTTP_200_OK

        user.refresh_from_db()
        assert user.notification_prefs["push_enabled"] is True
        assert user.notification_prefs["weekly_summary"] is True
        assert user.notification_prefs["dream_reminders"] is False

    def test_get_stats(self, authenticated_client, user):
        """Test GET /api/users/stats/"""
        response = authenticated_client.get("/api/users/stats/")

        assert response.status_code == status.HTTP_200_OK
        assert "total_dreams" in response.data
        assert "completed_dreams" in response.data
        assert "active_dreams" in response.data
        assert "total_tasks_completed" in response.data

    def test_unauthenticated_access(self, api_client):
        """Test unauthenticated access is denied"""
        response = api_client.get("/api/users/me/")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED


# ---------------------------------------------------------------------------
# Streak Service Tests
# ---------------------------------------------------------------------------


class TestStreakService:
    """Test StreakService logic."""

    def test_xp_multiplier_tiers(self):
        """Test XP multiplier returns correct values per streak tier."""
        from apps.users.streak_service import StreakService

        assert StreakService.get_xp_multiplier(0) == 1.0
        assert StreakService.get_xp_multiplier(6) == 1.0
        assert StreakService.get_xp_multiplier(7) == 1.5
        assert StreakService.get_xp_multiplier(29) == 1.5
        assert StreakService.get_xp_multiplier(30) == 2.0
        assert StreakService.get_xp_multiplier(99) == 2.0
        assert StreakService.get_xp_multiplier(100) == 3.0
        assert StreakService.get_xp_multiplier(500) == 3.0

    def test_record_activity_starts_streak(self, user):
        """Test recording first activity starts a streak of 1."""
        from apps.users.streak_service import StreakService

        assert user.streak_days == 0
        assert user.streak_updated_at is None

        StreakService.record_activity(user, "task_completion")

        user.refresh_from_db()
        assert user.streak_days == 1
        assert user.streak_updated_at is not None

    def test_record_activity_consecutive_day_increments(self, user):
        """Test recording activity on consecutive days increments streak."""
        from datetime import date, timedelta

        from apps.users.streak_service import StreakService

        yesterday = date.today() - timedelta(days=1)
        user.streak_days = 5
        user.streak_updated_at = yesterday
        user.save(update_fields=["streak_days", "streak_updated_at"])

        StreakService.record_activity(user, "task_completion")

        user.refresh_from_db()
        assert user.streak_days == 6

    def test_record_activity_gap_resets_streak(self, user):
        """Test recording activity after a 2+ day gap resets streak to 1."""
        from datetime import date, timedelta

        from apps.users.streak_service import StreakService

        three_days_ago = date.today() - timedelta(days=3)
        user.streak_days = 10
        user.streak_updated_at = three_days_ago
        user.save(update_fields=["streak_days", "streak_updated_at"])

        StreakService.record_activity(user, "check_in")

        user.refresh_from_db()
        assert user.streak_days == 1

    def test_record_activity_idempotent_same_day(self, user):
        """Test recording activity twice on the same day doesn't double-increment."""
        from apps.users.streak_service import StreakService

        StreakService.record_activity(user, "task_completion")
        user.refresh_from_db()
        assert user.streak_days == 1

        StreakService.record_activity(user, "focus_timer")
        user.refresh_from_db()
        assert user.streak_days == 1  # should still be 1

    def test_record_activity_updates_longest_streak(self, user):
        """Test that longest_streak is updated when surpassed."""
        from datetime import date, timedelta

        from apps.users.streak_service import StreakService

        yesterday = date.today() - timedelta(days=1)
        user.streak_days = 5
        user.longest_streak = 5
        user.streak_updated_at = yesterday
        user.save(
            update_fields=["streak_days", "longest_streak", "streak_updated_at"]
        )

        StreakService.record_activity(user, "task_completion")

        user.refresh_from_db()
        assert user.streak_days == 6
        assert user.longest_streak == 6

    def test_streak_freeze_requires_premium(self, user):
        """Test streak freeze is rejected for free users."""
        from apps.users.streak_service import StreakService

        user.streak_days = 5
        user.save(update_fields=["streak_days"])

        result = StreakService.use_streak_freeze(user)
        assert result["success"] is False
        assert "premium" in result["message"].lower()

    def test_streak_freeze_works_for_premium(self, premium_user):
        """Test streak freeze works for premium users."""
        from apps.users.streak_service import StreakService

        premium_user.streak_days = 5
        premium_user.save(update_fields=["streak_days"])

        GamificationProfile.objects.get_or_create(
            user=premium_user, defaults={"streak_jokers": 3}
        )

        result = StreakService.use_streak_freeze(premium_user)
        assert result["success"] is True
        assert "freeze_count" in result

    def test_streak_freeze_rejected_zero_streak(self, premium_user):
        """Test streak freeze is rejected when streak is 0."""
        from apps.users.streak_service import StreakService

        premium_user.streak_days = 0
        premium_user.save(update_fields=["streak_days"])

        result = StreakService.use_streak_freeze(premium_user)
        assert result["success"] is False
        assert "no active streak" in result["message"].lower()

    def test_streak_summary(self, user):
        """Test get_streak_summary returns correct structure."""
        from apps.users.streak_service import StreakService

        user.streak_days = 10
        user.longest_streak = 15
        user.save(update_fields=["streak_days", "longest_streak"])

        summary = StreakService.get_streak_summary(user)

        assert summary["current_streak"] == 10
        assert summary["longest_streak"] == 15
        assert summary["xp_multiplier"] == 1.5
        assert summary["next_milestone"] == 14
        assert summary["milestones"] == [7, 14, 30, 60, 90, 180, 365]

    def test_next_milestone(self):
        """Test _next_milestone returns correct next milestone."""
        from apps.users.streak_service import StreakService

        assert StreakService._next_milestone(0) == 7
        assert StreakService._next_milestone(7) == 14
        assert StreakService._next_milestone(14) == 30
        assert StreakService._next_milestone(365) is None

    def test_reset_broken_streaks(self, user):
        """Test reset_broken_streaks resets overdue streaks."""
        from datetime import date, timedelta

        from apps.users.streak_service import StreakService

        # Set streak_updated_at to 3 days ago (broken)
        three_days_ago = date.today() - timedelta(days=3)
        user.streak_days = 10
        user.streak_updated_at = three_days_ago
        user.save(update_fields=["streak_days", "streak_updated_at"])

        result = StreakService.reset_broken_streaks()
        assert result["reset"] >= 1

        user.refresh_from_db()
        assert user.streak_days == 0

    def test_calendar_heatmap(self, user):
        """Test get_calendar_heatmap returns correct structure."""
        from apps.users.streak_service import StreakService

        heatmap = StreakService.get_calendar_heatmap(user, days=7)
        assert len(heatmap) == 7
        for entry in heatmap:
            assert "date" in entry
            assert "count" in entry
            assert "level" in entry


class TestStreakEndpoints:
    """Test streak API endpoints."""

    def test_get_streak_details(self, authenticated_client):
        """Test GET /api/users/streak-details/"""
        response = authenticated_client.get("/api/users/streak-details/")
        assert response.status_code == status.HTTP_200_OK
        assert "current_streak" in response.data
        assert "longest_streak" in response.data
        assert "streak_history" in response.data
        assert "freeze_count" in response.data

    def test_get_streaks(self, authenticated_client):
        """Test GET /api/users/streaks/"""
        response = authenticated_client.get("/api/users/streaks/")
        assert response.status_code == status.HTTP_200_OK
        assert "current_streak" in response.data
        assert "xp_multiplier" in response.data
        assert "milestones" in response.data
        assert "streak_history" in response.data

    def test_get_streaks_calendar(self, authenticated_client):
        """Test GET /api/users/streaks/calendar/"""
        response = authenticated_client.get("/api/users/streaks/calendar/?days=7")
        assert response.status_code == status.HTTP_200_OK
        assert "heatmap" in response.data
        assert len(response.data["heatmap"]) == 7

    def test_streak_freeze_unauthorized(self, authenticated_client):
        """Test POST /api/users/streaks/freeze/ rejected for free user."""
        response = authenticated_client.post("/api/users/streaks/freeze/")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
