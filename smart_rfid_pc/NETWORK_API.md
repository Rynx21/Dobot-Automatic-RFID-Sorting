# Phase 3 Network API

This document defines communication between the PC application and Raspberry Pi controller.

## Authentication

Set the same value in matching configurations:

- Pi sends to PC: `CONTROLLER_API_TOKEN` on the Pi corresponds to `PC_INGEST_TOKEN` on the PC.
- PC sends to Pi: `RASPBERRY_PI_TOKEN` on the PC corresponds to `CONTROLLER_API_TOKEN` on the Pi.
- Optional Pi tag synchronization: set `PC_API_TOKEN` to the same value as `PC_INGEST_TOKEN`.

Requests use:

```text
Authorization: Bearer <token>
```

Do not expose these services to untrusted networks. For research demonstrations, use a trusted local network, firewall rules, and a dedicated Wi-Fi/VLAN segment.

## PC to Raspberry Pi

| Method | PC Route | Pi Route | Purpose |
|---|---|---|---|
| GET | `/api/status` | `/api/status` | Live controller status |
| POST | `/api/cycle/start` | `/api/cycle` | Start a cycle |
| POST | `/api/tags/sync` | `/api/tags` | Push PC RFID registry |
| GET | `/api/coordinates` | `/api/coordinates` | Read coordinate status |

## Raspberry Pi to PC

| Method | Pi Route | PC Route | Purpose |
|---|---|---|---|
| POST | `/api/events/sync` | `/api/events/physical` | Deliver queued sorting events |
| POST | `/api/tags/sync` | `/api/tags/export` | Pull PC RFID registry |

## Event Contract

```json
{
  "event_uuid": "uuid",
  "uid": "04A1B2C3",
  "category": "VIP",
  "destination": "RIGHT",
  "outcome": "success",
  "error_reason": null,
  "data_source": "physical",
  "cycle_time_ms": 1800,
  "started_at": "2026-12-07T00:00:00+00:00",
  "completed_at": "2026-12-07T00:00:02+00:00",
  "created_at": "2026-12-07T00:00:02+00:00"
}
```

## Delivery Guarantees

- The Raspberry Pi stores events locally before network delivery.
- `event_uuid` is the idempotency key.
- Re-delivery of the same event returns a duplicate response.
- The PC inserts the event only once.
- The queue marks an event delivered only after an HTTP success response.
- Network interruptions leave pending events on disk.
- Physical and simulation events remain distinctly labeled.
