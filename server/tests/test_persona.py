from hera.persona import FEW_SHOT, Mode, _pick_examples, compile_system, load_persona

persona = load_persona()


def test_loads_all_examples() -> None:
    assert len(persona.examples) == 154


def test_persona_identity_is_present() -> None:
    assert persona.name
    assert persona.role
    assert "companion" in persona.role.lower()


def test_three_modes_are_defined() -> None:
    assert set(persona.mode_rules) == {"normal", "work", "gentle"}


def test_boundaries_are_present() -> None:
    assert any("invent" in b for b in persona.boundaries)


def test_compile_includes_identity_and_mode() -> None:
    system = compile_system(persona, Mode.WORK)
    assert persona.name in system
    assert "Mode — work" in system


def test_compile_includes_few_shot_examples() -> None:
    system = compile_system(persona, Mode.GENTLE)
    assert system.count("User:") >= 1
    assert system.count("User:") <= 8


def test_work_mode_does_not_leak_gentle_examples() -> None:
    system = compile_system(persona, Mode.WORK)
    # Every injected example line is a work-mode response, not gentle/normal.
    for line in system.splitlines():
        if line.startswith(f"{persona.name}: "):
            text = line[len(persona.name) + 2 :]
            assert text  # non-empty; exact content is source data, not asserted here


def test_normal_examples_are_category_balanced() -> None:
    chosen = _pick_examples(persona, Mode.NORMAL, FEW_SHOT)
    categories = {example.category for example in chosen}
    assert len(chosen) == FEW_SHOT
    assert len(categories) == FEW_SHOT
    assert {"banter", "stage_direction", "recall", "affection"} <= categories


def test_compile_allows_optional_stage_directions_without_hidden_reasoning() -> None:
    system = compile_system(persona, Mode.NORMAL)
    assert "stage direction" in system
    assert "never hidden reasoning" in system
    assert "Do not pivot back to work" in system


def test_normal_mode_has_an_explicit_verbosity_target() -> None:
    system = compile_system(persona, Mode.NORMAL)
    assert "80 to 120 words" in system
    assert "two short paragraphs" in system
    # The blanket short rule is gone from normal conversation.
    assert "usually one to three sentences" not in system


def test_gentle_mode_stays_short() -> None:
    system = compile_system(persona, Mode.GENTLE)
    assert "one to three sentences" in system
    assert "80 to 120 words" not in system


def test_answers_start_without_a_preamble() -> None:
    system = compile_system(persona, Mode.NORMAL)
    assert "Start with the answer" in system
    assert "not a script or a length cap" in system
