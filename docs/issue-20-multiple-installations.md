# Multiple MyStiebel installations

[Issue #20](https://github.com/sanderkwantes/mystiebel/issues/20) reported missing sensors when two WWK i 300 Plus units used the same register numbers. Home Assistant now uses the installation ID as part of each register’s unique ID.

## Adding another device

Open **Settings → Devices & services → MyStiebel** and select **Add device**. Sign in and choose the installation. The number in parentheses distinguishes units with the same model and city.

![Home Assistant showing two WWK i 300 Plus installations with 204 entities each](images/multiple-installations.jpg)

## Existing installations

During setup, MyStiebel updates legacy unique IDs in the Home Assistant entity registry. For example, register 15 on installation 101 changes from `mystiebel_15` to `mystiebel_101_15`. The entity ID used by dashboards and automations stays the same. There is no need to remove and re-add the integration.

If the new unique ID is already in use, the integration skips that change and logs a warning.

## Local verification

Two simulated WWK i 300 Plus units in Utrecht used installation IDs 101 and 102. Both were selectable in the setup flow. Home Assistant registered 204 entities for each unit, 408 in total, with no unique IDs shared between units. The count includes disabled entities and may vary by model and integration version.

Regression tests also cover repeated migration and an existing target ID. No physical devices were involved.
