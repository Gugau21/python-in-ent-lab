"""Regression checks: a rejected reading names the field and shows the bad text.

Before this change a malformed timestamp leaked Python's own
"Invalid isoformat string" message, and a non-numeric value did not show
what was actually found. Both made a broken input file harder to repair.
"""
import unittest

from records import parse_record


def valid_row(**changes):
    """Return a fresh, valid CSV-style row with selected fields replaced."""
    row = {
        "time": "2026-10-24T12:00:00+00:00",
        "room": "laboratory",
        "sensor_id": "station-01",
        "metric": "temperature",
        "value": "20.5",
        "unit": "C",
    }
    row.update(changes)
    return row


class RecordErrorMessages(unittest.TestCase):
    def test_malformed_time_names_the_field_and_the_text(self):
        for bad in ("yesterday", "2026-13-01T00:00:00+00:00", "24/10/2026 12:00"):
            with self.subTest(time=bad):
                with self.assertRaises(ValueError) as caught:
                    parse_record(valid_row(time=bad))
                message = str(caught.exception)
                self.assertIn("time must be an ISO 8601 timestamp", message)
                self.assertIn(repr(bad), message)

    def test_non_numeric_value_shows_the_text(self):
        with self.assertRaisesRegex(ValueError, r"value must be numeric, got 'warm'"):
            parse_record(valid_row(value="warm"))

    def test_missing_timezone_message_is_unchanged(self):
        # A well-formed but naive time still gets the dedicated timezone message.
        with self.assertRaisesRegex(ValueError, "must include a timezone"):
            parse_record(valid_row(time="2026-10-24T12:00:00"))


if __name__ == "__main__":
    unittest.main()
