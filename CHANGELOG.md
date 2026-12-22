# Changelog

## 1.4.0b1 — 2026-12-22

- **VRC-W 450 Premium (#19)** — Optional ventilation mode control for LWZx80 units. Off by default. All five modes use register 2565. Failed or unconfirmed changes block further commands until reload. Tested with simulated data only. Thanks to @aureliencrespo41-bit for the register mapping and reference implementation.

## 1.3.0 — 2026-12-22

### What’s new

- **Hot Water Plus** — Choose an end time before starting or adjust it while active. Starting without a selection requests 72 hours. This fixes the invalid end timestamp reported in #24.
- **WWK clock synchronization** — Check clock drift and sync manually. Daily synchronization is off by default. When enabled, Home Assistant checks at 04:15 local time and corrects drift over one minute if the device is online and Hot Water Plus is inactive.
- **VRC-W 450 Premium** — The LWZx80 profile adds eight read-only ventilation readings and four diagnostics. The profile uses community observations from #19 and has been tested with simulated data. Physical verification is still pending.

### Reliability and privacy

- Home Assistant retries setup after temporary DNS, network and cloud failures (#22).
- Installations with the same model and city now appear separately. Existing entity IDs are preserved during migration (#20).
- A stalled device clock marks entities unavailable after ten minutes. Unconfirmed changes revert locally after 30 seconds without sending a second command (#21).
- Shared device information avoids deprecated Home Assistant field assignments (#23).
- Credentials use private, atomic storage with verified migration. The integration does not encrypt passwords itself. Protect configuration files and backups.
- Diagnostics now report missing and unexpected registers. Share only the reviewed `data.issue_report` section when requesting support.

### Upgrading

Back up Home Assistant, update MyStiebel in HACS and restart Home Assistant. Existing installations migrate automatically. Review the device clock before relying on scheduled programs.

### Verification and thanks

Tested on Home Assistant 2026.12.3 with 140 automated tests and five simulated integration checks. Live WWK checks covered Hot Water Plus, manual clock synchronization and diagnostics.

Thanks to Markus Schade (@asciiprod) for offline detection and write confirmation in #21, and to @SeoFood for the DeviceInfo compatibility fix in #23. Thanks also to everyone who shared device observations and reported issues.
