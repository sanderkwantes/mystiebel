# VRC-W 450 Premium ventilation

Home Assistant selects the read-only ventilation profile when MyStiebel reports `LWZx80`. Add the unit through **Settings → Devices & services → MyStiebel**. If the unit is already configured, reload the integration after updating. Old boiler entities may remain unavailable in the entity registry.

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

Use the MyStiebel app or the unit’s controls to change settings. Home Assistant exposes no writable entities for this profile.

## Local verification

An isolated Home Assistant instance used a simulated installation and a mocked WebSocket connection. The integration passed the eight ventilation registers and 16 system registers to the listener. Home Assistant created 12 entities, comprising the eight readings above and four diagnostics for software versions and product identifiers. No boiler controls or hot water calculations appeared.

The screenshot shows simulated readings. Testing against a physical VRC-W 450 Premium is still pending.
