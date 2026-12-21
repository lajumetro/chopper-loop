# Buck Monitor Web

Web clone of Buck Monitor 2.0 for the STM32F411 closed-loop buck converter with ESP32-C3 MQTT bridge.

## Deploy

This is a static site. Import the repository into Vercel and deploy with the default settings. No build command or environment variable is required.

## MQTT

Default broker:

```text
wss://o7d0fdd1.ala.asia-southeast1.emqxsl.com:8084/mqtt
```

Default username: `dashboard-buck01`

The site opens on a sign-in screen. The MQTT password is entered there at runtime and is not stored in this repository or in browser storage; the browser's own password manager may offer to save it. Wrong credentials are reported on the sign-in screen without reconnect loops. Sign out returns to the sign-in screen and clears the password.

Remote commands are intentionally limited to `ON`, `OFF`, `CLR`, `VSET`, `ILIM`, `SLEW`, `GET`, and `PING`. The STM32 remains the gatekeeper for validation, clamps, and protection.

## Simulation

Choose **Open simulation (no hardware)** on the sign-in screen to test the interface without hardware or broker credentials.
