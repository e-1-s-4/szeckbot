"""Social & community cog: Wrapped cards, Leaderboards, Privacy GDPR controls, Music Quiz, and Soundboard."""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import logging
import math
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from szeckbot.i18n import resolve_locale, resolve_user_locale, translate
from szeckbot.quiz import (
    STARTER_QUIZ_POOL,
    QuizGame,
    QuizManager,
    QuizQuestion,
    build_quiz_questions,
)
from szeckbot.security.moderation import is_text_channel_allowed
from szeckbot.ui.embeds import error_embed, info_embed, success_embed
from szeckbot.ui.wrapped import render_wrapped_card
from szeckbot.utils.formatting import format_duration
from szeckbot.utils.permissions import ensure_same_voice, is_dj_or_admin

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot

logger = logging.getLogger(__name__)

MAX_SOUNDBOARD_BYTES = 1_048_576  # 1 MiB
MAX_SOUNDBOARD_SECONDS = 10.0
ALLOWED_SOUNDBOARD_EXTS = frozenset({".mp3", ".wav", ".ogg", ".m4a", ".opus", ".flac"})
_SAFE_SLUG_RE = re.compile(r"[^a-z0-9_-]+")
__all__ = [
    "ALLOWED_SOUNDBOARD_EXTS",
    "MAX_SOUNDBOARD_BYTES",
    "MAX_SOUNDBOARD_SECONDS",
    "STARTER_QUIZ_POOL",
    "QuizGame",
    "QuizQuestion",
    "build_quiz_questions",
    "sanitize_clip_slug",
    "validate_soundboard_bytes",
]


def sanitize_clip_slug(name: str) -> str:
    slug = _SAFE_SLUG_RE.sub("-", name.strip().lower()).strip("-")
    return slug[:32] or "clip"


def validate_soundboard_bytes(filename: str, size_bytes: int) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_SOUNDBOARD_EXTS:
        raise ValueError(
            f"Unsupported audio format '{ext or 'none'}'. Allowed: {', '.join(sorted(ALLOWED_SOUNDBOARD_EXTS))}."
        )
    if size_bytes <= 0 or size_bytes > MAX_SOUNDBOARD_BYTES:
        raise ValueError("Soundboard clips must be between 1 byte and 1 MiB.")
    return ext


def probe_audio_duration_sync(file_path: Path) -> float:
    """Inspect local audio clip duration via ffprobe; raises ValueError if invalid/corrupt."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise ValueError("ffprobe binary is required on PATH to validate soundboard clips.")
    try:
        proc = subprocess.run(  # noqa: S603
            [
                ffprobe,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(file_path),
            ],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        raw = (proc.stdout or "").strip()
        dur = float(raw)
        if not math.isfinite(dur) or dur <= 0:
            raise ValueError("Audio clip has invalid or zero duration.")
        return dur
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Could not inspect audio duration: {exc}") from exc


def save_and_probe_clip_sync(
    sb_dir: Path, guild_id: int, slug: str, ext: str, raw_bytes: bytes
) -> tuple[Path, float]:
    resolved_dir = sb_dir.resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    dest = (resolved_dir / f"{guild_id}_{slug}{ext}").resolve()
    if not dest.is_relative_to(resolved_dir):
        raise ValueError("Invalid clip storage path.")
    dest.write_bytes(raw_bytes)
    try:
        dur = probe_audio_duration_sync(dest)
        if dur > MAX_SOUNDBOARD_SECONDS:
            raise ValueError(
                f"Clip is {dur:.1f}s long; maximum allowed is {MAX_SOUNDBOARD_SECONDS:.0f}s."
            )
        return dest, dur
    except Exception:
        with contextlib.suppress(OSError):
            dest.unlink(missing_ok=True)
        raise


def verify_clip_path_sync(sb_dir: Path, file_path: str) -> Path | None:
    resolved_dir = sb_dir.resolve()
    clip_path = Path(file_path).resolve()
    if not clip_path.is_relative_to(resolved_dir) or not clip_path.exists():
        return None
    return clip_path


def unlink_clip_sync(file_path: str) -> None:
    with contextlib.suppress(OSError):
        Path(file_path).unlink(missing_ok=True)


class _QuizOptionButton(discord.ui.Button["QuizRoundView"]):
    def __init__(self, idx: int, label_text: str) -> None:
        super().__init__(
            label=label_text,
            style=discord.ButtonStyle.secondary,
            custom_id=f"szeckbot:quiz:{idx}",
        )
        self._idx = idx

    async def callback(self, interaction: discord.Interaction) -> None:
        view = self.view
        if view is None:
            return
        uid = interaction.user.id
        if view.quiz_manager is not None:
            try:
                result = await view.quiz_manager.submit_answer(
                    view.game.guild_id,
                    uid,
                    interaction.user.display_name,
                    self._idx,
                )
            except LookupError as exc:
                await interaction.response.send_message(
                    embed=error_embed("Round Closed", str(exc)),
                    ephemeral=True,
                )
                return
            except ValueError as exc:
                await interaction.response.send_message(
                    embed=error_embed("Already Answered", str(exc)),
                    ephemeral=True,
                )
                return
            if result.correct:
                await interaction.response.send_message(
                    embed=success_embed("Correct!", f"+**{result.points_awarded}** points!"),
                    ephemeral=True,
                )
            else:
                await interaction.response.send_message(
                    embed=error_embed(
                        "Incorrect",
                        f"Correct answer: **{result.correct_answer}**.",
                    ),
                    ephemeral=True,
                )
            return

        if uid in view.answered_users:
            await interaction.response.send_message(
                embed=error_embed("Already Answered", "Wait for the next round!"),
                ephemeral=True,
            )
            return
        view.answered_users.add(uid)
        view.game.names[uid] = interaction.user.display_name
        if self._idx == view.question.correct_index:
            pts = 100 if view.first_winner_id is None else 50
            if view.first_winner_id is None:
                view.first_winner_id = uid
            view.game.scores[uid] = view.game.scores.get(uid, 0) + pts
            await interaction.response.send_message(
                embed=success_embed("Correct!", f"+**{pts}** points!"),
                ephemeral=True,
            )
        else:
            await interaction.response.send_message(
                embed=error_embed(
                    "Incorrect",
                    f"Correct answer: **{view.question.correct_answer}**.",
                ),
                ephemeral=True,
            )


class QuizRoundView(discord.ui.View):
    def __init__(
        self,
        question: QuizQuestion,
        game: QuizGame,
        *,
        quiz_manager: QuizManager | None = None,
    ) -> None:
        super().__init__(timeout=16.0)
        self.question = question
        self.game = game
        self.quiz_manager = quiz_manager
        self.answered_users: set[int] = set()
        self.first_winner_id: int | None = None
        labels = ("A", "B", "C", "D")
        for idx, opt in enumerate(question.options[:4]):
            self.add_item(_QuizOptionButton(idx, f"{labels[idx]}: {opt[:68]}"))


class PrivacyDeleteConfirmView(discord.ui.View):
    def __init__(self, bot: Szeckbot, user_id: int) -> None:
        super().__init__(timeout=45.0)
        self.bot = bot
        self.user_id = user_id

    @discord.ui.button(label="Confirm Permanent Delete", style=discord.ButtonStyle.danger)
    async def confirm_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[PrivacyDeleteConfirmView]
    ) -> None:
        loc = await resolve_user_locale(self.bot, interaction.user.id)
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                translate("privacy_only_requester_confirm", locale=loc), ephemeral=True
            )
            return
        counts = await self.bot.user_prefs_repo.delete_user_data(self.user_id)
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        total_deleted = sum(counts.values())
        await interaction.response.edit_message(
            embed=success_embed(
                translate("privacy_deleted_title", locale=loc),
                translate("privacy_deleted_body", locale=loc, count=total_deleted),
            ),
            view=self,
        )

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[PrivacyDeleteConfirmView]
    ) -> None:
        loc = await resolve_user_locale(self.bot, interaction.user.id)
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                embed=error_embed(
                    translate("not_your_action_title", locale=loc),
                    translate("privacy_only_requester_cancel", locale=loc),
                ),
                ephemeral=True,
            )
            return
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        await interaction.response.edit_message(
            embed=info_embed(
                translate("cancelled_title", locale=loc),
                translate("privacy_delete_cancelled", locale=loc),
            ),
            view=self,
        )


class SocialCog(commands.Cog):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot

    @app_commands.command(
        name="wrapped",
        description="Generate a visual PNG Wrapped summary card of top tracks, artists, and stats",
    )
    @app_commands.choices(
        period=[
            app_commands.Choice(name="Last 7 Days", value="week"),
            app_commands.Choice(name="Last 30 Days", value="month"),
            app_commands.Choice(name="Last 365 Days", value="year"),
            app_commands.Choice(name="All Time", value="all"),
        ],
        scope=[
            app_commands.Choice(name="My Stats", value="me"),
            app_commands.Choice(name="Server Stats", value="server"),
        ],
    )
    async def wrapped_cmd(
        self,
        interaction: discord.Interaction,
        period: app_commands.Choice[str] | None = None,
        scope: app_commands.Choice[str] | None = None,
    ) -> None:
        if interaction.guild is None:
            return
        await interaction.response.defer()
        p_val = period.value if period else "month"
        p_label = period.name if period else "Last 30 Days"
        s_val = scope.value if scope else "me"
        days_map = {"week": 7, "month": 30, "year": 365, "all": None}
        days = days_map.get(p_val, 30)

        target_uid = interaction.user.id if s_val == "me" else None
        subject_name = interaction.user.display_name if s_val == "me" else interaction.guild.name
        summary, top_provider = await self.bot.history_repo.get_wrapped_summary(
            guild_id=interaction.guild.id,
            user_id=target_uid,
            days=days,
            top_n=5,
        )
        streak = (
            await self.bot.history_repo.get_user_streak_days(
                interaction.user.id, guild_id=interaction.guild.id
            )
            if s_val == "me"
            else 0
        )

        png_bytes = await self.bot.executors.run_cpu(
            render_wrapped_card,
            subject_name=subject_name,
            period_label=p_label,
            summary=summary,
            top_provider=top_provider,
            streak_days=streak,
        )
        file = discord.File(io.BytesIO(png_bytes), filename="szeckbot-wrapped.png")
        embed = info_embed(
            f"Szeckbot Wrapped — {subject_name} ({p_label})",
            f"**Plays:** {summary.total_plays} • **Listen Time:** {format_duration(summary.total_duration_seconds)} • **Top Source:** `{top_provider}`",
        )
        embed.set_image(url="attachment://szeckbot-wrapped.png")
        await interaction.followup.send(embed=embed, file=file)

    @app_commands.command(
        name="leaderboard",
        description="View top server listeners or Music Quiz champions (respects privacy opt-out)",
    )
    @app_commands.choices(
        kind=[
            app_commands.Choice(name="Top Listeners", value="listeners"),
            app_commands.Choice(name="Music Quiz Standings", value="quiz"),
        ]
    )
    async def leaderboard_cmd(
        self,
        interaction: discord.Interaction,
        kind: app_commands.Choice[str] | None = None,
    ) -> None:
        if interaction.guild is None:
            return
        mode = kind.value if kind else "listeners"
        medals = ("🥇", "🥈", "🥉")
        if mode == "quiz":
            rows = await self.bot.quiz_repo.get_leaderboard(interaction.guild.id, limit=10)
            if not rows:
                await interaction.response.send_message(
                    embed=info_embed(
                        "Music Quiz Leaderboard",
                        "No quiz games completed yet! Run `/quiz` to start.",
                    )
                )
                return
            lines = [
                f"{medals[i - 1] if i <= 3 else f'`#{i}`'} <@{r.user_id}> — **{r.points} pts** · `{r.wins}W / {r.games_played}G`"
                for i, r in enumerate(rows, start=1)
            ]
            embed = info_embed(
                f"Music Quiz Leaderboard — {interaction.guild.name}", "\n".join(lines)
            )
            if interaction.guild.icon:
                embed.set_thumbnail(url=interaction.guild.icon.url)
            await interaction.response.send_message(embed=embed)
            return

        rows_l = await self.bot.history_repo.get_guild_leaderboard(interaction.guild.id, limit=10)
        if not rows_l:
            await interaction.response.send_message(
                embed=info_embed(
                    "Server Listener Leaderboard", "No opted-in listening activity recorded yet."
                )
            )
            return
        lines_l = [
            f"{medals[i - 1] if i <= 3 else f'`#{i}`'} <@{uid}> — **{plays}** plays · `{format_duration(dur)}`"
            for i, (uid, plays, dur) in enumerate(rows_l, start=1)
        ]
        embed = info_embed(
            f"Top Listeners — {interaction.guild.name}",
            "\n".join(lines_l),
        )
        if interaction.guild.icon:
            embed.set_thumbnail(url=interaction.guild.icon.url)
        await interaction.response.send_message(embed=embed)

    @app_commands.command(
        name="quiz",
        description="Start a multiplayer Music Trivia quiz round from server playlists and history",
    )
    @app_commands.describe(rounds="Number of trivia rounds (1-10)")
    async def quiz_cmd(
        self,
        interaction: discord.Interaction,
        rounds: app_commands.Range[int, 1, 10] = 5,
    ) -> None:
        if interaction.guild is None:
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted",
                    translate(
                        "channel_not_allowed",
                        locale=resolve_locale(prefs.locale, settings.locale),
                    ),
                ),
                ephemeral=True,
            )
            return
        if self.bot.quiz_manager.is_active(interaction.guild.id):
            await interaction.response.send_message(
                embed=error_embed(
                    "Quiz Active", "A Music Trivia game is already running in this server!"
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer()
        try:
            sess = await self.bot.quiz_manager.create_session(
                interaction.guild.id,
                interaction.user.id,
                rounds=rounds,
            )
        except RuntimeError as exc:
            await interaction.followup.send(
                embed=error_embed("Quiz Active", str(exc)),
                ephemeral=True,
            )
            return

        try:
            game = sess.game
            questions = game.questions

            await interaction.followup.send(
                embed=info_embed(
                    "Music Trivia Starting!",
                    f"**{len(questions)}** rounds — First correct answer earns **100 pts**, others earn **50 pts**.",
                )
            )
            channel = interaction.channel
            if not isinstance(channel, discord.abc.Messageable):
                return

            for r_idx, q in enumerate(questions, start=1):
                await self.bot.quiz_manager.begin_round(interaction.guild.id, r_idx)
                view = QuizRoundView(q, game, quiz_manager=self.bot.quiz_manager)
                deadline_ts = int(time.time() + 15)
                msg = await channel.send(
                    embed=info_embed(
                        f"🎵 Music Trivia · Round {r_idx}/{len(questions)}",
                        f"### {q.prompt}\n-# Ends <t:{deadline_ts}:R>  ·  First correct = **100 pts**",
                    ),
                    view=view,
                )
                await asyncio.sleep(15.0)
                for child in view.children:
                    if isinstance(child, discord.ui.Button):
                        child.disabled = True
                _, fastest_uid = await self.bot.quiz_manager.reveal_round(interaction.guild.id)
                winner_note = (
                    f"🏆 Fastest: <@{fastest_uid}>"
                    if fastest_uid
                    else "⏱️ Time's up — no one answered correctly."
                )
                with contextlib.suppress(Exception):
                    await msg.edit(
                        embed=info_embed(
                            f"Round {r_idx} Answer: {q.correct_answer}",
                            winner_note,
                        ),
                        view=view,
                    )

            standings = await self.bot.quiz_manager.finish_session(interaction.guild.id)
            if standings:
                medals = ("🥇", "🥈", "🥉")
                board = "\n".join(
                    f"{medals[i - 1] if i <= 3 else f'`#{i}`'} {game.names.get(uid, f'<@{uid}>')} — **{pts} pts**"
                    for i, (uid, pts) in enumerate(standings[:10], start=1)
                )
            else:
                board = "No points scored this game."

            await channel.send(embed=success_embed("Music Trivia Finished!", board))
        finally:
            self.bot.quiz_manager.cleanup_session(interaction.guild.id)


class PrivacyCog(
    commands.GroupCog,
    name="privacy",
    description="Manage listening analytics opt-out, JSON export, and permanent personal data deletion",
):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    @app_commands.command(
        name="optout",
        description="Opt in or out of personal listening history and server leaderboards",
    )
    async def optout_cmd(self, interaction: discord.Interaction, enabled: bool) -> None:
        loc = await resolve_user_locale(self.bot, interaction.user.id)
        await self.bot.user_prefs_repo.update_preferences(
            interaction.user.id, analytics_opt_out=enabled
        )
        msg_key = "privacy_optout_on" if enabled else "privacy_optout_off"
        await interaction.response.send_message(
            embed=success_embed(
                translate("privacy_updated_title", locale=loc),
                translate(msg_key, locale=loc),
            ),
            ephemeral=True,
        )

    @app_commands.command(
        name="export", description="Export all of your stored Szeckbot personal data as JSON"
    )
    async def export_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_user_locale(self.bot, interaction.user.id)
        await interaction.response.defer(ephemeral=True)
        payload = await self.bot.user_prefs_repo.export_user_data(interaction.user.id)
        file = discord.File(
            io.BytesIO(json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")),
            filename=f"szeckbot-data-{interaction.user.id}.json",
        )
        await interaction.followup.send(
            embed=success_embed(
                translate("privacy_export_title", locale=loc),
                translate("privacy_export_body", locale=loc),
            ),
            file=file,
            ephemeral=True,
        )

    @app_commands.command(
        name="delete", description="Permanently delete your history, favorites, presets, and scores"
    )
    async def delete_cmd(self, interaction: discord.Interaction) -> None:
        loc = await resolve_user_locale(self.bot, interaction.user.id)
        view = PrivacyDeleteConfirmView(self.bot, interaction.user.id)
        await interaction.response.send_message(
            embed=info_embed(
                translate("privacy_delete_prompt_title", locale=loc),
                translate("privacy_delete_prompt_body", locale=loc),
            ),
            view=view,
            ephemeral=True,
        )


class SoundboardCog(
    commands.GroupCog,
    name="soundboard",
    description="Server soundboard clips (<= 1 MiB, <= 10s, disabled by default until admin enables)",
):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        super().__init__()

    def _soundboard_dir(self) -> Path:
        return self.bot.config.db_path.parent / "soundboard"

    async def _soundboard_clip_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        if interaction.guild is None:
            return []
        clips = await self.bot.soundboard_repo.list_clips(interaction.guild.id)
        needle = current.strip().lower()
        choices: list[app_commands.Choice[str]] = []
        for clip in clips:
            if needle and needle not in clip.name.lower():
                continue
            choices.append(
                app_commands.Choice(
                    name=f"{clip.name} ({clip.duration_seconds:.1f}s)"[:100],
                    value=clip.name,
                )
            )
            if len(choices) >= 25:
                break
        return choices

    @app_commands.command(
        name="add",
        description="Upload a short audio clip (<= 1 MiB, <= 10s) to the server soundboard",
    )
    async def add_cmd(
        self,
        interaction: discord.Interaction,
        name: str,
        file: discord.Attachment,
    ) -> None:
        if interaction.guild is None:
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted",
                    translate(
                        "channel_not_allowed",
                        locale=resolve_locale(prefs.locale, settings.locale),
                    ),
                ),
                ephemeral=True,
            )
            return
        if not settings.soundboard_enabled:
            await interaction.response.send_message(
                embed=error_embed(
                    "Soundboard Disabled",
                    "Soundboard is disabled by default. Admins can enable it via `/settings soundboard enabled:True`.",
                ),
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)
        try:
            ext = validate_soundboard_bytes(file.filename, file.size)
            raw_bytes = await file.read()
            if len(raw_bytes) > MAX_SOUNDBOARD_BYTES:
                raise ValueError("Clip exceeds 1 MiB size limit.")

            slug = sanitize_clip_slug(name)
            dest, dur = await self.bot.executors.run_cpu(
                save_and_probe_clip_sync,
                self._soundboard_dir(),
                interaction.guild.id,
                slug,
                ext,
                raw_bytes,
            )
            try:
                clip = await self.bot.soundboard_repo.add_clip(
                    guild_id=interaction.guild.id,
                    name=slug,
                    file_path=str(dest),
                    duration_seconds=round(dur, 2),
                    size_bytes=len(raw_bytes),
                    added_by=interaction.user.id,
                )
            except Exception:
                await self.bot.executors.run_cpu(unlink_clip_sync, str(dest))
                raise

            await interaction.followup.send(
                embed=success_embed(
                    "Soundboard Clip Added",
                    f"Saved **{clip.name}** (`{clip.duration_seconds:.1f}s`, `{clip.size_bytes // 1024} KiB`).",
                ),
                ephemeral=True,
            )
        except ValueError as exc:
            await interaction.followup.send(
                embed=error_embed("Upload Rejected", str(exc)), ephemeral=True
            )

    @app_commands.command(
        name="play", description="Play a saved soundboard clip without disturbing the queue"
    )
    @app_commands.autocomplete(name=_soundboard_clip_autocomplete)
    async def play_cmd(self, interaction: discord.Interaction, name: str) -> None:
        vc = await ensure_same_voice(interaction)
        if vc is None or interaction.guild is None:
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            prefs = await self.bot.user_prefs_repo.get_preferences(interaction.user.id)
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted",
                    translate(
                        "channel_not_allowed",
                        locale=resolve_locale(prefs.locale, settings.locale),
                    ),
                ),
                ephemeral=True,
            )
            return
        if not settings.soundboard_enabled:
            await interaction.response.send_message(
                embed=error_embed("Soundboard Disabled", "Soundboard is disabled in this server."),
                ephemeral=True,
            )
            return
        cd = self.bot.cooldowns.check(interaction.guild.id, interaction.user.id, "soundboard")
        if not cd.allowed:
            await interaction.response.send_message(
                embed=error_embed("Slow Down", f"Try again in {cd.retry_after:.1f}s."),
                ephemeral=True,
            )
            return
        clip = await self.bot.soundboard_repo.get_clip(
            interaction.guild.id, sanitize_clip_slug(name)
        )
        if clip is None:
            await interaction.response.send_message(
                embed=error_embed("Clip Not Found", f"No soundboard clip named **{name}**."),
                ephemeral=True,
            )
            return
        clip_path = await self.bot.executors.run_cpu(
            verify_clip_path_sync, self._soundboard_dir(), clip.file_path
        )
        if clip_path is None:
            await interaction.response.send_message(
                embed=error_embed("Clip Missing", "Audio file is unavailable on disk."),
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            embed=success_embed(
                "Soundboard", f"Playing **{clip.name}** (`{clip.duration_seconds:.1f}s`)."
            ),
            ephemeral=True,
        )
        player = self.bot.players.for_voice(interaction.guild.id, vc.id)
        self.bot.track_task(
            player.play_soundboard_clip(str(clip_path), vc),
            name=f"soundboard:{interaction.guild.id}:{clip.name}",
        )

    @app_commands.command(name="list", description="List soundboard clips uploaded to this server")
    async def list_cmd(self, interaction: discord.Interaction) -> None:
        if interaction.guild is None:
            return
        clips = await self.bot.soundboard_repo.list_clips(interaction.guild.id)
        if not clips:
            await interaction.response.send_message(
                embed=info_embed("Server Soundboard", "No soundboard clips uploaded yet."),
                ephemeral=True,
            )
            return
        lines = [
            f"• **{c.name}** — `{c.duration_seconds:.1f}s` (`{c.size_bytes // 1024} KiB`)"
            for c in clips
        ]
        await interaction.response.send_message(
            embed=info_embed(f"Server Soundboard ({len(clips)}/25)", "\n".join(lines))
        )

    @app_commands.command(name="remove", description="Remove a soundboard clip")
    @app_commands.autocomplete(name=_soundboard_clip_autocomplete)
    async def remove_cmd(self, interaction: discord.Interaction, name: str) -> None:
        if interaction.guild is None or not isinstance(interaction.user, discord.Member):
            return
        slug = sanitize_clip_slug(name)
        existing = await self.bot.soundboard_repo.get_clip(interaction.guild.id, slug)
        if existing is None:
            await interaction.response.send_message(
                embed=error_embed("Not Found", f"No soundboard clip named **{name}**."),
                ephemeral=True,
            )
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if existing.added_by != interaction.user.id and not is_dj_or_admin(
            interaction.user, settings
        ):
            await interaction.response.send_message(
                embed=error_embed(
                    "Permission Required", "Only the uploader or a DJ/admin can delete clips."
                ),
                ephemeral=True,
            )
            return
        removed = await self.bot.soundboard_repo.remove_clip(interaction.guild.id, slug)
        if removed is not None:
            await self.bot.executors.run_cpu(unlink_clip_sync, removed.file_path)
        await interaction.response.send_message(
            embed=success_embed("Clip Removed", f"Deleted **{slug}** from the soundboard.")
        )


async def setup(bot: Szeckbot) -> None:
    await bot.add_cog(SocialCog(bot))
    await bot.add_cog(PrivacyCog(bot))
    await bot.add_cog(SoundboardCog(bot))
