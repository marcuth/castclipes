import logging

from castclipes.cli import RedactSecretsFilter


def test_redact_secrets_filter_hides_credentials_in_urls():
    record = logging.LogRecord(
        "httpx",
        logging.INFO,
        "client.py",
        1,
        "HTTP Request: GET https://graph.example/me?access_token=%s&fields=id",
        ("secret-value",),
        None,
    )

    assert RedactSecretsFilter().filter(record)
    assert record.getMessage() == (
        "HTTP Request: GET https://graph.example/me?access_token=[REDACTED]&fields=id"
    )
    assert "secret-value" not in record.getMessage()
