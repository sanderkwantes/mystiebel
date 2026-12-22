# MyStiebel Integration for Home Assistant

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://hacs.xyz)

MyStiebel connects Home Assistant to the MyStiebel cloud. It supports monitoring and control of WWK heat pump boilers and monitoring with optional beta controls for the [VRC-W 450 Premium ventilation unit](docs/issue-19-lwzx80-ventilation.md) (cloud profile `LWZx80`).

This integration was built by reverse-engineering the API used by the official MyStiebel mobile app and is not officially affiliated with Stiebel Eltron.

> **Note:** This integration has been tested with a WWK-I 200 Plus heat pump boiler. While it is designed to support other Stiebel Eltron devices, adding support for additional models may require extra development and testing. As I do not have access to other devices, contributions and feedback from users with different models are highly appreciated.

## Features

Available entities depend on the device profile. Ventilation units report extract air conditions, bypass state, fan level, requested mode, intensive ventilation timers and filter life. Ventilation control is off by default. To try it, open **Settings → Devices & services → MyStiebel → Configure** for the ventilation unit and turn on **Enable ventilation mode control (beta)**. See the [ventilation guide](docs/issue-19-lwzx80-ventilation.md) for supported modes and recovery after a failed change.

The following controls and hot water calculations apply to WWK boilers.

* **Multi-Device Support:** The configuration flow allows you to add multiple Stiebel Eltron devices from a single MyStiebel account, each appearing as a separate device in Home Assistant.
* **Rich Device Information:** Automatically populates device information, including model, manufacturer, software version, and MAC address.
* **Full Control Suite:** Provides entities for complete control over your device's settings:
    * **Switches:** For toggling functions like the hygiene program, frost protection, and more.
    * **Numbers:** For setting precise values like target temperatures and percentages.
    * **Selects:** For choosing from a list of modes, such as the heating mode for Eco or Comfort settings.
* **Advanced Sensors:** In addition to standard sensors, the integration creates several combined and calculated sensors for a better user experience:
    * Human-readable error messages instead of cryptic codes.
    * Combined software version and Product ID (PID) sensors.
    * Formatted runtime sensors for compressor and heating element (e.g., "8 d, 20 h").
    * Calculated sensors for "Available Baths" and "Available Shower Time" based on user-configurable values.
* **Smart Entity Management:** To provide a clean user experience out-of-the-box, only a curated list of essential sensors and controls are enabled by default. All other "installer" or diagnostic entities are created but disabled, and can be enabled by the user via the entity registry.
* **Languages** — The integration uses Home Assistant’s language setting where translations are available. The new LWZx80 sensor labels are in English.

## Prerequisites

* A Stiebel Eltron account registered with the MyStiebel service.
* Home Assistant Community Store (HACS) installed to easily manage this custom integration.

## Installation

The recommended way to install this integration is through the Home Assistant Community Store (HACS).

1.  **Add Custom Repository in HACS:**
    * Go to **HACS > Integrations** in your Home Assistant sidebar.
    * Click the three dots in the top right corner and select **"Custom repositories"**.
    * In the "Repository" field, paste `https://github.com/sanderkwantes/mystiebel`.
    * In the "Category" dropdown, select **"Integration"**.
    * Click **"ADD"**.

2.  **Install the Integration:**
    * The "MyStiebel" integration will now appear in your HACS integrations list.
    * Click on it and then click the **"DOWNLOAD"** button.
    * Follow the prompts to complete the download.

3.  **Restart Home Assistant:**
    * After installation, you **must restart Home Assistant** for the integration to be loaded. Go to **Settings > System** and click the **"RESTART"** button.

## Configuration

Configuration is done entirely through the Home Assistant UI.

1.  Navigate to **Settings > Devices & Services**.
2.  Click the **"+ ADD INTEGRATION"** button in the bottom right.
3.  Search for **"MyStiebel"** and click on it.
4.  **Step 1: Credentials:** You will be asked to enter your MyStiebel username and password.
5.  **Step 2: Device Selection:** The integration will connect to your account and discover your device(s). Select the specific device you want to add from the dropdown menu.
6.  Click **"SUBMIT"**.

The integration will be set up, and a new device with all its entities will be added to Home Assistant. Repeat these steps for each device. If two devices have the same model and city, use the installation ID in parentheses to tell them apart. See [multiple installations and existing entity IDs](docs/issue-20-multiple-installations.md).

### Credential storage

MyStiebel stores credentials in `.storage/mystiebel_credentials` inside the Home Assistant configuration directory. The integration uses atomic writes and restricts file access to the owner on POSIX systems. It does **not** encrypt the password itself. Protect the configuration directory and its backups, and never attach the credentials file to an issue.

During setup, older entries move their credentials to this file automatically. The integration verifies the saved data before replacing the original login fields with a credential reference. Reloading an entry keeps its credentials. Removing it deletes only its own record.

## Post-Installation Usage

### Enabling Entities

By default, only a small set of essential entities are enabled to keep your dashboard clean. To enable more "installer" or diagnostic entities:
1.  Navigate to the device page for your Stiebel Eltron device.
2.  Click on the link that says `XX entities`.
3.  You will see a list of all entities, with many marked as "disabled".
4.  Click on any disabled entity you want to use, and use the toggle in the top right of the dialog box to enable it.

### Configuration Options

You can configure the values for the calculated sensors (Available Baths and Shower Time).
1.  Navigate to **Settings > Devices & Services**.
2.  Find the MyStiebel integration and click the **"CONFIGURE"** button.
3.  Set your average volume for a bath and output for a shower. The integration will automatically reload with the new values.

### Automatic setup retries

If Home Assistant starts before DNS or the network is ready, it retries MyStiebel setup automatically. Check **Settings → Devices & services → MyStiebel** for the [retry message and recovery details](docs/issue-22-startup-retry.md).

### Offline devices and unconfirmed changes

The cloud can keep returning old readings after a boiler loses its connection. Once a device reports its clock, Home Assistant marks its entities unavailable if the clock stops changing for 10 minutes. A fresh clock update restores availability. Devices without a clock, such as the LWZx80, skip this check.

When a setting changes, Home Assistant waits up to 30 seconds for the device to confirm it. If confirmation never arrives, the integration logs a warning and restores the last reported value in Home Assistant. It sends no rollback command to the device. For changes involving multiple registers, such as Hot Water Plus, each register is checked separately.

### Device clock

On supported WWK devices, **Device time** and **Clock drift** show the reported local clock and its difference from Home Assistant in minutes. Positive values mean the device is ahead. Use **Synchronize time** for a manual correction after a fresh clock update arrives.

Automatic synchronization is **off by default**. Enable it per device in the integration options. At 04:15:00 local time, Home Assistant checks whether the clock is more than one minute ahead or behind. It skips automatic writes during Hot Water Plus. See [device clock behavior and simulation results](docs/device-clock.md).

### Hot Water Plus

Turn on **Hot Water Plus requested** to request 72 hours. To choose a different end time, set **Hot Water Plus end time** before switching on. Home Assistant keeps this one-time selection in memory until activation, reload or restart.

During an active request, editing the date, hour or minute sends each change immediately. Switching off clears the request and its end time. The **Hot Water Plus** binary sensor reports whether the boiler is actually running this mode.

If the date looks wrong, check the boiler’s system clock in the MyStiebel app. Hot Water Plus leaves that clock unchanged. See [clock handling and live test results](docs/issue-24-hot-water-plus.md).

### Time Schedules

The integration creates 42 `time` entities to control the heating schedules.

## New device support

Use the [passive diagnostics guide](docs/passive-diagnostics.md) and the [new device support template](.github/ISSUE_TEMPLATE/new_device.yml) to report missing features. Share only the reviewed `data.issue_report` section. Keep the full Home Assistant download private.

## Contributions

The [local development guide](docs/development.md) covers environment setup, automated tests and a Home Assistant smoke test using simulated devices.

Contributions are welcome! If you find a bug or have a feature request, please open an issue on the GitHub repository.

## Disclaimer

This is a third-party integration and is not officially supported by Stiebel Eltron. Use at your own risk.
