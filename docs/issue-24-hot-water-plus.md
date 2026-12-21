# Issue #24 — Hot Water Plus end time

[Issue #24](https://github.com/sanderkwantes/mystiebel/issues/24) reported an end date of 1 January 1970 in the official app after switching on from Home Assistant. The previous switch wrote only the request flag. The [WWK parameter file](../custom_components/mystiebel/data/parameters.json) gives the separate end-time register a default of zero. Interpreting zero as a Unix timestamp would explain the reported date.

## Setting an end time

Open **Settings → Devices & services → MyStiebel** and select the WWK device. Under **Configuration**, select the calendar icon next to **Hot Water Plus end time**. Choose a future date, hour and minute in Home Assistant’s local time zone.

![Hot Water Plus end time set to 23 December 2026 at 14:30](images/hot-water-plus-end.jpg)

The screenshot uses a simulated WWK with the same end time as the live test.

## How the integration handles a request

| Action | Behavior |
| --- | --- |
| Choose an end time while off | Keep a one-time selection in memory. Send nothing until activation. Reloading or restarting discards it. |
| Switch on | Send the end time (2394) and request flag (2487 = 1) together. The default is 72 hours from the latest device clock reading. |
| Edit an active request | Send only 2394. Editing the date, hour and minute separately can produce three immediate writes. |
| Switch off | Send zero for both 2394 and 2487, even if the device clock is unavailable. |

The switch shows the requested state. Register 2488 reports the actual status. Operating mode 2758 is 8 for Hot Water Plus and 7 for Comfort. The on-demand diagnostics export includes the latest values under `hot_water_plus`.

## Live results

Live tests on a WWK with Home Assistant 2026.12.3 compared the official app, outgoing requests, incoming register values and the Home Assistant display.

| Test | Observation |
| --- | --- |
| Activate in the official app | The default end time was 72 hours after the preceding clock sample. A manually extended request gave 73 hours. |
| Switch off from Home Assistant | The boiler echoed zero for 2394 and 2487. Status 2488 changed to 0 and mode 2758 settled at 7. |
| Switch on from Home Assistant without choosing a time | The boiler echoed the requested end time, exactly 259,200 seconds after the last clock sample, and 2487 = 1. Status changed to 1 and mode to 8. |
| Synchronize the boiler clock from the official app | Register 2391 advanced from March 2024 to December 2026 and continued updating every minute. |
| Edit the active end time in Home Assistant | The boiler echoed each change to 2394. Home Assistant displayed 23 December 2026 at 14:30, matching the selection. The request and active status stayed at 1 and mode stayed at 8. |

The official app did not show an end date during the Home Assistant test. The register checks confirm that the boiler accepted a nonzero deadline. The app display on the reporter's WWK-I 300 W Plus and automatic shutoff at the deadline remain unverified.

## Clock handling

Hot Water Plus never writes the boiler clock. The separate [device clock feature](device-clock.md) can synchronize it on request. For a custom deadline, Hot Water Plus calculates the time remaining from the Home Assistant minute associated with the latest device clock change, then adds that interval to 2391. The picker displays the corresponding local Home Assistant time. Missing, invalid or offline clock readings block activation. An expired selection is cleared and the activation fails.

After synchronization, the numeric clock value decoded as UTC matched the local wall clock. Converting that value from UTC to Amsterdam time added an hour in winter. The existing **Hot Water Plus active until** sensor uses that raw timestamp conversion, so its display can differ from the picker. It reports unknown for zero and 1451602800.

## Simulated coverage

An isolated Home Assistant instance with a simulated WWK verified that selecting a deadline while off sent no message. The following activation sent the selected deadline and request together. Preselection was tested only in simulation.

The [switch and end-time tests](../tests/test_hot_water_plus.py) cover the default duration, active edits, a daylight saving transition, expired choices, unavailable clocks and failed sends. The [diagnostics tests](../tests/test_hot_water_plus_diagnostics.py) distinguish a missing register from an explicit zero.
