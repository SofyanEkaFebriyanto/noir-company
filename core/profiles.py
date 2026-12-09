"""Profil kepala divisi: folder IDENTITY/SOUL/MEMORY/skills per agent."""
import json
import os
from dataclasses import dataclass, field

DIVISIONS = [
    "engineering", "specialized", "marketing", "design", "gis", "sales",
    "security", "testing", "academic", "finance", "game-development",
    "paid-media", "product", "project-management", "spatial-computing",
    "support", "healthcare", "research",
]

ACTIVE_V1 = ["marketing", "finance", "engineering", "research", "product"]

DEFAULT_AGENT_CONFIG = {
    "name": "",
    "heartbeat_hours": 2,
    "budget_llm_calls": None,  # None = ikut config global
    "active_v1": False,
}


@dataclass
class Profile:
    division: str
    name: str
    identity: str
    soul: str
    memory: str
    skills: dict = field(default_factory=dict)
    config: dict = field(default_factory=dict)


def list_divisions(agents_dir):
    """Divisi yang folder profilnya ada, urutan DIVISIONS."""
    if not os.path.isdir(agents_dir):
        return []
    present = set(os.listdir(agents_dir))
    return [d for d in DIVISIONS if d in present]


def _read(path):
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as f:
        return f.read()


def load_profile(agents_dir, division):
    base = os.path.join(agents_dir, division)
    config = dict(DEFAULT_AGENT_CONFIG)
    cfg_path = os.path.join(base, "agent.json")
    if os.path.exists(cfg_path):
        with open(cfg_path, encoding="utf-8") as f:
            config.update(json.load(f))
    skills = {}
    skills_dir = os.path.join(base, "skills")
    if os.path.isdir(skills_dir):
        for name in sorted(os.listdir(skills_dir)):
            if name.endswith(".md"):
                skills[name[:-3]] = _read(os.path.join(skills_dir, name))
    return Profile(
        division=division,
        name=config.get("name") or division,
        identity=_read(os.path.join(base, "IDENTITY.md")),
        soul=_read(os.path.join(base, "SOUL.md")),
        memory=_read(os.path.join(base, "MEMORY.md")),
        skills=skills,
        config=config,
    )


def validate_profile(agents_dir, division):
    """Daftar error profil; kosong berarti valid."""
    base = os.path.join(agents_dir, division)
    errors = []
    for fname in ("IDENTITY.md", "SOUL.md", "MEMORY.md"):
        if not os.path.exists(os.path.join(base, fname)):
            errors.append(f"{division}: {fname} hilang")
    if os.path.exists(os.path.join(base, "IDENTITY.md")):
        if not _read(os.path.join(base, "IDENTITY.md")).strip():
            errors.append(f"{division}: IDENTITY.md kosong")
    cfg_path = os.path.join(base, "agent.json")
    if not os.path.exists(cfg_path):
        errors.append(f"{division}: agent.json hilang")
    else:
        try:
            with open(cfg_path, encoding="utf-8") as f:
                cfg = json.load(f)
            if not cfg.get("name"):
                errors.append(f"{division}: agent.json tanpa name")
        except json.JSONDecodeError as e:
            errors.append(f"{division}: agent.json tidak valid: {e}")
    return errors
