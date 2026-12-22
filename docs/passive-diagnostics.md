# Requesting support for a new device

1. Open **Settings → Devices & services → MyStiebel** in Home Assistant.
2. Open the three-dot menu for the affected installation and select **Download diagnostics**.
3. Open the JSON file locally. Under `data`, find `issue_report`. Review that object and remove anything you prefer to keep private, including observed ranges.
4. Choose **New device support request** on GitHub and paste only the reviewed `issue_report` object. Enter the public model designation separately. If the report is missing, describe the device and what the official app shows.

Keep the full file private. Home Assistant adds system information and installed integrations, and the filename may contain an identifier. On WWK devices, the separate `data.hot_water_plus` section can include clock and schedule timestamps. Older exports may contain names, logs and raw readings.

## Reading the report

- **Profile** identifies the WWK family, LWZx80 support (`supported_read_only`, `beta_control_enabled` or `control_blocked`) or an unrecognised profile using the WWK fallback. The fallback describes the selected parameter list. Home Assistant may show WWK controls for an unknown model. Leave those controls untouched until compatibility is confirmed.
- **Firmware** shows controller and Wi-Fi adapter versions when all four components of each version are available.
- **Entities** counts registered and enabled entities for this installation. Enabled controls include buttons. Writable register metadata describes the selected parameter list, independently of enabled entities.
- **Registers** lists requested numbers, numbers received with a non-null value, requested numbers still missing and unexpected numbers. Zero counts as a reading. A missing register may simply have no data yet. Check the snapshot count and WebSocket status before drawing conclusions.
- **Unknown registers** include the observed data type and number of changes. Repeated equivalent numbers such as `1` and `1.0` count as the same reading. Minimum and maximum values appear only for numeric observations between −100 and 1000 with at most two decimal places. These are observed values, not supported operating limits. System registers from 65523 onwards expose no unknown-value statistics.

For example, this simulated fragment shows a previously unrequested register that changed twice.

```json
{
  "unknown": {
    "2564": {
      "data_type": "integer",
      "changes_observed": 2,
      "minimum_observed": 0,
      "maximum_observed": 3
    }
  }
}
```

## Collection and privacy

Each installation tracks its own incoming snapshots and change notifications in memory. Reloading the entry or restarting Home Assistant resets the statistics. Tracking stops adding new unexpected registers after 128 distinct numbers and sets `unknown_truncated`. Existing registers continue to update.

The report excludes credentials, names, locations, installation and product IDs, MAC addresses, raw text, log messages and raw register samples. The integration sends nothing to GitHub. Downloading diagnostics makes no extra cloud requests, scans or device writes. Passive observation cannot discover registers the cloud never sends.

## Live verification on a WWK boiler

Before the fix, Home Assistant received all 196 requested registers and displayed both firmware versions, yet the diagnostics export omitted both versions. The first download contained no Hot Water Plus readings. A later download included only the device clock (2391).

Simulated snapshots reproduced the problem with fixed-point strings such as `"1.0000"`. The exporter now ignores trailing fractional zeros during validation without rounding the reading. Firmware components must still be whole numbers.

After restarting Home Assistant, a fresh download confirmed the following results.

| Check | Result |
| --- | --- |
| Controller firmware | `1.0.00.0002`, matching the live sensor |
| Wi-Fi adapter firmware | `1.5.00.0372`, matching the live sensor |
| Register coverage | 196 of 196 received, no unexpected registers |
| Hot Water Plus | All seven registers present, including explicit zeros |

The seven readings (2391, 2394, 2486, 2487, 2488, 2751 and 2758) remained under `data.hot_water_plus`, outside `data.issue_report`. Verification required no boiler setting changes.
