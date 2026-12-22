# Local development

## Set up the test environment

Use Python 3.14 and uv. Run these commands from the repository root on macOS or Linux. Skip the first command if you already have a compatible virtual environment.

```sh
uv venv --python 3.14
uv pip install -r requirements-dev.txt
uv pip check
.venv/bin/pytest -q
```

The development requirements include the components that Home Assistant loads during startup. When upgrading Home Assistant, check their version pins and rerun the smoke test in a fresh environment.

## Run the simulated integration test

```sh
.venv/bin/python -m scripts.smoke_test
```

Keep port 18124 free. The script starts Home Assistant on `127.0.0.1:18124` with a temporary configuration, dummy credentials and simulated MyStiebel responses. It uses no existing Home Assistant configuration or physical devices. It stops the instance and removes the temporary directory on exit.

A successful run prints six `PASS` lines and exits with status zero. The test covers the following scenarios.

- Two WWK-I entries register 204 entities each, including disabled entities. The test checks manual clock sync, the default-off daily schedule, opt-in and cleanup on unload.
- Hot Water Plus accepts a planned deadline before activation and clears it when switched off.
- Legacy credentials move to Home Assistant storage. A legacy sensor keeps its entity ID across a reload.
- The LWZx80 registers 12 read-only entities by default. Simulated readings verify bypass state, fan level and requested mode. The device remains available without a clock register.
- Enabling ventilation control adds a mode selector. The test checks the outgoing command, independent fan speed, the device echo and disabling the control again.

Home Assistant may log a camera performance warning if the native `libturbojpeg` library is missing. These checks do not use camera snapshots.

## Start a persistent local instance

This optional setup is for manual testing. Only run the setup commands for a new configuration directory. Keep an existing configuration intact.

```sh
mkdir config && cp docs/configuration.example.yaml config/configuration.yaml && ln -s ../custom_components config/custom_components
.venv/bin/hass -c config
```

Open [local Home Assistant](http://127.0.0.1:18123/) and complete onboarding. This instance can connect to real devices if you sign in to MyStiebel. The `config/` directory is ignored by Git. Protect it and its backups as described in [credential storage](../README.md#credential-storage).

## Hardware verification

- For [issue #19](https://github.com/sanderkwantes/mystiebel/issues/19), compare the eight ventilation readings with the VRC-W 450 Premium app. The labels currently use English.
- For issue #24, see the [Hot Water Plus live test results](issue-24-hot-water-plus.md).
- For PR #21, check whether register 2391 changes regularly on a connected WWK-I. After ten minutes without a clock change, entities should become unavailable. Check recovery when the clock changes again.
