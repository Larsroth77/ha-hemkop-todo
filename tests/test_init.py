"""The integration inside Home Assistant."""

import json
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.components.todo import DOMAIN as TODO
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.hemkop.api import HemkopApi
from custom_components.hemkop.const import DOMAIN
from custom_components.hemkop.diagnostics import async_get_config_entry_diagnostics

from .fake import PASSWORD, USERNAME, FakeHemkop, text

LIST = "todo.hemkop_veckan"
LOGIN = {CONF_USERNAME: "900101-1234", CONF_PASSWORD: PASSWORD}


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    """Load the integration from this repository."""


@pytest.fixture
def fake():
    shop = FakeHemkop()

    async def send(self, method, path, *, params=None, json=None):
        return await shop.send(self, method, path, params=params, json=json)

    with patch.object(HemkopApi, "_send", send):
        yield shop


@pytest.fixture
async def entry(hass, fake):
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_USERNAME: USERNAME, CONF_PASSWORD: PASSWORD}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def call(hass, service, **data):
    await hass.services.async_call(
        TODO, service, {"entity_id": LIST, **data}, blocking=True
    )


async def items(hass):
    answer = await hass.services.async_call(
        TODO,
        "get_items",
        {"entity_id": LIST, "status": ["needs_action", "completed"]},
        blocking=True,
        return_response=True,
    )
    return {i["summary"]: i for i in answer[LIST]["items"]}


async def test_add_tick_rename_delete(hass, entry, fake):
    state = hass.states.get(LIST)
    assert state.state == "2"
    assert state.attributes["supported_features"] & 5 == 5

    await call(hass, "add_item", item="2 l Mjölk")
    rows = await items(hass)
    assert rows["2 l Mjölk"]["status"] == "needs_action"

    await call(hass, "update_item", item=rows["2 l Mjölk"]["uid"], rename="3 l Mjölk")
    rows = await items(hass)
    assert "2 l Mjölk" not in rows
    await call(hass, "update_item", item=rows["3 l Mjölk"]["uid"], status="completed")
    await call(hass, "update_item", item=rows["2 st Smör"]["uid"], status="completed")
    rows = await items(hass)
    assert rows["3 l Mjölk"]["status"] == rows["2 st Smör"]["status"] == "completed"

    # Adding a ticked item again unticks it instead of making a double
    await call(hass, "add_item", item="3 l mjölk")
    rows = await items(hass)
    assert rows["3 l Mjölk"]["status"] == "needs_action"
    assert len(rows) == 3

    await call(hass, "update_item", item=rows["3 l Mjölk"]["uid"], rename="1/2 Mjölk")
    rows = await items(hass)
    assert "3 l Mjölk" not in rows
    await call(hass, "remove_item", item=[rows["1/2 Mjölk"]["uid"]])
    assert set(await items(hass)) == {"Bröd", "2 st Smör"}


async def test_new_lists_appear(hass, entry):
    await hass.services.async_call(
        DOMAIN, "create_list", {"name": "Helgen"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get("todo.hemkop_helgen").state == "0"


async def test_a_deleted_list_is_unavailable_not_empty(hass, entry, fake):
    fake.lists = {"L2": {"name": "Annan", "entries": []}}
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(LIST).state == "unavailable"


async def test_a_changed_password_asks_for_the_new_one(hass, entry, fake):
    fake.logged_in = False
    fake.password = "Nytt-lösenord1"
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    flow = hass.config_entries.flow.async_progress()[0]
    assert flow["step_id"] == "reauth_confirm"
    logins = fake.logins
    await entry.runtime_data.async_refresh()
    assert fake.logins == logins
    done = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_PASSWORD: fake.password}
    )
    await hass.async_block_till_done()
    assert done["reason"] == "reauth_successful"
    assert hass.states.get(LIST).state == "2"


async def test_login_flow(hass, fake):
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    wrong = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {**LOGIN, CONF_PASSWORD: "fel"}
    )
    assert wrong["errors"] == {"base": "invalid_auth"}
    fake.lists = {}
    step = await hass.config_entries.flow.async_configure(flow["flow_id"], LOGIN)
    assert step["step_id"] == "create_list"
    done = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"name": "Veckan"}
    )
    await hass.async_block_till_done()
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert hass.states.get(LIST).state == "0"


async def test_diagnostics_have_no_personal_data(hass, entry, fake):
    fake.lists["L1"]["entries"].append(text("Hemlig vara"))
    await entry.runtime_data.async_refresh()
    dump = json.dumps(await async_get_config_entry_diagnostics(hass, entry))
    for secret in (USERNAME, PASSWORD, "Hemlig", "Veckan"):
        assert secret not in dump
    assert '"rows": 3' in dump
