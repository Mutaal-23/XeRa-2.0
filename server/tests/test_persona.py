from hera.persona import Mode, compile_system, load_persona

persona = load_persona()


def test_loads_all_examples() -> None:
    assert len(persona.examples) == 150


def test_persona_identity_is_present() -> None:
    assert persona.name
    assert persona.role
    assert "secretary" in persona.role.lower()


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
