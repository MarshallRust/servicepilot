# ServicePilot

A work order app for my handyman business. We get work orders from property management companies, and this puts everything in one place: the work orders, a calendar of what's scheduled, and invoices for when the job's done.

Everything is saved on the server now, not in the browser. People sign in, and each company using the app is its own organization (like a Jira site). There are two kinds of accounts:

- Service desk: creates work orders (by hand or from a PDF), assigns them to contractors, and manages the team
- Contractor: sees every work order in the organization, and can change the status of and bill the jobs they're assigned to

A job can have any number of contractors on it.

## Front end (`frontend/`)

Plain HTML/CSS/JS with no framework or build step. Start the server (see Running it below) and open http://localhost:8000. Opening `index.html` straight from the folder doesn't work anymore since everything comes from the server.

There's no inline JavaScript or inline styles anywhere, on purpose. The server sends a Content-Security-Policy that blocks them, so even if someone got HTML into a work order, it couldn't run anything. Buttons say what they do with `data-action="..."` and one click listener at the bottom of `app.js` runs it. `styles.css` is the work order stuff, `accounts.css` is sign in, Team, Account and assigning people.

Everything is in `app.js`, grouped below by what it's for.

### Talking to the server

- `api(method, url, body)` - every request goes through here. It sends the CSRF token with anything that isn't a GET and turns errors into a message that's safe to show. If the session ran out it goes back to the sign in screen
- `toast(msg, kind)` - the little message at the bottom
- `withBusy(btn, fn)` - disables a button while it saves so a double tap doesn't send it twice
- `escapeHtml(str)` - escapes anything that goes into innerHTML, quotes included, so a customer named `<script>` or `x" onmouseover="` can't break the page
- `safeStatus` / `safePriority` - status and priority end up in class names, so only ones I know about get through

### Signing in

- `showAuth(mode)` - the sign in, create organization, and accept invite screens
- `boot()` - on load, either opens an invite link or asks the server who's signed in
- `signedIn(data)` / `startApp()` / `refreshData()` - keeps the user, organization and CSRF token, then loads work orders, members and invoices
- `openInvite()` - invite links look like `/#invite=TOKEN`. The token is after the # so it never gets sent to the server in the URL, and it gets wiped from the address bar right away
- `signOut()` / `sessionEnded()` - back to the sign in screen

### Work order list

A work order looks like `{ id, num, company, customer, phone, address, description, priority, status, appointmentDate, source, created, assignees, seen }`. Status is one of `new`, `scheduled`, `progress`, or `done`. `assignees` is a list of contractor ids. `seen` is per person, so opening a job only clears the dot for you.

- `render()` - the main redraw. Pretty much every change ends by calling this
- `renderFilters()` / `filterTabs()` / `matchesFilter()` - the tabs. Contractors get "My jobs" first. The service desk gets "Unassigned"
- `filteredOrders()` - the orders for the current tab, sorted by priority (urgent, high, normal, low) and then by appointment date
- `renderList()` - draws the cards, with the initials of whoever's assigned and the company tag
- `nextTicketNum()` - what the next `WO-####` will probably be, for the panel title. The server picks the real one

### Swipe gestures

Swipe a card right to mark it done, swipe left to mark it unseen. It uses pointer events so it works with a mouse and on a phone. Swipes save right away and get put back if the server says no (a contractor swiping a job they're not on, for example).

### Select mode and bulk actions

Service desk only. `toggleSelectMode()`, `toggleSelect(id)`, `toggleSelectAll()`, `renderBulkBar()`, `bulkSetStatus(status)`.

### Work order panel

- `openPanel(id, prefillAppointment)` - with an id it opens that order. With no id it's a blank form with the PDF upload box. For a contractor everything's read only except the status, and only on their own jobs
- `renderAssigneePicker()` / `toggleAssignee(id)` - the "Assigned to" chips. Tap every contractor who should be on the job
- `saveTicket()` - the service desk saves everything. A contractor saves just the status
- `deleteTicket()` - confirms, then deletes

### Calendar

Day, week and month views (the buttons at the top), and it remembers which one you used last in that browser. Every view is built around one day, so switching views stays on the same day, and Today jumps back.

- Month: the grid, with that day's jobs listed underneath in time order. Tap a day to pick it, or its number to open it in day view
- Week and day: hours down the side (7 AM to 7 PM, wider if a job's earlier or later) and each job sitting at its time. Jobs with no time go in the "Any time" row at the top. Jobs at the same time sit side by side. A red line shows the time right now. On a phone the week scrolls sideways
- The service desk can tap an empty spot to make a new work order booked for that day and half hour

Appointments have a time now (`appointmentTime`, `HH:MM` on a 24 hour clock, or blank for any time that day). Every job is drawn an hour long since work orders don't have an end time. Jobs you're on get an amber edge.

### Invoices

- `invGenerate()` - sends what was typed in. The server works out every line amount and the total itself, so the browser can't fudge them
- The service desk sees every invoice. A contractor sees their own, and can only link one to a job they're on
- Copy for Sheets and Print / Save PDF work the same as before

### PDF upload

Works for any company's PDF now, not just Catalyst's. `uploadPdf(file)` sends it to the server, which reads it in the background and answers right away with a job id. `pollJob` checks on it every 1.5 seconds and the upload box says what's happening ("Reading...", "Waiting behind 1 other PDF for the AI reader"). You can close the panel and keep working. When it's done you get a "Finished reading X.pdf" pop-up with an Open it button. Then it fills in the form (Company and Work order # too) and shows the yellow "Double check" note, which says which reader did it: the Catalyst one, the keyword one, or the AI model. Nothing gets saved until you hit Save.

Whatever you fix before saving teaches the reader. The upload comes back with a `readId`, and Save sends it along with the work order, so the server knows what the reader filled in and what you kept (`backend/reads.py`). If a PDF couldn't be read and you type it in by hand, that counts too. The Work order # box is there so a wrong number can be fixed: blank on a new work order gets the next WO number, and blank on an existing one keeps its number.

### Team page (service desk only)

- Add someone with their name, email and role. That makes an invite link to text or email them. It works once and expires in 7 days
- Change someone's role, deactivate or reactivate them, or make a password reset link
- People get deactivated, not deleted, so their name stays on the jobs they did. Deactivating signs them out right away

### Account page

Your info, change password (signs you out everywhere else), and sign out. The service desk also gets "Bring over old work orders" for what was saved in the browser before accounts.

### Work orders from before accounts

They're still in the browser's localStorage, which is separate for every address (http://localhost:8000 and the Linux box don't share). If there's old data, the sign in page shows a "Download a copy" link, and the Account page can import that file. A service desk person signed in on the same browser just gets an "Import them" banner.

## Back end (`backend/`)

- `server.py` - puts it all together (FastAPI). The API, the PDF upload endpoints, error handling, and it serves `frontend/`
- `reads.py` - keeps every PDF read (the page text and what the reader filled in) and, once the work order's saved, what the person kept and fixed. Those become real test and training examples for the reader
- `jobs.py` - reads uploaded PDFs in the background, two at a time. Each person can have 5 waiting, 20 total. The AI model only takes one PDF at a time (it's the slow part and the box's CPU can only really run it once), so the others wait their turn and the browser says so
- `db.py` - the database tables. Postgres when `SP_DATABASE_URL` is set, which is how it runs for real. Without it, a SQLite file in `backend/data/` for tests and quick tries. Every query goes through SQLAlchemy, which is what keeps out SQL injection
- `migrations/` - Alembic. The server brings the database up to date on its own when it starts
- `envfile.py` - reads `backend/.env` on the Mac so the database URL doesn't need typing every time
- `tools/sqlite_to_postgres.py` - copies an old SQLite database into Postgres, once
- `tools/export_reads.py` - the reader's scorecard on real uploads, and the files for testing and training the next model (below)
- `security.py` - passwords, sessions, the CSRF check, rate limits, and the security headers
- `api/auth.py` - sign up (makes an organization), sign in and out, invites, change password
- `api/members.py` - the Team page
- `api/work_orders.py` - work orders, assigning, seen, bulk status
- `api/invoices.py` - invoices, and importing the old browser data
- `Main.py` - runs PDFs through the reader and prints what came out

### Reading PDFs (`backend/parsers/`)

`parse_work_order(path)` in `parsers/__init__.py` is what everything calls. It tries:

1. Catalyst's reader (`parsers/catalyst/`), if it's one of their PDFs. It's measured to their exact form so it's the most accurate for them. Same as before
2. The keyword reader (`parsers/general/keywords.py`). Finds labels like "Tenant:", "Unit #" or "DESCRIPTION OF REPAIR" and grabs the value next to or under each one. Works on any form that labels things. It's strict: it only counts if it finds an address, a description, and a name or phone, and every value has to look right
3. The AI model (`parsers/general/model.py`), for anything the keyword reader isn't sure about, like a plain email. It's a small model running in Ollama on the server, so nothing leaves the house. Every value it sends back has to actually be in the PDF, or it gets thrown out with a warning

Scans get straightened and OCR'd first (`parsers/ocr.py`), with table lines erased so Tesseract doesn't skip what's inside the boxes. `parsers/page.py` gets the words and their positions either way.

Model settings (environment variables, all optional):

- `SP_MODEL` - default `qwen3.5:0.8b`, which fits on the 8 GB box and takes about 3.5 seconds a PDF there. `servicepilot-reader` is our own trained version of it, see `backend/training/README.md`
- `SP_OLLAMA_URL` - default `http://127.0.0.1:11434`
- `SP_MODEL_TIMEOUT` - seconds, default 240

### Learning from fixes

Every PDF upload gets saved in `pdf_reads` with the page text, what the reader filled in, and which reader it was. When someone saves the work order, what they saved is the right answer, along with which fields they had to fix. A fix made later by the service desk updates it too. About 1 in 5 is marked as a test example and never trained on, so a new model always gets checked against real work orders it hasn't seen. The same PDF uploaded twice always lands on the same side.

The page text has tenant info in it, the same as the work order, so it stays in the database on the box, goes away when the work order is deleted, and reads nobody saved a work order from get deleted after two weeks. The PDF itself is never kept.

To see how each reader's doing on real uploads and get the examples out, on the box:

```
cd ~/servicepilot/backend
sudo sh -c 'set -a; . /etc/servicepilot.env; set +a; .venv/bin/python -m tools.export_reads'
```

It prints how often the Catalyst reader, the keyword reader and the AI model got each field right (nobody had to fix it), and writes `real_test.jsonl` and `real_train.jsonl` to `~/servicepilot-reads/`, readable only by you. Copy them to the Mac with `scp 'marshallrust@marshallrust:servicepilot-reads/*' backend/training/data/real/` (git ignores that folder), then `training.score --real data/real/real_test.jsonl` scores any model on them. Catalyst's PDFs are in the scorecard but not the files, since the model never reads those.

### Security

Going down the OWASP Top 10 (2025):

- Broken access control: every query is limited to the signed in person's organization. Another org's work order gives the same 404 as one that doesn't exist. Contractors get 403 on anything that isn't theirs to do
- Misconfiguration: security headers on everything (CSP, no framing, nosniff, no referrer), `/docs` off unless `SP_DEBUG=1`, API responses aren't cached
- Supply chain: everything comes from PyPI and Homebrew/apt. Run `pip-audit -r backend/requirements.txt` now and then
- Cryptographic failures: passwords are Argon2id. Session and invite tokens are 256-bit random, and only their SHA-256 hash is stored. Cookies are HttpOnly, SameSite=Strict, and Secure on HTTPS
- Injection: SQLAlchemy for every query. On the front end everything goes through `escapeHtml` or `textContent`, and the CSP blocks inline scripts as a backup
- Insecure design: rate limits on sign in, sign up, invite links and PDF uploads. Request size limits. You can't deactivate yourself or the owner
- Authentication: 12 character minimum, common passwords blocked, 5 wrong passwords locks the email for 15 minutes, the same message for a wrong email or a wrong password, sessions end after 3 days idle or 14 days total, a new session id on every sign in
- Integrity: request bodies reject fields they don't expect (so nobody can send `"role": "service_desk"`), and the server recalculates invoice totals
- Logging: sign ins, failures, lockouts, permission denials and member changes go to the server log (`journalctl -u servicepilot` on the Linux box). Never passwords or tenant info
- Exceptional conditions: unexpected errors are logged in full on the server, the browser only gets a plain message. Validation errors don't repeat back what was sent

### Running it

You need poppler and tesseract (`brew install poppler tesseract`, or `sudo apt install poppler-utils tesseract-ocr` on Linux) and `pip install -r backend/requirements.txt`. For the AI reader, install Ollama (https://ollama.com) and run `ollama pull qwen3.5:0.8b`. Without it, everything else still works and PDFs that need it say so.

Postgres runs in Docker, the same way on the Mac and the box (`deploy/compose.yaml`, Postgres 18, only reachable from the machine itself on port 5433). On the Mac, once:

```
cd deploy && (umask 077; openssl rand -hex 24 > db_password.txt) && docker compose up -d
echo "SP_DATABASE_URL=postgresql+psycopg://servicepilot:$(cat db_password.txt)@127.0.0.1:5433/servicepilot" > ../backend/.env
```

Both `db_password.txt` and `backend/.env` are gitignored.

From `backend/`:

- `python3.14 -m uvicorn server:app --reload` - starts the server. Open http://localhost:8000 and create your organization
- `python Main.py` - parse everything in `pdfs/`. `python Main.py tests/fixtures/*.pdf` does the fake ones
- `python -m pytest tests` - all the tests
- `python -m tests.try_model` - runs the fake work orders through the real model and shows how it did and how long it took
- `python -m training.score` - the bigger scorecard for the model, see `backend/training/README.md`

The tests:

- `tests/test_api.py` - sign in, permissions, and the security stuff. Two organizations that can't see each other, contractors that can't do service desk things, CSRF, lockouts, XSS and SQL injection staying plain text. Also the background PDF reading. Runs on SQLite, or on Postgres with `SP_TEST_DATABASE_URL` (the top of the file says how)
- `tests/test_migrations.py` - a fresh database and an old pre-Alembic one both end up the same
- `tests/test_training.py` - the model training tools: the weight merge math, the made-up data, the scorecard
- `tests/test_general.py` - the keyword reader on every fake work order, and the model fallback against a fake Ollama
- `tests/test_reads.py` - keeping reads: what gets saved, linking it to the work order, who can use a readId, fixes, deleting, and the export
- `tests/test_catalyst.py` - checks the OCR against the text version of the same Catalyst work order. Real work orders have tenant info so `backend/pdfs/` is gitignored, which means this one only runs on my machine
- `tests/make_fixtures.py` - makes the fake work orders in `tests/fixtures/`. Everything in them is made up, so they're committed

### The Linux box

`deploy/setup-box.sh` does the one-time setup: starts Postgres, writes the settings to `/etc/servicepilot.env` (only root can read it), installs the `servicepilot` service and a nightly backup, and runs one backup to prove it works.

```
cd ~/servicepilot && bash deploy/setup-box.sh /path/on/the/backup/drive/servicepilot qwen3.5:0.8b
```

Backups: `deploy/backup.sh` runs every night at 3:17 (`servicepilot-backup.timer`) and writes a `pg_dump` to the backup folder. It keeps 30 days, refuses to run if the backup drive isn't mounted, and complains if a dump comes out suspiciously small. To restore one:

```
docker exec -i servicepilot-db pg_restore -U servicepilot -d servicepilot --clean --if-exists < /path/to/servicepilot-2026-12-21-0317.dump
```

Updating the box: `cd ~/servicepilot && git pull && backend/.venv/bin/pip install -r backend/requirements.txt && sudo systemctl restart servicepilot`. The database updates itself on start.

### Still to do

- Sending invite links by email instead of copying them
- Pinning exact package versions (a lock file) so the Mac and the Linux box always install the same thing
- Reading more than page 1 of a PDF
- If Catalyst changes the layout of their form, the numbers at the top of `catalyst/scan.py` need re-measuring

## Where it's going

A separate view for dispatch and for techs, work orders coming in by email, text/email updates to tenants, and making it work offline as an installable app. I want to use it for my own business first and then see if other small companies want it.
