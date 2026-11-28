from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APIClient


class CactusEnterpriseBackendTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed_cactus", demo=True)

    def setUp(self):
        self.client = APIClient()

    def test_full_gdd_flow_progressive_curriculum_no_xp_farming_and_once_per_day_streak(self):
        # 1. Guest Auth
        res_first_guest = self.client.post("/api/v1/auth/guest/", {"language": "uz"}, format="json")
        self.assertEqual(res_first_guest.status_code, 201)
        res = self.client.post("/api/v1/auth/guest/", {"language": "uz"}, format="json")
        self.assertEqual(res.status_code, 201)
        token = res.data["tokens"]["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

        # 2. Calibration Submit
        cal_res = self.client.post(
            "/api/v1/progression/calibrate/",
            {"q1_id": "specialist", "q2_id": "strict"},
            format="json",
        )
        self.assertEqual(cal_res.status_code, 200)
        self.assertGreaterEqual(cal_res.data["user"]["stats"]["awareness"], 10)
        self.assertGreaterEqual(cal_res.data["user"]["stats"]["resilience"], 10)

        # 3. 20 Progressive Beginner-to-Pro Scenarios Sorted by Unit & Step!
        scen_res = self.client.get("/api/v1/scenarios/")
        self.assertEqual(scen_res.status_code, 200)
        scenarios = scen_res.data["scenarios"]
        self.assertEqual(len(scenarios), 20)
        self.assertEqual(scenarios[0]["slug"], "u1-sms-prize")
        self.assertEqual(scenarios[0]["unit_number"], 1)
        self.assertFalse(scenarios[0]["completed"])

        # Verify OpenAPI Swagger UI & Schema render cleanly
        self.assertEqual(self.client.get("/api/docs/").status_code, 200)
        self.assertEqual(self.client.get("/api/schema/").status_code, 200)

        first_task = scenarios[0]
        second_task = scenarios[1]

        # 4A. Solve Task 1 for the FIRST time -> Awards XP + Streak Extended Today = True!
        start_1 = self.client.post(
            "/api/v1/game/start/",
            {"template_id": first_task["id"], "language": "uz"},
            format="json",
        )
        self.assertEqual(start_1.status_code, 201)
        sid_1 = start_1.data["session"]["session_id"]

        self.client.post(
            f"/api/v1/game/{sid_1}/action/",
            {"action_type": "spot_clue", "clue_id": "c1"},
            format="json",
        )
        verdict_1 = self.client.post(
            f"/api/v1/game/{sid_1}/verdict/",
            {"verdict": "fraudster", "tactic_code": "domain_spoofing", "duration_seconds": 25},
            format="json",
        )
        self.assertEqual(verdict_1.status_code, 200)
        self.assertTrue(verdict_1.data["verdict_correct"])
        self.assertGreater(verdict_1.data["xp_earned"], 0)
        self.assertTrue(verdict_1.data["streak_extended_today"])
        self.assertFalse(verdict_1.data["is_repeat_practice"])
        xp_after_first = verdict_1.data["user"]["stats"]["total_xp"]

        # 4B. Re-play Task 1 AGAIN -> 0 XP, 0 Level/ELO inflation, is_repeat_practice = True!
        start_repeat = self.client.post(
            "/api/v1/game/start/",
            {"template_id": first_task["id"], "language": "uz"},
            format="json",
        )
        sid_repeat = start_repeat.data["session"]["session_id"]
        verdict_repeat = self.client.post(
            f"/api/v1/game/{sid_repeat}/verdict/",
            {"verdict": "fraudster", "duration_seconds": 15},
            format="json",
        )
        self.assertEqual(verdict_repeat.status_code, 200)
        self.assertEqual(verdict_repeat.data["xp_earned"], 0)
        self.assertTrue(verdict_repeat.data["is_repeat_practice"])
        self.assertFalse(verdict_repeat.data["streak_extended_today"])
        self.assertEqual(verdict_repeat.data["user"]["stats"]["total_xp"], xp_after_first)

        # 4C. Solve Task 2 on the SAME day -> Awards XP, but streak_extended_today = False!
        start_2 = self.client.post(
            "/api/v1/game/start/",
            {"template_id": second_task["id"], "language": "uz"},
            format="json",
        )
        sid_2 = start_2.data["session"]["session_id"]
        verdict_2 = self.client.post(
            f"/api/v1/game/{sid_2}/verdict/",
            {"verdict": "fraudster", "duration_seconds": 20},
            format="json",
        )
        self.assertEqual(verdict_2.status_code, 200)
        self.assertGreater(verdict_2.data["xp_earned"], 0)
        self.assertFalse(verdict_2.data["streak_extended_today"])

        # Confirm ScenarioListView now marks Task 1 & Task 2 as completed!
        scen_after = self.client.get("/api/v1/scenarios/").data["scenarios"]
        self.assertTrue(scen_after[0]["completed"])
        self.assertTrue(scen_after[1]["completed"])
        self.assertFalse(scen_after[2]["completed"])

        # 5. Voice Vishing Simulation
        v_start = self.client.post("/api/v1/voice/start/", {"language": "uz"}, format="json")
        self.assertEqual(v_start.status_code, 201)
        vid = v_start.data["voice_session_id"]
        v_expose = self.client.post(
            f"/api/v1/voice/{vid}/turn/",
            {"action": "expose_scam", "duration_seconds": 35},
            format="json",
        )
        self.assertEqual(v_expose.status_code, 200)
        self.assertTrue(v_expose.data["completed"])

        # 6. Multiplayer Tournament Arena Flow
        t_create = self.client.post("/api/v1/tournaments/create/", {"language": "uz"}, format="json")
        self.assertEqual(t_create.status_code, 201)
        code = t_create.data["lobby"]["code"]
        t_start = self.client.post(f"/api/v1/tournaments/{code}/start/", {}, format="json")
        self.assertEqual(t_start.status_code, 200)

        # 7. Security: AI server config endpoint is strictly locked to staff/superusers
        self.assertEqual(self.client.get("/api/v1/auth/ai-config/").status_code, 403)
        self.assertEqual(
            self.client.post("/api/v1/auth/ai-config/", {"gemini_api_key": "x"}, format="json").status_code,
            403,
        )


class GddP0IntegrityTests(TestCase):
    """P0 fixes: Resilience/Awareness growth integrity, server-side duration, Hall of Fame split."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_cactus", demo=True)

    def setUp(self):
        self.client = APIClient()
        res = self.client.post("/api/v1/auth/guest/", {"language": "en"}, format="json")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['tokens']['access']}")
        self.scenarios = self.client.get("/api/v1/scenarios/").data["scenarios"]

    def _fraud_template(self):
        from apps.scenarios.models import ScenarioTemplate

        return ScenarioTemplate.objects.filter(
            is_active=True, is_real_character=False, min_reputation_required=0, uses_urgency=True
        ).first()

    def test_resistance_pattern_matches_whole_words_only(self):
        from apps.gameplay.views import _is_resistance_reply

        self.assertTrue(_is_resistance_reply("I will verify this with the helpdesk"))
        self.assertTrue(_is_resistance_reply("Kodni bermayman"))
        self.assertTrue(_is_resistance_reply("Перезвоню по официальному номеру"))
        self.assertFalse(_is_resistance_reply("Please provide the video"))
        self.assertFalse(_is_resistance_reply("I know, okay"))

    def test_correct_verdict_without_resisting_gives_no_resilience(self):
        tpl = self._fraud_template()
        sid = self.client.post(
            "/api/v1/game/start/", {"template_id": str(tpl.id), "language": "en"}, format="json"
        ).data["session"]["session_id"]
        res = self.client.post(
            f"/api/v1/game/{sid}/verdict/",
            {"verdict": "fraudster", "tactic_code": tpl.primary_tactic_code, "duration_seconds": 5},
            format="json",
        )
        self.assertTrue(res.data["verdict_correct"])
        stats = {c["stat"] for c in res.data["stat_contributions"]}
        self.assertNotIn("resilience", stats)

    def test_tool_revealed_clue_does_not_grow_awareness(self):
        tpl = self._fraud_template()
        loc = tpl.translations.get("en", {})
        tool = next((t for t in loc.get("verification_tools", []) if t.get("reveals_clue_id")), None)
        if not tool:
            self.skipTest("seed template has no clue-revealing tool")
        sid = self.client.post(
            "/api/v1/game/start/", {"template_id": str(tpl.id), "language": "en"}, format="json"
        ).data["session"]["session_id"]
        self.client.post(
            f"/api/v1/game/{sid}/action/",
            {"action_type": "tool", "tool_code": tool["code"], "language": "en"},
            format="json",
        )
        res = self.client.post(
            f"/api/v1/game/{sid}/verdict/",
            {"verdict": "fraudster", "tactic_code": tpl.primary_tactic_code},
            format="json",
        )
        stats = {c["stat"] for c in res.data["stat_contributions"]}
        self.assertNotIn("awareness", stats)

    def test_client_duration_is_ignored(self):
        from apps.gameplay.models import GameSession

        tpl = self._fraud_template()
        sid = self.client.post(
            "/api/v1/game/start/", {"template_id": str(tpl.id), "language": "en"}, format="json"
        ).data["session"]["session_id"]
        self.client.post(
            f"/api/v1/game/{sid}/verdict/",
            {"verdict": "fraudster", "duration_seconds": 99999},
            format="json",
        )
        self.assertLess(GameSession.objects.get(id=sid).duration_seconds, 60)

    def test_untouchable_synergy_does_not_grant_mythic_hall_of_fame(self):
        from apps.accounts.models import User
        from apps.progression.engine import evaluate_and_award_achievements, get_or_create_profile
        from apps.progression.models import UserAchievement

        user = User.objects.filter(is_guest=True).order_by("-date_joined").first()
        profile = get_or_create_profile(user)
        profile.awareness = profile.intuition = profile.speed = profile.resilience = 50
        profile.reputation = 60
        profile.save()

        evaluate_and_award_achievements(profile)
        evaluate_and_award_achievements(profile)
        profile.refresh_from_db()

        self.assertIsNotNone(profile.untouchable_date)
        self.assertFalse(profile.hall_of_fame_unlocked)
        self.assertFalse(
            UserAchievement.objects.filter(user=user, achievement__code="hall_of_fame").exists()
        )
        hof = self.client.get("/api/v1/progression/leaderboards/").data["hall_of_fame"]
        mine = [r for r in hof if r["is_me"]]
        self.assertEqual(mine[0]["induction_reason"], "the_untouchable")


class GddP1SeasonsBoardsNotificationsTests(TestCase):
    """P1: seasonal boss + Serial Slayer, Newcomer-free boards, filtered feed, teammate notifications."""

    @classmethod
    def setUpTestData(cls):
        call_command("seed_cactus", demo=True)

    def _guest(self):
        client = APIClient()
        res = client.post("/api/v1/auth/guest/", {"language": "en"}, format="json")
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {res.data['tokens']['access']}")
        from apps.accounts.models import User

        return client, User.objects.get(username=res.data["user"]["username"])

    def test_curriculum_has_no_boss_and_seasonal_boss_is_rep_gated(self):
        client, _ = self._guest()
        data = client.get("/api/v1/scenarios/").data
        self.assertEqual(len(data["scenarios"]), 20)
        self.assertFalse(any(s["is_boss_scenario"] for s in data["scenarios"]))
        # Every curriculum card carries its own unit; the boss card has none (never lands in Unit 1)
        self.assertTrue(all(isinstance(s["unit_number"], int) for s in data["scenarios"]))
        self.assertIsNone(data["seasonal_boss"]["unit_number"])
        boss = data["seasonal_boss"]
        self.assertIsNotNone(boss)
        self.assertTrue(boss["season_active"])
        self.assertEqual(boss["min_reputation_required"], 80)
        self.assertTrue(boss["locked_by_reputation"])
        res = client.post("/api/v1/game/start/", {"template_id": boss["id"]}, format="json")
        self.assertEqual(res.status_code, 403)

    def test_boss_outside_its_season_is_blocked(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.progression.engine import get_or_create_profile
        from apps.scenarios.models import Season

        client, user = self._guest()
        prof = get_or_create_profile(user)
        prof.reputation = 90
        prof.reputation_updated_at = timezone.now()
        prof.save()
        boss_id = client.get("/api/v1/scenarios/").data["seasonal_boss"]["id"]
        Season.objects.filter(number=1).update(ends_on=timezone.localdate() - timedelta(days=1))
        res = client.post("/api/v1/game/start/", {"template_id": boss_id}, format="json")
        self.assertEqual(res.status_code, 403)
        self.assertIsNone(client.get("/api/v1/scenarios/").data["seasonal_boss"])

    def test_serial_slayer_needs_three_consecutive_seasons(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.progression.engine import get_or_create_profile
        from apps.scenarios.models import ScenarioTemplate, Season

        client, user = self._guest()
        prof = get_or_create_profile(user)
        prof.reputation = 90
        prof.reputation_updated_at = timezone.now()
        prof.save()
        boss1 = ScenarioTemplate.objects.get(slug="boss-operation-chimera")
        today = timezone.localdate()

        def win(tpl):
            # Keep the player at Rep 90 (past placement, so no forced reputation recalculation)
            type(prof).objects.filter(pk=prof.pk).update(
                reputation=90, total_games=10, placement_games_played=5,
                reputation_updated_at=timezone.now(),
            )
            sid = client.post("/api/v1/game/start/", {"template_id": str(tpl.id)}, format="json").data[
                "session"
            ]["session_id"]
            client.post(
                f"/api/v1/game/{sid}/verdict/",
                {"verdict": "fraudster", "tactic_code": tpl.primary_tactic_code},
                format="json",
            )

        win(boss1)
        for n in (2, 3):
            # The previous season ends, the next one starts today with its own boss
            Season.objects.filter(number=n - 1).update(ends_on=today - timedelta(days=1))
            season = Season.objects.create(number=n, name=f"S{n}", starts_on=today, ends_on=today + timedelta(days=60))
            tpl = ScenarioTemplate.objects.get(pk=boss1.pk)
            tpl.pk = None
            tpl.id = None
            tpl.slug = f"boss-s{n}"
            tpl.season = season
            tpl.save()
            win(tpl)

        user.refresh_from_db()
        prof.refresh_from_db()
        self.assertEqual(prof.consecutive_boss_wins, 3)
        self.assertTrue(user.has_serial_slayer_title)

    def test_newcomers_hidden_from_other_players_boards(self):
        from apps.progression.engine import get_or_create_profile

        viewer, _ = self._guest()
        _, newcomer = self._guest()
        prof = get_or_create_profile(newcomer)
        prof.reputation = 15
        prof.save()
        boards = viewer.get("/api/v1/progression/leaderboards/").data
        self.assertIn("monthly", boards)
        for key in ("weekly", "monthly", "all_time"):
            names = {r["user_id"] for r in boards[key]}
            self.assertNotIn(str(newcomer.id), names, key)

    def test_teammate_notifications_and_org_scoped_feed(self):
        from apps.accounts.models import Organization
        from apps.progression.models import CityActivity

        alice_client, alice = self._guest()
        bob_client, bob = self._guest()
        other_org = Organization.objects.exclude(id=alice.organization_id).first()
        alice_client.post("/api/v1/progression/notifications/")  # seed events already read
        bob_client.post("/api/v1/progression/notifications/")
        CityActivity.objects.create(
            user=bob, organization=bob.organization, event_type="achievement",
            headline_en="Bob unlocked First Blood!", headline_ru="x", headline_uz="x",
            metadata={"achievement_code": "first_blood", "rarity": "common"},
        )
        if other_org:
            CityActivity.objects.create(
                user=bob, organization=other_org, event_type="achievement",
                headline_en="Other org event", headline_ru="x", headline_uz="x",
            )

        notes = alice_client.get("/api/v1/progression/notifications/?lang=en").data
        self.assertEqual(notes["unread_count"], 1)
        self.assertIn("Bob unlocked", notes["notifications"][0]["headline"])
        # Own achievements are never "teammate" notifications
        self.assertEqual(bob_client.get("/api/v1/progression/notifications/").data["unread_count"], 0)
        alice_client.post("/api/v1/progression/notifications/")
        self.assertEqual(alice_client.get("/api/v1/progression/notifications/").data["unread_count"], 0)

        feed = alice_client.get("/api/v1/progression/city-feed/?lang=en").data["events"]
        self.assertFalse(any(e["headline"] == "Other org event" for e in feed))


class ProductionSeedTests(TestCase):
    def test_seed_without_demo_creates_content_but_no_accounts(self):
        import os
        from unittest import mock

        from apps.accounts.models import Organization, User
        from apps.progression.models import Achievement
        from apps.scenarios.models import ScenarioTemplate, Season

        with mock.patch.dict(os.environ, {"DJANGO_SUPERUSER_USERNAME": "", "DJANGO_SUPERUSER_PASSWORD": ""}):
            call_command("seed_cactus")
        self.assertEqual(User.objects.count(), 0)
        self.assertEqual(Organization.objects.count(), 0)
        self.assertEqual(Achievement.objects.count(), 11)
        self.assertEqual(ScenarioTemplate.objects.filter(is_active=True, is_boss_scenario=False).count(), 20)
        self.assertTrue(Season.objects.filter(number=1).exists())

    def test_superuser_comes_from_environment(self):
        import os
        from unittest import mock

        from apps.accounts.models import User

        env = {"DJANGO_SUPERUSER_USERNAME": "hr-root", "DJANGO_SUPERUSER_PASSWORD": "s3cret-Pass-123"}
        with mock.patch.dict(os.environ, env):
            call_command("seed_cactus")
        admin = User.objects.get(username="hr-root")
        self.assertTrue(admin.is_superuser and admin.is_staff)
        self.assertTrue(admin.check_password("s3cret-Pass-123"))
        self.assertFalse(User.objects.filter(username="admin").exists())
