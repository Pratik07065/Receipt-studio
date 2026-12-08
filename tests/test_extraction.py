from unittest.mock import MagicMock, patch

import httpx
import pytest
from google.genai import errors

from backend.config import Settings
from backend.errors import AppError
from backend.extraction import GeminiExtractor
from backend.files import PreparedFile


@pytest.fixture
def sdk():
    with patch("backend.extraction.genai.Client") as factory:
        client = factory.return_value.__enter__.return_value
        yield client


def run_extract():
    return GeminiExtractor(Settings(api_key="test-key")).extract(
        PreparedFile("receipt.png", b"test", "image/png")
    )


def test_structured_response(sdk, receipt):
    sdk.models.generate_content.return_value = MagicMock(text=receipt.model_dump_json())
    assert run_extract().total_amount == receipt.total_amount
    assert sdk.models.generate_content.call_count == 1


@pytest.mark.parametrize("text", ["not json", '{"merchant_name":"only one field"}'])
def test_invalid_model_output(sdk, text):
    sdk.models.generate_content.return_value = MagicMock(text=text)
    with pytest.raises(AppError) as result:
        run_extract()
    assert result.value.code == "invalid_extraction"


def test_empty_output(sdk):
    sdk.models.generate_content.return_value = MagicMock(text=None)
    with pytest.raises(AppError) as result:
        run_extract()
    assert result.value.code == "empty_extraction"


def test_quota_error_not_retried_or_leaked(sdk):
    sdk.models.generate_content.side_effect = errors.ClientError(
        429, {"error": {"message": "private provider information"}}
    )
    with pytest.raises(AppError) as result:
        run_extract()
    assert result.value.status_code == 429
    assert "private" not in result.value.message
    assert sdk.models.generate_content.call_count == 1


def test_server_error_retried_once(sdk, receipt):
    sdk.models.generate_content.side_effect = [
        errors.ServerError(503, {"error": {"message": "unavailable"}}),
        MagicMock(text=receipt.model_dump_json()),
    ]
    with patch("backend.extraction.time.sleep"):
        assert run_extract().merchant_name == receipt.merchant_name
    assert sdk.models.generate_content.call_count == 2


def test_timeout(sdk):
    sdk.models.generate_content.side_effect = httpx.ReadTimeout("timeout")
    with pytest.raises(AppError) as result:
        run_extract()
    assert result.value.status_code == 504


def test_repeated_overload_is_bounded(sdk):
    sdk.models.generate_content.side_effect = errors.ServerError(
        503, {"error": {"message": "busy"}}
    )
    with patch("backend.extraction.time.sleep"), pytest.raises(AppError) as result:
        run_extract()
    assert result.value.code == "provider_unavailable"
    assert sdk.models.generate_content.call_count == 2


@pytest.mark.parametrize("status,code", [(403, "api_access_denied"), (404, "model_unavailable")])
def test_configuration_errors_not_retried(sdk, status, code):
    sdk.models.generate_content.side_effect = errors.ClientError(
        status, {"error": {"message": "configuration error"}}
    )
    with pytest.raises(AppError) as result:
        run_extract()
    assert result.value.code == code
    assert sdk.models.generate_content.call_count == 1


def test_gemini_schema_omits_state_heavy_constraints(sdk, receipt):
    sdk.models.generate_content.return_value = MagicMock(text=receipt.model_dump_json())
    run_extract()
    config = sdk.models.generate_content.call_args.kwargs["config"]
    serialized = str(config.response_json_schema)
    for keyword in ("maxItems", "minItems", "maxLength", "minLength", "'format'"):
        assert keyword not in serialized


def test_provider_error_logged_without_leaking_to_client(sdk, caplog):
    sdk.models.generate_content.side_effect = errors.ClientError(
        400, {"error": {"message": "internal schema details"}}
    )
    with caplog.at_level("WARNING", logger="backend.extraction"), pytest.raises(AppError) as result:
        run_extract()
    assert result.value.code == "provider_error"
    assert "internal schema details" not in result.value.message
    assert "internal schema details" in caplog.text
