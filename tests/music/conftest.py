"""Pytest fixtures for the music tests."""

from __future__ import annotations

import copy

import pytest

import music_fixtures as fixtures


@pytest.fixture()
def score() -> dict:
    return copy.deepcopy(fixtures.base_score())


@pytest.fixture()
def music() -> dict:
    return fixtures.hand_music()
