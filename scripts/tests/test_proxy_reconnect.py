"""Fix C — resilient MCP proxy (reconnect + initialize replay).

Unit-tests the handshake observers and drift check, and integration-tests
_proxy_session against a mock daemon Unix socket: a mid-session drop is absorbed
by a transparent reconnect + handshake replay; an in-flight request gets a
synthesized retryable error; while a daemon stays down past the budget each
request gets an error at once, and the same proxy goes on when it is back.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import b12_mcp_server as srv  # noqa: E402

INIT_ID = 1
PROTO = "2025-06-18"
MB = 1_000_000


def _line(obj) -> bytes:
    return (json.dumps(obj) + "\n").encode()


def _init_req() -> bytes:
    return _line({"jsonrpc": "2.0", "id": INIT_ID, "method": "initialize",
                  "params": {"protocolVersion": PROTO, "capabilities": {},
                             "clientInfo": {"name": "t", "version": "0"}}})


def _initialized() -> bytes:
    return _line({"jsonrpc": "2.0", "method": "notifications/initialized"})


def _init_resp(caps=None) -> dict:
    return {"jsonrpc": "2.0", "id": INIT_ID,
            "result": {"protocolVersion": PROTO,
                       "capabilities": caps if caps is not None else {"tools": {}},
                       "serverInfo": {"name": "mock", "version": "1"}}}


# ── Unit: observers + drift check ──────────────────────────────────────────

def _fresh_state():
    return {"init_line": None, "init_id": None, "initialized_line": None,
            "init_response": None, "outstanding": set()}


def test_observe_client_captures_handshake_only():
    st = _fresh_state()
    init = _init_req()
    srv._observe_client_line(init, st)
    assert st["init_line"] == init and st["init_id"] == INIT_ID
    # handshake capture does NOT add ids to outstanding (that happens post-write).
    assert st["outstanding"] == set()
    srv._observe_client_line(_initialized(), st)            # notification: no id
    assert st["initialized_line"] is not None


def test_client_request_id():
    assert srv._client_request_id(_init_req()) == INIT_ID
    assert srv._client_request_id(_line({"jsonrpc": "2.0", "id": 7,
                                         "method": "tools/call", "params": {}})) == 7
    assert srv._client_request_id(_initialized()) is None       # notification
    assert srv._client_request_id(_line({"jsonrpc": "2.0", "id": 7,
                                         "result": {}})) is None  # response
    assert srv._client_request_id(b"not json\n") is None


def test_observe_server_captures_init_response_and_clears_ids():
    st = _fresh_state()
    srv._observe_client_line(_init_req(), st)
    # simulate the caller recording ids as outstanding after writing them
    st["outstanding"].update({INIT_ID, 7})
    srv._observe_server_line(_line(_init_resp()), st)
    assert st["init_response"] is not None
    assert INIT_ID not in st["outstanding"]                 # init response cleared its id
    srv._observe_server_line(_line({"jsonrpc": "2.0", "id": 7, "result": {}}), st)
    assert 7 not in st["outstanding"]


def test_init_responses_compatible():
    base = _init_resp()
    assert srv._init_responses_compatible(_init_resp(), base) is True
    # different protocol version → incompatible
    drift = {"jsonrpc": "2.0", "id": INIT_ID,
             "result": {"protocolVersion": "1999-01-01", "capabilities": {"tools": {}}}}
    assert srv._init_responses_compatible(drift, base) is False
    # different capability surface → incompatible
    capdrift = _init_resp(caps={"tools": {}, "prompts": {}})
    assert srv._init_responses_compatible(capdrift, base) is False
    # NESTED capability drift (same top-level keys) → incompatible (Codex PR #141)
    nested_base = _init_resp(caps={"tools": {"listChanged": True}})
    nested_drift = _init_resp(caps={"tools": {"listChanged": False}})
    assert srv._init_responses_compatible(nested_drift, nested_base) is False
    assert srv._init_responses_compatible(nested_base, nested_base) is True
    # missing data → don't block
    assert srv._init_responses_compatible(None, base) is True


# ── Integration harness ────────────────────────────────────────────────────

class _MockDaemon:
    """Unix-socket server emulating the B12 daemon. `script` is a list of
    per-connection behaviors (extra connections default to 'serve'):
      - 'serve': handshake, then answer every request with a result.
      - 'drop' : handshake, then close the connection.
      - 'drop_pre_init': read the initialize request, then close WITHOUT responding
        (simulates a drop during the very first handshake).
      - 'silent': handshake, then read requests but never answer (orphans them).
      - 'mute': accept and read, but never answer, not even the handshake.
      - 'long': handshake, then answer every request with a line of 1 MB.
      - 'cut': handshake, then close in the middle of the answer to a request.
    stop() force-closes any live connection so a blocked-on-read handler can't
    wedge wait_closed()."""

    def __init__(self, sock_path, script, drift=False):
        self.sock_path = sock_path
        self.script = script
        self.drift = drift          # if True, conn #1+ negotiates DIFFERENT capabilities
        self.conns = 0
        self.seen: list[dict] = []  # what arrived after the handshake
        self.second_lines: list[bytes] = []
        self.server = None
        self._writers: set = set()

    async def start(self):
        self.server = await asyncio.start_unix_server(self._handle, path=self.sock_path, limit=2 ** 24)

    async def stop(self):
        for w in list(self._writers):
            try:
                w.close()
            except Exception:
                pass
        self._writers.clear()
        if self.server is not None:
            self.server.close()
            try:
                await self.server.wait_closed()
            except Exception:
                pass
            self.server = None

    async def _handle(self, reader, writer):
        idx = self.conns
        self.conns += 1
        behavior = self.script[idx] if idx < len(self.script) else "serve"
        self._writers.add(writer)
        try:
            init = json.loads(await reader.readline())
            if behavior == "drop_pre_init":
                return  # close after reading initialize, before responding
            if behavior == "mute":
                await reader.read()
                return
            caps = {"tools": {}, "prompts": {}} if (self.drift and idx >= 1) else None
            writer.write(_line(_init_resp(caps=caps) | {"id": init.get("id")}))
            await writer.drain()
            self.second_lines.append(await reader.readline())  # notifications/initialized
            if behavior == "drop":
                return
            while True:
                line = await reader.readline()
                if not line:
                    break
                msg = json.loads(line)
                self.seen.append(msg)
                if behavior == "silent":
                    continue  # read the request but never answer it
                if behavior == "cut":
                    writer.write(b'{"jsonrpc": "2.0", "id": ')
                    await writer.drain()
                    return
                if msg.get("method") and msg.get("id") is not None:
                    writer.write(_line({"jsonrpc": "2.0", "id": msg["id"],
                                        "result": {"ok": True, "served_by": idx,
                                                   "text": "x" * (MB if behavior == "long" else 0)}}))
                    await writer.drain()
        except (ConnectionResetError, BrokenPipeError, asyncio.IncompleteReadError, ValueError):
            pass
        finally:
            self._writers.discard(writer)
            try:
                writer.close()
            except Exception:
                pass


@pytest.fixture
def sock():
    """A short Unix-socket path under /tmp — AF_UNIX paths are capped near 104
    chars and pytest's tmp_path on macOS (/var/folders/...) blows that limit."""
    with tempfile.TemporaryDirectory(prefix="b12t", dir="/tmp") as folder:
        yield os.path.join(folder, "d.sock")


def _responses(out):
    msgs = []
    for b in out:
        try:
            msgs.append(json.loads(b))
        except ValueError:
            pass
    return msgs


def _with_budget(budget, coro_factory):
    """Run an async scenario with srv._RECONNECT_BUDGET_S temporarily set."""
    async def runner():
        old = srv._RECONNECT_BUDGET_S
        srv._RECONNECT_BUDGET_S = budget
        try:
            return await coro_factory()
        finally:
            srv._RECONNECT_BUDGET_S = old
    return asyncio.run(runner())


def test_reconnect_after_midsession_drop(sock):
    async def scenario():
        daemon = _MockDaemon(sock, ["drop", "serve"])
        await daemon.start()
        stdin = asyncio.StreamReader()
        out: list[bytes] = []
        task = asyncio.create_task(srv._proxy_session(stdin, out.append, sock))
        try:
            stdin.feed_data(_init_req())
            stdin.feed_data(_initialized())
            await asyncio.sleep(0.4)        # handshake on conn #1, which then drops
            await asyncio.sleep(0.6)        # proxy reconnects to conn #2
            stdin.feed_data(_line({"jsonrpc": "2.0", "id": 42, "method": "tools/call",
                                   "params": {"name": "memory_search"}}))
            await asyncio.sleep(0.6)
            stdin.feed_eof()
            await asyncio.wait_for(task, timeout=5.0)
        finally:
            await daemon.stop()
        return out, daemon.conns

    out, conns = _with_budget(5.0, scenario)
    msgs = _responses(out)
    # exactly ONE initialize response reached the client (conn #1's; conn #2's swallowed)
    init_resps = [m for m in msgs if m.get("id") == INIT_ID and "result" in m]
    assert len(init_resps) == 1, f"expected 1 init response forwarded, got {len(init_resps)}"
    # the post-reconnect tool call was answered by conn #2
    tool = [m for m in msgs if m.get("id") == 42]
    assert tool and tool[0]["result"]["served_by"] == 1, f"tool not served by reconnect: {msgs}"
    assert conns >= 2, "proxy did not reconnect"


def test_inflight_request_gets_synthesized_error(sock):
    async def scenario():
        daemon = _MockDaemon(sock, ["silent", "serve"])
        await daemon.start()
        stdin = asyncio.StreamReader()
        out: list[bytes] = []
        task = asyncio.create_task(srv._proxy_session(stdin, out.append, sock))
        try:
            stdin.feed_data(_init_req())
            stdin.feed_data(_initialized())
            await asyncio.sleep(0.4)
            # send a tool call, then kill the daemon so the in-flight id #99 orphans.
            stdin.feed_data(_line({"jsonrpc": "2.0", "id": 99, "method": "tools/call",
                                   "params": {"name": "slow"}}))
            await asyncio.sleep(0.05)
            await daemon.stop()             # daemon gone → socket EOF, id 99 outstanding
            await asyncio.sleep(0.2)
            await daemon.start()            # daemon back → proxy reconnects
            await asyncio.sleep(0.8)
            stdin.feed_eof()
            await asyncio.wait_for(task, timeout=6.0)
        finally:
            await daemon.stop()
        return out

    out = _with_budget(5.0, scenario)
    msgs = _responses(out)
    errs = [m for m in msgs if m.get("id") == 99 and "error" in m]
    assert errs, f"no synthesized error for in-flight request: {msgs}"
    assert errs[0]["error"]["code"] == -32001


def test_startup_drop_forwards_replayed_init_response(sock):
    """Codex PR #141: if the daemon drops AFTER reading initialize but BEFORE the
    host got an init response, the reconnect must FORWARD the replayed init response
    (not swallow it) so startup completes instead of hanging / erroring."""
    async def scenario():
        daemon = _MockDaemon(sock, ["drop_pre_init", "serve"])
        await daemon.start()
        stdin = asyncio.StreamReader()
        out: list[bytes] = []
        task = asyncio.create_task(srv._proxy_session(stdin, out.append, sock))
        try:
            stdin.feed_data(_init_req())       # conn #1 reads it, closes w/o responding
            await asyncio.sleep(0.8)           # proxy reconnects to conn #2, forwards init
            stdin.feed_data(_initialized())
            stdin.feed_data(_line({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                                   "params": {}}))
            await asyncio.sleep(0.5)
            stdin.feed_eof()
            await asyncio.wait_for(task, timeout=5.0)
        finally:
            await daemon.stop()
        return out

    out = _responses(_with_budget(5.0, scenario))
    init_resps = [m for m in out if m.get("id") == INIT_ID and isinstance(m.get("result"), dict)
                  and "protocolVersion" in m["result"]]
    assert len(init_resps) == 1, f"startup init response not forwarded exactly once: {out}"
    # no spurious -32001 for the init id, and the post-startup tool call succeeded
    assert not [m for m in out if m.get("id") == INIT_ID and "error" in m]
    assert [m for m in out if m.get("id") == 5 and "result" in m], f"session not usable: {out}"


def test_request_queued_during_reconnect_not_double_answered(sock):
    """Codex PR #141: a request the host sends WHILE reconnect is in progress must
    not be both synthesized-errored AND answered. Its id is recorded outstanding only
    after it actually reaches a daemon."""
    async def scenario():
        daemon = _MockDaemon(sock, ["serve", "serve"])
        await daemon.start()
        stdin = asyncio.StreamReader()
        out: list[bytes] = []
        task = asyncio.create_task(srv._proxy_session(stdin, out.append, sock))
        try:
            stdin.feed_data(_init_req())
            stdin.feed_data(_initialized())
            await asyncio.sleep(0.4)           # handshake on conn #1 (init id cleared)
            await daemon.stop()                # conn #1 dropped → proxy reconnect retrying
            await asyncio.sleep(0.15)
            stdin.feed_data(_line({"jsonrpc": "2.0", "id": 55, "method": "tools/call",
                                   "params": {}}))   # queued while connected is cleared
            await asyncio.sleep(0.15)
            await daemon.start()               # reconnect succeeds → id 55 sent to conn #2
            await asyncio.sleep(0.8)
            stdin.feed_eof()
            await asyncio.wait_for(task, timeout=6.0)
        finally:
            await daemon.stop()
        return out

    out = _responses(_with_budget(5.0, scenario))
    results = [m for m in out if m.get("id") == 55 and "result" in m]
    errors = [m for m in out if m.get("id") == 55 and "error" in m]
    assert results, f"queued request never answered: {out}"
    assert not errors, f"queued request was double-answered with an error too: {out}"


def test_capability_drift_on_reconnect_exits_cleanly(sock):
    """Codex PR #141: when a reconnect negotiates DIFFERENT capabilities, the proxy
    must log + exit cleanly (not splice a divergent session, and not NameError on the
    stderr log — _proxy_session must have `_sys` in scope)."""
    async def scenario():
        daemon = _MockDaemon(sock, ["drop", "serve"], drift=True)
        await daemon.start()
        stdin = asyncio.StreamReader()
        out: list[bytes] = []
        task = asyncio.create_task(srv._proxy_session(stdin, out.append, sock))
        try:
            stdin.feed_data(_init_req())          # conn #1 handshake (caps A) then drops
            stdin.feed_data(_initialized())
            await asyncio.sleep(0.8)              # reconnect to conn #2 → caps B → drift → exit
            # task should have exited on drift (no NameError, no hang)
            await asyncio.wait_for(task, timeout=5.0)
        finally:
            await daemon.stop()
        return out, daemon.conns, task

    out, conns, task = _with_budget(5.0, scenario)
    assert conns >= 2, "proxy did not reach the reconnect/drift path"
    assert task.exception() is None, f"proxy crashed instead of exiting cleanly: {task.exception()!r}"
    # only conn #1's init response (caps A) was forwarded; the drifted one was not spliced
    init_resps = [m for m in _responses(out) if m.get("id") == INIT_ID and "result" in m]
    assert len(init_resps) == 1, f"a divergent init response leaked: {_responses(out)}"


# ── A daemon that stays away longer than the budget ────────────────────────

def _call(rid, name="memory_search") -> bytes:
    return _line({"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": {"name": name}})


class _Session:
    """One proxy with its host side: `send` lines, `wait` for the answer to an id."""

    def __init__(self, sock_path):
        self.stdin = asyncio.StreamReader(limit=srv.STREAM_LINE_LIMIT)
        self.out: list[bytes] = []
        self.task = asyncio.create_task(srv._proxy_session(self.stdin, self.out.append, sock_path))

    def send(self, *lines):
        for line in lines:
            self.stdin.feed_data(line)

    async def until(self, condition, what, timeout=4.0):
        end = time.monotonic() + timeout
        while not condition():
            assert not self.task.done(), f"the proxy ended before {what}: {self.out!r:.500}"
            assert time.monotonic() < end, f"no {what} in {timeout}s: {self.out!r:.500}"
            await asyncio.sleep(0.02)

    async def wait(self, rid):
        await self.until(lambda: rid in self.answers(), f"answer to {rid}")
        return self.answers()[rid]

    def answers(self):
        return {m["id"]: m for m in _responses(self.out)}

    async def close(self):
        self.stdin.feed_eof()
        await asyncio.wait_for(self.task, timeout=5.0)
        counts = Counter(m["id"] for m in _responses(self.out))
        assert set(counts.values()) <= {1}, f"answered twice: {counts}"


def _run_away(sock, script, scenario, monkeypatch, budget=0.3, retry=0.2, **daemon_args):
    """Run `scenario(daemon, session)` with a small budget and a short pause between dials."""
    monkeypatch.setattr(srv, "_AWAY_RETRY_S", retry, raising=False)

    async def run():
        daemon = _MockDaemon(sock, script, **daemon_args)
        await daemon.start()
        session = _Session(sock)
        try:
            return await scenario(daemon, session)
        finally:
            session.task.cancel()
            await daemon.stop()

    return _with_budget(budget, run)


async def _go_away(daemon, session, capsys):
    """Stop the daemon and wait until the budget is over."""
    err = ""

    def told():
        nonlocal err
        err += capsys.readouterr().err
        return "away" in err

    await daemon.stop()
    await session.until(told, "line on stderr")
    return err


def test_long_answer_passes(sock, monkeypatch):
    async def scenario(daemon, session):
        session.send(_init_req(), _initialized(), _call(2))
        assert len((await session.wait(2))["result"]["text"]) == MB
        session.send(_call(3))
        await session.wait(3)
        await session.close()

    _run_away(sock, ["long"], scenario, monkeypatch)


def test_an_answer_that_is_too_long_is_replaced_by_an_error(sock, monkeypatch, capsys):
    """The proxy ended with a traceback, and nobody told the host why."""
    async def scenario(daemon, session):
        session.send(_init_req(), _initialized(), _call(2))
        assert (await session.wait(2))["error"]["code"] == -32001
        session.send(_call(3))
        assert (await session.wait(3))["result"]["served_by"] == 1
        await session.close()

    monkeypatch.setattr(srv, "STREAM_LINE_LIMIT", MB // 2)
    _run_away(sock, ["long"], scenario, monkeypatch)
    assert "an answer was longer than" in capsys.readouterr().err


def test_a_request_that_is_too_long_ends_the_proxy_with_a_reason(sock, monkeypatch, capsys):
    async def scenario(daemon, session):
        session.send(_init_req(), _initialized(), _call(2))
        await session.wait(2)
        session.send(_call(3, "y" * MB))
        await asyncio.wait_for(session.task, timeout=5.0)

    monkeypatch.setattr(srv, "STREAM_LINE_LIMIT", MB // 2)
    _run_away(sock, ["serve"], scenario, monkeypatch)
    assert "a message was longer than" in capsys.readouterr().err


def test_long_request_passes(sock, monkeypatch):
    """Through the reader that _run_as_proxy puts around stdin."""
    read_fd, write_fd = os.pipe()

    class Stdout:
        def __init__(self):
            self.buffer, self.lines = self, []

        def write(self, data):
            self.lines.append(data)

        def flush(self):
            pass

    async def run():
        daemon = _MockDaemon(sock, ["serve"])
        await daemon.start()
        stdout = Stdout()
        monkeypatch.setattr(sys, "stdin", os.fdopen(read_fd, "rb"))
        monkeypatch.setattr(sys, "stdout", stdout)
        task = asyncio.create_task(srv._run_as_proxy(sock))
        try:
            host, _ = await asyncio.get_running_loop().connect_write_pipe(
                asyncio.BaseProtocol, os.fdopen(write_fd, "wb"))
            host.write(_init_req() + _initialized() + _call(2, "y" * MB) + _call(3))
            end = time.monotonic() + 4
            while len(stdout.lines) < 3 and not task.done() and time.monotonic() < end:
                await asyncio.sleep(0.02)
            host.close()
            await asyncio.wait_for(task, timeout=5.0)
        finally:
            await daemon.stop()
        return [json.loads(line)["id"] for line in stdout.lines], daemon.seen

    ids, seen = asyncio.run(run())
    assert ids == [INIT_ID, 2, 3]
    assert len(seen[0]["params"]["name"]) == MB


def test_daemon_back_long_after_the_budget(sock, monkeypatch, capsys):
    async def scenario(daemon, session):
        session.send(_init_req(), _initialized())
        await session.wait(INIT_ID)
        session.send(_call(10))                         # under way when the daemon goes
        await session.until(lambda: daemon.seen, "request at the daemon")
        await daemon.stop()
        await asyncio.sleep(0.1)
        session.send(_call(11), _call(12))              # waits for the budget
        await asyncio.sleep(0.1)
        assert not {10, 11, 12} & set(session.answers())
        await _go_away(daemon, session, capsys)
        for rid in (10, 11, 12):
            await session.wait(rid)
        started, cpu = time.monotonic(), time.process_time()
        session.send(_line({"jsonrpc": "2.0", "method": "notifications/cancelled"}), _call(13))
        await session.wait(13)
        assert time.monotonic() - started < 0.5         # at once, not at the next dial
        await asyncio.sleep(1.0)
        assert time.process_time() - cpu < 0.3          # no busy loop
        assert capsys.readouterr().err == ""            # said once, not at every dial
        await daemon.start()
        await session.until(lambda: "back" in capsys.readouterr().err, "line on stderr")
        session.send(_call(14))
        await session.wait(14)
        await session.close()
        return session.answers(), daemon.seen

    answers, seen = _run_away(sock, ["silent", "serve"], scenario, monkeypatch, retry=1.0)
    assert set(answers) == {INIT_ID, 10, 11, 12, 13, 14}
    assert {answers[rid]["error"]["code"] for rid in (10, 11, 12, 13)} == {srv._AWAY_ERROR_CODE}
    assert srv._AWAY_ERROR_CODE != -32001
    assert "not read or changed" in answers[13]["error"]["message"]
    # The old daemon had this one: nobody knows what it still did with it.
    assert "not read or changed" not in answers[10]["error"]["message"]
    assert answers[14]["result"]["served_by"] == 1
    assert [m.get("id") for m in seen] == [10, 14]


def test_budget_of_zero_answers_at_once_and_reconnects(sock, monkeypatch, capsys):
    async def scenario(daemon, session):
        session.send(_init_req(), _initialized())
        await session.wait(INIT_ID)
        await _go_away(daemon, session, capsys)
        session.send(_call(2))
        assert "error" in await session.wait(2)
        await daemon.start()
        await session.until(lambda: "back" in capsys.readouterr().err, "line on stderr")
        session.send(_call(3))
        assert "result" in await session.wait(3)
        await session.close()

    _run_away(sock, [], scenario, monkeypatch, budget=0.0)


def test_handshake_that_ends_while_the_daemon_is_away(sock, monkeypatch, capsys):
    """`initialized` arrives in the absence: the new daemon has to get it all the same."""
    async def scenario(daemon, session):
        session.send(_init_req())
        await session.wait(INIT_ID)
        await _go_away(daemon, session, capsys)
        session.send(_initialized(), _call(2))
        await session.wait(2)
        await daemon.start()
        await session.until(lambda: "back" in capsys.readouterr().err, "line on stderr")
        session.send(_call(3))                          # the mock reads `initialized` first
        assert "result" in await session.wait(3)
        await session.close()

    _run_away(sock, [], scenario, monkeypatch)


def test_initialize_that_got_an_error_is_not_answered_again(sock, monkeypatch, capsys):
    async def scenario(daemon, session):
        await asyncio.sleep(0.1)
        await _go_away(daemon, session, capsys)
        session.send(_init_req())
        assert "error" in await session.wait(INIT_ID)
        await daemon.start()
        await session.until(lambda: "back" in capsys.readouterr().err, "line on stderr")
        await asyncio.sleep(0.1)
        await session.close()                           # checks that no id came twice

    _run_away(sock, [], scenario, monkeypatch)


def test_initialize_sent_during_the_reconnect_is_answered_once(sock, monkeypatch):
    async def scenario(daemon, session):
        await asyncio.sleep(0.1)
        await daemon.stop()
        await asyncio.sleep(0.1)
        session.send(_init_req(), _initialized(), _call(2))
        await asyncio.sleep(0.1)
        await daemon.start()
        assert "result" in await session.wait(INIT_ID)
        assert "result" in await session.wait(2)
        await session.close()
        assert daemon.second_lines[-1] == _initialized()    # not `initialize` once more

    _run_away(sock, [], scenario, monkeypatch, budget=5.0)


def test_answer_cut_off_by_the_drop_is_replaced_by_an_error(sock, monkeypatch):
    """Half a line on stdout would swallow the line after it."""
    async def scenario(daemon, session):
        session.send(_init_req(), _initialized(), _call(2))
        assert (await session.wait(2))["error"]["code"] == -32001
        assert all(line.endswith(b"\n") for line in session.out)
        await session.close()

    _run_away(sock, ["cut", "serve"], scenario, monkeypatch, budget=5.0)


def test_daemon_that_does_not_answer_the_handshake_is_away(sock, monkeypatch, capsys):
    async def scenario(daemon, session):
        session.send(_init_req(), _initialized())
        await session.wait(INIT_ID)
        session.send(_call(2))                          # held while the mute daemon is asked
        await session.until(lambda: "away" in capsys.readouterr().err, "line on stderr")
        assert (await session.wait(2))["error"]["code"] == srv._AWAY_ERROR_CODE
        await session.until(lambda: daemon.conns >= 3, "second dial", timeout=8.0)
        session.send(_call(3))
        assert (await session.wait(3))["error"]["code"] == srv._AWAY_ERROR_CODE
        started = time.monotonic()
        await session.close()                           # in the middle of a silent handshake
        assert time.monotonic() - started < 1.0

    _run_away(sock, ["drop"] + ["mute"] * 9, scenario, monkeypatch)


def test_stdin_closed_while_away_ends_the_proxy(sock, monkeypatch, capsys):
    async def scenario(daemon, session):
        session.send(_init_req(), _initialized())
        await session.wait(INIT_ID)
        await _go_away(daemon, session, capsys)
        started = time.monotonic()
        await session.close()
        return time.monotonic() - started

    assert _run_away(sock, [], scenario, monkeypatch, retry=30.0) < 1.0


def test_exit_when_reconnecting_is_switched_off(sock, monkeypatch, capsys):
    monkeypatch.setattr(srv, "_PROXY_RECONNECT", False)

    async def scenario(daemon, session):
        session.send(_init_req(), _initialized())
        await asyncio.wait_for(session.task, timeout=2.0)

    _run_away(sock, ["drop"], scenario, monkeypatch)
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "B12_MCP_PROXY_RECONNECT=0" in err


def test_exit_when_the_daemon_comes_back_different(sock, monkeypatch, capsys):
    async def scenario(daemon, session):
        session.send(_init_req(), _initialized())
        await session.wait(INIT_ID)
        await _go_away(daemon, session, capsys)
        await daemon.start()
        await asyncio.wait_for(session.task, timeout=3.0)

    _run_away(sock, [], scenario, monkeypatch, drift=True)
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "capabilities" in err


@pytest.mark.parametrize("away", [False, True])
def test_exit_when_stdout_is_closed(sock, monkeypatch, capsys, away):
    async def scenario(daemon, session):
        session.send(_init_req(), _initialized())
        await session.wait(INIT_ID)
        if away:
            await _go_away(daemon, session, capsys)
        closed["now"] = True
        session.send(_call(2))
        await asyncio.wait_for(session.task, timeout=2.0)

    closed = {"now": False}
    real = srv._proxy_session

    def with_closing_stdout(stdin, write, path):
        def sink(data):
            if closed["now"]:
                raise BrokenPipeError
            write(data)
        return real(stdin, sink, path)

    monkeypatch.setattr(srv, "_proxy_session", with_closing_stdout)
    _run_away(sock, [], scenario, monkeypatch)
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "stdout" in err
