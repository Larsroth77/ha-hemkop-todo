"""One to-do entity per Hemköp shopping list."""

from __future__ import annotations

from collections.abc import Awaitable

from homeassistant.components.todo import (
    TodoItem,
    TodoItemStatus,
    TodoListEntity,
    TodoListEntityFeature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import HemkopAuthError, HemkopError
from .const import BASE_URL, DOMAIN
from .coordinator import HemkopConfigEntry, HemkopCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HemkopConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the lists, and lists created later."""
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def add_new() -> None:
        new = [list_id for list_id in coordinator.data if list_id not in known]
        known.update(new)
        async_add_entities(HemkopTodoList(coordinator, list_id) for list_id in new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class HemkopTodoList(CoordinatorEntity[HemkopCoordinator], TodoListEntity):
    """A shopping list."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:cart"
    _attr_supported_features = (
        TodoListEntityFeature.CREATE_TODO_ITEM
        | TodoListEntityFeature.UPDATE_TODO_ITEM
        | TodoListEntityFeature.DELETE_TODO_ITEM
    )

    def __init__(self, coordinator: HemkopCoordinator, list_id: str) -> None:
        """Set up the entity."""
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._list_id = list_id
        self._attr_unique_id = f"{entry_id}_{list_id}"
        self._attr_name = coordinator.data[list_id].name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Hemköp",
            manufacturer="Hemköp",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=f"{BASE_URL}/mina-sidor/mina-listor",
        )

    @property
    def available(self) -> bool:
        """Unavailable if the list has been deleted at Hemköp."""
        return super().available and self._list_id in self.coordinator.data

    @property
    def todo_items(self) -> list[TodoItem] | None:
        """The rows."""
        current = self.coordinator.data.get(self._list_id)
        if current is None:
            return None
        return [
            TodoItem(
                uid=row.uid,
                summary=row.summary,
                status=TodoItemStatus.COMPLETED
                if row.checked
                else TodoItemStatus.NEEDS_ACTION,
            )
            for row in current.rows
        ]

    async def async_create_todo_item(self, item: TodoItem) -> None:
        """Add a row."""
        await self._run(self.coordinator.add(self._list_id, (item.summary or "").strip()))

    async def async_update_todo_item(self, item: TodoItem) -> None:
        """Rename or tick a row."""
        checked = None
        if item.status is not None:
            checked = item.status == TodoItemStatus.COMPLETED
        await self._run(
            self.coordinator.update(
                self._list_id, item.uid or "", text=item.summary, checked=checked
            )
        )

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        """Delete rows."""
        await self._run(self.coordinator.remove(self._list_id, uids))

    async def _run(self, change: Awaitable[None]) -> None:
        try:
            await change
        except HemkopAuthError as err:
            self.coordinator.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(str(err)) from err
        except HemkopError as err:
            raise HomeAssistantError(str(err)) from err
