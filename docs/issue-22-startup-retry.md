# Automatic setup retries after a restart

[Issue #22](https://github.com/sanderkwantes/mystiebel/issues/22) describes a host restart where DNS was unavailable when Home Assistant tried to sign in to MyStiebel. Setup failed and required a manual reload.

Home Assistant now schedules another attempt when a temporary failure interrupts sign-in or the installation lookup. You can leave the entry in place while the network recovers. Home Assistant increases the delay between attempts, so the warning may remain visible for a while after connectivity returns.

![MyStiebel under Needs attention with the message “Failed setup, will retry: Cannot reach MyStiebel”](images/setup-retry.jpg)

## Which errors trigger a retry?

Connection failures (including DNS errors), timeouts, incomplete responses and HTTP 408, 429 and 5xx responses trigger a retry. Home Assistant treats HTTP 401 and 403 as authentication failures. If the warning persists, check DNS and internet connectivity on the Home Assistant host.

## Local verification

In an isolated Home Assistant instance, a simulated DNS failure during sign-in put the entry into `SETUP_RETRY`, as shown above. Once the simulated service became reachable, Home Assistant loaded the entry on a scheduled retry without a manual reload or restart. The test used a simulated installation and made no changes to a physical device.

Regression tests cover both sign-in and installation lookup, including access denials, unrelated errors and recovery after a DNS failure.
