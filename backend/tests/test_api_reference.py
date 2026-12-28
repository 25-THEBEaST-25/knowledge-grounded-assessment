"""docs/api.md says what the application does now."""
from backend.tests import api_reference


def test_the_api_reference_is_up_to_date():
    assert api_reference.FILE.read_text() == api_reference.render(), "run: python -m backend.tests.api_reference"
