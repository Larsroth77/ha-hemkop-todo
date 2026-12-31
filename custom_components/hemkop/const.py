"""Constants for the Hemköp shopping list integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "hemkop"

BASE_URL = "https://www.hemkop.se"
CSRF_PATH = "/axfood/rest/v2/csrf-token"
CUSTOMER_PATH = "/axfood/rest/v2/customer"
LISTS_PATH = "/axfood/rest/v2/user-wishlist"
LOGIN_PATH = "/login"

UPDATE_INTERVAL = timedelta(minutes=5)

SERVICE_CREATE_LIST = "create_list"
ATTR_NAME = "name"
