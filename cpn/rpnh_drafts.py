"""Explicit local follow-up drafts; no queue, task execution from private CLI, or cross-root read."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shlex
import stat
import sys
from uuid import UUID, uuid4

SCHEMA = "rpnh/private_followup_draft/v1"
STATES = {"not_submitted", "handoff_attempted", "original_accepted_observed", "unknown_after_attempt"}
KEY_PREFIX = "local-followup-draft/v1:"


def _now():
    return datetime.now(timezone.utc).isoformat()


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("draft text must be nonempty")
    return value


def _path(value):
    path = Path(value).expanduser().absolute()
    if path != path.resolve():
        raise ValueError("select one canonical private path")
    return path


def _identity(value):
    try:
        identity = UUID(value)
    except (ValueError, AttributeError) as exc:
        raise ValueError("invalid draft ID") from exc
    if identity.version != 4 or str(identity) != value:
        raise ValueError("invalid draft ID")
    return value


def _private_mode(st, *, directory=False):
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(st.st_mode) or st.st_mode & 0o077 or st.st_uid != os.getuid():
        raise ValueError("select an owner-private existing store or ordinary private draft file")


class DraftStore:
    """Explicit user-elected single local shelf, never a Registry or business lock."""
    def __init__(self, root, *, create=False):
        # This candidate's real durable filesystem protocol is POSIX local.
        # Other existing frontends/defaults remain unchanged.
        if os.name != "posix":
            raise RuntimeError("private durable draft store requires supported POSIX local storage")
        self.root = _path(root)
        created_or_raced = create and not self.root.exists()
        if created_or_raced:
            try:
                self.root.mkdir(mode=0o700)
            except FileExistsError:
                pass
        _private_mode(self.root.lstat(), directory=True)
        if create:
            # Only explicit add elects creation. An already visible shelf may
            # be the other first creator's not-yet-durable entry, so existence
            # alone is not proof. Sync this one elected durable parent entry
            # before an add can return; never on read/send/edit/drop.
            self._sync_directory(self.root.parent)

    def _record(self, i):
        return self.root / (_identity(i) + ".json")

    @contextmanager
    def _mutate(self, i):
        # Only one exact draft shares this native local lock. Nothing here
        # coordinates workers, different draft IDs, or different root stores.
        import fcntl
        lock = self.root / (_identity(i) + ".lock")
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
        fd = os.open(lock, flags, 0o600)
        primary = None
        try:
            _private_mode(os.fstat(fd))
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        except BaseException as exc:
            primary = exc
            raise
        finally:
            # close releases the original local flock; it is never deleted
            # because a second process may already have opened its inode.
            try:
                os.close(fd)
            except BaseException:
                if primary is None:
                    raise

    def _sync_directory(self, path=None):
        fd = os.open(self.root if path is None else path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        primary = None
        try:
            os.fsync(fd)
        except BaseException as exc:
            primary = exc
            raise
        finally:
            try:
                os.close(fd)
            except BaseException:
                if primary is None:
                    raise

    def _read(self, i):
        path = self._record(i)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        with os.fdopen(fd, "r", encoding="utf-8") as f:
            _private_mode(os.fstat(f.fileno()))
            value = json.load(f)
        expected = {"schema", "draft_id", "session_root", "label", "text", "state",
                    "attempt_key", "attempt_target", "original", "historical_original", "last_error",
                    "created_at", "updated_at"}
        if (not isinstance(value, dict) or set(value) != expected
                or value["schema"] != SCHEMA or value["draft_id"] != i
                or value["state"] not in STATES
                or not isinstance(value["session_root"], str)
                or not Path(value["session_root"]).is_absolute()):
            raise ValueError("private draft record unavailable or malformed")
        if value["state"] == "not_submitted":
            if any(value[k] is not None for k in ("attempt_key", "attempt_target", "original", "historical_original")):
                raise ValueError("unsubmitted draft contains attempt evidence")
            _text(value["text"])
        elif (not isinstance(value["attempt_key"], str)
                or not value["attempt_key"].startswith(KEY_PREFIX)
                or not isinstance(value["attempt_target"], dict)):
            raise ValueError("attempted draft lacks local durable attempt evidence")
        return value

    def _write(self, value):
        # No original turn may start unless this exact durable attempted write
        # (file + directory) has actually returned. A later failure is never
        # used as evidence of non-admission.
        path = self._record(value["draft_id"])
        tmp = self.root / (".draft-" + uuid4().hex + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, 0o600)
        primary = None
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(value, f, ensure_ascii=False, indent=2)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            self._sync_directory()
        except BaseException as exc:
            primary = exc
            raise
        finally:
            try:
                tmp.unlink()
            except FileNotFoundError:
                pass
            except BaseException:
                if primary is None:
                    raise

    @staticmethod
    def _view(value, *, body=False):
        view = {k: v for k, v in value.items() if k != "text"}
        if body:
            view["text"] = value["text"]
        return view

    def add(self, session, text, label=None):
        target = str(_path(session))
        i = str(uuid4())
        now = _now()
        value = {"schema": SCHEMA, "draft_id": i, "session_root": target,
                 "label": label, "text": _text(text), "state": "not_submitted",
                 "attempt_key": None, "attempt_target": None, "original": None,
                 "historical_original": None, "last_error": None, "created_at": now, "updated_at": now}
        with self._mutate(i):
            if self._record(i).exists():
                raise RuntimeError("new draft ID collision")
            self._write(value)
        return self._view(value)

    def list(self, session):
        target = str(_path(session))
        out = []
        for path in sorted(self.root.glob("*.json")):
            try:
                i = _identity(path.stem)
            except ValueError:
                continue
            try:
                v = self._read(i)
            except FileNotFoundError:
                continue
            if v["session_root"] == target:
                out.append({k: v[k] for k in ("draft_id", "label", "state", "session_root",
                                               "created_at", "updated_at")})
        return out

    def show(self, i, *, body=False):
        return self._view(self._read(i), body=body)

    def edit(self, i, text):
        with self._mutate(i):
            v = self._read(i)
            if v["state"] != "not_submitted":
                raise ValueError("attempted draft cannot be edited or sent again")
            v["text"] = _text(text)
            v["updated_at"] = _now()
            self._write(v)
            return self._view(v)

    def drop(self, i):
        with self._mutate(i):
            v = self._read(i)
            if v["state"] == "original_accepted_observed":
                # User removes only the local text; preserve receipt and
                # attempt marker to prevent treating it as a new draft.
                v["text"] = None
                v["updated_at"] = _now()
                self._write(v)
                return self._view(v)
            if v["state"] != "not_submitted":
                raise ValueError("unknown attempted draft cannot be dropped as unsubmitted")
            self._record(i).unlink()
            self._sync_directory()
            return {"draft_id": i, "local_unsubmitted_draft_removed": True}

    @staticmethod
    def _selected_owner(session, focus_main):
        if not focus_main:
            raise ValueError("draft delivery requires the main focus, not a child")
        session._assert_owner_lease()

    @staticmethod
    def _target(session):
        from cpn.rpnh.registry.publication import _ref_payload
        return {"root": str(session.root), "task_id": str(session._registry_core.task_id),
                "branch_id": session._registry_core.branch_id,
                "thread_ref": _ref_payload(session._thread_ref)}

    @staticmethod
    def _preserve_previous(v):
        # At most one strongest previously established actual receipt window
        # in addition to the latest current attempt. Never assemble a new
        # current receipt from old fields or grow a general audit log.
        candidates = [w for w in (v["historical_original"], v["original"]) if w is not None]
        def strength(w):
            attempt = w.get("selected_attempt_source") or {}
            child = w.get("child_link") or {}
            return (sum(v is not None for v in (
                w.get("accepted_ref"), w.get("attempt_ref"), w.get("main_execution_receipt_ref"),
                attempt.get("terminal_evidence_ref"), attempt.get("terminal_result_ref"),
                child.get("main_child_registry_link_ref"), child.get("child_task_ref"), child.get("child_run_ref"))),
                w.get("observation_complete") is True)
        if candidates:
            v["historical_original"] = max(enumerate(candidates),
                key=lambda item: (strength(item[1]), item[0]))[1]
        v["original"] = None

    @classmethod
    def _current_unknown(cls, v, code):
        cls._preserve_previous(v)
        if v["state"] != "original_accepted_observed":
            v["state"] = "unknown_after_attempt"
        v["last_error"] = code

    def _observable(self, v, session):
        self._selected_owner(session, True)
        if v["session_root"] != str(session.root):
            raise ValueError("draft belongs to a different selected root")
        # Whole-parent native history is processed by this already-current
        # authorized owner; output only this exact draft's receipt.
        old = _known_accepted_ref(v)
        observed = _observe_original(session.history_registry, v)
        if observed is None:
            self._current_unknown(v, "current-original-match-not-observed")
            return
        if old is not None and old != observed["accepted_ref"]:
            raise RuntimeError("previous accepted draft reference differs")
        self._preserve_previous(v)
        v["original"] = observed
        v["state"] = "original_accepted_observed"
        v["last_error"] = observed["observation_error"]

    def current_status(self, i, session, focus_main):
        self._selected_owner(session, focus_main)
        with self._mutate(i):
            v = self._read(i)
            if v["session_root"] != str(session.root):
                raise ValueError("draft belongs to a different selected root")
            if v["state"] == "not_submitted":
                return self._view(v)
            try:
                self._observable(v, session)
            except (OSError, ValueError, TypeError, RuntimeError) as exc:
                self._current_unknown(v, type(exc).__name__)
            v["updated_at"] = _now()
            self._write(v)
            return self._view(v)

    def send(self, i, session, focus_main, run_original):
        # Original live Owner/focus and explicit selected root only. Reject all
        # original active states including terminal not committed by parent.
        self._selected_owner(session, focus_main)
        with self._mutate(i):
            v = self._read(i)
            if v["session_root"] != str(session.root):
                raise ValueError("draft belongs to a different selected root")
            if v["state"] != "not_submitted":
                raise ValueError("draft was already attempted; use its original receipt, never resend")
            if session.active_turn_snapshot() is not None:
                raise ValueError("original main turn is not settled; use its original controls")
            v["attempt_target"] = self._target(session)
            v["attempt_key"] = KEY_PREFIX + str(uuid4())
            v["state"] = "handoff_attempted"
            v["updated_at"] = _now()
            self._write(v)
        # The durable irreversible local state is visible now. Other mutators
        # on this draft cannot return it to not_submitted, and unrelated drafts
        # remain usable while the real ordinary turn runs.
        primary = None
        result = None
        try:
            result = run_original(session, v["text"], idempotency_key=v["attempt_key"])
        except BaseException as exc:
            primary = exc
        try:
            with self._mutate(i):
                current = self._read(i)
                if current["attempt_key"] != v["attempt_key"]:
                    raise RuntimeError("local attempted record identity changed")
                if current["state"] != "original_accepted_observed":
                    current["state"] = "unknown_after_attempt"
                if isinstance(primary, KeyboardInterrupt):
                    # A real interruption is not permission to start another
                    # original read. Preserve the durable marker and known
                    # previous safe observation, if one exists.
                    self._current_unknown(current, type(primary).__name__)
                else:
                    try:
                        self._observable(current, session)
                    except BaseException as exc:
                        self._current_unknown(current, type(exc).__name__)
                        if isinstance(exc, KeyboardInterrupt) and primary is None:
                            primary = exc
                if primary is not None:
                    current["last_error"] = type(primary).__name__
                elif result is False:
                    current["last_error"] = "original-turn-reported-failure"
                current["updated_at"] = _now()
                self._write(current)
        except BaseException as exc:
            if primary is None:
                primary = exc
            else:
                # No body, paths or raw error data on this supplemental stream.
                try:
                    print("draft receipt unavailable: " + type(exc).__name__, file=sys.stderr)
                except BaseException:
                    pass
        if primary is not None:
            raise primary
        return result


def _known_accepted_ref(value):
    for w in (value["original"], value["historical_original"]):
        if w is not None and w.get("accepted_ref") is not None:
            return w["accepted_ref"]
    return None


def _observe_original(reader, value):
    from cpn.rpnh.registry.main_thread import _parse_ref
    from cpn.rpnh.registry.publication import _ref_payload
    from cpn.rpnh.main_session import MainSession

    target = value["attempt_target"]
    cut = reader.capture_read_cut()
    bound = _parse_ref(target["thread_ref"])
    if (str(cut.task_id) != target["task_id"] or cut.branch_id != target["branch_id"]
            or cut.thread_ref.entity_type != bound.entity_type
            or cut.thread_ref.entity_id != bound.entity_id):
        raise RuntimeError("current native parent differs from attempted original source")
    matches = []
    for lineage in reader._turn_lineages(cut.thread_ref.entity_id, view=cut.view):
        first_ref, first = lineage[0]
        event = reader.core.event_store.object_publication_event(first_ref.version_id,
                                                                object_type=first_ref.entity_type)
        command = json.loads(event.command_id)
        if not isinstance(command, dict) or command.get("caller_idempotency_key") != value["attempt_key"]:
            continue
        material = command.get("material")
        thread = _parse_ref(material["thread_ref"]) if isinstance(material, dict) else None
        if (event.task_id != cut.task_id or event.branch_id != cut.branch_id
                or event.ordinal > cut.view.through_ordinal
                or command.get("authority") != "main_thread/v1" or command.get("command") != "accept_turn"
                or not isinstance(material, dict) or material.get("turn_ref") != _ref_payload(first_ref)
                or material.get("user_input") != first["user_input"]
                or thread is None or thread.entity_type != cut.thread_ref.entity_type
                or thread.entity_id != cut.thread_ref.entity_id):
            raise RuntimeError("original acceptance lineage differs")
        if value["text"] is not None:
            if first["user_input"].get("text") != value["text"]:
                raise RuntimeError("selected original input differs from attempted draft")
        elif _known_accepted_ref(value) != _ref_payload(first_ref):
            raise RuntimeError("cleared draft has no retained exact accepted reference")
        matches.append((lineage, event))
    if len(matches) > 1:
        raise RuntimeError("ambiguous original acceptance")
    if not matches:
        return None
    lineage, event = matches[0]
    ref, current = lineage[-1]
    out = {"accepted_ref": _ref_payload(lineage[0][0]), "accepted_event_id": str(event.event_id),
           "accepted_ordinal": event.ordinal, "current_turn_ref": _ref_payload(ref),
           "parent_state": current["state"], "attempt_ref": None, "main_execution_receipt_ref": None,
           "main_attempt_outcome": None, "main_run_outcome": None, "child_registration": "unknown",
           "child_link": None, "child_terminal_observed": False, "source": {
              "task_id": str(cut.task_id), "branch_id": cut.branch_id, "thread_ref": _ref_payload(cut.thread_ref),
              "boundary_event_id": str(cut.boundary_event_id), "through_ordinal": cut.view.through_ordinal},
           "observation_complete": False, "observation_error": None}
    # Acceptance itself is already evidenced. Preserve it even when a later
    # interpretation of the selected attempt or child cannot be completed.
    try:
        if len(lineage) > 1:
            if lineage[1][1]["state"] != "running":
                raise RuntimeError("original attempt predecessor unavailable")
            out["attempt_ref"] = _ref_payload(lineage[1][0])
        if current.get("execution_receipt_ref") is not None:
            rec_ref = _parse_ref(current["execution_receipt_ref"])
            rec = reader._read_exact(reader.core, rec_ref, expected_type="main_turn_execution_receipt/v1",
                                     view=cut.view)
            if (len(lineage) < 2 or rec["main_turn_execution_receipt_ref"] != _ref_payload(rec_ref)
                    or rec["main_turn_ref"] != out["attempt_ref"]
                    or rec["attempt_relative_path"] != lineage[1][1]["attempt_relative_path"]):
                raise RuntimeError("original execution receipt differs from selected attempt")
            out.update(main_execution_receipt_ref=_ref_payload(rec_ref), main_attempt_outcome=rec["outcome"],
                       main_run_outcome=rec["run_outcome"], selected_attempt_source={
                           "task_ref": rec["child_task_ref"], "run_ref": rec["child_run_ref"],
                           "terminal_evidence_ref": rec["terminal_evidence_ref"],
                           "terminal_result_ref": rec["terminal_result_ref"]})
        if current["state"] == "committed":
            decision = MainSession._decision_from_document(current["answer"])
            if decision.task is None:
                out["child_registration"] = "not-requested"
            else:
                links = [items[-1][1] for items in
                         reader._child_registry_link_lineages(cut.thread_ref.entity_id, view=cut.view)
                         if items[-1][1].get("origin_main_turn_ref") == _ref_payload(ref)]
                if len(links) > 1 or (links and links[0]["task_kind"] != decision.task.kind):
                    raise RuntimeError("selected child link differs")
                if links:
                    link = links[0]
                    out["child_registration"] = "registered"
                    out["child_link"] = {k: link.get(k) for k in (
                        "task_control_id", "task_kind", "main_child_registry_link_ref", "state",
                        "child_task_ref", "child_run_ref")}
        out["observation_complete"] = True
    except (OSError, ValueError, TypeError, RuntimeError, KeyError) as exc:
        out["observation_error"] = type(exc).__name__
    return out


def _print(value):
    print(json.dumps(value, ensure_ascii=False))


def _input(args):
    if args.text is not None:
        return args.text
    if args.file == "-":
        return sys.stdin.read()
    return Path(args.file).expanduser().read_text(encoding="utf-8")


def _text_flags(p):
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--text")
    g.add_argument("--file", help="Explicit user's local text file or - for stdin")


def cli(arguments):
    p = argparse.ArgumentParser(prog="rpnh drafts", allow_abbrev=False)
    p.add_argument("--store", required=True, help="Explicit user-private local draft shelf")
    sub = p.add_subparsers(dest="mode", required=True)
    a = sub.add_parser("add", allow_abbrev=False)
    a.add_argument("--session", required=True); a.add_argument("--label"); _text_flags(a)
    a = sub.add_parser("list", allow_abbrev=False); a.add_argument("--session", required=True)
    for mode in ("show", "status", "drop", "edit"):
        a = sub.add_parser(mode, allow_abbrev=False); a.add_argument("id")
        if mode == "edit":
            _text_flags(a)
    x = p.parse_args(arguments)
    s = DraftStore(x.store, create=x.mode == "add")
    if x.mode == "add":
        result = s.add(x.session, _input(x), x.label)
    elif x.mode == "list":
        result = s.list(x.session)
    elif x.mode == "edit":
        result = s.edit(x.id, _input(x))
    elif x.mode == "drop":
        result = s.drop(x.id)
    else:
        result = s.show(x.id, body=x.mode == "show")
    _print(result)
    return 0


def basic_command(session, line, *, focus_main, run_original):
    if not (line == "/drafts" or line.startswith("/drafts ")
            or line == "/draft" or line.startswith("/draft ")):
        return False, False
    parts = shlex.split(line)
    if parts[0] == "/drafts":
        if len(parts) != 3 or parts[1] != "--store":
            raise ValueError("usage: /drafts --store PRIVATE_DIR")
        _print(DraftStore(parts[2]).list(session.root))
        return True, False
    if len(parts) != 5 or parts[1] not in ("send", "status") or parts[3] != "--store":
        raise ValueError("usage: /draft send|status ID --store PRIVATE_DIR")
    store = DraftStore(parts[4])
    if parts[1] == "status":
        _print(store.current_status(parts[2], session, focus_main))
        return True, False
    store.send(parts[2], session, focus_main, run_original)
    _print(store.show(parts[2]))
    return True, True
