"""
monthly_notice_cog.py
1) 매달 1일, 관리자 채널에 "경고 차감 대상 유저 확인" 알림을 전송
2) 매일 오전 6시(KST), 서버 내 음성 채널을 훑어서
   - 사람이 있으면 → 아무 것도 안 함
   - 사람이 없으면 → 해당 음성 채널의 채팅 메시지를 전부 삭제
   (음성 채널에만 적용. 텍스트/포럼/스테이지 채널은 건드리지 않음)
"""

from __future__ import annotations
import os
from datetime import datetime, timezone, timedelta, time as dtime

import discord
from discord.ext import commands, tasks

# 한국 시간 기준
KST = timezone(timedelta(hours=9))

# ── 월간 알림 설정 ─────────────────────────────────────────────
# 매일 이 시각(KST)에 "오늘이 1일인지" 확인하고, 맞으면 알림을 보냄.
# 필요하면 환경변수로 시각을 바꿀 수 있음 (기본값: 매일 09:00 KST에 체크).
NOTICE_HOUR = int(os.getenv("MONTHLY_NOTICE_HOUR", 9))
NOTICE_MINUTE = int(os.getenv("MONTHLY_NOTICE_MINUTE", 0))
NOTICE_TIME = dtime(hour=NOTICE_HOUR, minute=NOTICE_MINUTE, tzinfo=KST)

NOTICE_MESSAGE = "새 달의 1일이 되었습니다. 경고 차감 대상 유저를 확인해 주세요."

# ── 음성 채널 채팅 정리 설정 ───────────────────────────────────
# 매일 이 시각(KST)에 음성 채널을 훑음 (기본값: 06:00 KST).
VOICE_CLEANUP_HOUR = int(os.getenv("VOICE_CLEANUP_HOUR", 6))
VOICE_CLEANUP_MINUTE = int(os.getenv("VOICE_CLEANUP_MINUTE", 0))
VOICE_CLEANUP_TIME = dtime(
    hour=VOICE_CLEANUP_HOUR, minute=VOICE_CLEANUP_MINUTE, tzinfo=KST
)


def _load_admin_channel_id() -> int | None:
    val = os.getenv("ADMINISTRATORS_ROOM_ID")
    return int(val) if val else None


def _load_guild_id() -> int | None:
    val = os.getenv("SOURCE_GUILD_ID")
    return int(val) if val else None


class MonthlyNoticeCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.admin_channel_id: int | None = _load_admin_channel_id()
        self.guild_id: int | None = _load_guild_id()
        self.check_monthly_notice.start()
        self.cleanup_empty_voice_chats.start()

    def cog_unload(self):
        self.check_monthly_notice.cancel()
        self.cleanup_empty_voice_chats.cancel()

    # ──────────────────────────────────────────────────────────
    # 1) 매달 1일 관리자 알림
    # ──────────────────────────────────────────────────────────
    # tasks.loop(time=...)는 discord.py가 매일 지정된 시각(타임존 포함)에
    # 자동으로 실행해 줌. 여기서는 그 시각에 "오늘이 1일인지"만 확인.
    @tasks.loop(time=NOTICE_TIME)
    async def check_monthly_notice(self):
        now_kst = datetime.now(KST)
        if now_kst.day != 1:
            return  # 매달 1일이 아니면 아무 것도 하지 않음

        if not self.admin_channel_id:
            print("[MonthlyNotice] ADMINISTRATORS_ROOM_ID가 설정되지 않아 알림을 보낼 수 없습니다.")
            return

        channel = self.bot.get_channel(self.admin_channel_id)
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(self.admin_channel_id)
            except Exception as e:
                print(f"[MonthlyNotice] 채널을 찾을 수 없습니다 (id={self.admin_channel_id}): {e}")
                return

        try:
            await channel.send(NOTICE_MESSAGE)
        except Exception as e:
            print(f"[MonthlyNotice] 메시지 전송 실패: {e}")

    @check_monthly_notice.before_loop
    async def before_check_monthly_notice(self):
        # 봇이 완전히 준비될 때까지 대기 (get_channel/fetch_channel이 정상 동작하도록)
        await self.bot.wait_until_ready()

    # ──────────────────────────────────────────────────────────
    # 2) 매일 06:00 빈 음성 채널 채팅 정리
    # ──────────────────────────────────────────────────────────
    @tasks.loop(time=VOICE_CLEANUP_TIME)
    async def cleanup_empty_voice_chats(self):
        if not self.guild_id:
            print("[VoiceCleanup] SOURCE_GUILD_ID가 설정되지 않아 정리를 건너뜁니다.")
            return

        guild = self.bot.get_guild(self.guild_id)
        if guild is None:
            print(f"[VoiceCleanup] 서버를 찾을 수 없습니다 (id={self.guild_id})")
            return

        # guild.voice_channels는 일반 음성 채널(VoiceChannel)만 반환
        # (텍스트/포럼/스테이지/카테고리는 포함되지 않음)
        for vc in guild.voice_channels:
            # 사람이 한 명이라도 있으면 건너뜀
            if vc.members:
                continue

            try:
                deleted = await vc.purge(limit=None)
                print(f"[VoiceCleanup] #{vc.name}: 메시지 {len(deleted)}개 삭제")
            except discord.Forbidden:
                print(
                    f"[VoiceCleanup] 권한 부족 — #{vc.name} "
                    f"('메시지 관리', '메시지 기록 보기' 권한 필요)"
                )
            except discord.HTTPException as e:
                print(f"[VoiceCleanup] 삭제 실패 — #{vc.name}: {e}")
            except Exception as e:
                # 한 채널에서 문제가 생겨도 나머지 채널은 계속 처리
                print(f"[VoiceCleanup] 예상치 못한 오류 — #{vc.name}: {e}")

    @cleanup_empty_voice_chats.before_loop
    async def before_cleanup_empty_voice_chats(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(MonthlyNoticeCog(bot))