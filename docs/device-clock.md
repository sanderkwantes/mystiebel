# WWK device clock

This feature is independent of Hot Water Plus. It uses register 2391 on WWK profiles that declare it writable. The LWZx80 ventilation profile has no clock controls.

On one WWK, the device clock continued ticking with a date more than two years behind. The owner suspected a reset after a power outage. We did not observe an outage or establish the cause. After a power interruption, check the device date and drift before relying on time-based programs.

## Where to find the option

Open **Settings → Devices & services → MyStiebel**. Select the **Configure** gear next to the WWK entry. In **MyStiebel Options**, the daily sync checkbox is **off by default**. Select it and choose **Submit** to opt in for that device.

![MyStiebel Options showing the unchecked daily clock synchronization setting](images/device-clock-options.jpg)

## Readings

**Device time** keeps the existing Home Assistant entity ID when upgrading to an installation-specific unique ID. An entity previously disabled by the integration becomes visible on upgrade. An entity disabled by the user stays disabled. **Clock drift** gives the signed difference in minutes from Home Assistant at the last observed clock change. A value of −10 means the device is ten minutes behind.

After the owner synchronized a WWK with the official phone app, register 2391 represented local wall time encoded as seconds from a naive Unix epoch. The integration uses Home Assistant's configured time zone to interpret and encode the clock at minute precision. The zone should match the device location. During the repeated autumn hour the integration uses the offset observed by Home Assistant.

## Synchronization

The **Synchronize time** button sends the current local minute to 2391. The clock display changes only on receiving device data. After connecting, wait for the first clock change. The button requires a live connection, a valid clock reading less than three minutes old and no outstanding clock write.

Each enabled entry schedules a daily check at 04:15:00 local time. No correction is sent just for enabling the option or restarting Home Assistant.

A daily check sends a correction only when the absolute drift exceeds one minute. It skips the write when the clock is unavailable or either Hot Water Plus flag (2487 or 2488) is active or unknown. The next check is the following day. Manual synchronization bypasses the drift threshold and Hot Water Plus check. Changing the device clock can affect scheduled programs and active deadlines.

## Verification

The [unit tests](../tests/test_device_clock.py) cover time zones, both daylight saving transitions, positive and negative drift, invalid readings and scheduling guards. An isolated Home Assistant test exercised the options form, manual button, scheduled callback, device echo and unload using simulated devices. In a manual WWK test, the owner pressed the Home Assistant button. Register 2391 echoed the requested minute in under a second and advanced by 60 seconds on the next tick. Automatic correction has been tested only in simulation. The scheduled time controls when Home Assistant checks the drift. Cloud delivery and device confirmation may occur later.
