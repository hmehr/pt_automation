# Airtable Schema — PT Tool

## Table: Clients

| Field         | Type        | Notes                                      |
|---------------|-------------|--------------------------------------------|
| client_id     | Auto ID     | Primary key                                |
| name          | Single line | Full name                                  |
| phone         | Phone       | WhatsApp / SMS number                      |
| joined_date   | Date        | When they started with this trainer        |
| status        | Single sel. | active / inactive (never hard delete)      |
| notes         | Long text   | General trainer notes                      |

## Table: Sessions

| Field         | Type        | Notes                                      |
|---------------|-------------|--------------------------------------------|
| session_id    | Auto ID     | Primary key                                |
| client_id     | Link        | → Clients                                  |
| date          | Date        | Session date                               |
| exercise      | Single line | Exercise name                              |
| weight_kg     | Number      | Weight in kilograms                        |
| sets          | Number      | Number of sets                             |
| reps          | Number      | Number of reps per set                     |
| notes         | Long text   | Session-level notes                        |

## Table: Notes

| Field         | Type        | Notes                                      |
|---------------|-------------|--------------------------------------------|
| note_id       | Auto ID     | Primary key                                |
| client_id     | Link        | → Clients                                  |
| created_at    | Date/time   | Timestamp                                  |
| note_text     | Long text   | Content                                    |

## Table: Bookings

| Field         | Type        | Notes                                      |
|---------------|-------------|--------------------------------------------|
| booking_id    | Auto ID     | Primary key                                |
| client_id     | Link        | → Clients                                  |
| datetime      | Date/time   | Scheduled session datetime                 |
| status        | Single sel. | scheduled / completed / no_show / cancelled|
| reminders_set | Checkbox    | Whether reminders have been scheduled      |

## Table: PendingActions

| Field         | Type        | Notes                                      |
|---------------|-------------|--------------------------------------------|
| session_id    | Single line | UUID for disambiguation session            |
| action        | Long text   | JSON-serialised pending action             |
| candidates    | Long text   | JSON-serialised candidate clients          |
| created_at    | Date/time   | For TTL/cleanup                            |
