"""Linux invocation-owned process trees that retain the caller process group.

The supervisor is only an OS lifetime owner. It does not interpret application
results, grant authority, retry commands, or change the target environment.
"""
from __future__ import annotations

import ctypes
from dataclasses import dataclass
import errno
import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import time
from types import ModuleType


_STARTUP_STAGES = (
    "descriptor-read", "subreaper-setup", "proc-children-view",
    "signal-setup", "target-start",
)


@dataclass(frozen=True, slots=True)
class _StartupDiagnostic:
    stage: str
    errno: int | None


def _parse_startup_tail(tail):
    # Called only after the original non-ready branch consumed E. The valid
    # remainder is version, stage, flag and uint32 errno, exactly seven bytes.
    if type(tail) is not bytes or len(tail) != 7:
        return None
    version, stage, known = tail[:3]
    number = int.from_bytes(tail[3:], "big")
    if (version != 1 or not 1 <= stage <= len(_STARTUP_STAGES)
            or known not in (0, 1)
            or (known == 0 and number != 0)
            or (known == 1 and not 1 <= number <= 65535)):
        return None
    return _StartupDiagnostic(_STARTUP_STAGES[stage - 1],
                              number if known else None)


def _read_startup_diagnostic(report_fd):
    # A ready first byte alone does not establish availability of the tail.
    # Observe once, without waiting, and allow one extra byte to reject an
    # overlong frame in the same read. Failure or a partial frame remains the
    # original generic startup failure. Restore the existing descriptor mode.
    try:
        blocking = os.get_blocking(report_fd)
        if blocking:
            os.set_blocking(report_fd, False)
        try:
            tail = os.read(report_fd, 8)
        finally:
            if blocking:
                os.set_blocking(report_fd, True)
        return _parse_startup_tail(tail)
    except BaseException:
        return None


class ProcessStartError(OSError):
    def __init__(self, code, *, startup_diagnostic=None):
        self.code = code
        self._startup_diagnostic = (
            startup_diagnostic if type(startup_diagnostic) is _StartupDiagnostic
            and type(code) is str and code == "local_process_unavailable"
            and type(startup_diagnostic.stage) is str
            and startup_diagnostic.stage in _STARTUP_STAGES
            and (startup_diagnostic.errno is None
                 or type(startup_diagnostic.errno) is int
                 and 1 <= startup_diagnostic.errno <= 65535) else None)
        super().__init__(code)

    @property
    def startup_diagnostic(self):
        return self._startup_diagnostic


def startup_diagnostic_message(error):
    """Only the current direct error or its existing explicit typed cause."""
    for _ in range(3):
        if type(error) is ProcessStartError:
            item = error.startup_diagnostic
            if item is None:
                return None
            number = "" if item.errno is None else f" errno={item.errno}"
            return (f"RPNH owned process startup: step={item.stage}{number}; "
                    "original launch error retained.")
        # No arbitrary wrapper, ambient context, exception text, late log,
        # or import of another component to obtain diagnostic authority.
        allowed = False
        for module_name, class_name in (
                ("cpn.components.tool_executors", "RuntimeEnvironmentFrameworkFault"),
                ("cpn.plugins.worker", "WorkerFailure")):
            module = sys.modules.get(module_name)
            if (type(module) is ModuleType
                    and type(error) is vars(module).get(class_name)):
                allowed = True
                break
        if not allowed:
            return None
        error = error.__cause__
    return None


def write_startup_diagnostic(error):
    """Best effort on the existing local human diagnostic stream only."""
    try:
        message = startup_diagnostic_message(error)
        if message is not None:
            sys.stderr.write(message + "\n")
            sys.stderr.flush()
    except BaseException:
        pass


class ProcessCleanupError(RuntimeError):
    """The invocation tree has not been confirmed reaped; never retry it."""


def _environment_descriptor(document):
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        create = libc.memfd_create
    except AttributeError as exc:
        raise OSError(errno.ENOSYS, "anonymous launch descriptor unavailable") from exc
    create.argtypes = (ctypes.c_char_p, ctypes.c_uint)
    create.restype = ctypes.c_int
    descriptor = create(b"rpnh-process-launch", 1)  # MFD_CLOEXEC
    if descriptor < 0:
        raise OSError(ctypes.get_errno(), "anonymous launch descriptor unavailable")
    try:
        with os.fdopen(os.dup(descriptor), "wb") as stream:
            stream.write(json.dumps(document, ensure_ascii=True).encode("utf-8"))
            stream.seek(0)
    except BaseException:
        os.close(descriptor)
        raise
    return descriptor


class SupervisedProcess:
    """Popen-shaped handle for an owned tree; pid identifies its supervisor.

    The original target exit status is preserved. Cleanup is confirmed only
    after the owned descendants have exited and been reaped.
    had_live_descendants records whether target exit required descendant cleanup;
    strict installation callers can refuse such a completion without weakening
    the existing LLM/worker result policy.
    """
    def __init__(self, process, report_fd):
        self._process = process
        self._report_fd = report_fd
        self.started = False
        self._startup_error_marker_seen = False
        self.cleanup_complete = False
        self.had_live_descendants = False

    @property
    def pid(self):
        return self._process.pid

    @property
    def returncode(self):
        return self._process.returncode

    @property
    def stdin(self):
        return self._process.stdin

    @property
    def stdout(self):
        return self._process.stdout

    @property
    def stderr(self):
        return self._process.stderr

    def _collect_report(self):
        if self._report_fd is None:
            return
        try:
            # Once E was consumed on the non-ready branch, its residue is
            # never a cleanup marker (including an invalid/partial frame).
            # The original wait/stop and report descriptor close still occur.
            if self._startup_error_marker_seen:
                return
            value = os.read(self._report_fd, 8)
            # A startup interruption can leave the ready marker unread.
            if value.startswith(b"R"):
                value = value[1:]
            self.cleanup_complete = value in (b"C0", b"C1")
            self.had_live_descendants = value == b"C1"
        finally:
            os.close(self._report_fd)
            self._report_fd = None

    def poll(self):
        result = self._process.poll()
        if result is not None:
            self._collect_report()
        return result

    def wait(self, timeout=None):
        result = self._process.wait(timeout=timeout)
        self._collect_report()
        return result

    def communicate(self, input=None, timeout=None):
        result = self._process.communicate(input=input, timeout=timeout)
        self._collect_report()
        return result

    def terminate(self):
        self._process.terminate()

    def kill(self):
        # Never SIGKILL the reaper before it has collected its owned descendants.
        stop_process(self)


def stop_process(process: SupervisedProcess, timeout=2):
    try:
        process.terminate()
        process.wait(timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ProcessCleanupError("owned process cleanup was not confirmed") from exc
    if process.started and not process.cleanup_complete:
        raise ProcessCleanupError("owned process cleanup was not confirmed")


def _wait_started(process, *, deadline, interrupted):
    with selectors.DefaultSelector() as ready:
        ready.register(process._report_fd, selectors.EVENT_READ)
        while True:
            if interrupted is not None and interrupted():
                raise ProcessStartError("owner_interrupted")
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                raise ProcessStartError("timeout")
            if ready.select(0.05 if remaining is None else min(remaining, 0.05)):
                marker = os.read(process._report_fd, 1)
                if marker != b"R":
                    diagnostic = None
                    if marker == b"E":
                        process._startup_error_marker_seen = True
                        diagnostic = _read_startup_diagnostic(process._report_fd)
                    raise ProcessStartError("local_process_unavailable",
                                            startup_diagnostic=diagnostic)
                process.started = True
                return


def start_process(argv, *, env, cwd=None, stdin=None, stdout=None, stderr=None,
                  pass_fds=(), executable=None, deadline=None, interrupted=None,
                  bufsize=-1):
    """Start the original target and confirm exec before exposing its input pipe.

    Uses Linux subreaper/procfs and anonymous descriptors. Non-Linux callers keep
    their existing platform implementation rather than silently losing cleanup.
    """
    if sys.platform != "linux":
        raise OSError(errno.ENOSYS, "owned inherited-group processes require Linux")
    target_fds = tuple(sorted(set(pass_fds)))
    for descriptor in target_fds:
        os.fstat(descriptor)  # Reject closed caller FDs before allocating ours.
    read_fd = write_fd = launch_fd = None
    process = None
    try:
        read_fd, write_fd = os.pipe()
        launch_fd = _environment_descriptor({
            "environment": dict(env), "pass_fds": target_fds,
            "executable": None if executable is None else os.fsdecode(executable),
        })
        command = (sys.executable, "-I", "-B", str(Path(__file__).with_name(
            "_process_supervisor.py")), str(write_fd), str(launch_fd), *argv)
        process = SupervisedProcess(subprocess.Popen(
            command, stdin=stdin, stdout=stdout, stderr=stderr, cwd=cwd,
            env=dict(env), close_fds=True, bufsize=bufsize,
            pass_fds=(write_fd, launch_fd, *target_fds), start_new_session=False), read_fd)
    except BaseException:
        if read_fd is not None:
            os.close(read_fd)
        raise
    finally:
        for descriptor in (write_fd, launch_fd):
            if descriptor is not None:
                os.close(descriptor)
    try:
        _wait_started(process, deadline=deadline, interrupted=interrupted)
    except BaseException:
        try:
            stop_process(process)
        finally:
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream is not None:
                    stream.close()
        raise
    return process
