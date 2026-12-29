"""Private local project/session UX; never a Registry directory or grant."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile

PROJECT = "rpnh/session_navigation_project/v1"
ENTRY = "rpnh/session_navigation_entry/v1"
REPORT = "rpnh/session_navigation/v1"


class NavigationError(ValueError):
    """Only a fixed safe message; no original profile or transcript."""


def _key(value):
    if (not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", value)
            or value in {".", ".."}):
        raise NavigationError("use a nonempty single-component navigation key (letters, digits, dot, underscore, dash)")
    return value


def _stored_path(value):
    if not isinstance(value, str):
        raise NavigationError("navigation path is invalid")
    path = Path(value)
    if not path.is_absolute() or str(path) != value or ".." in path.parts:
        raise NavigationError("navigation path is not an absolute saved locator")
    return path


def _explicit_dir(value):
    path = value.expanduser().resolve(strict=True)
    if not path.is_dir():
        raise NavigationError("the explicitly selected local directory is unavailable")
    return path


def _current_dir(path):
    try:
        return not path.is_symlink() and path.is_dir() and path.resolve(strict=True) == path
    except (OSError, RuntimeError):
        return False


def _title(value):
    if (not isinstance(value, str) or not value.strip() or len(value) > 240
            or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value)):
        raise NavigationError("a nonempty single-line title of at most 240 characters is required")
    return value


def _file_json(path):
    if path.is_symlink():
        raise NavigationError("navigation record is unavailable")
    try:
        with path.open("r", encoding="utf-8") as stream:
            content = stream.read(65537)
            if len(content) > 65536:
                raise NavigationError("navigation record exceeds its small metadata format")
            value = json.loads(content)
    except (OSError, UnicodeError, ValueError):
        raise NavigationError("navigation record is unavailable") from None
    if not isinstance(value, dict):
        raise NavigationError("navigation record is invalid")
    return value


def _new_file(path, value):
    wire = (json.dumps(value, ensure_ascii=True, indent=2) + "\n").encode("utf-8")
    # O_EXCL is the new record's claim, never replace a different root.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(wire)


def _replace_file(path, value):
    wire = (json.dumps(value, ensure_ascii=True, indent=2) + "\n").encode("utf-8")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent,
                prefix=".navigation-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(wire)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _project_doc(path, key):
    v = _file_json(path)
    if (set(v) != {"schema", "project_key", "directory"} or v["schema"] != PROJECT
            or _key(v["project_key"]) != key):
        raise NavigationError("project navigation record is invalid")
    _stored_path(v["directory"])
    return v


def _entry_doc(path, project, key):
    v = _file_json(path)
    if (set(v) != {"schema", "project_key", "entry_key", "root", "title"} or v["schema"] != ENTRY
            or v["project_key"] != project or _key(v["entry_key"]) != key):
        raise NavigationError("entry navigation record is invalid")
    _stored_path(v["root"])
    if v["title"] is not None:
        _title(v["title"])
    return v


class _Navigator:
    def __init__(self):
        from cpn.rpnh.user_config import config_path
        # A private sibling, never read or rewrite the provider/frontend config.
        self.base = config_path().expanduser().absolute().parent / "sessions-navigation.v1"
        if self.base.is_symlink():
            raise NavigationError("navigation directory is unavailable")

    def _ensure_private_record_parent(self, path):
        # Create only the selected UX hierarchy. Existing user config parent
        # and other records are never chmod'ed or rewritten.
        self.base.mkdir(parents=True, mode=0o700, exist_ok=True)
        current=self.base
        for part in path.parent.relative_to(self.base).parts:
            current=current/part
            current.mkdir(mode=0o700,exist_ok=True)

    @property
    def projects_dir(self):
        return self.base / "projects"

    def _project_path(self, key):
        if self.projects_dir.is_symlink():
            raise NavigationError("project navigation directory is unavailable")
        return self.projects_dir / (_key(key) + ".json")

    def _entries_dir(self, key):
        parent = self.base / "entries"
        directory = parent / _key(key)
        if parent.is_symlink() or directory.is_symlink():
            raise NavigationError("entry navigation directory is unavailable")
        return directory

    def _entry_path(self, project, key):
        return self._entries_dir(project) / (_key(key)+".json")

    @staticmethod
    def _records(directory):
        # Do not create directories on a read; no recursion. A malformed or
        # unavailable directory is different from an observed empty directory.
        if directory.is_symlink():
            raise NavigationError("navigation directory is unavailable")
        try:
            return sorted((p for p in directory.iterdir()
                           if p.suffix == ".json"), key=lambda p:p.name)
        except FileNotFoundError:
            return []
        except OSError:
            raise NavigationError("navigation directory is unavailable") from None

    def _projects(self):
        rows=[]
        for path in self._records(self.projects_dir):
            k=path.stem
            try:
                rows.append(_project_doc(path,_key(k)))
            except NavigationError:
                rows.append({"project_key":k,"directory":None,"metadata_unknown":True})
        return rows

    def project(self, key):
        return _project_doc(self._project_path(key),_key(key))

    def add(self, key, directory):
        key=_key(key);directory=_explicit_dir(directory)
        path=self._project_path(key)
        existing=self._projects()
        for p in existing:
            if p["project_key"] == key:
                if p.get("directory") == str(directory):
                    return p
                raise NavigationError("project key already records a different or unavailable project")
            if p.get("directory") == str(directory):
                raise NavigationError("this canonical directory is already enrolled under another project key")
        value={"schema":PROJECT,"project_key":key,"directory":str(directory)}
        self._ensure_private_record_parent(path)
        try:
            _new_file(path,value)
        except FileExistsError:
            raise NavigationError("project key already exists; no record replaced") from None
        return value

    def entries(self, project):
        if project is None:
            return []
        rows=[]
        for p in self._records(self._entries_dir(project)):
            key=p.stem
            try:
                rows.append(_entry_doc(p,project,_key(key)))
            except NavigationError:
                rows.append({"entry_key":key,"root":None,"title":None,"metadata_unknown":True})
        return rows

    def selected_projects(self, args):
        if getattr(args,"project",None) is not None:
            return [self.project(args.project)]
        if getattr(args,"all_enrolled",False):
            projects=self._projects()
            known=[v["directory"] for v in projects if v.get("directory") is not None]
            if len(set(known))!=len(known):
                raise NavigationError("more than one enrolled key identifies one project directory; select explicitly")
            return projects
        cwd=Path.cwd().resolve()
        # Reading this user's registration metadata does not inspect other
        # projects' session directories. Default only selects exact cwd.
        matches=[v for v in self._projects() if v.get("directory")==str(cwd)]
        if len(matches)>1:
            raise NavigationError("more than one enrolled key identifies this cwd; select a project explicitly")
        return matches or [{"project_key":None,"directory":str(cwd)}]

    def _shelf(self, directory):
        group=directory/".rpnh";shelf=group/"sessions"
        if group.is_symlink() or shelf.is_symlink():
            return [],"unknown"
        try:
            candidates=[]
            for child in shelf.iterdir():
                # Never follow an implicitly reached session symlink.
                if child.is_symlink():
                    candidates.append((child,"implicit-link-unavailable"))
                elif child.is_dir():
                    candidates.append((child,None))
            return sorted(candidates,key=lambda v:v[0].name),"observed"
        except FileNotFoundError:
            return [],"absent"
        except OSError:
            return [],"unknown"

    @staticmethod
    def _new_locator(project, directory, root):
        return {"project_key":project,"project_directory":directory,
                "root":root,"entry_keys":[],"labels":[],"discovery":[],
                "eligibility":"unknown"}

    @staticmethod
    def _candidate(row):
        from cpn.rpnh.session_access import inspect_main_session_root
        root=Path(row["root"])
        if not _current_dir(root):
            return "unknown"
        try:
            # Real original direct root/profile shape, selected no-transcript
            # fallback. No provider/SQLite/Owner/TaskControl/frontends.
            inspect_main_session_root(root,allow_legacy_fallback=False)
        except (OSError,RuntimeError,TypeError,ValueError):
            return "unknown"
        return "eligible-candidate"

    def list_project(self, p):
        project=p["project_key"];directory=p.get("directory")
        pr={"project_key":project,"project_directory":directory,
            "project_available":False,"shelf_status":"unknown","entries":[]}
        if p.get("metadata_unknown") or directory is None:
            return pr
        project_root=_stored_path(directory)
        available=_current_dir(project_root)
        pr["project_available"]=available
        locators={};unknown=[];blocked=set()
        def one(path):
            if path not in locators:
                locators[path]=self._new_locator(project,directory,path)
            return locators[path]
        if available:
            shelf,status=self._shelf(project_root);pr["shelf_status"]=status
            for root,reason in shelf:
                path=str(root);row=one(path)
                row["entry_keys"].append(root.name)
                row["discovery"].append("standard-shelf")
                if reason:
                    blocked.add(path)
                    row["candidate_reason"]=reason
        for e in self.entries(project):
            if e.get("metadata_unknown"):
                row=self._new_locator(project,directory,None)
                row["entry_keys"].append(e["entry_key"])
                row["candidate_reason"]="remembered-metadata-unavailable"
                row["discovery"].append("remembered")
                unknown.append(row)
                continue
            path=e["root"];row=one(path)
            row["entry_keys"].append(e["entry_key"])
            row["discovery"].append("remembered")
            if e["title"] is not None:
                row["labels"].append({"entry_key":e["entry_key"],"title":e["title"]})
        # Exactly one row per same project/canonical locator. An explicitly
        # remembered path is canonical when registered; if it changes, do
        # not follow it. Same path in another project remains a different
        # cwd choice, not another native Registry.
        for row in locators.values():
            row["entry_keys"]=sorted(set(row["entry_keys"]))
            row["discovery"]=sorted(set(row["discovery"]))
            row["labels"].sort(key=lambda v:(v["title"],v["entry_key"]))
            if available and row["root"] not in blocked:
                row["eligibility"]=self._candidate(row)
        pr["entries"]=sorted([*locators.values(),*unknown],
            key=lambda v:((v["labels"][0]["title"] if v["labels"] else
                           v["entry_keys"][0] if v["entry_keys"] else "").casefold(),v["root"] or ""))
        return pr

    @staticmethod
    def _direct_shelf_key(directory,key):
        parent=directory/".rpnh";shelf=parent/"sessions"
        if parent.is_symlink() or shelf.is_symlink():
            return None
        candidate=shelf/key
        # A link is never entered. It is still a conflicting literal
        # discovery key if another explicit root tries to appropriate it.
        return candidate if candidate.is_symlink() or candidate.is_dir() else None

    def _check_shelf_key(self, project, key, root):
        directory=_stored_path(project["directory"])
        if not _current_dir(directory):
            return
        direct=self._direct_shelf_key(directory,key)
        if direct is not None and str(direct)!=root:
            raise NavigationError("entry key identifies another direct shelf locator")

    def _remember_doc(self, project, root, key, *, title=None):
        from cpn.rpnh.session_access import inspect_main_session_root
        if not _current_dir(_stored_path(project["directory"])):
            raise NavigationError("the selected project directory is unavailable")
        requested=root.expanduser()
        if requested.is_symlink():
            raise NavigationError("select the actual canonical session root, not a link")
        canonical=_explicit_dir(requested)
        try:
            inspect_main_session_root(canonical,allow_legacy_fallback=False)
        except (OSError,RuntimeError,TypeError,ValueError):
            raise NavigationError("the selected session candidate is unavailable") from None
        key=_key(key if key is not None else canonical.name)
        project_id=project["project_key"]
        self._check_shelf_key(project,key,str(canonical))
        for e in self.entries(project_id):
            if e["entry_key"]==key:
                if e.get("root")==str(canonical):
                    return e
                raise NavigationError("entry key cannot replace a different or unavailable record")
            if e.get("root")==str(canonical):
                raise NavigationError("this canonical root is already remembered under another key")
        value={"schema":ENTRY,"project_key":project_id,"entry_key":key,
               "root":str(canonical),"title":title}
        path=self._entry_path(project_id,key)
        self._ensure_private_record_parent(path)
        try:
            _new_file(path,value)
        except FileExistsError:
            raise NavigationError("entry key already exists; no record replaced") from None
        return value

    def remember(self, project, root, key):
        return self._remember_doc(self.project(project),root,key)

    def name(self, project, key, title):
        p=self.project(project);key=_key(key);title=_title(title)
        path=self._entry_path(project,key)
        # Name mutates only a single explicit UX record. A direct observed
        # shelf candidate may be explicitly named/remembered by its exact key.
        if path.exists() or path.is_symlink():
            old=_entry_doc(path,project,key)
            self._check_shelf_key(p,key,old["root"])
            # An existing record can still be labeled even if the original
            # root has become unavailable. The label is not proof of life.
        else:
            directory=_stored_path(p["directory"])
            if not _current_dir(directory):
                raise NavigationError("the selected project directory is unavailable")
            direct=self._direct_shelf_key(directory,key)
            if direct is None or direct.is_symlink():
                raise NavigationError("select exactly one existing candidate or remembered entry before naming")
            old=self._remember_doc(p,direct,key,title=title)
        value={**old,"title":title}
        if value!=old:
            _replace_file(path,value)
        return value

    def search(self,args):
        report={"schema":REPORT,"projects":[]}
        for p in self.selected_projects(args):
            pr=self.list_project(p)
            term=getattr(args,"find",None)
            if term is not None:
                def matches(v):
                    vals=[v["root"],v["project_key"],v["project_directory"],
                          *v["entry_keys"],*(t["title"] for t in v["labels"])]
                    return any(term.casefold() in k.casefold() for k in vals if isinstance(k,str))
                pr["entries"]=[v for v in pr["entries"] if matches(v)]
            report["projects"].append(pr)
        return report

    def resolve(self,args):
        return self.resolve_report(self.search(args),args)

    @staticmethod
    def resolve_report(report,args):
        rows=[v for pr in report["projects"] for v in pr["entries"]
              if ((args.entry is not None and args.entry in v["entry_keys"])
                  or (args.title is not None and any(t["title"]==args.title for t in v["labels"])))]
        # Reuse only the observations already made in the selected scope.
        # An unavailable direct shelf may hide an entry key; user titles
        # come only from remembered labels, not the standard shelf.
        related_unknown = any(
            pr["project_directory"] is None
            or (args.entry is not None and pr["shelf_status"] == "unknown")
            or (args.title is not None and any(
                v.get("candidate_reason") == "remembered-metadata-unavailable"
                for v in pr["entries"]))
            for pr in report["projects"])
        result={"schema":REPORT,"operation":"resolve","candidates":rows,
                "status":"unknown","selected":None,
                "related_scope_information_unknown":related_unknown}
        if len(rows)>1:
            result["status"]="ambiguous"
        elif (len(rows)==1 and rows[0]["eligibility"]=="eligible-candidate"
              and not related_unknown):
            result["status"]="selected"
            result["selected"]=rows[0]
        return result


def _scope(parser):
    g=parser.add_mutually_exclusive_group()
    g.add_argument("--project",metavar="KEY")
    g.add_argument("--all-enrolled",action="store_true",
                   help="only this user's explicitly enrolled local projects")


def _selection(parser):
    _scope(parser)
    g=parser.add_mutually_exclusive_group(required=True)
    g.add_argument("--entry",metavar="KEY")
    g.add_argument("--title")


def _parser():
    p=argparse.ArgumentParser(prog="rpnh sessions",allow_abbrev=False,
        description="Find local project sessions and explicitly select one original resume root. "
                    "A listing is a locator, not permission or a running-state observation.")
    sub=p.add_subparsers(dest="mode",required=True)
    q=sub.add_parser("list",allow_abbrev=False);_scope(q);q.add_argument("--find");q.add_argument("--json",action="store_true")
    q=sub.add_parser("project",allow_abbrev=False)
    child=q.add_subparsers(dest="action",required=True)
    a=child.add_parser("add",allow_abbrev=False);a.add_argument("key");a.add_argument("directory",type=Path)
    a.add_argument("--json",action="store_true")
    q=sub.add_parser("remember",allow_abbrev=False);q.add_argument("--project",required=True)
    q.add_argument("--root",type=Path,required=True);q.add_argument("--key");q.add_argument("--json",action="store_true")
    q=sub.add_parser("name",allow_abbrev=False);q.add_argument("--project",required=True)
    q.add_argument("--entry",required=True);q.add_argument("--title",required=True);q.add_argument("--json",action="store_true")
    q=sub.add_parser("resolve",allow_abbrev=False);_selection(q);q.add_argument("--json",action="store_true")
    q=sub.add_parser("workboard",allow_abbrev=False,description="Read only explicitly selected, self-owned local registered headers and optional independent native metadata. Not a live-process or history inspection.")
    q.add_argument("--session",nargs=2,action="append",metavar=("PROJECT","ENTRY"),default=[])
    q.add_argument("--root",type=Path,action="append",default=[],help="an explicit canonical self-owned main-session root")
    q.add_argument("--native-run",type=Path,action="append",default=[],help="explicit self-owned native run; not attached to any selected parent")
    q.add_argument("--whole-controller-task",nargs=2,action="append",metavar=("CONTROLLER","TASK_ID"),default=[],help="explicit authorization of existing whole-controller manifest/spec read; select just this child result metadata")
    q.add_argument("--registered-child-links",action="store_true",
                   help="one selected parent only; requires already lawful whole-parent processing and metadata disclosure; registered locators, not child reads or access grants; no independent child selectors")
    q.add_argument("--json",action="store_true")
    q=sub.add_parser("open",allow_abbrev=False);_selection(q)
    q.add_argument("--frontend",choices=("basic","codex","opencode","dsh"))
    return p


def _print(report, as_json):
    from cpn.rpnh.basic_terminal import terminal_text
    if as_json:
        print(json.dumps(report,ensure_ascii=True,indent=2))
    elif "projects" in report:
        for pr in report["projects"]:
            print("Project "+terminal_text(pr["project_key"] or "(current directory)")+
                  "  "+terminal_text(pr["project_directory"] or "(unknown)")+
                  "  shelf="+terminal_text(pr["shelf_status"]))
            for row in pr["entries"]:
                names=", ".join(x["title"] for x in row["labels"])
                print("  "+terminal_text(", ".join(row["entry_keys"]))+
                      ("  "+terminal_text(names) if names else "")+
                      "  "+terminal_text(row["root"] or "(unknown)")+
                      "  "+terminal_text(row["eligibility"]))
    elif "candidates" in report:
        print("Selection: "+terminal_text(report["status"]))
        for row in report["candidates"]:
            print("  "+terminal_text(row["project_key"] or "(current directory)")+
                  " cwd="+terminal_text(row["project_directory"])+
                  " root="+terminal_text(row["root"] or "(unknown)"))
    else:
        print(terminal_text(json.dumps(report,ensure_ascii=True)))


def _open(row, frontend):
    from cpn.rpnh.basic_terminal import terminal_text
    cwd=Path.cwd();project=_stored_path(row["project_directory"])
    if not _current_dir(project):
        raise NavigationError("the selected project directory is unavailable")
    root=_stored_path(row["root"])
    # This is a current explicit cwd choice, not a claim of the session's
    # historical creation directory or a new grant. The original resume will
    # perform its own current root/profile/owner checks.
    os.chdir(project)
    rc=None
    try:
        actual_cwd=Path.cwd()
        if actual_cwd!=project:
            raise NavigationError("the selected project is not the actual current directory")
        # Reuse the current canonical directory predicate at the original
        # handoff; do not let the old dispatcher follow a moved/link root.
        # This is still a locator, not proof of immutable historical identity.
        if not _current_dir(root):
            raise NavigationError("the selected session root is now unavailable")
        print("Selected current directory: "+terminal_text(actual_cwd)+"; original resume root: "+
              terminal_text(root),file=sys.stderr)
        from cpn.rpnh_cli import main as ordinary
        args=["--resume",str(root)]
        if frontend is not None:args.extend(["--frontend",frontend])
        rc=ordinary(args)
        return rc
    finally:
        try:
            os.chdir(cwd)
        except BaseException:
            # Preserve the original return/exception. This process exits;
            # the calling shell's cwd was never changed.
            try:
                print("rpnh sessions: could not restore the navigation process cwd",file=sys.stderr)
            except BaseException:
                pass


def entry(argv):
    from cpn.rpnh.update_install import lifecycle_lease
    parser=_parser()
    args=parser.parse_args(argv)
    if (args.mode=="workboard" and args.registered_child_links
            and (len(args.session)+len(args.root)!=1 or args.native_run or args.whole_controller_task)):
        parser.error("--registered-child-links requires exactly one explicit parent and no independent child selectors")
    selected=None
    try:
        with lifecycle_lease():
            nav=_Navigator()
            if args.mode=="list":
                _print(nav.search(args),args.json);return 0
            if args.mode=="workboard":
                from cpn.rpnh.session_workboard import workboard, print_workboard
                report=workboard(nav,args)
                print_workboard(report,args.json)
                return 0 if report["status"]=="observed" else 2
            if args.mode=="project":
                _print({"schema":REPORT,"project":nav.add(args.key,args.directory)},args.json);return 0
            if args.mode=="remember":
                _print({"schema":REPORT,"entry":nav.remember(args.project,args.root,args.key)},args.json);return 0
            if args.mode=="name":
                _print({"schema":REPORT,"entry":nav.name(args.project,args.entry,args.title)},args.json);return 0
            result=nav.resolve(args)
            if args.mode=="resolve" or result["status"]!="selected":
                _print(result,getattr(args,"json",False))
                return 0 if result["status"]=="selected" else 2
            selected=result["selected"]
        # Navigation lease ends before original interactive update/normal
        # launch. The original --resume takes its own current runtime/Owner
        # path; no second Writer, resume implementation or retry.
        return _open(selected,args.frontend)
    except (NavigationError,OSError) as exc:
        # OSError may include a raw selected private path; show only the safe
        # navigation message or generic type. Original normal --resume errors
        # retain their original handling within the delegated CLI.
        safe=str(exc) if isinstance(exc,NavigationError) else "selected local navigation operation unavailable"
        print("rpnh sessions: "+safe,file=sys.stderr)
        return 2
