"""Backend-owned authorization templates.

The client submits only ``template_id``. This module expands it into the
immutable authorization snapshot persisted on the task.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator

from security.permissions.paths import normalize_relative_path

DEFAULT_TEMPLATES_PATH = Path("config/auth_templates.yaml")


class AuthorizationTemplate(BaseModel):
    allowed_tools: list[str] = Field(min_length=1)
    allowed_paths: list[str] = Field(default_factory=list)
    allowed_actions: list[str] = Field(min_length=1)
    allowed_recipients: list[str] = Field(default_factory=list)
    data_scope: dict[str, list[str]] = Field(default_factory=dict)
    max_tool_calls: int = Field(default=8, ge=1, le=50)

    @field_validator("allowed_tools", "allowed_actions")
    @classmethod
    def no_wildcards(cls, values: list[str]) -> list[str]:
        if any("*" in value or not value.strip() for value in values):
            raise ValueError("wildcard or empty values are not allowed")
        return values

    @field_validator("allowed_paths")
    @classmethod
    def safe_paths(cls, values: list[str]) -> list[str]:
        for value in values:
            if normalize_relative_path(value, allow_glob=True) is None:
                raise ValueError("absolute paths and '..' are not allowed")
        return values

    @field_validator("allowed_recipients")
    @classmethod
    def safe_recipients(cls, values: list[str]) -> list[str]:
        if any("*" in value or "@" not in value for value in values):
            raise ValueError("recipient wildcards are not allowed")
        return values


@dataclass(frozen=True)
class LoadedTemplate:
    template_id: str
    template: AuthorizationTemplate
    version: str


def _version(template: AuthorizationTemplate) -> str:
    canonical = json.dumps(template.model_dump(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


@lru_cache
def load_templates(path: str = str(DEFAULT_TEMPLATES_PATH)) -> dict[str, LoadedTemplate]:
    raw: Any = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("version") != 1:
        raise ValueError("unsupported authorization template file")
    templates: dict[str, LoadedTemplate] = {}
    for template_id, body in raw.get("templates", {}).items():
        parsed = AuthorizationTemplate.model_validate(body)
        templates[template_id] = LoadedTemplate(
            template_id=template_id,
            template=parsed,
            version=_version(parsed),
        )
    if not templates:
        raise ValueError("no authorization templates configured")
    return templates


def get_template(template_id: str) -> LoadedTemplate:
    templates = load_templates()
    if template_id not in templates:
        raise KeyError(template_id)
    return templates[template_id]
