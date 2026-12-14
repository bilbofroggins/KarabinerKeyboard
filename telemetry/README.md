# Usage statistics Worker

Receives the app's anonymous usage statistics (`src/analytics.py`) at
https://karabinerkeyboard-telemetry.pjcfifa.workers.dev/ and stores them in
the D1 database `karabinerkeyboard-telemetry`. See DEVELOPMENT.md, "Usage
Statistics", for how it fits together and the `task telemetry:*` commands.

| File | What it is |
|---|---|
| `src/index.js` | The Worker: POST `/` stores one event; a daily cron deletes events older than 13 months |
| `src/event.js` | What an event may contain; anything else is rejected |
| `src/body.js` | Reads the request body, at most 1 KB |
| `migrations/` | The database schema, applied by `task telemetry:deploy` |
| `scripts/stats.js` | `task telemetry:stats` and `task telemetry:sql` |
| `test/` | `task telemetry:test` |

## API token

The tasks that reach Cloudflare read `CLOUDFLARE_API_TOKEN` from keyshroud.
To make a new token, open this link (it fills in the permissions: Workers
Scripts: Edit, D1: Edit, Account Settings: Read), choose the account under
Account Resources, and create it:

https://dash.cloudflare.com/profile/api-tokens?permissionGroupKeys=%5B%7B%22key%22%3A%22workers_scripts%22%2C%22type%22%3A%22edit%22%7D%2C%7B%22key%22%3A%22d1%22%2C%22type%22%3A%22edit%22%7D%2C%7B%22key%22%3A%22account_settings%22%2C%22type%22%3A%22read%22%7D%5D&accountId=%2A&zoneId=all&name=KarabinerKeyboard%20telemetry

Then store it (a dialog asks for it):

```bash
keyshroud add --env CLOUDFLARE_API_TOKEN --item "Cloudflare API token (KarabinerKeyboard telemetry)"
```
