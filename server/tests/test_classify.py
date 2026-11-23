from hera.classify import detect_mode, detect_reasoning
from hera.persona import Mode


def test_default_mode_is_normal() -> None:
    assert detect_mode("hey what's up") is Mode.NORMAL
    assert detect_mode("good morning") is Mode.NORMAL


def test_work_signals_trigger_work_mode() -> None:
    assert detect_mode("why is my code not working") is Mode.WORK
    assert detect_mode("review this pull request") is Mode.WORK
    assert detect_mode("there's a bug in the api") is Mode.WORK


def test_gentle_signals_trigger_gentle_mode() -> None:
    assert detect_mode("i had a rough day") is Mode.GENTLE
    assert detect_mode("i'm exhausted") is Mode.GENTLE
    assert detect_mode("i barely slept last night") is Mode.GENTLE


def test_gentle_wins_over_work() -> None:
    # Down and asking for help: she stays warm, not terse.
    assert detect_mode("i'm so tired and this code won't compile") is Mode.GENTLE


def test_reasoning_default_low_high_for_complex() -> None:
    assert detect_reasoning("what's 2+2") == "low"
    assert detect_reasoning("explain why this architecture fails") == "high"
    assert detect_reasoning("compare these two approaches step by step") == "high"
