"""Unit tests for the Log Analysis agent."""

from plm_commander.agents.log_analysis import parse_log


def test_parses_and_counts_timeout_errors(sample_log):
    result = parse_log(sample_log)
    assert result.total_lines == 5
    assert result.errors_found >= 2
    assert result.primary_error is not None
    assert result.primary_error.error_type == "ENOVIA_CONNECTION_TIMEOUT"
    assert result.primary_error.count >= 2
    assert result.primary_error.service == "ENOVIAConnector"


def test_no_errors_empty_result():
    result = parse_log("2026-08-05 09:12:04,512 INFO  svc-one msg=\"all good\"\n")
    assert result.primary_error is None
    assert result.errors_found == 0


def test_malformed_lines_ignored():
    result = parse_log("garbage line without format\n\n\n")
    assert result.total_lines == 1  # empty lines are filtered
    assert result.primary_error is None