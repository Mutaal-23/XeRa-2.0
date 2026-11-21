"""The published JSON Schema and the code enum must not drift."""

import json
from pathlib import Path

from hera.events import EventType

SCHEMA = Path(__file__).resolve().parents[2] / "contracts" / "events.schema.json"


def test_schema_exists() -> None:
    assert SCHEMA.is_file()


def test_every_enum_value_is_in_the_schema() -> None:
    schema = json.loads(SCHEMA.read_text())
    published = set(schema["properties"]["type"]["enum"])
    implemented = {event.value for event in EventType}
    assert implemented == published
