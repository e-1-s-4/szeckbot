"""Shared interactive Music Trivia engine synchronized between Discord and Activity."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from szeckbot.bot import Szeckbot

logger = logging.getLogger(__name__)

DEFAULT_ROUND_SECONDS = 15.0
REVEAL_PAUSE_SECONDS = 2.5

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


@dataclass(slots=True)
class QuizSession:
    guild_id: int
    game: QuizGame
    phase: Literal["question", "reveal", "finished"] = "question"
    current_round: int = 1
    round_deadline_ms: int = 0
    answered_users: set[int] = field(default_factory=set)
    first_winner_id: int | None = None
    last_reveal: dict[str, Any] | None = None
    task: asyncio.Task[None] | None = None
    round_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


@dataclass(frozen=True, slots=True)
class QuizAnswerResult:
    correct: bool
    points_awarded: int
    total_points: int
    correct_answer: str
    is_fastest: bool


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


class QuizManager:
    """Coordinates live Music Trivia sessions across Discord slash commands and Activity WebSockets."""

    def __init__(self, bot: Szeckbot) -> None:
        self.bot = bot
        self._sessions: dict[int, QuizSession] = {}
        self._last_finished: dict[int, dict[str, Any]] = {}
        self._guild_locks: dict[int, asyncio.Lock] = {}

    def _guild_lock(self, guild_id: int) -> asyncio.Lock:
        lock = self._guild_locks.get(guild_id)
        if lock is None:
            lock = asyncio.Lock()
            self._guild_locks[guild_id] = lock
        return lock

    def is_active(self, guild_id: int) -> bool:
        sess = self._sessions.get(guild_id)
        return sess is not None and sess.phase != "finished"

    def get_active_session(self, guild_id: int) -> QuizSession | None:
        sess = self._sessions.get(guild_id)
        if sess is None or sess.phase == "finished":
            return None
        return sess

    def _scores_map(self, game: QuizGame) -> dict[str, int]:
        return {
            game.names.get(uid, str(uid)): pts
            for uid, pts in sorted(game.scores.items(), key=lambda kv: kv[1], reverse=True)
        }

    def get_snapshot(self, guild_id: int) -> dict[str, Any]:
        sess = self._sessions.get(guild_id)
        if sess is None:
            prev = self._last_finished.get(guild_id)
            if prev is not None:
                return dict(prev)
            return {
                "active": False,
                "phase": "idle",
                "round": 0,
                "totalRounds": 0,
                "question": None,
                "prompt": None,
                "options": [],
                "roundDeadlineMs": None,
                "answeredUserIds": [],
                "scores": {},
                "lastWinner": None,
                "lastReveal": None,
            }

        total = len(sess.game.questions)
        q = sess.game.questions[min(max(0, sess.current_round - 1), total - 1)] if total else None
        is_live_question = sess.phase == "question" and q is not None
        scores = self._scores_map(sess.game)
        standings = sorted(sess.game.scores.items(), key=lambda kv: kv[1], reverse=True)
        winner_name = sess.game.names.get(standings[0][0]) if standings else None

        return {
            "active": sess.phase in {"question", "reveal"},
            "phase": sess.phase,
            "round": sess.current_round,
            "totalRounds": total,
            "question": q.prompt if is_live_question and q is not None else None,
            "prompt": q.prompt if is_live_question and q is not None else None,
            "options": list(q.options) if is_live_question and q is not None else [],
            "roundDeadlineMs": sess.round_deadline_ms if is_live_question else None,
            "answeredUserIds": [str(uid) for uid in sorted(sess.answered_users)],
            "scores": scores,
            "lastWinner": (
                sess.game.names.get(sess.first_winner_id)
                if sess.first_winner_id is not None
                else winner_name
            ),
            "lastReveal": sess.last_reveal,
        }

    async def broadcast_state(self, guild_id: int) -> None:
        ws_hub = getattr(getattr(self.bot, "web_server", None), "ws_hub", None)
        if ws_hub is None:
            return
        snap = self.get_snapshot(guild_id)
        payload: dict[str, Any] = {
            "type": "quiz_update",
            "round": snap["round"],
            "totalRounds": snap["totalRounds"],
            "prompt": snap["prompt"],
            "options": snap["options"],
            "quiz": snap,
        }
        with contextlib.suppress(Exception):
            await ws_hub.broadcast_guild_event(guild_id, payload)

    async def build_game_for_guild(
        self, guild_id: int, user_id: int, *, rounds: int = 5
    ) -> QuizGame:
        safe_rounds = max(1, min(10, int(rounds)))
        history = await self.bot.history_repo.get_guild_history(guild_id, limit=40)
        pool: list[tuple[str, str]] = [(h.title, h.artist) for h in history]
        playlists = await self.bot.playlist_repo.list_accessible_playlists(guild_id, user_id)
        for pl in playlists[:5]:
            items = await self.bot.playlist_repo.get_items(pl.id)
            pool.extend((it.title, it.artist) for it in items)
        questions = build_quiz_questions(pool, rounds=safe_rounds)
        return QuizGame(guild_id=guild_id, questions=questions)

    async def create_session(
        self,
        guild_id: int,
        user_id: int,
        *,
        rounds: int = 5,
        round_seconds: float = DEFAULT_ROUND_SECONDS,
    ) -> QuizSession:
        async with self._guild_lock(guild_id):
            if self.is_active(guild_id):
                raise RuntimeError("A Music Trivia game is already running in this server!")
            game = await self.build_game_for_guild(guild_id, user_id, rounds=rounds)
            sess = QuizSession(
                guild_id=guild_id,
                game=game,
                phase="question",
                current_round=1,
                round_deadline_ms=int((time.time() + round_seconds) * 1000),
            )
            self._sessions[guild_id] = sess
            return sess

    async def begin_round(
        self, guild_id: int, round_index: int, *, round_seconds: float = DEFAULT_ROUND_SECONDS
    ) -> QuizQuestion | None:
        sess = self._sessions.get(guild_id)
        if sess is None:
            return None
        async with sess.round_lock:
            if round_index < 1 or round_index > len(sess.game.questions):
                return None
            sess.phase = "question"
            sess.current_round = round_index
            sess.answered_users.clear()
            sess.first_winner_id = None
            sess.last_reveal = None
            sess.round_deadline_ms = int((time.time() + round_seconds) * 1000)
            q = sess.game.questions[round_index - 1]
        await self.broadcast_state(guild_id)
        return q

    async def reveal_round(self, guild_id: int) -> tuple[QuizQuestion | None, int | None]:
        sess = self._sessions.get(guild_id)
        if sess is None:
            return None, None
        async with sess.round_lock:
            total = len(sess.game.questions)
            if total == 0:
                return None, None
            q = sess.game.questions[min(max(0, sess.current_round - 1), total - 1)]
            fastest_uid = sess.first_winner_id
            fastest_name = sess.game.names.get(fastest_uid) if fastest_uid is not None else None
            sess.phase = "reveal"
            sess.round_deadline_ms = 0
            sess.last_reveal = {
                "round": sess.current_round,
                "correctAnswer": q.correct_answer,
                "correctIndex": q.correct_index,
                "fastestUser": fastest_name,
            }
        await self.broadcast_state(guild_id)
        return q, fastest_uid

    async def finish_session(self, guild_id: int) -> list[tuple[int, int]]:
        sess = self._sessions.get(guild_id)
        if sess is None:
            return []
        standings = sorted(sess.game.scores.items(), key=lambda kv: kv[1], reverse=True)
        if standings:
            top_uid = standings[0][0]
            for uid, pts in standings:
                await self.bot.quiz_repo.record_result(
                    guild_id=guild_id,
                    user_id=uid,
                    points_delta=pts,
                    won=(uid == top_uid),
                )
        sess.phase = "finished"
        final_snap = self.get_snapshot(guild_id)
        final_snap["active"] = False
        final_snap["phase"] = "finished"
        self._last_finished[guild_id] = final_snap
        self._sessions.pop(guild_id, None)
        await self.broadcast_state(guild_id)
        return standings

    def cleanup_session(self, guild_id: int) -> None:
        sess = self._sessions.pop(guild_id, None)
        if sess is not None:
            sess.phase = "finished"

    async def submit_answer(
        self,
        guild_id: int,
        user_id: int,
        username: str,
        option_index: int,
    ) -> QuizAnswerResult:
        sess = self._sessions.get(guild_id)
        if sess is None or sess.phase != "question":
            raise LookupError("No active Music Trivia question right now.")

        async with sess.round_lock:
            if sess.phase != "question":
                raise LookupError("Round has already closed — wait for the next round!")
            q = sess.game.questions[sess.current_round - 1]
            if option_index < 0 or option_index >= len(q.options):
                raise ValueError("Selected answer option is out of range.")
            if user_id in sess.answered_users:
                raise ValueError("Already answered this round — wait for the next round!")

            sess.answered_users.add(user_id)
            sess.game.names[user_id] = username
            correct = option_index == q.correct_index
            is_fastest = False
            pts = 0
            if correct:
                is_fastest = sess.first_winner_id is None
                pts = 100 if is_fastest else 50
                if is_fastest:
                    sess.first_winner_id = user_id
                sess.game.scores[user_id] = sess.game.scores.get(user_id, 0) + pts
            total_pts = sess.game.scores.get(user_id, 0)

        await self.broadcast_state(guild_id)
        return QuizAnswerResult(
            correct=correct,
            points_awarded=pts,
            total_points=total_pts,
            correct_answer=q.correct_answer,
            is_fastest=is_fastest,
        )

    async def start_background_game(
        self,
        guild_id: int,
        user_id: int,
        *,
        rounds: int = 5,
        round_seconds: float = DEFAULT_ROUND_SECONDS,
    ) -> QuizSession:
        sess = await self.create_session(
            guild_id, user_id, rounds=rounds, round_seconds=round_seconds
        )

        async def _runner() -> None:
            try:
                total = len(sess.game.questions)
                for r_idx in range(1, total + 1):
                    await self.begin_round(guild_id, r_idx, round_seconds=round_seconds)
                    await asyncio.sleep(round_seconds)
                    await self.reveal_round(guild_id)
                    if r_idx < total:
                        await asyncio.sleep(REVEAL_PAUSE_SECONDS)
                await self.finish_session(guild_id)
            except asyncio.CancelledError:
                self.cleanup_session(guild_id)
                raise
            except Exception as exc:
                logger.warning("Background quiz session failed for guild %s: %s", guild_id, exc)
                self.cleanup_session(guild_id)

        sess.task = self.bot.track_task(_runner(), name=f"quiz:{guild_id}")
        await self.broadcast_state(guild_id)
        return sess
