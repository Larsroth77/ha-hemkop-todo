# Hemköp shopping lists for Home Assistant

Your shopping lists at [Hemköp](https://www.hemkop.se) as to-do lists in Home Assistant. Add, tick, rename and delete items; changes show up in Hemköp's app and on the web.

**Unofficial.** Hemköp has no public API. This integration uses the same calls as hemkop.se and may stop working when the site changes. It is not made by, or connected to, Hemköp or Axfood.

## Install

1. HACS → ⋮ → *Custom repositories* → add `https://github.com/Larsroth77/ha-hemkop-todo` as type *Integration*.
2. Download **Hemköp shopping list** and restart Home Assistant.
3. Settings → Devices & services → *Add integration* → **Hemköp**.
4. Log in with the personal or membership number and password you use on hemkop.se. BankID does not work here; set a password at Hemköp if you do not have one.

If the account has no list, you are asked to create one. The action `hemkop.create_list` creates more.

## Good to know

- The login is stored only in your Home Assistant, like other integrations do. It is sent only to hemkop.se.
- A rejected password is not tried again until you enter a new one, so that the account is not locked.
- Lists are read every five minutes, and right after a change made in Home Assistant.
- Products from Hemköp's range keep their own name. Only free text items can be renamed.
- Adding an item that is already in the list but ticked unticks it.

## Problems

*Settings → Devices & services → Hemköp → Download diagnostics* contains which fields Hemköp answers with, but no login, list names or items.

## Thanks

The login is adapted from [ha-willys-shopping-list](https://github.com/skorpi0n/ha-willys-shopping-list) (MIT). MIT licensed.
