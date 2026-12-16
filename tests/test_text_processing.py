"""Tests for the text and pattern rules. Run from the project folder: python -m pytest tests"""
import pytest

from text_processing import normalize_name, parse_growth, parse_rank_change, strip_footnotes


@pytest.mark.parametrize("text, expected", [
    ("Increase (3)", 3), ("Decrease (9)", -9), ("Decrease (12)", -12), ("Steady", 0),
    ("Increase (3)[a]", 3), ("—", None), ("", None)])
def test_rank_change(text, expected):
    assert parse_rank_change(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("Increase 0.28%", 0.28), ("Decrease 0.11%", -0.11), ("+0.28%", 0.28),
    ("−0.11%", -0.11), ("—", None), ("N/A", None)])
def test_growth(text, expected):
    assert parse_growth(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("Somalia[a]", "Somalia"), ("Chad[12][note 3]", "Chad"), (" South  Sudan ", "South Sudan")])
def test_footnotes(text, expected):
    assert strip_footnotes(text) == expected


@pytest.mark.parametrize("one, other", [
    ("Gambia, The", "The Gambia"), ("Côte d'Ivoire", "Cote d'Ivoire"),
    ("São Tomé and Príncipe", "Sao Tome and Principe")])
def test_same_country_written_differently(one, other):
    assert normalize_name(one) == normalize_name(other)


@pytest.mark.parametrize("one, other", [
    ("Niger", "Nigeria"), ("Guinea", "Guinea-Bissau"), ("Sudan", "South Sudan"),
    ("Republic of the Congo", "Democratic Republic of the Congo")])
def test_different_countries_stay_different(one, other):
    assert normalize_name(one) != normalize_name(other)
