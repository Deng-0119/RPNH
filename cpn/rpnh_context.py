"""Ordinary user-selected private registered reference basket.
No original write, new grants, body delivery, model dispatch, or source discovery.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat
import sys
from uuid import UUID, uuid4

SCHEMA = "rpnh/private_registered_context_basket/v1"
PROPOSAL_SCHEMA = "rpnh/private_context_reference_proposal/v1"
DEFAULT_FIELDS = ("resource_id", "resource_version_id", "media_type", "byte_count")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _path(value):
    p = Path(value).expanduser().absolute()
    if p != p.resolve():
        raise ValueError("select an exact canonical local private path")
    return p


def _private(st, *, directory=False):
    predicate = stat.S_ISDIR if directory else stat.S_ISREG
    if not predicate(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError("select the user's owner-private basket directory or file")


def _id(value):
    try:
        i = UUID(value)
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("invalid private basket entry ID") from exc
    if i.version != 4 or str(i) != value:
        raise ValueError("invalid private basket entry ID")
    return value


def _load_json(p):
    # These are explicitly supplied local reference descriptors, never a
    # source root, attachment, arbitrary registered payload or credential.
    from cpn.rpnh.collaboration.share_packages import strict_json
    return strict_json(Path(p).expanduser().read_bytes(), path="explicit-local-reference-descriptor")


def _catalog():
    from cpn.rpnh.registry.schema_catalog import SchemaCatalog
    from cpn.rpnh.collaboration.schema_catalog import registry_read_schema_data
    schemas, types, paths = registry_read_schema_data()
    return SchemaCatalog(schemas=schemas, types=types, schema_paths=paths)


def _reference(selection, resource, catalog):
    from cpn.rpnh.collaboration.references import SourceQualifiedResourceRef, SourceQualifiedVersionRef
    from cpn.rpnh.collaboration.registry_read_contracts import SourceSelection
    if not isinstance(selection, dict) or set(selection) != {"source_ref", "access_path"}:
        raise ValueError("one exact source task selection and access path required")
    sel = SourceSelection(SourceQualifiedVersionRef.from_dict(selection["source_ref"], catalog=catalog),
                          selection["access_path"])
    ref = SourceQualifiedResourceRef.from_dict(resource, catalog=catalog)
    if sel.source_ref.source_id != ref.source_id:
        raise ValueError("resource and selected source task identity differ")
    return sel, ref


def _write_new(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, allow_nan=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())


def _sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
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


class Basket:
    def __init__(self, path):
        if os.name != "posix":
            raise RuntimeError("private basket requires the supported local POSIX storage")
        self.path = _path(path)
        _private(self.path.parent.lstat(), directory=True)
        self.catalog = _catalog()

    @contextmanager
    def _mutate(self):
        # Only same private basket mutations depend on each other. No root,
        # native task, source reader or other basket is locked.
        import fcntl
        lock = self.path.with_name(self.path.name + ".lock")
        fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        primary = None
        try:
            _private(os.fstat(fd))
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        except BaseException as exc:
            primary = exc
            raise
        finally:
            try:
                os.close(fd)
            except BaseException:
                if primary is None:
                    raise

    def init(self, host_locator):
        # Merely the local explicitly chosen host configuration locus, not
        # reading it or obtaining its grants. No credentials are copied.
        locator = str(_path(host_locator))
        with self._mutate():
            _write_new(self.path, {"schema_version": SCHEMA,
                "declared_local_host_locator": locator, "entries": []})
            _sync_dir(self.path.parent)
        return {"local_basket_created": True, "selection_count": 0,
                "original_access_observed": False}

    def _read(self):
        fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        with os.fdopen(fd, "r", encoding="utf-8") as f:
            _private(os.fstat(f.fileno()))
            from cpn.rpnh.collaboration.share_packages import strict_json
            value = strict_json(f.read().encode("utf-8"), path="selected-private-basket")
        if (not isinstance(value, dict) or set(value) != {"schema_version", "declared_local_host_locator", "entries"}
                or value["schema_version"] != SCHEMA or not isinstance(value["entries"], list)
                or not isinstance(value["declared_local_host_locator"], str)):
            raise ValueError("invalid private basket")
        ids = set()
        for e in value["entries"]:
            if (not isinstance(e, dict) or set(e) != {"entry_id", "selection", "resource", "label", "created_at"}
                    or e["label"] is not None and not isinstance(e["label"], str)
                    or not isinstance(e["created_at"], str)):
                raise ValueError("invalid local selector record")
            i = _id(e["entry_id"])
            if i in ids:
                raise ValueError("duplicate private entry ID")
            ids.add(i)
            _reference(e["selection"], e["resource"], self.catalog)
        return value

    def _write(self, value):
        tmp = self.path.with_name(".context-" + uuid4().hex + ".tmp")
        primary = None
        try:
            _write_new(tmp, value)
            os.replace(tmp, self.path)
            _sync_dir(self.path.parent)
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

    def add(self, selection, resource, label):
        sel, ref = _reference(selection, resource, self.catalog)
        with self._mutate():
            value = self._read()
            match = [e for e in value["entries"] if
                     e["selection"] == sel.to_dict() and e["resource"] == ref.to_dict()]
            if len(match) > 1:
                raise ValueError("ambiguous private selector record")
            if match:
                # Exact declared same host locus/task/access/resource locator
                # only. No claim physical binding or actual source unchanged.
                if match[0]["label"] != label:
                    raise ValueError("exact local selector already exists with another label")
                return {"entry_id": match[0]["entry_id"], "new_local_selector": False,
                        "state": "user_selector_unobserved"}
            e = {"entry_id": str(uuid4()), "selection": sel.to_dict(),
                 "resource": ref.to_dict(), "label": label, "created_at": _now()}
            value["entries"].append(e)
            self._write(value)
            return {"entry_id": e["entry_id"], "new_local_selector": True,
                    "state": "user_selector_unobserved"}

    def remove(self, i):
        i = _id(i)
        with self._mutate():
            v = self._read()
            if not any(e["entry_id"] == i for e in v["entries"]):
                raise ValueError("selected private entry missing")
            v["entries"] = [e for e in v["entries"] if e["entry_id"] != i]
            self._write(v)
        return {"entry_id": i, "local_selector_removed": True, "original_resource_changed": False}

    def list(self):
        return {"selection_count": len(v := self._read()["entries"]),
                "entries": [{"entry_id": e["entry_id"], "label": e["label"],
                             "state": "user_selector_unobserved"} for e in v]}

    def show(self, i):
        v, es = self.choose([i])
        return {**es[0], "state": "user_selector_unobserved", "original_authority_established": False}

    def choose(self, ids):
        v = self._read()
        ids = tuple(_id(i) for i in ids)
        if not ids or len(set(ids)) != len(ids):
            raise ValueError("select one or more distinct private entry IDs")
        lookup = {e["entry_id"]: e for e in v["entries"]}
        if any(i not in lookup for i in ids):
            raise ValueError("selected private entry missing")
        return v, [lookup[i] for i in ids]


def _error(exc):
    from cpn.rpnh.collaboration.registry_read_contracts import RegistryReadSessionError
    if isinstance(exc, RegistryReadSessionError):
        return exc.code
    # No raw exception text, private source path or config contents.
    return "SOURCE_OBSERVATION_UNAVAILABLE"


def _history_cut(cut):
    d = cut.to_dict()
    # No session/cut live handle, credential or cross-process grant retained.
    return {"source_id": d["source_id"], "head": d["head"],
            "reader_contract_version": d["reader_contract_version"],
            "current_only_at_original_read_window": True}


def _source_session(v, rows, host_path, catalog):
    from cpn.rpnh.collaboration.read_host_config import load_read_host_config
    from cpn.rpnh.collaboration.registry_read_contracts import ExplicitSources, SelectedSourceSet
    from cpn.rpnh.collaboration.registry_read_session import RegistryReadSession
    actual_locator = str(_path(host_path))
    if actual_locator != v["declared_local_host_locator"]:
        raise ValueError("select the original basket's declared host configuration; never silently rebind an opaque ID")
    cfg = load_read_host_config(actual_locator)
    original = cfg.request.selection
    configured = {s.source_ref.source_id: s for s in original.sources}
    groups = {}
    facts = {}
    for e in rows:
        i = e["entry_id"]
        selection, ref = _reference(e["selection"], e["resource"], catalog)
        # Compare full actual original configured typed task, version and
        # access path, not only the opaque source_id, before any source opens.
        if configured.get(ref.source_id) != selection:
            facts[i] = {"entry_id": i, "state": "not_disclosed_or_unknown",
                        "code": "SELECTED_SOURCE_NOT_CONFIGURED", "actual_source_read": False}
            continue
        groups.setdefault(ref.source_id, []).append((e, ref))
    if not groups:
        return None, groups, facts, None
    selected = tuple(s for s in original.sources if s.source_ref.source_id in groups)
    if type(original) is SelectedSourceSet:
        subset = SelectedSourceSet(original.source_set_ref, selected)
    elif type(original) is ExplicitSources:
        subset = ExplicitSources(selected)
    else:
        raise ValueError("unsupported original source selection")
    # Preserve the original request category, exact manifest if present,
    # purpose, request limits and trusted binding/authority. No source-set
    # downgrade or new factory, credentials, paths or roots.
    request = replace(cfg.request, selection=subset)
    try:
        session = RegistryReadSession(request, cfg.binding)
    except Exception as exc:
        for members in groups.values():
            for e,_ in members:
                facts[e["entry_id"]] = {"entry_id": e["entry_id"], "state": "not_disclosed_or_unknown",
                                     "code": _error(exc), "actual_source_read": "not-established"}
        return None, {}, facts, {"request":request.to_dict(),"actual_session_constructed":False}
    return session, groups, facts, {"request":request.to_dict(),"actual_session_constructed":True}


def _structure_fields(fields):
    from cpn.rpnh.collaboration.material_read_policy import STRUCTURAL_RESOURCE_FIELDS
    from cpn.rpnh.collaboration.registry_typed_readers import DEFAULT_TYPED_READER_CATALOG
    selected = tuple(fields or DEFAULT_FIELDS)
    catalog_fields = DEFAULT_TYPED_READER_CATALOG.fields("resource_version/v1")
    if (not selected or len(set(selected)) != len(selected)
            or set(selected) - set(catalog_fields) or set(selected) - STRUCTURAL_RESOURCE_FIELDS):
        raise ValueError("choose only the original structural resource fields")
    return selected


def _unknown(rows, code):
    return {e["entry_id"]: {"entry_id": e["entry_id"], "state": "not_disclosed_or_unknown",
                            "code": code, "actual_source_read": "not-established"} for e in rows}


def _run_current_session(session, rows, facts, operation):
    """Original session once; keep safe already-returned windows on cleanup failure."""
    lifecycle = {"actual_session_entered": False, "actual_close_attempted": False,
                 "actual_close_returned": False, "first_error": None, "secondary_errors": [],
                 "actual_technical_returncode": 0}
    if session is None:
        return lifecycle
    primary = None
    def fault(exc, phase):
        nonlocal primary
        f = {"stage": phase, "type": type(exc).__name__, "code": _error(exc)}
        if primary is None:
            primary = exc
            lifecycle["first_error"] = f
            lifecycle["actual_technical_returncode"] = 130 if isinstance(exc, KeyboardInterrupt) else 2
        else:
            lifecycle["secondary_errors"].append(f)
    try:
        session.__enter__()
        lifecycle["actual_session_entered"] = True
        operation()
    except BaseException as exc:
        fault(exc, "original-session-operation" if lifecycle["actual_session_entered"] else "original-session-enter")
    finally:
        lifecycle["actual_close_attempted"] = True
        try:
            if lifecycle["actual_session_entered"]:
                session.__exit__(None if primary is None else type(primary), primary,
                                 None if primary is None else primary.__traceback__)
            else:
                session.close()
            lifecycle["actual_close_returned"] = True
        except BaseException as exc:
            fault(exc, "original-session-close")
    if primary is not None:
        for e in rows:
            if e["entry_id"] not in facts:
                facts[e["entry_id"]] = {"entry_id": e["entry_id"],"state": "not_disclosed_or_unknown",
                    "actual_source_read": "not-established", "code": "ORIGINAL_SESSION_NOT_COMPLETED"}
    return lifecycle


def observe(basket, ids, host_path, fields):
    selected_fields = _structure_fields(fields)
    value, rows = basket.choose(ids)
    try:
        session, groups, facts, selected_request = _source_session(value, rows, host_path, basket.catalog)
    except Exception as exc:
        session, groups, facts, selected_request = None, {}, _unknown(rows, _error(exc)), None
    def operation():
        for source_id, members in groups.items():
            try:
                cut = session.capture_cut(source_id)
            except Exception as exc:
                facts.update(_unknown([e for e,_ in members], _error(exc)))
                continue
            for e, ref in members:
                i = e["entry_id"]
                try:
                    result = session.read_exact(entry_ref=ref, at_cut=cut, projection=selected_fields)
                    # Original authorization, actual projection and final
                    # recheck already ran. No new direct raw data path.
                    partial = set(selected_fields) - set(result["record"])
                    facts[i] = {"entry_id": i, "state": "exact_structure_observed_at_specific_source_cut" if not partial else
                        "exact_resource_observed_structure_partial_at_specific_cut",
                        "reference": result["entry_ref"], "source_selection": e["selection"],
                        "source_cut": _history_cut(cut), "actual_source_read": True,
                        "structural_record": result["record"], "disclosure": result["disclosure"],
                        "unprovided_selected_fields": sorted(partial),
                        "access_revision": result["access_revision"],
                        "availability": result.get("availability"),
                        "availability_as_of": result.get("availability_as_of"),
                        "new_selected_material_body_delivery": False,
                        "consumer_authority_established": False}
                except Exception as exc:
                    facts.update(_unknown([e], _error(exc)))
    lifecycle = _run_current_session(session, rows, facts, operation)
    return {"original_operation": "read_exact_selected_structural_fields",
            "actual_selected_original_request":selected_request,
            "entries": [facts[e["entry_id"]] for e in rows],
            "global_atomic_snapshot": False, "body_or_model_delivery": False,
            "actual_session_lifecycle": lifecycle,
            "actual_technical_returncode": lifecycle["actual_technical_returncode"]}


def prepare(basket, ids, host_path, destination, user_text, proposal_path):
    if not isinstance(destination, str) or not destination.strip():
        raise ValueError("explicit existing original export destination required")
    if not isinstance(user_text, str) or not user_text.strip():
        raise ValueError("explicit user's own task text required")
    output = _path(proposal_path)
    _private(output.parent.lstat(), directory=True)
    if output.exists():
        raise ValueError("select a new private not-sent proposal file")
    value, rows = basket.choose(ids)
    try:
        session, groups, facts, selected_request = _source_session(value, rows, host_path, basket.catalog)
    except Exception as exc:
        session, groups, facts, selected_request = None, {}, _unknown(rows, _error(exc)), None
    def operation():
        for source_id, members in groups.items():
            authorization_entered = False
            try:
                cut = session.capture_cut(source_id)
                # One original export authorization of exact selected
                # resources at that current source cut. No selected
                # payload delivery or model input. Original governed
                # policy (including deny) remains unchanged.
                authorization_entered = True
                session.authorize_export(tuple(ref for _,ref in members),
                    destination=destination, at_cuts={source_id:cut})
            except Exception as exc:
                # This whole selected-source operation did not return a
                # complete authorization result. Original code may already
                # have considered different refs; no individual allow or deny
                # is established, and no per-entry retry is made.
                for e,_ in members:
                    facts[e["entry_id"]] = {"entry_id":e["entry_id"],
                        "state":"not_disclosed_or_unknown","code":_error(exc),
                        "operation_scope":"selected-source-group","source_id":source_id,
                        "group_result":"no_complete_group_authorization_result",
                        "individual_authorization":"not-established",
                        "original_group_authorization_call_entered":authorization_entered,
                        "actual_source_read":"not-established"}
                continue
            for e, ref in members:
                facts[e["entry_id"]] = {"entry_id": e["entry_id"],
                    "state": "current_original_export_authorization_observed",
                    "reference": ref.to_dict(), "source_selection": e["selection"],
                    "source_cut": _history_cut(cut), "destination": destination,
                    "actual_material_delivery": False, "consumer_authority_established": False}
    lifecycle = _run_current_session(session, rows, facts, operation)
    results = [facts[e["entry_id"]] for e in rows]
    eligible = all(f["state"]=="current_original_export_authorization_observed" for f in results)
    if lifecycle["actual_technical_returncode"]:
        # Keep real source-specific observations, but a failed session is not
        # an actually created private proposal or a completed original export.
        return {"proposal_id":None,"local_state":"private_proposal_not_created",
            "all_selected_source_exports_observed_allowed":None,
            "consumer_authority":"not_established_HOLD",
            "original_normal_text_acceptance":"not_observed_unknown",
            "target_ready_input":None,"automatic_submit":False,
            "actual_selected_original_request":selected_request,
            "actual_session_lifecycle":lifecycle,
            "actual_technical_returncode":lifecycle["actual_technical_returncode"],
            "source_export_outcomes":results}
    # This source-only product does not have an original current Consumer
    # adapter/independent processing authority proof. Caller or Viewer may
    # use a separate lawful mature route if already available. Never form a
    # target-ready model prompt, nor treat this local record as acceptance.
    proposal = {"schema_version": PROPOSAL_SCHEMA, "proposal_id": str(uuid4()),
        "created_at": _now(), "local_state": "reference_proposal_not_sent",
        "original_normal_text_acceptance": "not_observed_unknown",
        "old_or_current_consumer_trial": False, "destination": destination,
        "user_owned_text_for_private_preparation": user_text,
        "selected_local_entry_ids": list(ids), "source_export_observations": results,
        "actual_selected_original_request": selected_request,
        "actual_session_lifecycle":lifecycle,
        "all_selected_source_exports_observed_allowed": eligible,
        "consumer_authority": "not_established_HOLD",
        "native_material_binding": "unproven", "target_ready_input": None,
        "delivery_or_model_use": "not_observed", "automatic_submit": False}
    _write_new(output, proposal)
    _sync_dir(output.parent)
    return {"proposal_id": proposal["proposal_id"], "local_state": proposal["local_state"],
        "all_selected_source_exports_observed_allowed": eligible,
        "consumer_authority": proposal["consumer_authority"],
        "original_normal_text_acceptance": proposal["original_normal_text_acceptance"],
        "target_ready_input": None, "automatic_submit": False,
        "actual_selected_original_request": selected_request,
        "actual_session_lifecycle":lifecycle,"actual_technical_returncode":0,
        "source_export_outcomes": [{"entry_id": f["entry_id"], "state": f["state"], "code": f.get("code"),
            "operation_scope":f.get("operation_scope"),"individual_authorization":f.get("individual_authorization")} for f in results]}


def main(arguments):
    if arguments and arguments[0] == "preview":
        from cpn.rpnh.context_plan import ContextPlan
        parser = argparse.ArgumentParser(prog="rpnh context preview", allow_abbrev=False,
            description="Candidates only. In Basic, use /context preview then /context send.")
        parser.add_argument("file", type=Path, metavar="ABS_FILE")
        args = parser.parse_args(arguments[1:])
        print(json.dumps(ContextPlan.load(args.file).preview(), indent=2))
        return 0
    p = argparse.ArgumentParser(prog="rpnh context", allow_abbrev=False,
        epilog="For local procedural guidance use rpnh context preview ABS_FILE without --basket.",
        description="Private reference basket. Original Viewer/human delivery and ordinary task admission remain separate.")
    p.add_argument("--basket", required=True)
    sub = p.add_subparsers(dest="mode", required=True)
    a = sub.add_parser("init", allow_abbrev=False);a.add_argument("--host-locator",required=True)
    a = sub.add_parser("add", allow_abbrev=False);a.add_argument("--selection",required=True)
    a.add_argument("--resource-ref",required=True);a.add_argument("--label")
    sub.add_parser("list", allow_abbrev=False)
    for name in ("show","remove"):
        a = sub.add_parser(name,allow_abbrev=False);a.add_argument("id")
    for name in ("observe","prepare"):
        a = sub.add_parser(name,allow_abbrev=False);a.add_argument("--id",action="append",required=True)
        a.add_argument("--read-host",required=True)
        if name=="observe":
            a.add_argument("--field",action="append")
        else:
            a.add_argument("--destination",required=True);a.add_argument("--proposal-out",required=True)
            g=a.add_mutually_exclusive_group(required=True);g.add_argument("--text");g.add_argument("--text-file")
    x = p.parse_args(arguments)
    basket = Basket(x.basket)
    if x.mode=="init":result=basket.init(x.host_locator)
    elif x.mode=="add":result=basket.add(_load_json(x.selection),_load_json(x.resource_ref),x.label)
    elif x.mode=="list":result=basket.list()
    elif x.mode=="show":result=basket.show(x.id)
    elif x.mode=="remove":result=basket.remove(x.id)
    elif x.mode=="observe":result=observe(basket,x.id,x.read_host,x.field)
    else:
        text=x.text if x.text is not None else (sys.stdin.read() if x.text_file=="-" else
                                Path(x.text_file).expanduser().read_text(encoding="utf-8"))
        result=prepare(basket,x.id,x.read_host,x.destination,text,x.proposal_out)
    rc=result.get("actual_technical_returncode",0)
    try:
        print(json.dumps(result,ensure_ascii=False,allow_nan=False))
        sys.stdout.flush()
    except BaseException as exc:
        if not rc:
            raise
        try:
            sys.stderr.write("context receipt output unavailable: " + type(exc).__name__ + "\n")
            sys.stderr.flush()
        except BaseException:
            pass
    return rc
