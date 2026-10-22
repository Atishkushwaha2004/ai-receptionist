<img width="1535" height="705" alt="Screenshot 2026-10-22 064935" src="https://github.com/user-attachments/assets/c59fee2f-82ef-4262-bf14-22f0d576da9a" />
 <br><img width="1600" height="420" alt="banner" src="https://github.com/user-attachments/assets/7a0fc039-3633-436b-b149-a90fb294a64c" />


<img src=""C:\Users\HP\Downloads\banner.png"g" alt="AI Receptionist" width="100%">

<br>

[![Live Demo](https://img.shields.io/badge/%F0%9F%9A%80_Live_Demo-Open_chat-6366f1?style=for-the-badge)](https://ai-receptionist-mf0o.onrender.com/receptionist)
[![API Docs](https://img.shields.io/badge/API-Swagger_UI-009688?style=for-the-badge&logo=swagger&logoColor=white)](https://ai-receptionist-mf0o.onrender.com/docs)

![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon-4169E1?logo=postgresql&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-dev-003B57?logo=sqlite&logoColor=white)
![Twilio](https://img.shields.io/badge/Twilio-SMS-F22F46?logo=twilio&logoColor=white)
![Render](https://img.shields.io/badge/Deployed_on-Render-46E3B7?logo=render&logoColor=black)
![Tests](https://img.shields.io/badge/tests-passing-brightgreen)

### An AI front-desk that talks to your customers, books their appointments, and reminds them before they forget.

[**Live demo**](#-live-demo) · [**Screenshots**](#-screenshots) · [**How it works**](#-how-it-works) · [**Quick start**](#-quick-start) · [**API**](#-api-reference) · [**Deploy**](#-deploy-neon--render)

</div>

---

## ✨ Highlights

| | Feature | Details |
|---|---|---|
| 💬 | **Natural-language booking** | Customers just chat. The LLM collects name, phone, date, time and purpose, then books through tool calls. |
| 🗣️ | **English + Hinglish** | Reply language can be switched live from the chat header. |
| 🧠 | **Tool-calling agent** | Availability check, slot suggestions, book, look up, cancel, reschedule, all executed by real functions, never "hallucinated". |
| 📅 | **Admin suite** | Dashboard, calendar view and analytics (status split, donut chart) behind a login. |
| 🔔 | **Automatic reminders** | A background scheduler texts customers before their slot; the lead time is configurable from the admin panel. |
| ✅ | **Confirmation SMS** | When an admin confirms an appointment, the customer is notified in the background. |
| 🛡️ | **Built defensively** | No double bookings, ownership check by phone number, rate limiting, XSS-safe UI, input validation. |
| 🗄️ | **Two databases, one codebase** | SQLite for local development, PostgreSQL ([Neon](https://neon.tech)) in production, switched by one environment variable. |

---

## 🔴 Live demo

| What | Link |
|---|---|
| 💬 **Customer chat** | **https://ai-receptionist-mf0o.onrender.com/receptionist** |
| 📖 API docs (Swagger) | https://ai-receptionist-mf0o.onrender.com/docs |
| 🔐 Admin panel | `/admin` · `/calendar` · `/analytics` *(login required)* |

> ⏳ The demo runs on a free Render instance. If it has been idle, the **first load can take 30–60 seconds** while the server wakes up.
>
> 📱 SMS runs on a Twilio account. Trial accounts only deliver to verified numbers, so the demo may not text you.

---

## 📸 Screenshots

<!--
  HOW TO ADD YOUR OWN SCREENSHOTS
  1. Open the live app and take a screenshot of each page.
  2. Save them in  docs/screenshots/  with EXACTLY these names (they replace the placeholders):
       chat.png   admin.png   calendar.png   analytics.png
  3. Commit and push. That's it, this section updates itself.
  Want more? Add a new <td> below, or drop a GIF (docs/screenshots/demo.gif) and add  ![demo](docs/screenshots/demo.gif)
-->

<table>
  <tr>
    <td align="center" width="50%"> <img src="docs/screenshots/chat.png" alt="Customer chat">

   <sub><b>Customer chat</b>: book, check, reschedule, cancel</sub>
   </td><img width="1533" height="821" alt="Admin dashboard png" src="https://github.com/user-attachments/assets/98d8b8fa-cb10-464d-8b00-835a69ebc93a" />
![Uploading Admin dashboard.png.png…]()

   <td align="center" width="50%">
   <img src="docs/screenshots/admin.png![Uploading Admin dashboard.png.png…]()
" alt="Admin dashboard"><br>
      <sub><b>Admin dashboard</b>: manage and confirm appointments</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/screenshots/calendar.png" alt="Calendar view"><br>
      <sub><b>Calendar</b>: month view with status colours</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/screenshots/analytics.png" alt="Analytics"><br>
      <sub><b>Analytics</b>: pending / confirmed / cancelled / completed</sub>
    </td>
  </tr>
</table>

---

## 🧠 How it works

```mermaid
flowchart LR
    C([👤 Customer]) -->|chat| W[Web chat<br/>/receptionist]
    W -->|POST /chat| API{{FastAPI}}
    API <-->|tool calls| LLM[🧠 Groq LLM]
    API --> SVC[services.py<br/>booking rules]
    SVC --> DB[(PostgreSQL<br/>or SQLite)]
    API -->|SMS| TW[📱 Twilio]
    S([⏰ APScheduler]) -->|due reminders| TW
    S --> DB
    A([🔑 Admin]) -->|Basic auth| D[Dashboard · Calendar · Analytics]
    D --> API
```

**One conversation, end to end**

```text
👤  hi, I want to book an appointment
🤖  Sure! May I have your name?
👤  Sanjay
🤖  Thanks, Sanjay. What's your phone number?
👤  6205399455
🤖  Which date and time would you like? Open slots: 09:00, 10:00, 11:00, 12:00, 14:00 …
👤  tomorrow 10 AM
🤖  Great, 10:00 is free. What's the purpose of the visit?
👤  dental checkup
🤖  Booked! ✅ Appointment ID 49 · tomorrow at 10:00 · status: pending
    (a confirmation text is on its way)
```

Behind the scenes the model never touches the database. It can only call six tools, and every tool goes through the same validated service layer:

| Tool | Purpose |
|---|---|
| `check_availability` | Is this exact slot free? |
| `find_available_slots` | Free slots on a date (past times are hidden) |
| `save_appointment` | Create the booking |
| `get_appointment` | Look up by ID **+ phone number** |
| `cancel_appointment` | Cancel by ID **+ phone number** |
| `reschedule_appointment` | Move to a new free slot, reminder is re-armed |

---

## 🧰 Tech stack

| Layer | Tech |
|---|---|
| **API** | FastAPI, Pydantic v2, Uvicorn |
| **AI** | Groq API (OpenAI-compatible SDK), function/tool calling |
| **Database** | PostgreSQL on Neon (production) · SQLite (local), `psycopg 3` |
| **Jobs** | APScheduler (background reminder job) |
| **SMS** | Twilio |
| **Frontend** | Vanilla HTML / CSS / JS, no build step |
| **Hosting** | Render (web service) + Neon (database) |

---

## 🚀 Quick start

```bash
# 1. Get the code
git clone https://github.com/Atishkushwaha2004/ai-receptionist.git
cd ai-receptionist

# 2. Virtual environment
python -m venv venv
venv\Scripts\activate            # Windows (PowerShell: .\venv\Scripts\Activate.ps1)
# source venv/bin/activate       # macOS / Linux

# 3. Install
pip install -r requirements.txt

# 4. Configure
copy .env.example .env           # macOS / Linux: cp .env.example .env
#    then open .env and fill in your keys (see Configuration below)

# 5. Run
uvicorn backend.app.main:app --reload
```

Open **http://127.0.0.1:8000/receptionist** and say hi 👋

With no `DATABASE_URL` set, the app creates a local `appointments.db` (SQLite) automatically.

---

## ⚙️ Configuration

Create a `.env` file in the project root (never commit it, it is already in `.gitignore`). On Render, set the same names under **Environment**.

| Variable | Required | Description |
|---|:---:|---|
| `GROQ_API_KEY` | ✅ | Groq API key for the chat model |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | ✅ | Login for `/admin`, `/calendar`, `/analytics` |
| `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` / `TWILIO_PHONE_NUMBER` | ➖ | SMS. Without them the app still works; SMS is simply skipped |
| `DATABASE_URL` | ➖ | PostgreSQL connection string (Neon). Leave empty for local SQLite |
| `GROQ_MODEL` | ➖ | Override the chat model (default `openai/gpt-oss-20b`) |
| `TIMEZONE` | ➖ | Business time zone (default `Asia/Kolkata`) |
| `TIME_SLOTS` | ➖ | Bookable slots, e.g. `09:00,10:00,11:00,14:00` |
| `DEFAULT_COUNTRY_CODE` | ➖ | Used for 10-digit numbers (default `+91`) |
| `REMINDER_CHECK_MINUTES` | ➖ | How often to look for due reminders (default 1 on SQLite, 15 on PostgreSQL) |
| `CORS_ORIGINS` | ➖ | Comma-separated allowed origins (default `*`) |
| `CHAT_RATE_LIMIT` / `BOOKING_RATE_LIMIT` | ➖ | Requests per minute per IP (defaults 20 / 10) |
| `ENVIRONMENT` | ➖ | `development` or `production` |

On startup the server prints which `.env` file it loaded and warns about every missing key (names only, never values).

---

## 🔌 API reference

Interactive docs live at **`/docs`**.

**Public**

| Method | Path | Description |
|---|---|---|
| `GET` | `/receptionist` | Customer chat page |
| `POST` | `/chat` | Send a message to the AI receptionist |
| `POST` | `/appointments` | Create an appointment (validated, rate-limited) |
| `GET` | `/health` | Liveness check |

**Admin** *(HTTP Basic auth)*

| Method | Path | Description |
|---|---|---|
| `GET` | `/admin` · `/calendar` · `/analytics` | Admin pages |
| `GET` | `/admin/appointments` | All appointments sorted by slot |
| `GET` | `/admin/stats` | Counts per status |
| `PUT` | `/admin/appointments/{id}/status?status=confirmed` | Change status (confirming texts the customer) |
| `GET` `PUT` | `/admin/settings/reminder` | Read / set reminder lead time (hours) |
| `GET` `PUT` `DELETE` | `/appointments/{id}` | Read, edit, delete one appointment |

<details>
<summary><b>Example: create an appointment with curl</b></summary>

```bash
curl -X POST https://ai-receptionist-mf0o.onrender.com/appointments \
  -H "Content-Type: application/json" \
  -d '{"name":"Sanjay","phone":"6205399455","date":"2026-12-11","time":"10:00","purpose":"Dental checkup"}'
```

```json
{
  "message": "Appointment created successfully",
  "appointment_id": 49,
  "appointment": { "status": "pending", "date": "2026-12-11", "time": "10:00", "phone": "+916205399455" }
}
```
</details>

---

## 🗂️ Project structure

```text
ai-receptionist/
├── backend/app/
│   ├── main.py                  # FastAPI app: routes, admin auth, rate limiting
│   ├── ai.py                    # LLM loop + tool calling, retries, chat sessions
│   ├── services.py              # ALL booking rules (single source of truth)
│   ├── database.py              # SQLite / PostgreSQL layer, schema, migrations
│   ├── notifications.py         # Twilio SMS (+ trial-account fallback)
│   ├── reminders.py             # APScheduler job for due reminders
│   ├── utils.py                 # date/time/phone normalisation, slot validation
│   ├── config.py                # .env loading + startup diagnostics
│   ├── clean_db.py              # one-time cleanup of old data
│   ├── migrate_to_postgres.py   # copy a local SQLite DB into Neon
│   └── test_appointment.py      # unit tests
├── frontend/                    # index · admin · calendar · analytics (.html)
├── docs/                        # banner + screenshots
├── requirements.txt
└── .env.example
```

---

## 🛡️ Engineering notes

<details open>
<summary><b>Reliability</b></summary>

- **No double bookings, even under concurrency.** Rules are checked in the service layer *and* enforced by a partial unique index on `(date, time)` for non-cancelled rows.
- **One service layer.** The REST API and the AI tools call the same functions, so a rule can't be bypassed by a different entry point.
- **Graceful degradation.** A failed SMS never breaks a booking, and the assistant is told not to claim a message was sent.
- **LLM-proofing.** If the model emits an invalid tool call, the request is retried, then falls back to a plain reply that asks the customer for the missing detail. Tool loops are capped and a failed turn never leaves a half-finished tool call in the history.
- **Timezone-aware.** Reminders and "past slot" checks use the business time zone, not the server's.
</details>

<details open>
<summary><b>Security</b></summary>

- Admin routes use HTTP Basic auth with constant-time comparison and fail closed if credentials are not configured.
- Looking up, cancelling or rescheduling needs the **appointment ID and the phone number** used when booking.
- Per-IP rate limiting on `/chat` and `POST /appointments`.
- All user-controlled text is escaped in the admin UI, and the chat renders messages with `textContent`.
- Pydantic validates and normalises every field (E.164 phone numbers, `YYYY-MM-DD` dates, `HH:MM` times).
- Secrets live only in environment variables; `.env` and `*.db` are git-ignored.
</details>

<details>
<summary><b>Twilio trial accounts</b></summary>

Trial accounts may only send predefined templates to verified numbers. The app tries the real message first and, if Twilio answers with the trial restriction, switches to the template automatically and says so in the log. After you upgrade, restart the server and real messages flow with no code change.
</details>

---

## 🌐 Deploy (Neon + Render)

**1. Database: [Neon](https://neon.tech)**
Create a project and copy the **pooled** connection string (`…-pooler…?sslmode=require`).
Optional: copy existing local data into Neon:

```bash
python -m backend.app.migrate_to_postgres
```

**2. Code: GitHub.** Push the repo (`.env` and `*.db` are ignored).

**3. Hosting: [Render](https://render.com)** → *New +* → *Web Service* → pick the repo.

| Setting | Value |
|---|---|
| Build command | `pip install -r requirements.txt` |
| Start command | `uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT` |
| Environment | `DATABASE_URL`, `GROQ_API_KEY`, `TWILIO_*`, `ADMIN_*`, `ENVIRONMENT=production` |

> 💡 Render's **free** instances sleep after ~15 minutes without traffic, and background reminders only run while the server is awake. Keep it warm by pinging `/health` every 5–10 minutes with a free uptime monitor, or use a paid instance.
> 💡 Keep the database on Neon (not SQLite) on Render: local files don't survive restarts.

---

## 🧪 Tests & maintenance

```bash
# unit tests (use a temporary database, your real data is never touched)
python -m unittest backend.app.test_appointment -v

# preview, then apply, a one-time clean-up of old rows (formats + duplicate slots)
python -m backend.app.clean_db --dry-run
python -m backend.app.clean_db
```

---

## 🗺️ Roadmap

- [x] Chat booking, cancel and reschedule with tool calling
- [x] Admin dashboard, calendar and analytics
- [x] Reminders and confirmation SMS
- [x] PostgreSQL (Neon) + Render deployment
- [ ] Email notifications
- [ ] WhatsApp channel
- [ ] Edit appointments from the admin UI
- [ ] Google Calendar sync
- [ ] Voice receptionist (phone calls)

---

<div align="center">

Built with ☕ and curiosity by [@Atishkushwaha2004](https://github.com/Atishkushwaha2004)

**If this project helped you, please consider giving it a ⭐**

</div>
