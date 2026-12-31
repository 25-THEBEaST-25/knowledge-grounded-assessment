"""docs/database.md shows the tables as the models define them now."""
from backend.tests import schema_reference


def test_the_database_reference_is_up_to_date():
    assert schema_reference.FILE.read_text() == schema_reference.render(), "run: python -m backend.tests.schema_reference"
