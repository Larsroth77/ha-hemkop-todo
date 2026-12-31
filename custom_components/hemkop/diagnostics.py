"""Diagnostics: which fields Hemköp answers with, never their contents."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import HemkopConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: HemkopConfigEntry
) -> dict[str, Any]:
    """No login, list names or items are included."""
    coordinator = entry.runtime_data
    return {
        "last_update_success": coordinator.last_update_success,
        "lists": [
            {
                "rows": len(item.rows),
                "checked": sum(row.checked for row in item.rows),
                "free_text": sum(row.is_free_text for row in item.rows),
            }
            for item in (coordinator.data or {}).values()
        ],
        "response_shapes": coordinator.api.shapes,
    }
