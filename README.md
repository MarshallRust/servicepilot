# ServicePilot

A work order app for my handyman business. We get work orders from property management companies, and this puts everything in one place: the work orders, a calendar of what's scheduled, and invoices for when the job's done.

Right now the front end saves to the browser's localStorage. The back end is a small local server that runs the front end and reads work order PDFs, so you can upload a Catalyst PDF and it fills in the new work order for you.

## Front end (`frontend/`)

Plain HTML/CSS/JS with no framework or build step. Start the server (see Running it below) and open http://localhost:8000. Opening `index.html` straight from the folder still works for everything except PDF upload. There are three pages you switch between in the nav: Work Orders, Calendar, and Invoices.

Everything is in `app.js`, grouped below by what it's for.

### Data and storage

A work order looks like `{ id, num, customer, phone, address, description, priority, status, appointmentDate, seen, created }`. Status is one of `new`, `scheduled`, `progress`, or `done`.

- `load()` - reads work orders from localStorage. If there's nothing there it loads the sample data. It also fills in fields that older saved records didn't have (`seen`, `appointmentDate`, `created`) so old data still works after I changed the format.
- `seedData()` - three fake work orders so the app isn't empty the first time
- `save()` - writes work orders back to localStorage
- `cryptoId()` - random ID for a new record. Despite the name it isn't crypto, it's `Math.random` plus a timestamp.
- `nextTicketNum()` - finds the highest `WO-####` number and adds one
- `nextDays(days)` - date string N days from today, only used for the sample data

### Date helpers

- `pad2(n)`, `dateKey(d)`, `todayKey()`, `startOfMonth(d)` - build `YYYY-MM-DD` keys. Dates are compared as strings everywhere so I don't have to deal with timezones.
- `formatDate(str)` - `2026-09-23` -> `Sep 23`
- `formatCreated(ts)` - timestamp -> `Sep 23, 2026`

### Work order list

- `render()` - the main redraw. Updates the filters, the list, the bulk bar, the Select button, and the counts in the nav, plus the calendar or invoices if you're on those pages. Pretty much every change ends by calling this.
- `renderFilters()` - the tabs across the top (Active, New, Scheduled, In Progress, Done, All) with a count on each. Active means everything that isn't done.
- `setFilter(id)` - switches tabs
- `filteredOrders()` - the orders for the current tab, sorted by priority (urgent, high, normal, low) and then by appointment date. Orders with no date go last.
- `renderList()` - draws the cards. Each card is wrapped in a `.ticket-swipe` div with the Done and Unseen backgrounds behind it, which show when you swipe. Unseen orders get a dot next to the customer name.
- `statusLabel(id)` - `progress` -> `In Progress`
- `escapeHtml(str)` - escapes anything I put into innerHTML so a customer named `<script>` can't break the page
- `switchPage(page)` - shows one page and hides the other two

### Swipe gestures

Swipe a card right to mark it done, swipe left to mark it unseen (like marking an email unread). It uses pointer events so it works with a mouse and on a phone.

- The pointerdown listener on the list remembers which card you grabbed and where
- The pointermove listener moves the card with you, limited to 130px either way
- `applyDragVisual(state)` - moves the card and fades in the background behind it depending on the direction
- `endDrag()` - if you went past 84px it calls `markDone` or `markUnseen`. It also blocks the click that fires right after a swipe so you don't swipe a card and open it by accident.
- `resetDragVisual(state)` - animates the card back to where it was
- `markDone(id)` / `markUnseen(id)` - change the order, save, and redraw

### Select mode and bulk actions

- `toggleSelectMode()` - turns select mode on or off and clears the selection
- `toggleSelect(id)` - checks or unchecks one card
- `toggleSelectAll()` - selects everything in the current tab, or deselects if it's all already selected
- `renderBulkBar()` - the bar with the selected count and the "Mark as" status buttons
- `bulkSetStatus(status)` - sets every selected order to that status

### Work order panel

The slide-out form for creating or editing a work order.

- `openPanel(id, prefillAppointment)` - with an id it fills the form from that order, shows Delete and "Bill this job", and marks the order as seen. With no id it's a blank form with the next ticket number and the PDF upload box. `prefillAppointment` is used when you hit "+ Add for this day" on the calendar.
- `renderStatusRow(selected)` / `selectStatus(id)` / `getSelectedStatus()` - the status pills in the form
- `saveTicket()` - customer name is required. If you set an appointment date and leave the status as New, it bumps it to Scheduled automatically. Then it updates or creates the order.
- `deleteTicket()` - confirms, then deletes
- `closePanel()` - closes it and redraws

Keyboard: Esc closes whatever's open (or leaves select mode), and Cmd/Ctrl+N opens a new work order.

### Calendar

- `calPrevMonth()`, `calNextMonth()`, `calGoToday()` - move around
- `ordersByDate()` - groups orders by appointment date into `{ 'YYYY-MM-DD': [orders] }`
- `sortByPriority(list)` - sorts one day's orders by priority
- `renderCalendar()` - builds a 6-week grid (42 cells) that includes the end of last month and the start of next month so the weeks line up. Each day shows its top 2 orders by priority and "+N more" for the rest. Also marks today and the selected day.
- `renderAgenda()` - the list under the calendar for whatever day you clicked, with a button to add a work order on that day

One click listener on the calendar page handles everything: a chip or agenda card opens that order, the add button opens a new one, and a day cell selects that day.

### Invoices

An invoice has one labor line (description, hours, rate) and any number of item lines (parts or extra labor). It can be linked back to the work order it came from.

- `loadInvoices()` / `saveInvoices()` - localStorage, same as work orders
- `nextInvoiceNum()` - highest invoice number plus one, starting at 101
- `invFmtMoney(n)` - `$12.50`
- `invFmtDateDisplay(iso)` - `September 23, 2026`
- `openInvoicePanel(existingInvoiceId, fromWorkOrder)` - opens an existing invoice or starts a new one. A new invoice defaults to today with payment due in 30 days, 1 hour of labor at $25. If it came from a work order it fills in the customer and address.
- `closeInvoicePanel()` - closes it and clears which invoice and work order it was tied to
- `billThisJob()` - the "Bill this job" button on a work order. Closes that panel and opens a new invoice linked to it.
- `makeInvoiceItemRow(prefill)` - adds an item card (description, qty, cost each, and type: Part, Labor, or Billed to tenant). A small `recalc()` inside it updates the line total as you type.
- `invCollectItems()` - reads all the item cards into an array and skips any empty ones
- `invGenerate()` - labor description is required. Adds up labor plus items, saves the invoice (updating it if you're editing one), and shows the preview.
- `renderInvoiceReceipt(data)` - the invoice preview: bill to, job location, dates, the line items, and the total
- `updateInvLinkedTag()` - shows "Linked to work order WO-####"
- `renderInvoiceList()` - the invoices page, newest first
- Copy for Sheets button - copies the invoice as tab-separated text so it pastes straight into Google Sheets as rows and columns
- Print / Save PDF button - just `window.print()`, and the print CSS takes care of the layout
- `flashInvCopy()` - the "Copied" message

### PDF upload

The box at the top of a new work order. Click it or drag a PDF onto it.

- `pickPdf()` - opens the file picker
- `uploadPdf(file)` - sends the PDF to the server, fills in the form with what comes back, and shows the yellow "Double check" note with any warnings. Nothing gets saved until you hit Save.
- `resetUpload()` / `setUploadBox(state, title, subtitle)` - the box's normal, loading, done, and error looks
- `showUploadNote(notes)` - the "Double check" list. It also says if that work order number is already in the app, and reminds you to check spelling when it was a scan.
- `uploaded` - remembers the Catalyst number from the last PDF, so Save uses 20053 instead of the next WO-####

Catalyst work orders keep Catalyst's number. `nextTicketNum()` only counts my own `WO-` numbers, so uploading 20053 doesn't make the next hand-typed one WO-20054.

## Back end (`backend/`)

This takes a work order PDF and pulls the fields out of it so I don't have to type them in. Right now it only knows Catalyst's work order format.

- `server.py` - the local server (FastAPI). `POST /api/parse-work-order` takes a PDF, reads it, and sends back a work order to fill in the form with. It also serves `frontend/`, so the page and the API are at the same address and the browser doesn't block the upload. The PDF gets saved to a temp file while it's being read and deleted right after.
- `Main.py` - runs every PDF in `backend/pdfs/` through the parser and prints what came out
- `parsers/__init__.py` - `parse_work_order(path)`. This is what everything else should call. It only hands off to Catalyst for now, but it's where picking between companies will go once there's more than one.
- `parsers/catalyst/__init__.py` - checks whether the PDF has real text in it and sends it to the text path or the scan path
- `parsers/catalyst/text.py` - for the normal emailed PDFs. Every cell in Catalyst's report is a colored rectangle (grey for labels, white for values), so it reads the text in the white cell next to each grey one. No OCR.
- `parsers/catalyst/scan.py` - for scanned PDFs. Straightens the page, lines up a template of Catalyst's form against the black "Work Order Detail" bar, and OCRs each cell on its own. The row heights change depending on what's in them, so it finds the rows from where the labels and text are. The contacts table and Description box move around too, so it finds those on the page.
- `parsers/catalyst/mapper.py` - `to_work_order(result)` turns what the parser read into a ServicePilot work order. The customer is the Primary contact (then the first contact, then Request By, then the owner from the Portfolio line). The phone is that person's mobile, then home, then work. The address drops Catalyst's Portfolio and Building lines. Priority goes Low -> low, Med -> normal, High -> high, Emergency/Urgent -> urgent, and anything else is normal with a warning.
- `parsers/catalyst/common.py` - the stuff both paths need to agree on: the cell colors, the contacts column names, and how to split the one cell that holds both "Scheduled End Date" and "Key Code"

Both paths return the same thing:

```
{"source": "text" or "ocr", "fields": {label: value}, "contacts": [{column: value}],
 "ambiguous": [[label, label]], "warnings": [...]}
```

`ambiguous` lists labels that shared a cell, where the split was a guess. `warnings` is anything else worth checking, like a PDF with more than one page (only page 1 gets read) or a contacts table it couldn't make sense of.

### Running it

You need poppler and tesseract (`brew install poppler tesseract`) and `pip install -r backend/requirements.txt`. Then from `backend/`:

- `python3.14 -m uvicorn server:app --reload` - starts the server. Open http://localhost:8000 for the app, or http://localhost:8000/docs to try the upload without the front end. `--reload` restarts it every time I save a file. Ctrl+C stops it.
- `python Main.py` - parse everything in `pdfs/`. Each one prints the file name and which way it got read (straight from the text, or OCR)
- `python Main.py --ocr` - same thing but makes every PDF go through the OCR, even ones with text. Good for checking how the scan reader is doing
- `python -m pytest tests` - checks the OCR against the text version of the same work order. PDFs with text get run both ways and have to match. A real scan gets checked against the text PDF with the same W.O. #, so if I have both the email and a scan of a work order, putting both in `pdfs/` makes the scan part of the test. If Catalyst changes their form, this is what will catch it.

Real work orders have tenant info in them so `backend/pdfs/` is gitignored, which means the test only runs on my machine.

localStorage is tied to the address the page was opened from, so work orders saved while opening `index.html` as a file won't show up at http://localhost:8000 and the other way around.

### Still to do

- Move from localStorage to PostgreSQL, with the server saving work orders and invoices instead of the browser
- If Catalyst changes the layout of their form, the numbers at the top of `scan.py` need re-measuring

## Where it's going

The plan is FastAPI and PostgreSQL behind this instead of localStorage, a separate view for dispatch and for techs, work orders coming in by email, PDF upload, or typed in by hand, text/email updates to tenants, and making it work offline as an installable app. I want to use it for my own business first and then see if other small companies want it.
