"""research-agent deterministic tool tests."""


def requires_chromium(test):
    """Mark a real-browser test without changing unittest's default execution."""
    test.requires_chromium = True
    return test
