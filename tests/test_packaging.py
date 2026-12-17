"""Tests for packaging metadata hygiene (PEP 639 licence fields)."""

import tomllib
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent


def _project_metadata():
    with (PROJECT / "pyproject.toml").open("rb") as fh:
        return tomllib.load(fh)["project"]


def test_license_uses_pep639_spdx_metadata():
    project = _project_metadata()
    assert project["license"] == "GPL-2.0-only"
    assert project["license-files"] == ["LICENSE"]
    assert (PROJECT / "LICENSE").is_file()
    classifiers = project.get("classifiers", [])
    assert not any(item.startswith("License ::") for item in classifiers)


def test_license_file_is_gpl2_and_documents_driver_fork():
    text = (PROJECT / "LICENSE").read_text(encoding="utf-8")
    assert "GNU GENERAL PUBLIC LICENSE" in text
    assert "Version 2, June 1991" in text
    assert "Driver submodule" in text
    assert "third_party/rpi-rgb-led-matrix" in text
    assert "gelse/rpi-rgb-led-matrix" in text
    assert "hzeller/rpi-rgb-led-matrix" in text


def test_driver_submodule_points_to_fork():
    gitmodules = (PROJECT / ".gitmodules").read_text(encoding="utf-8")
    assert "path = third_party/rpi-rgb-led-matrix" in gitmodules
    assert "url = https://github.com/gelse/rpi-rgb-led-matrix.git" in gitmodules


def test_author_metadata_uses_full_name():
    project = _project_metadata()
    assert project["authors"] == [{"name": "Werner Schiller"}]
