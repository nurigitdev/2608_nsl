from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum
import multiprocessing
from threading import Event, Lock, Thread
from time import monotonic_ns
from typing import Callable


MAX_ISOLATED_PAYLOAD_BYTES = 8 * 1024 * 1024
MAX_ISOLATED_TIMEOUT_MS = 2_147_483_647
_FRAME_COMPLETED = b"\x00"
_FRAME_TARGET_ERROR = b"\x01"
_FRAME_PROTOCOL_ERROR = b"\x02"


class ProcessIsolationError(RuntimeError):
    def __init__(self, message: str, *, cleanup=None, cleanup_handle=None) -> None:
        super().__init__(message)
        self.cleanup = cleanup
        self.cleanup_handle = cleanup_handle


class IsolatedProcessStatus(StrEnum):
    COMPLETED = "COMPLETED"
    TARGET_ERROR = "TARGET_ERROR"
    CRASHED = "CRASHED"
    TIMED_OUT = "TIMED_OUT"
    PROTOCOL_ERROR = "PROTOCOL_ERROR"


_CLEANUP_ERRORS = frozenset({
    "REAP", "STATE", "TERMINATE", "KILL", "SENDER_CLOSE", "RECEIVER_CLOSE",
    "PROCESS_CLOSE", "CLEANUP_START",
})
_PENDING_LOCK = Lock()
_PENDING: set[ProcessCleanupHandle] = set()


@dataclass(frozen=True, slots=True)
class ProcessCleanup:
    startup_finished: bool
    child_started: bool
    termination_attempted: bool
    kill_attempted: bool
    child_reaped: bool
    resources_released: bool
    timed_out: bool
    exit_code: int | None
    errors: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        flags = (self.startup_finished, self.child_started, self.termination_attempted,
                 self.kill_attempted, self.child_reaped, self.resources_released, self.timed_out)
        if not all(type(value) is bool for value in flags):
            raise ValueError("cleanup flags must be boolean")
        if self.exit_code is not None and type(self.exit_code) is not int:
            raise ValueError("cleanup exit_code must be an integer or null")
        if type(self.errors) is not tuple or any(type(code) is not str or code not in _CLEANUP_ERRORS for code in self.errors):
            raise ValueError("cleanup errors must contain safe fixed kinds")
        if self.child_reaped and not self.child_started:
            raise ValueError("cleanup cannot reap an unstarted child")
        if self.resources_released and (not self.startup_finished or (self.child_started and not self.child_reaped)):
            raise ValueError("cleanup cannot release pending resources")

    @property
    def is_complete(self) -> bool:
        return self.resources_released and not self.timed_out and not self.errors


class ProcessCleanupHandle:
    """Owns pending local resources; can only continue cleanup, never execution."""

    __slots__ = ("_session",)

    def __init__(self, session: _ProcessSession) -> None:
        self._session = session
        with _PENDING_LOCK:
            _PENDING.add(self)

    def __repr__(self) -> str:
        return "<ProcessCleanupHandle>"

    def __deepcopy__(self, memo):
        # An ownership capability must not duplicate process/thread/pipe handles.
        return self

    @property
    def observation(self) -> ProcessCleanup:
        return self._session.observation()

    def finish(self, *, timeout_ms: int = 5_000) -> ProcessCleanup:
        _validate_timeout(timeout_ms, "cleanup_timeout_ms")
        result = self._session.cleanup(timeout_ms)
        if result.resources_released:
            with _PENDING_LOCK:
                _PENDING.discard(self)
        return result


def pending_process_cleanups() -> tuple[ProcessCleanupHandle, ...]:
    """Host-owned pending resources also survive a discarded CLI/result wrapper."""
    with _PENDING_LOCK:
        released = {handle for handle in _PENDING if handle.observation.resources_released}
        _PENDING.difference_update(released)
        return tuple(_PENDING)


def _validate_timeout(value: int, name: str) -> None:
    if type(value) is not int or value < 1 or value > MAX_ISOLATED_TIMEOUT_MS:
        raise ValueError(f"isolated {name} must be between 1 and {MAX_ISOLATED_TIMEOUT_MS}")


@dataclass(frozen=True, slots=True)
class IsolatedProcessResult:
    status: IsolatedProcessStatus
    payload: bytes | None
    exit_code: int | None
    error_code: str | None
    cleanup: ProcessCleanup | None = field(default=None, kw_only=True, compare=False)
    cleanup_handle: ProcessCleanupHandle | None = field(default=None, kw_only=True, compare=False, repr=False)

    def __post_init__(self) -> None:
        if self.cleanup is not None and not isinstance(self.cleanup, ProcessCleanup):
            raise ValueError("isolated cleanup observation is invalid")
        if self.cleanup_handle is not None and not isinstance(self.cleanup_handle, ProcessCleanupHandle):
            raise ValueError("isolated cleanup handle is invalid")
        if (self.cleanup_handle is not None) != (self.cleanup is not None and not self.cleanup.resources_released):
            raise ValueError("pending cleanup must retain its ownership handle")
        if not isinstance(self.status, IsolatedProcessStatus):
            raise ValueError("isolated process status is invalid")
        if self.exit_code is not None and type(self.exit_code) is not int:
            raise ValueError("isolated process exit_code must be an integer or null")
        if self.status is IsolatedProcessStatus.COMPLETED:
            if type(self.payload) is not bytes:
                raise ValueError("completed isolated process requires bytes payload")
            if self.exit_code != 0 or self.error_code is not None:
                raise ValueError("completed isolated process metadata is inconsistent")
            return
        if self.payload is not None:
            raise ValueError("failed isolated process must not expose a payload")
        if not isinstance(self.error_code, str) or not self.error_code:
            raise ValueError("failed isolated process requires an error code")
        if self.status is IsolatedProcessStatus.CRASHED and (
            self.exit_code is None or self.exit_code == 0
        ):
            raise ValueError("crashed isolated process requires a non-zero exit code")


class ProcessIsolatedRuntime:
    """Runs a trusted bytes-to-bytes Runtime entrypoint in a spawned process."""

    def __init__(
        self,
        target: Callable[[bytes], bytes],
        *,
        timeout_ms: int = 30_000,
        cleanup_timeout_ms: int = 5_000,
        max_payload_bytes: int = MAX_ISOLATED_PAYLOAD_BYTES,
    ) -> None:
        if not callable(target):
            raise TypeError("isolated Runtime target must be callable")
        _validate_timeout(timeout_ms, "timeout_ms")
        _validate_timeout(cleanup_timeout_ms, "cleanup_timeout_ms")
        if (
            type(max_payload_bytes) is not int
            or max_payload_bytes < 1
            or max_payload_bytes > MAX_ISOLATED_PAYLOAD_BYTES
        ):
            raise ValueError(
                "isolated max_payload_bytes must be between 1 and "
                f"{MAX_ISOLATED_PAYLOAD_BYTES}"
            )
        self.target = target
        self.timeout_ms = timeout_ms
        self.cleanup_timeout_ms = cleanup_timeout_ms
        self.max_payload_bytes = max_payload_bytes

    def execute(self, payload: bytes) -> IsolatedProcessResult:
        if type(payload) is not bytes:
            raise TypeError("isolated Runtime payload must be bytes")
        if len(payload) > self.max_payload_bytes:
            raise ValueError("isolated Runtime payload exceeds the configured limit")

        deadline = monotonic_ns() + self.timeout_ms * 1_000_000
        session = _ProcessSession(self.target, payload, self.max_payload_bytes, deadline)
        try:
            session.start()
            remaining = max(0, deadline - monotonic_ns()) / 1_000_000_000
            ready = remaining > 0 and session.wait(remaining)
            expired = monotonic_ns() >= deadline
            start_failed = session.start_failed
            result = None
            if ready and not expired and not start_failed:
                frame, exit_code, reaped = session.exchange()
                if reaped and frame is not None:
                    result = self._from_frame(frame, exit_code)
                else:
                    result = self._without_frame(exit_code)
                expired = monotonic_ns() >= deadline
        except BaseException as error:
            cleanup = session.cleanup(self.cleanup_timeout_ms)
            error.cleanup = cleanup
            error.cleanup_handle = None if cleanup.resources_released else ProcessCleanupHandle(session)
            raise
        cleanup = session.cleanup(self.cleanup_timeout_ms)
        handle = None if cleanup.resources_released else ProcessCleanupHandle(session)
        if ready and not expired and start_failed:
            raise ProcessIsolationError("isolated Runtime process could not start",
                                        cleanup=cleanup, cleanup_handle=handle) from None
        if not ready or expired:
            result = IsolatedProcessResult(IsolatedProcessStatus.TIMED_OUT, None,
                                           cleanup.exit_code, "ISOLATED_RUNTIME_TIMEOUT")
        return replace(result, cleanup=cleanup, cleanup_handle=handle)

    def _without_frame(self, exit_code: int | None) -> IsolatedProcessResult:
        if exit_code not in {None, 0}:
            return IsolatedProcessResult(
                IsolatedProcessStatus.CRASHED,
                None,
                exit_code,
                "ISOLATED_RUNTIME_CRASH",
            )
        return IsolatedProcessResult(
            IsolatedProcessStatus.PROTOCOL_ERROR,
            None,
            exit_code,
            "ISOLATED_RUNTIME_PROTOCOL_ERROR",
        )

    def _from_frame(
        self, frame: bytes, exit_code: int | None
    ) -> IsolatedProcessResult:
        if exit_code not in {None, 0}:
            return self._without_frame(exit_code)
        if frame.startswith(_FRAME_COMPLETED):
            return IsolatedProcessResult(
                IsolatedProcessStatus.COMPLETED,
                frame[1:],
                0,
                None,
            )
        if frame == _FRAME_TARGET_ERROR:
            return IsolatedProcessResult(
                IsolatedProcessStatus.TARGET_ERROR,
                None,
                0,
                "ISOLATED_RUNTIME_TARGET_ERROR",
            )
        return IsolatedProcessResult(
            IsolatedProcessStatus.PROTOCOL_ERROR,
            None,
            exit_code,
            "ISOLATED_RUNTIME_PROTOCOL_ERROR",
        )


class _ProcessSession:
    """Owns one exchange and explicit cleanup continuations outside the kernel."""

    def __init__(self, target, payload, limit, deadline) -> None:
        self._target, self._payload, self._limit, self._deadline = target, payload, limit, deadline
        self._state = Lock()
        self._process_lock = Lock()
        self._cleanup_lock = Lock()
        self._abort, self._started_done, self._done = Event(), Event(), Event()
        self._cleanup_done = Event()
        self._cleanup_thread = None
        self._cleanup_deadline = 0
        self._thread = Thread(target=self._run, daemon=True, name="nsl-isolated-exchange")
        self._process = self._receiver = self._sender = None
        self._sender_closed = self._receiver_closed = self._process_closed = False
        self._started = self._reaped = self._terminated = self._killed = False
        self._timed_out = self.start_failed = False
        self._exit_code = None
        self._frame = None
        self._errors: list[str] = []

    def _error(self, code) -> None:
        with self._state:
            if code not in self._errors:
                self._errors.append(code)

    def start(self) -> None:
        try:
            self._thread.start()
        except Exception:
            self.start_failed = True
            self._started_done.set()
            self._done.set()

    def wait(self, timeout) -> bool:
        return self._done.wait(timeout)

    def exchange(self):
        with self._state:
            return self._frame, self._exit_code, self._reaped

    def _run(self) -> None:
        try:
            try:
                context = multiprocessing.get_context("spawn")
                self._receiver, self._sender = context.Pipe(duplex=False)
                self._process = context.Process(target=_isolated_entry,
                    args=(self._target, self._payload, self._sender, self._limit, self._deadline))
                if self._abort.is_set() or monotonic_ns() >= self._deadline:
                    return
                self._process.start()
                self._started = True
            except Exception:
                self.start_failed = True
                return
            finally:
                self._started_done.set()
            self._close("sender")
            if self._abort.is_set():
                return
            try:
                frame = self._receive()
                if type(frame) is bytes and len(frame) <= self._limit + 1:
                    self._frame = frame
            except Exception:
                pass  # EOF, oversize and transport failure retain the existing protocol projection.
            while not self._abort.is_set():
                try:
                    with self._process_lock:
                        self._process.join(0)
                        code = self._process.exitcode
                    if code is not None:
                        with self._state:
                            self._exit_code, self._reaped = code, True
                        return
                except Exception:
                    self._error("REAP")
                    return
                remaining = max(0, self._deadline - monotonic_ns()) / 1_000_000_000
                if remaining == 0:
                    return
                self._abort.wait(min(0.005, remaining))
        finally:
            self._done.set()

    def _receive(self):
        # In particular on Windows, do not enter a pending overlapped read before
        # data is ready: killing a bootstrapping child need not wake that read.
        while not self._abort.is_set():
            remaining = max(0, self._deadline - monotonic_ns()) / 1_000_000_000
            if remaining == 0:
                return None
            if self._receiver.poll(min(0.01, remaining)):
                if self._abort.is_set():
                    return None
                return self._receiver.recv_bytes(self._limit + 1)
            with self._process_lock:
                self._process.join(0)
                code = self._process.exitcode
            if code is not None:
                with self._state:
                    self._exit_code, self._reaped = code, True
                # Drain a last frame that raced the first readiness probe and exit.
                if self._receiver.poll(0):
                    return self._receiver.recv_bytes(self._limit + 1)
                return None
        return None

    def _close(self, name) -> None:
        endpoint = getattr(self, "_" + name)
        if endpoint is not None and not getattr(self, "_" + name + "_closed"):
            try:
                endpoint.close()
                setattr(self, "_" + name + "_closed", True)
            except Exception:
                self._error(name.upper() + "_CLOSE")

    def _remaining_cleanup(self) -> float:
        with self._state:
            deadline = self._cleanup_deadline
        return max(0, deadline - monotonic_ns()) / 1_000_000_000

    def _alive(self) -> bool:
        try:
            return self._process.is_alive()
        except Exception:
            self._error("STATE")
            return True

    def _join(self, timeout) -> None:
        try:
            self._process.join(timeout)
            code = self._process.exitcode
            if code is not None:
                with self._state:
                    self._exit_code, self._reaped = code, True
        except Exception:
            self._error("REAP")

    def _clean(self, done) -> None:
        try:
            # A blocked start keeps ownership here, never on the bounded caller.
            self._started_done.wait()
            if self._started:
                with self._process_lock:
                    if self._alive():
                        self._terminated = True
                        try:
                            self._process.terminate()
                        except Exception:
                            self._error("TERMINATE")
                        self._join(min(0.05, self._remaining_cleanup() / 2))
                        if self._alive():
                            self._killed = True
                            try:
                                self._process.kill()
                            except Exception:
                                self._error("KILL")
                    self._join(self._remaining_cleanup())
            self._done.wait(self._remaining_cleanup())
            if self._done.is_set():
                # Never close a connection concurrently with a blocked read/start.
                self._close("sender")
                self._close("receiver")
                if not self._started or self._reaped:
                    self._close("process")
        finally:
            done.set()

    def cleanup(self, timeout_ms) -> ProcessCleanup:
        self._abort.set()
        deadline = monotonic_ns() + timeout_ms * 1_000_000
        with self._state:
            self._cleanup_deadline = max(deadline, self._cleanup_deadline)
        with self._cleanup_lock:
            if not self.observation().resources_released and (
                self._cleanup_thread is None or not self._cleanup_thread.is_alive()
            ):
                done = Event()
                self._cleanup_done = done
                self._cleanup_thread = Thread(target=self._clean, args=(done,), daemon=True,
                                              name="nsl-isolated-cleanup")
                try:
                    self._cleanup_thread.start()
                except Exception:
                    self._error("CLEANUP_START")
                    done.set()
            done = self._cleanup_done
        if not self.observation().resources_released:
            ready = done.wait(max(0, deadline - monotonic_ns()) / 1_000_000_000)
            if not ready or monotonic_ns() >= deadline:
                with self._state:
                    self._timed_out = True
        return self.observation()

    def observation(self) -> ProcessCleanup:
        with self._state:
            released = (self._started_done.is_set() and self._done.is_set()
                and (self._sender is None or self._sender_closed)
                and (self._receiver is None or self._receiver_closed)
                and (self._process is None or self._process_closed)
                and (not self._started or self._reaped))
            return ProcessCleanup(self._started_done.is_set(), self._started,
                self._terminated, self._killed, self._reaped, released,
                self._timed_out, self._exit_code, tuple(self._errors))


def _isolated_entry(
    target: Callable[[bytes], bytes],
    payload: bytes,
    sender: object,
    max_payload_bytes: int,
    deadline_ns: int | None = None,
) -> None:
    try:
        if deadline_ns is not None and monotonic_ns() >= deadline_ns:
            return
        try:
            result = target(payload)
        except Exception:
            sender.send_bytes(_FRAME_TARGET_ERROR)
            return
        if type(result) is not bytes or len(result) > max_payload_bytes:
            sender.send_bytes(_FRAME_PROTOCOL_ERROR)
            return
        sender.send_bytes(_FRAME_COMPLETED + result)
    finally:
        sender.close()
