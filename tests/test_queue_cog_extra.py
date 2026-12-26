"""Additional behavior and coverage tests for the queue cog."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from helpers import (
    FakeInteraction,
    FakeMember,
)
from szeckbot.cogs.queue import QueueCog
from szeckbot.db.database import DatabaseManager
from szeckbot.db.repositories import QueueSnapshotRepository
from test_queue_cog import _make_queue_env, _track


async def _env(db_manager: DatabaseManager):
    bot, player, guild, ch = await _make_queue_env(db_manager)
    bot.queue_snapshot_repo = QueueSnapshotRepository(db_manager)
    return bot, player, guild, ch


async def test_queue_view_autocomplete_and_search(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch = await _env(db_manager)
    cog = QueueCog(bot)  # type: ignore[arg-type]
    player.queue.add_many([_track(1, title="Alpha Song"), _track(2, title="Beta Song")])
    await bot.settings_repo.update_settings(50)

    inter = FakeInteraction(
        user=FakeMember(1, "U", guild_obj=guild, voice_channel=ch),
        guild=guild,
        channel=ch,
        client=bot,
    )
    await cog.view_cmd.callback(cog, inter, 1)  # type: ignore[arg-type]
    assert inter.response.sent[0]["view"] is not None

    ac1 = await cog._queue_index_autocomplete(inter, "beta")  # type: ignore[arg-type]
    assert len(ac1) == 1 and ac1[0].value == "2"
    ac2 = await cog._queue_int_autocomplete(inter, "")  # type: ignore[arg-type]
    assert len(ac2) == 2
    assert await cog._queue_index_autocomplete(SimpleNamespace(guild=None), "") == []

    found = FakeInteraction(
        user=FakeMember(1, "U", guild_obj=guild, voice_channel=ch),
        guild=guild,
        channel=ch,
        client=bot,
    )
    await cog.search_queue_cmd.callback(cog, found, "alpha")  # type: ignore[arg-type]
    assert "Alpha Song" in found.response.sent[0]["embed"].description
    missing = FakeInteraction(
        user=FakeMember(1, "U", guild_obj=guild, voice_channel=ch),
        guild=guild,
        channel=ch,
        client=bot,
    )
    await cog.search_queue_cmd.callback(cog, missing, "zzz")  # type: ignore[arg-type]
    assert "No Matches" in missing.response.sent[0]["embed"].title


async def test_queue_remove_permissions_and_ranges(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch = await _env(db_manager)
    cog = QueueCog(bot)  # type: ignore[arg-type]
    await bot.settings_repo.update_settings(50)
    user = FakeMember(1, "U", guild_obj=guild, voice_channel=ch)
    other = FakeMember(2, "O", guild_obj=guild, voice_channel=ch)
    ch.members = [user, other]
    player.queue.add_many(
        [_track(1, requester_id=1), _track(2, requester_id=2), _track(3, requester_id=1)]
    )

    bad = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.remove_cmd.callback(cog, bad, "99")  # type: ignore[arg-type]
    assert "Invalid Position" in bad.response.sent[0]["embed"].title

    denied = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.remove_cmd.callback(cog, denied, "2")  # type: ignore[arg-type]
    assert "Permission Required" in denied.response.sent[0]["embed"].title
    assert len(player.queue) == 3

    own = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.remove_cmd.callback(cog, own, "1")  # type: ignore[arg-type]
    assert len(player.queue) == 2
    assert "Removed" in own.response.sent[0]["embed"].description

    # DJ range removal.
    await bot.settings_repo.update_settings(50, dj_role_id=77)
    dj = FakeMember(3, "DJ", dj_role_id=77, guild_obj=guild, voice_channel=ch)
    ch.members.append(dj)
    ranged = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
    await cog.remove_cmd.callback(cog, ranged, "1-2")  # type: ignore[arg-type]
    assert len(player.queue) == 0
    assert "2" in ranged.response.sent[0]["embed"].description


async def test_queue_reorder_commands_and_errors(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch = await _env(db_manager)
    await bot.settings_repo.update_settings(50, dj_role_id=77)
    cog = QueueCog(bot)  # type: ignore[arg-type]
    dj = FakeMember(3, "DJ", dj_role_id=77, guild_obj=guild, voice_channel=ch)
    ch.members = [dj]
    player.queue.add_many([_track(1), _track(2), _track(3)])

    inter = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
    await cog.move_cmd.callback(cog, inter, 1, 3)  # type: ignore[arg-type]
    assert "Track Moved" in inter.response.sent[0]["embed"].title
    inter2 = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
    await cog.swap_cmd.callback(cog, inter2, 1, 2)  # type: ignore[arg-type]
    assert "Swapped" in inter2.response.sent[0]["embed"].title
    inter3 = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
    await cog.shuffle_cmd.callback(cog, inter3)  # type: ignore[arg-type]
    assert "Shuffled" in inter3.response.sent[0]["embed"].title
    inter4 = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
    await cog.smartshuffle_cmd.callback(cog, inter4)  # type: ignore[arg-type]
    assert "Smart Shuffle" in inter4.response.sent[0]["embed"].title
    inter5 = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
    await cog.reverse_cmd.callback(cog, inter5)  # type: ignore[arg-type]
    assert "Reversed" in inter5.response.sent[0]["embed"].title

    # Invalid index errors.
    for cmd, args in ((cog.move_cmd, (99, 1)), (cog.swap_cmd, (99, 1))):
        err = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
        await cmd.callback(cog, err, *args)  # type: ignore[arg-type]
        assert "Invalid Position" in err.response.sent[0]["embed"].title

    # Jump success and invalid.
    player.jump = AsyncMock(return_value=_track(1, title="Jumped"))  # type: ignore[method-assign]
    jump = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
    await cog.jump_cmd.callback(cog, jump, 1)  # type: ignore[arg-type]
    assert jump.response.deferred and jump.followup.sent
    player.jump = AsyncMock(side_effect=IndexError("bad"))  # type: ignore[method-assign]
    jump_bad = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
    await cog.jump_cmd.callback(cog, jump_bad, 99)  # type: ignore[arg-type]
    assert "Invalid Position" in jump_bad.followup.sent[0]["embed"].title

    # Clear, undo and no-undo paths.
    clear = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
    await cog.clear_cmd.callback(cog, clear)  # type: ignore[arg-type]
    assert "Queue Cleared" in clear.response.sent[0]["embed"].title
    undo = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
    await cog.undo_cmd.callback(cog, undo)  # type: ignore[arg-type]
    assert "Queue Restored" in undo.response.sent[0]["embed"].title
    player.queue._undo_stack.clear()
    undo2 = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
    await cog.undo_cmd.callback(cog, undo2)  # type: ignore[arg-type]
    assert "Nothing to Undo" in undo2.response.sent[0]["embed"].title

    # Empty queue errors for shuffle/reverse/smartshuffle.
    player.queue._items.clear()
    for cmd in (cog.shuffle_cmd, cog.reverse_cmd, cog.smartshuffle_cmd):
        empty = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
        await cmd.callback(cog, empty)  # type: ignore[arg-type]
        assert "Nothing" in empty.response.sent[0]["embed"].title

    # Leave cleanup removes absent requesters.
    guild.voice_client.channel.members = [dj]
    player.queue.add_many([_track(1, requester_id=999), _track(2, requester_id=3)])
    cleanup = FakeInteraction(user=dj, guild=guild, channel=ch, client=bot)
    await cog.leavecleanup_cmd.callback(cog, cleanup)  # type: ignore[arg-type]
    assert "Leave Cleanup" in cleanup.response.sent[0]["embed"].title
    assert len(player.queue) == 1


async def test_queue_removeuser_permissions_and_audit(db_manager: DatabaseManager) -> None:
    bot, player, guild, ch = await _env(db_manager)
    await bot.settings_repo.update_settings(50)
    cog = QueueCog(bot)  # type: ignore[arg-type]
    user = FakeMember(1, "U", guild_obj=guild, voice_channel=ch)
    other = FakeMember(2, "Other", guild_obj=guild, voice_channel=ch)
    ch.members = [user, other]
    player.queue.add_many([_track(1, requester_id=1), _track(2, requester_id=2)])
    denied = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.removeuser_cmd.callback(cog, denied, other)  # type: ignore[arg-type]
    assert "Permission Required" in denied.response.sent[0]["embed"].title
    own = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.removeuser_cmd.callback(cog, own, user)  # type: ignore[arg-type]
    assert len(player.queue) == 1
    admin = FakeMember(9, "Admin", admin=True, guild_obj=guild, voice_channel=ch)
    removed = FakeInteraction(user=admin, guild=guild, channel=ch, client=bot)
    await cog.removeuser_cmd.callback(cog, removed, other)  # type: ignore[arg-type]
    assert "Queue Updated" in removed.response.sent[0]["embed"].title


async def test_queue_snapshot_save_export_and_import(
    db_manager: DatabaseManager, monkeypatch
) -> None:
    bot, player, guild, ch = await _env(db_manager)
    await bot.settings_repo.update_settings(50)
    cog = QueueCog(bot)  # type: ignore[arg-type]
    user = FakeMember(1, "U", guild_obj=guild, voice_channel=ch)
    ch.members = [user]

    empty_save = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.snapshot_save_cmd.callback(cog, empty_save, "empty")  # type: ignore[arg-type]
    assert "Empty Queue" in empty_save.response.sent[0]["embed"].title
    empty_export = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.export_cmd.callback(cog, empty_export)  # type: ignore[arg-type]
    assert "Empty Queue" in empty_export.response.sent[0]["embed"].title

    player.current = _track(1, title="Current")
    player.queue.add(_track(2, title="Queued"))
    saved = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.snapshot_save_cmd.callback(cog, saved, "Mix One")  # type: ignore[arg-type]
    assert "Snapshot Saved" in saved.response.sent[0]["embed"].title
    autocomplete = await cog._snapshot_name_autocomplete(
        FakeInteraction(user=user, guild=guild, channel=ch, client=bot),
        "mix",  # type: ignore[arg-type]
    )
    assert autocomplete and autocomplete[0].value == "Mix One"
    assert await cog._snapshot_name_autocomplete(SimpleNamespace(guild=None), "") == []

    exported = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.export_cmd.callback(cog, exported)  # type: ignore[arg-type]
    assert exported.response.sent[0]["file"] is not None

    load = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    player.enqueue_and_play = AsyncMock(return_value=(True, []))  # type: ignore[method-assign]
    await cog.snapshot_load_cmd.callback(cog, load, "Mix One")  # type: ignore[arg-type]
    assert load.response.deferred and load.followup.sent
    assert "Snapshot Loaded" in load.followup.sent[0]["embed"].title

    not_found = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.snapshot_load_cmd.callback(cog, not_found, "Nope")  # type: ignore[arg-type]
    assert "Not Found" in not_found.response.sent[0]["embed"].title

    # Import validation and success (patch DNS/SSRF validation for speed).
    monkeypatch.setattr(
        "szeckbot.cogs.queue.validate_http_url_async",
        AsyncMock(side_effect=lambda url: url),
    )
    payload = json.dumps(
        {
            "tracks": [
                {
                    "url": "https://example.com/a",
                    "title": "A",
                    "artist": "Artist",
                    "duration": 90,
                    "provider": "direct",
                }
            ]
        }
    ).encode()
    attachment = SimpleNamespace(
        size=len(payload), read=AsyncMock(return_value=payload), filename="q.json"
    )
    file_inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.import_cmd.callback(cog, file_inter, attachment)  # type: ignore[arg-type]
    assert file_inter.response.deferred
    assert "Imported" in file_inter.followup.sent[0]["embed"].title

    too_big = SimpleNamespace(size=10**7, read=AsyncMock(), filename="big.json")
    big_inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.import_cmd.callback(cog, big_inter, too_big)  # type: ignore[arg-type]
    assert "File Too Large" in big_inter.response.sent[0]["embed"].title

    bad_attachment = SimpleNamespace(
        size=10, read=AsyncMock(return_value=b"{}"), filename="bad.json"
    )
    bad_inter = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.import_cmd.callback(cog, bad_inter, bad_attachment)  # type: ignore[arg-type]
    assert "Invalid Queue File" in bad_inter.followup.sent[0]["embed"].title

    # No valid track entries after filtering.
    empty_payload = json.dumps({"tracks": [{"url": "http://127.0.0.1/x", "title": "bad"}]}).encode()
    bad_url = SimpleNamespace(
        size=len(empty_payload), read=AsyncMock(return_value=empty_payload), filename="bad.json"
    )
    monkeypatch.setattr(
        "szeckbot.cogs.queue.validate_http_url_async",
        AsyncMock(side_effect=ValueError("blocked")),
    )
    rejected = FakeInteraction(user=user, guild=guild, channel=ch, client=bot)
    await cog.import_cmd.callback(cog, rejected, bad_url)  # type: ignore[arg-type]
    assert "Import Skipped" in rejected.followup.sent[0]["embed"].title
