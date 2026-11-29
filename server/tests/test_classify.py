from hera.classify import detect_mode, detect_reasoning, needs_tool_context, requested_selfie_outfit
from hera.persona import Mode


def test_default_mode_is_normal() -> None:
    assert detect_mode("hey what's up") is Mode.NORMAL
    assert detect_mode("good morning") is Mode.NORMAL


def test_work_signals_trigger_work_mode() -> None:
    assert detect_mode("why is my code not working") is Mode.WORK
    assert detect_mode("review this pull request") is Mode.WORK
    assert detect_mode("there's a bug in the api") is Mode.WORK


def test_generic_technical_chat_stays_in_companion_mode() -> None:
    assert detect_mode("what is an api?") is Mode.NORMAL
    assert detect_mode("I was talking about the server") is Mode.NORMAL
    assert detect_mode("can you explain react?") is Mode.NORMAL
    assert detect_mode("what do you think about this architecture?") is Mode.NORMAL


def test_tool_context_only_for_action_like_requests() -> None:
    assert requested_selfie_outfit("picture of u wearing naruto's suit") == "naruto's suit"
    assert requested_selfie_outfit("pic of urself in a blue hoodie") == "a blue hoodie"
    assert requested_selfie_outfit("selfie in a green dress lol") == "a green dress"
    assert requested_selfie_outfit("send a selfie") == ""
    assert requested_selfie_outfit("what is an image?") is None
    assert needs_tool_context("wear your red dress")
    assert needs_tool_context("pose with a wave")
    assert needs_tool_context("generate a picture of yourself")
    assert needs_tool_context("search the web for Project Kyndred")
    assert needs_tool_context("read this link https://example.com")
    assert needs_tool_context("why am i not hearing ur voice")
    assert needs_tool_context("can u get me a picture of u wearing it")
    assert not needs_tool_context("what is an image?")
    assert not needs_tool_context("I like your wave")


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
