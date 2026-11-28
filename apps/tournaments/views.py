from collections import Counter
from datetime import timedelta
import random
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.progression.engine import compute_level_info, get_or_create_profile, recalculate_reputation
from .models import TournamentLobby, TournamentMessage, TournamentParticipant, TournamentTask

DEFAULT_ARENA_TASKS = [
    {
        "code": "audit_swift",
        "en": "Cross-check SWIFT beneficiary IBAN checksum",
        "ru": "Сверить контрольную сумму IBAN получателя в SWIFT",
        "uz": "SWIFT oluvchi IBAN nazorat raqamini solishtirish",
        "xp": 35,
    },
    {
        "code": "verify_dmarc",
        "en": "Inspect sender SPF/DMARC signature alignment",
        "ru": "Проверить подпись SPF/DMARC отправителя письма",
        "uz": "Xat yuboruvchisining SPF/DMARC imzosini tekshirish",
        "xp": 40,
    },
    {
        "code": "freeze_escrow",
        "en": "Lock unauthorized transit account transfer",
        "ru": "Заблокировать вывод средств на транзитный счет",
        "uz": "Ruxsatsiz tranzit hisob o'tkazmasini muzlatish",
        "xp": 45,
    },
]

BOT_CHAT_REPLIES = {
    "uz": [
        "Men SWIFT rekvizitlarini tekshiryapman, kim oxirgi invoysni tasdiqlagan?",
        "Diqqat qilinglar, bitta tranzit hisob raqami ro'yxatdan o'tmagan ko'rinyapti.",
        "Hamma o'z bo'limidagi oxirgi avtorizatsiya logini aytsin!",
        "Nega buncha shoshilyapsizlar? Kelinglar, avval muhrni tekshiraylik.",
    ],
    "ru": [
        "Я сверяю реквизиты SWIFT, кто одобрил последний инвойс?",
        "Обратите внимание: транзитный счет не совпадает с базой поставщиков.",
        "Пусть каждый назовет статус проверки своего узла!",
        "Не спешите голосовать, давайте проверим журнал доступа.",
    ],
    "en": [
        "Checking the SWIFT ledger now — who signed off on the last vendor invoice?",
        "Heads up: the transit account doesn't match our verified vendor registry.",
        "Everyone share your node audit status before we call a vote.",
        "Hold on, don't rush the lock — let's inspect the access timestamp first.",
    ],
}


def serialize_lobby(lobby: TournamentLobby, viewer_username: str = "", lang: str = "uz") -> dict:
    participants = list(lobby.participants.all())
    my_part = next((p for p in participants if p.username == viewer_username), None)
    reveal_roles = lobby.status == TournamentLobby.Status.COMPLETED

    rem_seconds = 0
    if lobby.ends_at and lobby.status in (TournamentLobby.Status.ACTIVE, TournamentLobby.Status.VOTING):
        rem_seconds = max(0, int((lobby.ends_at - timezone.now()).total_seconds()))

    return {
        "id": str(lobby.id),
        "code": lobby.code,
        "title": lobby.title,
        "host_username": lobby.host.username,
        "max_players": lobby.max_players,
        "status": lobby.status,
        "winner_team": lobby.winner_team,
        "accused_username": lobby.accused_username,
        "remaining_seconds": rem_seconds,
        "my_secret_role": my_part.secret_role if my_part else "bank_staff",
        "participants": [
            {
                "username": p.username,
                "is_bot": p.is_bot,
                "xp_earned": p.xp_earned,
                "has_voted": bool(p.voted_suspect),
                "revealed_role": p.secret_role if reveal_roles else None,
            }
            for p in participants
        ],
        "tasks": [
            {
                "id": t.id,
                "code": t.code,
                "title": getattr(t, f"title_{lang}", t.title_en),
                "reward_xp": t.reward_xp,
                "completed_by": t.completed_by or [],
            }
            for t in lobby.tasks.all()
        ],
        "messages": [
            {
                "id": m.id,
                "sender": m.sender_name,
                "type": m.message_type,
                "content": m.content,
                "time": m.created_at.strftime("%H:%M"),
            }
            for m in lobby.messages.all()[max(0, lobby.messages.count() - 40) :]
        ],
    }


def _broadcast_state(lobby: TournamentLobby):
    channel_layer = get_channel_layer()
    if channel_layer:
        async_to_sync(channel_layer.group_send)(
            f"lobby_{lobby.code}",
            {"type": "broadcast_lobby", "lobby": serialize_lobby(lobby)},
        )


class CreateLobbyView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        lang = request.data.get("language") or request.user.language or "uz"
        title = str(request.data.get("title") or "Operation: Phantom Invoice")[:100]
        lobby = TournamentLobby.objects.create(host=request.user, title=title)
        uname = request.user.display_name or request.user.username
        TournamentParticipant.objects.create(lobby=lobby, user=request.user, username=uname)
        for td in DEFAULT_ARENA_TASKS:
            TournamentTask.objects.create(
                lobby=lobby,
                code=td["code"],
                title_en=td["en"],
                title_ru=td["ru"],
                title_uz=td["uz"],
                reward_xp=td["xp"],
            )
        TournamentMessage.objects.create(
            lobby=lobby,
            sender_name="SYSTEM",
            message_type="system",
            content=f"Squad room {lobby.code} initialized.",
        )
        return Response(
            {"lobby": serialize_lobby(lobby, viewer_username=uname, lang=lang)},
            status=status.HTTP_201_CREATED,
        )


class JoinLobbyView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, code: str):
        lang = request.data.get("language") or request.user.language or "uz"
        lobby = TournamentLobby.objects.filter(code__iexact=code.strip()).first()
        if not lobby:
            return Response({"detail": "Lobby topilmadi."}, status=status.HTTP_404_NOT_FOUND)

        add_bot = bool(request.data.get("add_bot", False))
        if add_bot:
            if lobby.participants.count() >= lobby.max_players:
                return Response({"detail": "Lobby to'lgan."}, status=status.HTTP_400_BAD_REQUEST)
            bot_names = ["Analyst_Sardor", "Compliance_Nilufar", "Auditor_Timur", "SecOps_Kamola"]
            existing = set(lobby.participants.values_list("username", flat=True))
            avail = [b for b in bot_names if b not in existing]
            bname = avail[0] if avail else f"Bot_{random.randint(10, 99)}"
            TournamentParticipant.objects.create(lobby=lobby, username=bname, is_bot=True)
        else:
            uname = request.user.display_name or request.user.username
            if not lobby.participants.filter(username=uname).exists():
                if lobby.participants.count() >= lobby.max_players:
                    return Response({"detail": "Lobby to'lgan."}, status=status.HTTP_400_BAD_REQUEST)
                TournamentParticipant.objects.create(lobby=lobby, user=request.user, username=uname)

        _broadcast_state(lobby)
        viewer = request.user.display_name or request.user.username
        return Response({"lobby": serialize_lobby(lobby, viewer_username=viewer, lang=lang)})


class LobbyDetailView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, code: str):
        lang = request.query_params.get("lang") or request.user.language or "uz"
        lobby = TournamentLobby.objects.filter(code__iexact=code.strip()).first()
        if not lobby:
            return Response({"detail": "Lobby not found."}, status=status.HTTP_404_NOT_FOUND)
        viewer = request.user.display_name or request.user.username
        return Response({"lobby": serialize_lobby(lobby, viewer_username=viewer, lang=lang)})


class StartArenaView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, code: str):
        lang = request.data.get("language") or request.user.language or "uz"
        lobby = TournamentLobby.objects.filter(code__iexact=code.strip()).first()
        if not lobby:
            return Response({"detail": "Lobby not found."}, status=status.HTTP_404_NOT_FOUND)

        # Auto-fill up to at least 4 operatives with AI squadmates for solo testing/play!
        bot_pool = ["Analyst_Sardor", "Auditor_Nilufar", "SecOps_Timur", "RiskLead_Madina"]
        existing = set(lobby.participants.values_list("username", flat=True))
        for bname in bot_pool:
            if lobby.participants.count() >= 4:
                break
            if bname not in existing:
                TournamentParticipant.objects.create(lobby=lobby, username=bname, is_bot=True)

        parts = list(lobby.participants.all())
        impostor = random.choice(parts)
        for p in parts:
            p.secret_role = "fraudster" if p.id == impostor.id else "bank_staff"
            p.save(update_fields=["secret_role"])

        now = timezone.now()
        lobby.status = TournamentLobby.Status.ACTIVE
        lobby.started_at = now
        lobby.ends_at = now + timedelta(minutes=4)
        lobby.save()

        TournamentMessage.objects.create(
            lobby=lobby,
            sender_name="SYSTEM",
            message_type="system",
            content="Investigation live! One operative inside this room is an infiltrated Fraudster.",
        )
        _broadcast_state(lobby)
        viewer = request.user.display_name or request.user.username
        return Response({"lobby": serialize_lobby(lobby, viewer_username=viewer, lang=lang)})


class ArenaActionView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, code: str):
        lang = request.data.get("language") or request.user.language or "uz"
        lobby = TournamentLobby.objects.filter(code__iexact=code.strip()).first()
        if not lobby:
            return Response({"detail": "Lobby not found."}, status=status.HTTP_404_NOT_FOUND)

        uname = request.user.display_name or request.user.username
        part = lobby.participants.filter(username=uname).first()
        action = request.data.get("action")  # complete_task | chat | vote_suspect

        if action == "complete_task" and part:
            task_id = request.data.get("task_id")
            task = lobby.tasks.filter(id=task_id).first()
            if task and uname not in (task.completed_by or []):
                done = list(task.completed_by or [])
                done.append(uname)
                task.completed_by = done
                task.save(update_fields=["completed_by"])
                part.xp_earned += task.reward_xp
                part.save(update_fields=["xp_earned"])

        elif action == "chat":
            msg = str(request.data.get("content", "")).strip()
            if msg:
                TournamentMessage.objects.create(lobby=lobby, sender_name=uname, content=msg[:300])
                bots = list(lobby.participants.filter(is_bot=True))
                if bots:
                    bot = random.choice(bots)
                    lines = BOT_CHAT_REPLIES.get(lang, BOT_CHAT_REPLIES["uz"])
                    TournamentMessage.objects.create(
                        lobby=lobby, sender_name=bot.username, content=random.choice(lines)
                    )

        elif action == "vote_suspect" and part:
            suspect = str(request.data.get("suspect_username", "")).strip()
            part.voted_suspect = suspect
            part.save(update_fields=["voted_suspect"])

            # Bots cast intelligent votes too so solo/small-group rounds conclude cleanly
            fraudster_p = lobby.participants.filter(secret_role="fraudster").first()
            all_names = [p.username for p in lobby.participants.all()]
            for bp in lobby.participants.filter(is_bot=True, voted_suspect=""):
                if bp.secret_role == "fraudster":
                    others = [n for n in all_names if n != bp.username]
                    bp.voted_suspect = random.choice(others) if others else suspect
                else:
                    # 65% chance bot spots the real fraudster
                    bp.voted_suspect = (
                        fraudster_p.username
                        if (fraudster_p and random.random() < 0.65)
                        else random.choice(all_names)
                    )
                bp.save(update_fields=["voted_suspect"])

            votes = [
                p.voted_suspect for p in lobby.participants.all() if p.voted_suspect
            ]
            if len(votes) >= lobby.participants.count():
                most_common_suspect, _ = Counter(votes).most_common(1)[0]
                lobby.accused_username = most_common_suspect
                lobby.status = TournamentLobby.Status.COMPLETED
                caught_fraudster = fraudster_p and most_common_suspect == fraudster_p.username
                lobby.winner_team = "bank_staff" if caught_fraudster else "fraudster"
                lobby.save()

                # Award XP & Layer 3 Community Contribution to real players!
                for rp in lobby.participants.select_related("user").filter(user__isnull=False):
                    prof = get_or_create_profile(rp.user)
                    won = (rp.secret_role == lobby.winner_team)
                    bonus_xp = rp.xp_earned + (80 if won else 25)
                    prof.total_xp += bonus_xp
                    prof.current_level = compute_level_info(prof.total_xp)["level"]
                    prof.community_challenges_completed += 1
                    prof.save()
                    recalculate_reputation(prof, force=True)

        _broadcast_state(lobby)
        return Response({"lobby": serialize_lobby(lobby, viewer_username=uname, lang=lang)})
