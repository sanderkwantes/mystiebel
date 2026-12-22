# VRC-W 450 Premium ventilation

Home Assistant selects the ventilation profile when MyStiebel reports `LWZx80`. Add the unit through **Settings → Devices & services → MyStiebel**. If the unit is already configured, reload the integration after updating. Old boiler entities may remain unavailable in the entity registry.

The unit reports the active fan level separately from the requested mode. For example, a time program can run the fan at level 1. The bypass reading describes the actual damper position. It stays unknown until a reading arrives.

![Simulated LWZx80 readings with fan level 1 and Time program selected](images/lwzx80-ventilation.jpg)

## Register mapping

The mapping comes from the [VRC-W 450 Premium observations in issue #19](https://github.com/sanderkwantes/mystiebel/issues/19).

| Register | Reading | Unit or meaning |
| --- | --- | --- |
| 2553 | Extract air humidity | % |
| 2554 | Extract air temperature | °C |
| 2555 | Bypass open | 0 closed, 1 open |
| 2557 | Intensive ventilation remaining | Minutes left in the current cycle |
| 2558 | Time until filter change | Days |
| 2563 | Intensive ventilation duration | Configured minutes per cycle |
| 2564 | Fan level | Current level from 0 to 3 |
| 2565 | Requested ventilation mode | 0 humidity protection, 1 or 2 fixed level, 3 intensive ventilation, 4 time program |

## Ventilation mode control (beta)

Control is **off by default**, including after an upgrade. To enable it, go to **Settings → Devices & services → MyStiebel**, choose **Configure** for the ventilation unit, turn on **Enable ventilation mode control (beta)** and save. This reloads the entry without sending a command.

Open the device and choose **Ventilation mode** under **Configuration**. Select **Humidity protection**, **Level 1**, **Level 2**, **Intensive ventilation** or **Time program**. Humidity protection is not a power switch. The unit manages the intensive cycle and its duration. Time program follows the schedule configured on the unit.

Only register 2565 can be changed. **Requested ventilation mode** remains available to existing dashboards and automations. **Fan level** shows the actual speed. The two can differ, especially during a time program. The selector follows reported readings and may take a few seconds to change.

- Wait at least 10 seconds between changes. Commands are never retried automatically.
- After the cloud acknowledges a change, Home Assistant reads the requested mode again after 40 seconds. A newer accepted request replaces the previous check.
- If the cloud rejects a command, fails to reply within 10 seconds or cannot confirm the latest mode, the selector becomes unavailable. Monitoring continues. Check the unit or the official app, then reload the MyStiebel entry to restore control.
- To return to monitoring only, turn off the option. This leaves the current mode unchanged.

Thanks to Aurélien ([@aureliencrespo41-bit](https://github.com/aureliencrespo41-bit)) for mapping the registers and sharing the [VRC-W implementation](https://github.com/aureliencrespo41-bit/vmc_stiebel) used as a reference for command handling and timing.

## Local verification

An isolated Home Assistant instance used a simulated installation and a mocked WebSocket connection. The integration passed the eight ventilation registers and 16 system registers to the listener. Home Assistant created 12 entities, comprising the eight readings above and four diagnostics for software versions and product identifiers. No boiler controls or hot water calculations appeared.

The screenshot shows simulated readings with control disabled. The simulated Home Assistant service test enabled control, selected Level 2, checked the outgoing register and verified that fan level stayed independent. Disabling control restored monitoring only. Unit tests cover all five modes, invalid commands, the write interval, readback, failure handling and cleanup. Testing against a physical VRC-W 450 Premium is still pending.
