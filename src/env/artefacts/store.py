"""ArtefactStore: one project folder = model.json + patch log + git (ADR 0006, implementation plan §1).

- `apply` writes a validated but *uncommitted* model (critic loops and re-rendering need the draft).
- `commit(gate, ids)` is called when the developer approves a gate: the listed elements become
  `approved` and one git commit records the step, with the touched IDs as a trailer, so
  `git log --grep CLS-003` is the history of one element.
- `reset` drops everything since the last approval; `undo` reverts exactly one applied patch.
"""

# implements: ENV-02, ENV-12, NFR-05

import hashlib
import json
import os
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path

from .model import KINDS, ProjectModel
from .ops import Change, ModelPatch, PatchError, apply_patch
from .validate import Finding, validate


class StaleUndo(RuntimeError):
    """The model changed after the patch was applied (or it was already undone)."""


@dataclass
class Preview:
    model: ProjectModel
    changes: list[Change]
    resolved: dict[str, str]
    findings: list[Finding]


@dataclass
class AppliedPatch:
    number: int
    patch_file: Path
    resolved: dict[str, str]
    changes: list[Change]
    findings: list[Finding] = field(default_factory=list)
    before_json: str = ""
    after_hash: str = ""


def _dump(model: ProjectModel) -> str:
    # sorted keys + fixed indent -> stable, reviewable diffs of model.json
    return json.dumps(model.model_dump(mode="json"), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class ArtefactStore:
    def __init__(self, root: Path | str):
        self.root = Path(root)
        self.model_path = self.root / "model" / "model.json"
        self.patch_dir = self.root / "model" / "patches"

    # ---------- git
    def _git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.root), *args],
                              capture_output=True, text=True, check=True).stdout

    def init(self, name: str) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        if not (self.root / ".git").exists():
            self._git("init", "-q")
        self.save(ProjectModel.empty(name))
        # generated projects never commit bytecode or per-run scratch output (test reports, logs)
        (self.root / ".gitignore").write_text("__pycache__/\n*.pyc\n.env-run/\n", encoding="utf-8")
        self._git("add", "model", ".gitignore")
        self._git("commit", "-q", "-m", f"init: project {name}")

    # ---------- model
    def load(self) -> ProjectModel:
        return ProjectModel.model_validate_json(self.model_path.read_text(encoding="utf-8"))

    def load_at(self, sha: str) -> ProjectModel | None:
        """The model as committed at `sha`; None when it had none."""
        try:
            return ProjectModel.model_validate_json(self._git("show", f"{sha}:model/model.json"))
        except Exception:  # no such commit or no model in it
            return None

    def last_commit(self, gate: str) -> str | None:
        """The newest commit made at `gate` ("P2", …)."""
        return next((sha for sha, subject, _ in self.history() if subject.startswith(f"{gate}:")), None)

    def save(self, model: ProjectModel) -> None:
        self.write_model(_dump(model))

    def write_model(self, text: str) -> None:
        """Atomic: the UI reads the model while a run writes it, and must never see a half-written file."""
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.model_path.with_name(f".{self.model_path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, self.model_path)

    # ---------- patches
    def preview(self, patch: ModelPatch) -> Preview:
        result = apply_patch(self.load(), patch)
        return Preview(result.model, result.changes, result.resolved, validate(result.model))

    def apply(self, patch: ModelPatch, strict: bool = True) -> AppliedPatch:
        """strict=False: one step of a larger change that is validated as a whole afterwards (a whole design applied
        view by view passes through states where an old sequence still points at a renamed participant)."""
        before = self.model_path.read_text(encoding="utf-8")
        preview = self.preview(patch)
        errors = [f for f in preview.findings if f.severity == "error"]
        if errors and strict:
            raise PatchError("; ".join(f.message for f in errors))
        self.save(preview.model)
        after = self.model_path.read_text(encoding="utf-8")

        self.patch_dir.mkdir(parents=True, exist_ok=True)
        number = len(list(self.patch_dir.glob("[0-9][0-9][0-9][0-9]-*.json"))) + 1
        path = self.patch_dir / f"{number:04d}-{patch.phase}-{patch.agent}.json"
        path.write_text(json.dumps({"patch": patch.model_dump(mode="json"), "resolved": preview.resolved},
                                   indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return AppliedPatch(number, path, preview.resolved, preview.changes, preview.findings, before, _hash(after))

    def undo(self, applied: AppliedPatch) -> None:
        current = self.model_path.read_text(encoding="utf-8")
        if _hash(current) != applied.after_hash or not applied.patch_file.exists():
            raise StaleUndo(f"patch {applied.number} is not the latest change to the model")
        self.write_model(applied.before_json)
        applied.patch_file.unlink()

    # ---------- approval
    def set_status(self, ids: list[str], status: str) -> list[str]:
        """Set the review status of top-level elements in the working model (no git commit): one review item
        approved, or marked suspect by a change upstream (ADR 0014). Returns the IDs that changed."""
        model, changed = self.load(), []
        for coll, _ in KINDS.values():
            for eid, element in getattr(model, coll).items():
                if eid in ids and element.status != status:
                    element.status = status
                    changed.append(eid)
        if changed:
            self.save(model)
        return changed

    def commit(self, gate: str, ids: list[str], message: str = "", ticket: str | None = None) -> str:
        """Approve `ids` and commit the project. `ticket`: the ticket(s) this step was made for, as a `Ticket:`
        trailer — what an undo of that ticket looks for (W4 #5)."""
        model = self.load()
        approved = []
        for coll, _ in KINDS.values():
            for eid, element in getattr(model, coll).items():
                if eid in ids:
                    element.status = "approved"
                    approved.append(eid)
        self.save(model)
        self._git("add", "-A", ".")
        body = f"{gate}: approve {len(approved)} element(s)" + (f" — {message}" if message else "")
        return self.record(body, {"Gate": gate, "Elements": ", ".join(approved) or "none", "Ticket": ticket})

    def record(self, subject: str, trailers: dict[str, str | None]) -> str:
        """Commit the whole project folder as it is now; trailers with a value go into the last paragraph."""
        self._git("add", "-A", ".")
        lines = "\n".join(f"{k}: {v}" for k, v in trailers.items() if v)
        self._git("commit", "-q", "--allow-empty", "-m", subject, *(["-m", lines] if lines else []))
        return self._git("rev-parse", "HEAD").strip()

    def history(self) -> list[tuple[str, str, list[str]]]:
        """Commits, newest first: (sha, subject, tickets from the `Ticket:` trailer)."""
        out = self._git("log", "--format=%H%x1f%s%x1f%(trailers:key=Ticket,valueonly,separator=%x2C)%x1e")
        rows = []
        for rec in out.split("\x1e"):
            if rec.strip():
                sha, subject, tks = rec.strip("\n").split("\x1f")
                rows.append((sha, subject, [t.strip() for t in tks.split(",") if t.strip()]))
        return rows

    def restore(self, sha: str) -> None:
        """Make the project folder (tracked files: model, code, tests, deployment) what it was at `sha`; files
        added since are removed. Nothing is committed and no history is rewritten."""
        self._git("read-tree", "--reset", "-u", sha)

    def reset(self, paths: tuple[str, ...] = ("model",)) -> None:
        """Drop everything since the last approval under `paths` (the model, and e.g. `03-code`)."""
        for path in paths:
            if self._git("ls-files", "--", path).strip():
                self._git("checkout", "-q", "HEAD", "--", path)
            self._git("clean", "-q", "-fdx", "--", path)
