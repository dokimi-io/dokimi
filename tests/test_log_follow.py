"""Following a run's log across reopened streams, without a cluster or the client library.

``test_cluster_adapter.py`` drives the same logic through ``KubernetesCluster.stream_logs``;
these tests drive the cursor directly, a line at a time.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from dokimi.k8s.log_follow import RESUME_MARGIN_SECONDS, LogCursor, lines, split_timestamp

#: 2026-11-24T10:00:00Z in nanoseconds since the epoch.
_AT_TEN = int(datetime(2026, 11, 24, 10, tzinfo=UTC).timestamp()) * 1_000_000_000


def _admitted(cursor: LogCursor, *stamped: str, now: float = 0.0) -> list[str]:
    return [text for line in stamped if (text := cursor.admit(line, now)) is not None]


# -- lines and timestamps -------------------------------------------------------------


def test_chunks_are_split_into_lines_across_their_boundaries() -> None:
    # A line, and a character inside it, can be split across two chunks.
    euro = "€".encode()
    chunks = [b"one\ntw", b"o\nthree " + euro[:1], euro[1:] + b"\nlast"]

    assert list(lines(chunks)) == ["one", "two", "three €", "last"]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("2026-11-24T10:00:00Z x", (_AT_TEN, "x")),
        ("2026-11-24T10:00:00.5Z x", (_AT_TEN + 500_000_000, "x")),
        ("2026-11-24T10:00:00.123456789Z  two spaces", (_AT_TEN + 123_456_789, " two spaces")),
        ("2026-11-24T10:00:00Z", (_AT_TEN, "")),
        ("no timestamp here", (None, "no timestamp here")),
    ],
)
def test_the_kubelets_timestamp_is_read_and_removed(
    line: str, expected: tuple[int | None, str]
) -> None:
    assert split_timestamp(line) == expected


# -- since_seconds --------------------------------------------------------------------


def test_a_cursor_that_has_seen_nothing_starts_from_the_beginning() -> None:
    assert LogCursor().since_seconds(now=500.0) is None


def test_a_reopened_stream_starts_a_margin_before_the_last_line_arrived() -> None:
    cursor = LogCursor()
    cursor.admit("2026-11-24T10:00:00Z a", now=100.0)

    assert cursor.since_seconds(now=100.0) == RESUME_MARGIN_SECONDS
    # Whole seconds, rounded up: never later than the last line.
    assert cursor.since_seconds(now=160.2) == 61 + RESUME_MARGIN_SECONDS


def test_a_line_without_a_timestamp_moves_nothing() -> None:
    cursor = LogCursor()

    assert cursor.admit("plain", now=100.0) == "plain"
    assert cursor.since_seconds(now=100.0) is None
    assert cursor.followed == 0


# -- admit ----------------------------------------------------------------------------


def test_the_replay_is_dropped_and_what_follows_it_yielded() -> None:
    cursor = LogCursor()
    first = _admitted(cursor, "2026-11-24T10:00:00Z a", "2026-11-24T10:00:01Z b")
    cursor.reopened()
    second = _admitted(
        cursor, "2026-11-24T10:00:00Z a", "2026-11-24T10:00:01Z b", "2026-11-24T10:00:02Z c"
    )

    assert (first, second) == (["a", "b"], ["c"])
    assert cursor.followed == 3


def test_a_line_repeated_at_the_resume_point_counts_its_repeats() -> None:
    cursor = LogCursor()
    same = "2026-11-24T10:00:00.5Z tick"
    _admitted(cursor, same, same)
    cursor.reopened()

    assert _admitted(cursor, same, same, same) == ["tick"]


def test_a_line_stamped_earlier_than_the_last_is_kept_after_the_replay() -> None:
    # stdout and stderr are stamped separately, so a later line can carry an earlier time.
    cursor = LogCursor()
    _admitted(cursor, "2026-11-24T10:00:02Z out", "2026-11-24T10:00:01.9Z err")
    cursor.reopened()

    assert _admitted(
        cursor,
        "2026-11-24T10:00:02Z out",
        "2026-11-24T10:00:01.9Z err",
        "2026-11-24T10:00:01.95Z late err",
    ) == ["late err"]


def test_a_replay_that_starts_after_the_last_line_ends_at_the_first_newer_line() -> None:
    cursor = LogCursor()
    _admitted(cursor, "2026-11-24T10:00:00Z a")
    cursor.reopened()

    assert _admitted(cursor, "2026-11-24T10:00:05Z b") == ["b"]


def test_a_newer_line_before_the_last_one_duplicates_rather_than_loses() -> None:
    # Out of order by more than the replay tolerates: the replay ends at "late", and the
    # last line yielded comes again. Chosen: a duplicate is reported, a loss is not seen.
    cursor = LogCursor()
    _admitted(cursor, "2026-11-24T10:00:01Z a", "2026-11-24T10:00:00Z b")
    cursor.reopened()

    assert _admitted(cursor, "2026-11-24T10:00:02Z late", "2026-11-24T10:00:00Z b") == [
        "late",
        "b",
    ]


def test_a_replay_that_starts_inside_a_run_of_identical_lines_drops_the_next_new_line() -> None:
    # The second edge in LogCursor's docstring, pinned so that a change to it is a decision:
    # the replay starts after the first of two byte-identical lines, so only one comes by
    # again, and the different line stamped the same nanosecond is taken for the replay.
    cursor = LogCursor()
    same = "2026-11-24T10:00:00.5Z tick"
    _admitted(cursor, same, same)
    cursor.reopened()

    assert _admitted(cursor, same, "2026-11-24T10:00:00.5Z tock") == []
    # The first line stamped later ends the replay, as it would anyway.
    assert _admitted(cursor, "2026-11-24T10:00:01Z next") == ["next"]


def test_a_reopened_cursor_that_had_yielded_nothing_drops_nothing() -> None:
    cursor = LogCursor()
    cursor.reopened()

    assert _admitted(cursor, "2026-11-24T10:00:00Z a") == ["a"]
