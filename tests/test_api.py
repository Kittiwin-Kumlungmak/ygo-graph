import pytest
import requests
import responses

from ygo_graph import api


@responses.activate
def test_check_db_version_happy(checkdbver_payload):
    responses.add(responses.GET, api.CHECK_DB_VER_URL, json=checkdbver_payload, status=200)
    ver = api.check_db_version()
    assert ver.database_version == "2026-06-29"
    assert ver.last_update == "2026-06-29 18:26:02"


@responses.activate
def test_check_db_version_non_200():
    responses.add(responses.GET, api.CHECK_DB_VER_URL, status=503)
    with pytest.raises(api.ApiError, match="HTTP 503"):
        api.check_db_version()


@responses.activate
def test_check_db_version_malformed_json():
    responses.add(responses.GET, api.CHECK_DB_VER_URL, body="not json", status=200)
    with pytest.raises(api.ApiError, match="malformed JSON"):
        api.check_db_version()


@responses.activate
def test_check_db_version_empty_list():
    responses.add(responses.GET, api.CHECK_DB_VER_URL, json=[], status=200)
    with pytest.raises(api.ApiError, match="unexpected payload"):
        api.check_db_version()


@responses.activate
def test_check_db_version_missing_fields():
    responses.add(responses.GET, api.CHECK_DB_VER_URL, json=[{"foo": "bar"}], status=200)
    with pytest.raises(api.ApiError, match="missing expected fields"):
        api.check_db_version()


@responses.activate
def test_check_db_version_network_error():
    responses.add(responses.GET, api.CHECK_DB_VER_URL, body=requests.ConnectionError("boom"))
    with pytest.raises(api.ApiError, match="request to"):
        api.check_db_version()


@responses.activate
def test_fetch_all_cards_happy(sample_cards):
    responses.add(responses.GET, api.CARD_INFO_URL, json={"data": sample_cards}, status=200)
    cards = api.fetch_all_cards()
    assert len(cards) == 5
    assert cards[0]["name"] == "Blue-Eyes White Dragon"


@responses.activate
def test_fetch_all_cards_no_data_key():
    responses.add(responses.GET, api.CARD_INFO_URL, json={"error": "nope"}, status=200)
    with pytest.raises(api.ApiError, match="no 'data'"):
        api.fetch_all_cards()


@responses.activate
def test_fetch_all_cards_empty_list():
    responses.add(responses.GET, api.CARD_INFO_URL, json={"data": []}, status=200)
    with pytest.raises(api.ApiError, match="empty card list"):
        api.fetch_all_cards()


@responses.activate
def test_fetch_all_cards_non_200():
    responses.add(responses.GET, api.CARD_INFO_URL, status=500)
    with pytest.raises(api.ApiError, match="HTTP 500"):
        api.fetch_all_cards()
