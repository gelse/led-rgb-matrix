"""Tests for packaging metadata hygiene (PEP 639 licence fields)."""

import tomllib
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent


def _project_metadata():
    with (PROJECT / "pyproject.toml").open("rb") as fh:
        return tomllib.load(fh)["project"]


def test_license_uses_pep639_spdx_metadata():
    project = _project_metadata()
    assert project["license"] == "MIT"
    assert project["license-files"] == ["LICENSE"]
    assert (PROJECT / "LICENSE").is_file()
    classifiers = project.get("classifiers", [])
    assert not any(item.startswith("License ::") for item in classifiers)


def test_author_metadata_uses_full_name():
    project = _project_metadata()
    assert project["authors"] == [{"name": "Werner Schiller"}]
