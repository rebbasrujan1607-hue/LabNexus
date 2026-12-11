# LabNexus Monitoring Agent

The independent Python agent performs bounded, read-only checks on an explicitly authorized computer. It never repairs the computer, executes remotely supplied commands, scans a LAN, or reads user files. The server binds its random bearer token to one non-demo computer and stores only the SHA-256 digest.

## Local setup

For the existing local LabNexus installation on macOS, the project-root `./start-labnexus.sh` starts the backend, fixed-port frontend and already registered agent together. `./status-labnexus.sh` and `./stop-labnexus.sh` report status and stop only launcher-managed processes. The launcher does not register the computer or generate a replacement credential. See [the monitoring guide](../docs/MONITORING_AGENT_GUIDE.md) for the hidden credential prompt, ignored local credential file and log locations.

For an additional computer, the authorized operator uses **Monitoring → Add device** to register it and download its one-use setup ZIP. On that computer, extract the ZIP, review `README-INSTALL.txt`, then run `install-macos.command`, `Install-LabNexus.ps1`, or `install-linux.sh` for its operating system. The installer shows the read-only collection scope and requires explicit authorization. It offers separate choices to start now and to enable current-user login startup. Installed Start, Stop, Status, and Uninstall scripts are provided. The remote computer runs only the agent; it does not need a LabNexus backend, frontend, or operator credential.

Python 3.10 or later and package-index access are required. The ZIP is not self-contained and is not code-signed/notarized. Do not bypass OS security warnings or installation policy. The enrollment code expires after 30 minutes and can be exchanged once. Agent tokens are saved in a per-user private configuration; they are not printed to the UI. Delete the enrollment ZIP after installation. See [the monitoring guide](../docs/MONITORING_AGENT_GUIDE.md) before enabling trusted-network transport.

From the repository root:

```bash
cd lab-agent
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp config.example.json config.json
```

Edit `config.json` for the backend URL, authorized code and thresholds. `config.json` is ignored by Git. Plain HTTP is accepted only for localhost; use HTTPS for a remote backend. Keep the agent token out of that file where possible and set it in the process environment:

```bash
export LABNEXUS_AGENT_TOKEN='token-issued-by-local-registration-command'
```

Run locally without sending any data:

```bash
python agent.py --dry-run
```

Run the agent test suite from the repository root after installing the agent requirements:

```bash
lab-agent/.venv/bin/python -m pytest lab-agent/tests -q
```

After provisioning and configuring credentials, submit one report with `python agent.py --once`, or run periodic checks with `python agent.py`. The default interval is 60 seconds. The agent sends heartbeat then an append-only batch. It uses bounded timeouts and short backoff; it does not queue an unbounded offline history.

When the network or central server is unavailable, the long-running agent retries with bounded exponential backoff and resolves its configured HTTPS server name again on later requests. TLS verification and the enrolled device credential remain required. Temporary failure never triggers re-enrollment or plain-HTTP fallback. The Windows `Update-LabNexus-Server.ps1` helper changes only the HTTPS `server_url` for an already enrolled installation; it preserves the existing device token and CA file.

`LABNEXUS_SERVER_URL`, `LABNEXUS_COMPUTER_CODE`, `LABNEXUS_AGENT_TOKEN`, and `LABNEXUS_ACADEMIC_PYTHON` may override corresponding local config values. Use `academic_python_executable` to inspect the lab's academic Python environment instead of the agent's own environment. No raw audio, personal documents, browser history, credentials for software, or passwords are collected.

The network check tries only the configured `network_test_host` and port (default `1.1.1.1:53`). It is bounded and not a network scan. Configure a campus-approved endpoint if necessary. Database connection/query and program execution checks are explicitly unsupported because they require a controlled test fixture or credentials.

The backend and monitoring agent use separate Python environments. The backend's root `.venv` intentionally does not install `psutil`; install `lab-agent/requirements.txt` into `lab-agent/.venv` before running the agent or its tests.

## Platform support

CPU, memory, disk, process-version and package checks use psutil and fixed-argument subprocess calls. Windows has a read-only PowerShell MySQL service query; Linux uses `systemctl` only when available. macOS and other service managers return `unsupported` for MySQL service state by default. Do not infer that MySQL is absent from a missing `mysql` executable on PATH. See [the monitoring guide](../docs/MONITORING_AGENT_GUIDE.md) for actual verification status.
