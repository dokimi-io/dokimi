"""Following a run's log across reopened streams: the parts that need no cluster.

:meth:`~dokimi.k8s._kubernetes.KubernetesCluster.stream_logs` reads the log in bounded
reads and reopens the stream when one ends early. What it reads arrives as HTTP chunks,
each line prefixed with the kubelet's timestamp. Turning those into lines, and dropping
what a reopened stream replays, needs nothing from the client library, so it lives here,
where it is tested directly.
"""

from __future__ import annotations

import calendar
import math
import re
import time
from collections.abc import Iterable, Iterator

__all__ = ["RESUME_MARGIN_SECONDS", "LogCursor", "lines", "split_timestamp"]

#: How far before the last line seen a reopened stream starts. ``since_seconds`` is whole
#: seconds, counted by the kubelet from when it is asked, and the last line reached the CLI
#: a moment after the node wrote it; this covers both, and the cursor drops the overlap.
RESUME_MARGIN_SECONDS = 10


def lines(chunks: Iterable[bytes]) -> Iterator[str]:
    """Lines from HTTP chunks.

    One chunk can hold many lines, and a line, or a character inside it, can be split
    across two. So the bytes are buffered and split on newlines before anything is decoded.
    """
    pending = b""
    for chunk in chunks:
        *complete, pending = (pending + chunk).split(b"\n")
        for line in complete:
            yield line.decode("utf-8", errors="replace")
    if pending:
        yield pending.decode("utf-8", errors="replace")


#: The kubelet's prefix with ``timestamps=True``: RFC 3339 in UTC, with up to nine
#: fractional digits and trailing zeros dropped, then one space.
_TIMESTAMP = re.compile(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?Z(?: |$)")


def split_timestamp(line: str) -> tuple[int | None, str]:
    """A log line's timestamp, in nanoseconds since the epoch, and the line without it."""
    match = _TIMESTAMP.match(line)
    if match is None:
        return None, line
    seconds = calendar.timegm(time.strptime(match[1], "%Y-%m-%dT%H:%M:%S"))
    nanoseconds = int((match[2] or "").ljust(9, "0"))
    return seconds * 1_000_000_000 + nanoseconds, line[match.end() :]


class LogCursor:
    """Where a followed log has got to, so that a reopened stream carries on from there.

    A stream reopened with ``since_seconds`` starts somewhat before the last line yielded,
    and replays what was already seen, in the same order. So after reopening, lines are
    dropped until that last line has come by again, as many times as it was yielded in a
    row, and everything after it is new. Matching the whole line, timestamp included, and
    not comparing timestamps, is what keeps a line whose timestamp is out of order: the
    runtime stamps stdout and stderr separately.

    Should the replay start after that last line after all, the first line stamped later
    than any yielded so far ends the replay. A line without a timestamp is passed through as
    it is.

    Two edges, both chosen or unreachable in practice:

    - A line stamped later than every line yielded so far, arriving in the replay *before*
      the last line yielded, ends the replay early, and what follows is yielded again. That
      duplicates rather than loses: inside the artifact block a duplicate fails the
      checksum and is reported, and in the console log it is harmless.
    - If the replay window starts inside a run of byte-identical lines, timestamp included,
      fewer of them are replayed than were yielded, and the next line with that same
      timestamp but different text is dropped. Byte-identical needs the same nanosecond
      from the runtime, for lines of the same text.
    """

    def __init__(self) -> None:
        self._last: str | None = None  # the last line yielded, timestamp included
        self._newest = 0  # the latest timestamp yielded, which need not be the last's
        self._repeats = 0  # how many times in a row it was yielded
        self._received: float | None = None  # when, on the CLI's clock, it arrived
        self._replaying = False
        self._matched = 0
        self.followed = 0  # how many timestamped lines it has yielded

    def since_seconds(self, now: float) -> int | None:
        """How far back a reopened stream should start; ``None`` for the beginning."""
        if self._received is None:
            return None
        return math.ceil(now - self._received) + RESUME_MARGIN_SECONDS

    def reopened(self) -> None:
        """A new stream starts: what it replays is dropped until the last line comes by."""
        self._replaying = self._last is not None
        self._matched = 0

    def admit(self, line: str, now: float) -> str | None:
        """*line* without its timestamp if it's new, else ``None``."""
        stamp, text = split_timestamp(line)
        if stamp is None:
            return text
        if self._replaying:
            if stamp <= self._newest:
                if line == self._last:
                    self._matched += 1
                    self._replaying = self._matched < self._repeats
                return None
            self._replaying = False
        if line == self._last:
            self._repeats += 1
        else:
            self._last, self._repeats = line, 1
        self._newest = max(self._newest, stamp)
        self._received = now
        self.followed += 1
        return text
