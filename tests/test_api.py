"""The client against the pretend Hemköp."""

from datetime import date
from unittest.mock import patch

import pytest

from custom_components.hemkop.api import (
    HemkopApi,
    HemkopAuthError,
    HemkopError,
    encrypt_credential,
    normalize_username,
    shape,
)

from .fake import PASSWORD, USERNAME, FakeHemkop, decrypt, text


def make(fake, password=PASSWORD):
    api = HemkopApi(None, USERNAME, password)

    async def send(method, path, *, params=None, json=None):
        return await fake.send(api, method, path, params=params, json=json)

    api._send = send
    return api


def test_credentials_can_be_read_by_the_receiver():
    envelope, key = encrypt_credential("Åäö-hemligt 16 tecken!")
    assert len(key) == 16
    assert decrypt(envelope, key) == "Åäö-hemligt 16 tecken!"


def test_username_gets_a_century():
    today = date(2026, 12, 31)
    assert normalize_username("900101-1234", today) == "199001011234"
    assert normalize_username("0501011234", today) == "200501011234"
    assert normalize_username("19900101-1234", today) == "199001011234"


async def test_reads_ticks_and_deletes():
    fake = FakeHemkop()
    api = make(fake)
    assert [x.name for x in await api.get_lists()] == ["Veckan"]
    current = await api.get_list("L1")
    assert [r.summary for r in current.rows] == ["Bröd", "2 st Smör"]
    await api.set_checked("L1", current.rows[0], True)
    await api.set_checked("L1", current.rows[1], True)
    assert all(r.checked for r in (await api.get_list("L1")).rows)
    await api.add_text("L1", "Toa-/hushållspapper 100 %")
    row = (await api.get_list("L1")).rows[-1]
    assert not row.checked
    # Stored with look-alikes, since the server refuses them in the address
    assert row.summary == "Toa-/hushållspapper 100 %"
    assert not set("/%") & set(row.raw["freeTextProduct"])
    await api.remove("L1", row)
    assert len((await api.get_list("L1")).rows) == 2
    assert fake.logins == 1


async def test_a_row_the_server_refuses_to_delete_is_explained():
    fake = FakeHemkop()
    fake.lists["L1"]["entries"].append(text("1/2 kg Fisk"))
    api = make(fake)
    row = (await api.get_list("L1")).rows[-1]
    with pytest.raises(HemkopError, match="Hemköp's app"):
        await api.remove("L1", row)


async def test_logs_in_again_when_the_session_ends():
    fake = FakeHemkop()
    api = make(fake)
    await api.get_lists()
    fake.logged_in = False
    await api.add_text("L1", "Mjölk")
    assert fake.logins == 2
    assert [r.summary for r in (await api.get_list("L1")).rows].count("Mjölk") == 1


async def test_a_stale_token_is_renewed_without_logging_in():
    fake = FakeHemkop()
    api = make(fake)
    await api.get_lists()
    fake.csrf += 1
    await api.add_text("L1", "Mjölk")
    assert fake.logins == 1


async def test_a_rejected_password_is_tried_once():
    fake = FakeHemkop()
    api = make(fake, "fel")
    for _ in range(3):
        with pytest.raises(HemkopAuthError) as err:
            await api.get_lists()
    assert fake.logins == 1
    assert "fel" not in str(err.value)
    assert USERNAME not in str(err.value)


async def test_an_outage_is_not_a_wrong_password():
    fake = FakeHemkop()
    fake.down = True
    with pytest.raises(HemkopError) as err:
        await make(fake).login()
    assert not isinstance(err.value, HemkopAuthError)


async def test_unknown_answers_are_never_an_empty_list():
    fake = FakeHemkop()
    api = make(fake)
    await api.get_lists()
    for body in (None, {}, {"entries": None}, {"entries": [{"something": 1}]}):
        with (
            patch.object(api, "_send", return_value=(200, body)),
            pytest.raises(HemkopError),
        ):
            await api.get_list("L1")


def test_shape_has_no_values():
    described = shape({"entries": [{"name": "Hemligt", "n": 1}, {"name": "X", "n": 2}]})
    assert described == {"entries": [{"name": "str", "n": "int"}]}
