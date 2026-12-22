"""Skill loader. A skill is a folder:

    skills/<name>/manifest.json   {"name": ..., "description": ..., "entry": "skill.py"}
    skills/<name>/skill.py        def run(kernel, **kwargs): ...

Drop a folder in, the OS can discover and run it. This is the 'download a
skill like Neo' mechanism — capability as a pluggable file, not a rewrite.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path


class Skill:
    def __init__(self, folder: Path):
        self.folder = folder
        manifest = json.loads((folder / "manifest.json").read_text())
        self.name = manifest["name"]
        self.description = manifest.get("description", "")
        self._entry = manifest.get("entry", "skill.py")
        self._fn = None

    def load(self):
        if self._fn is None:
            spec = importlib.util.spec_from_file_location(
                f"agent_os_skill_{self.name}", self.folder / self._entry)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            if not hasattr(module, "run"):
                raise AttributeError(f"skill '{self.name}' has no run() function")
            self._fn = module.run
        return self._fn

    def run(self, kernel, **kwargs):
        return self.load()(kernel, **kwargs)


class SkillLoader:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def discover(self) -> list[Skill]:
        if not self.root.exists():
            return []
        return [Skill(d) for d in sorted(self.root.iterdir())
                if d.is_dir() and (d / "manifest.json").exists()]

    def get(self, name: str) -> Skill:
        for skill in self.discover():
            if skill.name == name:
                return skill
        raise KeyError(f"unknown skill '{name}'")
