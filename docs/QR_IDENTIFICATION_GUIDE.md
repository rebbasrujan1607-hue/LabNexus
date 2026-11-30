# QR Identification

## Generation and payload

`GET /api/computers/{computer_id}/qr-code` generates a PNG QR from the registered computer's internal database ID and returns its PC code, laboratory, destination URL, image data URL, and demo indicator. The destination follows the existing frontend route `/computers/{internal_id}`. The current endpoint is demo-scoped and cannot generate a QR for non-demo monitoring devices.

QR codes contain only the destination URL. They do not contain agent/operator tokens, passwords, diagnostics, or an authorization grant. Scanning does not bypass LabNexus access restrictions.

## Base URL

`APP_PUBLIC_BASE_URL` is validated as an absolute HTTP(S) URL without credentials, query, or fragment. Its default is `http://localhost:5173` for local frontend development. Docker Compose defaults it to `http://localhost:8080`.

A localhost QR works only on a device that can resolve that same localhost service. A phone scanning a QR code generated on a developer computer will try to open the phone's own localhost. The supplied Docker Compose configuration binds the frontend to host loopback for local evaluation, so cross-device opening is intentionally unavailable. Changing `APP_PUBLIC_BASE_URL` changes the QR payload only; it does not open a network listener. Do not expose the demo application to a network without appropriate authentication and access controls.

## Verification status

The project root virtual environment has `qrcode[pil]` installed. Actual PNG generation, payload URL matching the selected computer, rendering in the ComputersPage details popup, and popup scrolling were verified in the running browser. The verification test also checks the encoded URL supplied to the QR encoder and validates the returned PNG with Pillow.

The browser download link is wired to the generated PNG data URL and supplies a computer-specific `.png` filename. **Project-team manual result:** the team reports that PNG download and independent scanning passed and the decoded destination matched the UI. Codex did not independently inspect the downloaded artifact in this pass. A localhost address is not reachable from another device's own localhost; use a reachable configured base URL for cross-device scanning.

## Limitations

The Python `qrcode[pil]` dependency is declared in `backend/requirements.txt` and installed in the project root virtual environment. The endpoint returns a clear 503 if another runtime environment omits this dependency. The project team reports the Docker build/runtime passed manually. Docker is unavailable to Codex in its current environment, so Codex did not independently repeat that check.
