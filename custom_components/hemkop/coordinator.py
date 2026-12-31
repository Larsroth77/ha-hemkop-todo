"""Polls the shopping lists."""

from __future__ import annotations

import asyncio
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import HemkopApi, HemkopAuthError, HemkopError, Row, ShoppingList
from .const import DOMAIN, UPDATE_INTERVAL

_LOGGER = logging.getLogger(__name__)

type HemkopConfigEntry = ConfigEntry[HemkopCoordinator]


class HemkopCoordinator(DataUpdateCoordinator[dict[str, ShoppingList]]):
    """All lists on the account, by id."""

    config_entry: HemkopConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: HemkopConfigEntry, api: HemkopApi
    ) -> None:
        """Set up polling."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.api = api
        # One change or poll at a time, so that a poll never overwrites a change
        self._lock = asyncio.Lock()

    async def _async_update_data(self) -> dict[str, ShoppingList]:
        async with self._lock:
            try:
                return {
                    item.id: await self.api.get_list(item.id)
                    for item in await self.api.get_lists()
                }
            except HemkopAuthError as err:
                raise ConfigEntryAuthFailed(str(err)) from err
            except HemkopError as err:
                raise UpdateFailed(str(err)) from err

    async def _reload(self, list_id: str) -> None:
        fresh = await self.api.get_list(list_id)
        self.async_set_updated_data({**(self.data or {}), list_id: fresh})

    async def add(self, list_id: str, text: str) -> None:
        """Add a row. A ticked row with the same text is unticked instead."""
        async with self._lock:
            current = await self.api.get_list(list_id)
            same = _same_text(current, text)
            if same is None:
                await self.api.add_text(list_id, text)
            elif same.checked:
                await self.api.set_checked(list_id, same, False)
            await self._reload(list_id)

    async def update(
        self, list_id: str, uid: str, *, text: str | None, checked: bool | None
    ) -> None:
        """Rename and/or tick a row."""
        async with self._lock:
            current = await self.api.get_list(list_id)
            row = next((r for r in current.rows if r.uid == uid), None)
            if row is None:
                self.async_set_updated_data({**(self.data or {}), list_id: current})
                raise HemkopError("The item is no longer in the list")
            done = row.checked if checked is None else checked
            # Products keep Hemköp's own name; only free text can be renamed,
            # and only if the old text can be deleted afterwards
            if (
                text
                and text != row.summary
                and row.is_free_text
                and row.can_delete
            ):
                await self._replace(list_id, current, row, text, done)
            elif done != row.checked:
                await self.api.set_checked(list_id, row, done)
            await self._reload(list_id)

    async def _replace(
        self, list_id: str, current: ShoppingList, row: Row, text: str, done: bool
    ) -> None:
        """The text is the identity of a free text row: add the new, drop the old."""
        new = _same_text(current, text)
        if new is None:
            await self.api.add_text(list_id, text)
            new = _same_text(await self.api.get_list(list_id), text)
            if new is None:
                raise HemkopError("Hemköp did not save the new text")
        if new.checked != done:
            await self.api.set_checked(list_id, new, done)
        # Same uid: only upper/lower case differs, which Hemköp cannot tell apart
        if new.uid != row.uid:
            await self.api.remove(list_id, row)

    async def remove(self, list_id: str, uids: list[str]) -> None:
        """Delete rows."""
        async with self._lock:
            current = await self.api.get_list(list_id)
            for row in current.rows:
                if row.uid in uids:
                    await self.api.remove(list_id, row)
            await self._reload(list_id)


def _same_text(current: ShoppingList, text: str) -> Row | None:
    wanted = text.strip().casefold()
    return next(
        (
            row
            for row in current.rows
            if row.is_free_text
            and wanted
            in (row.summary.casefold(), str(row.raw["freeTextProduct"]).casefold())
        ),
        None,
    )
