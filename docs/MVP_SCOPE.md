# Original MVP scope

This page records the scope of the historical MVP baseline. Current SCREEN AXIS behavior and tests are indexed in the [scenario map](README.md). Managed offline updates require a verified recovery point as part of the [update transaction](../kiosk/updates/README.md#transaction-and-migration-contract).

## Included

- Local server startup
- `/kiosk`
- `/kiosk/feed`
- `/tv`
- `/preview`
- `/admin`
- Event CRUD
- Tag management
- System title editing
- Icon editing
- Image upload
- Image compression with Pillow
- SQLite database
- `/api/version` auto-update support
- Random delay protection against simultaneous client refresh
- Interface translations
- Visual style based on the prototype
- EXE build

## Excluded

- Automatic event translation
- Separate event cards per language
- Complex user roles
- Cloud server
- Internet publishing
- Mobile app
- React frontend
- Mandatory WebSocket
- View statistics
- Backup system
- QR codes
- Weather
- Gallery
- News
- Schedule
- Ticker
