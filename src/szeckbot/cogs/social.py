"""Social & community cog: Wrapped cards, Leaderboards, Privacy GDPR controls, Music Quiz, and Soundboard."""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import logging
import random
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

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

STARTER_QUIZ_POOL: tuple[tuple[str, str], ...] = (
    ("Around the World", "Daft Punk"),
    ("Midnight City", "M83"),
    ("Resonance", "HOME"),
    ("Nightcall", "Kavinsky"),
    ("Bohemian Rhapsody", "Queen"),
    ("Blinding Lights", "The Weeknd"),
    ("Feel Good Inc.", "Gorillaz"),
    ("Take On Me", "a-ha"),
    ("Mr. Brightside", "The Killers"),
    ("Dreams", "Fleetwood Mac"),
    ("Redbone", "Childish Gambino"),
    ("Electric Feel", "MGMT"),
)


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
        if dur <= 0:
            raise ValueError("Audio clip has zero duration.")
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


@dataclass(slots=True)
class QuizQuestion:
    prompt: str
    correct_answer: str
    options: list[str]
    correct_index: int


@dataclass(slots=True)
class QuizGame:
    guild_id: int
    questions: list[QuizQuestion]
    scores: dict[int, int] = field(default_factory=dict)
    names: dict[int, str] = field(default_factory=dict)


def build_quiz_questions(
    pool: list[tuple[str, str]],
    *,
    rounds: int,
) -> list[QuizQuestion]:
    deduped: list[tuple[str, str]] = []
    seen: set[str] = set()
    for title, artist in pool:
        clean_title = title.strip()
        clean_artist = artist.strip()
        if not clean_title or not clean_artist or clean_artist.lower() == "unknown":
            continue
        key = f"{clean_title.lower()}|{clean_artist.lower()}"
        if key not in seen:
            seen.add(key)
            deduped.append((clean_title, clean_artist))

    for item in STARTER_QUIZ_POOL:
        if len(deduped) >= max(8, rounds + 4):
            break
        key = f"{item[0].lower()}|{item[1].lower()}"
        if key not in seen:
            seen.add(key)
            deduped.append(item)

    if len(deduped) < 4:
        deduped = list(STARTER_QUIZ_POOL)

    chosen = random.sample(deduped, k=min(rounds, len(deduped)))
    questions: list[QuizQuestion] = []
    all_artists = list({a for _, a in deduped})
    all_titles = list({t for t, _ in deduped})

    for idx, (title, artist) in enumerate(chosen):
        ask_artist = idx % 2 == 0 and len(all_artists) >= 4
        if ask_artist:
            wrong_pool = [a for a in all_artists if a.lower() != artist.lower()]
            distractors = random.sample(wrong_pool, k=min(3, len(wrong_pool)))
            options = [artist, *distractors]
            prompt = f"Which artist recorded **{title}**?"
            correct = artist
        else:
            wrong_pool = [t for t in all_titles if t.lower() != title.lower()]
            distractors = random.sample(wrong_pool, k=min(3, len(wrong_pool)))
            options = [title, *distractors]
            prompt = f"Which track is performed by **{artist}**?"
            correct = title
        random.shuffle(options)
        questions.append(
            QuizQuestion(
                prompt=prompt,
                correct_answer=correct,
                options=options,
                correct_index=options.index(correct),
            )
        )
    return questions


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
    def __init__(self, question: QuizQuestion, game: QuizGame) -> None:
        super().__init__(timeout=16.0)
        self.question = question
        self.game = game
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
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "Only the requester can confirm.", ephemeral=True
            )
            return
        counts = await self.bot.user_prefs_repo.delete_user_data(self.user_id)
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        total_deleted = sum(counts.values())
        await interaction.response.edit_message(
            embed=success_embed(
                "Personal Data Deleted",
                f"Removed **{total_deleted}** personal records across history, favorites, filter presets, quiz scores, and preferences.",
            ),
            view=self,
        )

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel_btn(
        self, interaction: discord.Interaction, button: discord.ui.Button[PrivacyDeleteConfirmView]
    ) -> None:
        for child in self.children:
            if isinstance(child, discord.ui.Button):
                child.disabled = True
        await interaction.response.edit_message(
            embed=info_embed("Cancelled", "No personal data was deleted."),
            view=self,
        )


class SocialCog(commands.Cog):
    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        self._active_quizzes: set[int] = set()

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
                f"`#{i}` <@{r.user_id}> — **{r.points} pts** ({r.wins} wins / {r.games_played} games)"
                for i, r in enumerate(rows, start=1)
            ]
            await interaction.response.send_message(
                embed=info_embed(
                    f"Music Quiz Leaderboard — {interaction.guild.name}", "\n".join(lines)
                )
            )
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
            f"`#{i}` <@{uid}> — **{plays}** plays ({format_duration(dur)})"
            for i, (uid, plays, dur) in enumerate(rows_l, start=1)
        ]
        await interaction.response.send_message(
            embed=info_embed(
                f"Top Listeners — {interaction.guild.name}",
                "\n".join(lines_l),
            )
        )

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
        if interaction.guild.id in self._active_quizzes:
            await interaction.response.send_message(
                embed=error_embed(
                    "Quiz Active", "A Music Trivia game is already running in this server!"
                ),
                ephemeral=True,
            )
            return

        self._active_quizzes.add(interaction.guild.id)
        await interaction.response.defer()
        try:
            history = await self.bot.history_repo.get_guild_history(interaction.guild.id, limit=40)
            pool: list[tuple[str, str]] = [(h.title, h.artist) for h in history]
            playlists = await self.bot.playlist_repo.list_accessible_playlists(
                interaction.guild.id, interaction.user.id
            )
            for pl in playlists[:5]:
                items = await self.bot.playlist_repo.get_items(pl.id)
                pool.extend((it.title, it.artist) for it in items)

            questions = build_quiz_questions(pool, rounds=rounds)
            game = QuizGame(guild_id=interaction.guild.id, questions=questions)

            await interaction.followup.send(
                embed=info_embed(
                    "Music Trivia Starting!",
                    f"**{len(questions)}** rounds — First correct answer earns **100 pts**, others earn **50 pts**.",
                )
            )
            channel = interaction.channel
            if not isinstance(channel, discord.abc.Messageable):
                return

            prev_winner_id: int | None = None
            for r_idx, q in enumerate(questions, start=1):
                view = QuizRoundView(q, game)
                scores_map = {
                    game.names.get(uid, str(uid)): pts
                    for uid, pts in sorted(game.scores.items(), key=lambda kv: kv[1], reverse=True)
                }
                last_winner_name = game.names.get(prev_winner_id) if prev_winner_id else None
                if hasattr(self.bot, "web_server"):
                    with contextlib.suppress(Exception):
                        await self.bot.web_server.ws_hub.broadcast_guild_event(
                            interaction.guild.id,
                            {
                                "type": "quiz_update",
                                "round": r_idx,
                                "totalRounds": len(questions),
                                "prompt": q.prompt,
                                "options": q.options,
                                "quiz": {
                                    "active": True,
                                    "round": r_idx,
                                    "totalRounds": len(questions),
                                    "question": q.prompt,
                                    "prompt": q.prompt,
                                    "options": q.options,
                                    "scores": scores_map,
                                    "lastWinner": last_winner_name,
                                },
                            },
                        )
                msg = await channel.send(
                    embed=info_embed(f"Round {r_idx}/{len(questions)}", q.prompt),
                    view=view,
                )
                await asyncio.sleep(15.0)
                for child in view.children:
                    if isinstance(child, discord.ui.Button):
                        child.disabled = True
                prev_winner_id = view.first_winner_id
                winner_note = (
                    f"Fastest: <@{view.first_winner_id}>"
                    if view.first_winner_id
                    else "No one answered correctly this round."
                )
                with contextlib.suppress(Exception):
                    await msg.edit(
                        embed=info_embed(
                            f"Round {r_idx} Answer: {q.correct_answer}",
                            winner_note,
                        ),
                        view=view,
                    )

            standings = sorted(game.scores.items(), key=lambda kv: kv[1], reverse=True)
            final_scores = {game.names.get(uid, str(uid)): pts for uid, pts in standings}
            top_winner_name = game.names.get(standings[0][0]) if standings else None
            if hasattr(self.bot, "web_server"):
                with contextlib.suppress(Exception):
                    await self.bot.web_server.ws_hub.broadcast_guild_event(
                        interaction.guild.id,
                        {
                            "type": "quiz_update",
                            "quiz": {
                                "active": False,
                                "round": len(questions),
                                "totalRounds": len(questions),
                                "question": None,
                                "prompt": None,
                                "options": [],
                                "scores": final_scores,
                                "lastWinner": top_winner_name,
                            },
                        },
                    )
            if standings:
                top_uid = standings[0][0]
                for uid, pts in standings:
                    await self.bot.quiz_repo.record_result(
                        guild_id=interaction.guild.id,
                        user_id=uid,
                        points_delta=pts,
                        won=(uid == top_uid),
                    )
                board = "\n".join(
                    f"`#{i}` {game.names.get(uid, f'<@{uid}>')} — **{pts} pts**"
                    for i, (uid, pts) in enumerate(standings[:10], start=1)
                )
            else:
                board = "No points scored this game."

            await channel.send(embed=success_embed("Music Trivia Finished!", board))
        finally:
            self._active_quizzes.discard(interaction.guild.id)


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
        await self.bot.user_prefs_repo.update_preferences(
            interaction.user.id, analytics_opt_out=enabled
        )
        msg = (
            "Analytics opt-out **enabled**. New tracks will not be logged to your history and you are hidden from leaderboards."
            if enabled
            else "Analytics opt-out **disabled**. Personal Wrapped summaries and leaderboards are active."
        )
        await interaction.response.send_message(
            embed=success_embed("Privacy Updated", msg), ephemeral=True
        )

    @app_commands.command(
        name="export", description="Export all of your stored Szeckbot personal data as JSON"
    )
    async def export_cmd(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True)
        payload = await self.bot.user_prefs_repo.export_user_data(interaction.user.id)
        file = discord.File(
            io.BytesIO(json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")),
            filename=f"szeckbot-data-{interaction.user.id}.json",
        )
        await interaction.followup.send(
            embed=success_embed(
                "Personal Data Export", "Attached your complete stored JSON archive."
            ),
            file=file,
            ephemeral=True,
        )

    @app_commands.command(
        name="delete", description="Permanently delete your history, favorites, presets, and scores"
    )
    async def delete_cmd(self, interaction: discord.Interaction) -> None:
        view = PrivacyDeleteConfirmView(self.bot, interaction.user.id)
        await interaction.response.send_message(
            embed=info_embed(
                "Confirm Personal Data Deletion",
                "This permanently erases your listening history, favorites, saved filter presets, quiz scores, and preferences.",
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
    async def play_cmd(self, interaction: discord.Interaction, name: str) -> None:
        vc = await ensure_same_voice(interaction)
        if vc is None or interaction.guild is None:
            return
        settings = await self.bot.settings_repo.get_settings(interaction.guild.id)
        if not is_text_channel_allowed(interaction.channel_id, settings):
            await interaction.response.send_message(
                embed=error_embed(
                    "Channel Restricted", "Commands are not allowed in this channel."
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
