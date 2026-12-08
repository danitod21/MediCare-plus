# MediCare+

A web-based medication organiser for older adults, people with memory difficulties and their caregivers.
It is a non-clinical aid: it never gives medical advice.

**Stack:** Django 5.2 · PostgreSQL · Bootstrap 5 (reboot + grid) · vanilla JS · Web Push (VAPID) · HTTPS

## Quick start (local, 2 minutes)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo          # optional: demo_patient / demo_caregiver, password Demo12345!
python manage.py runserver
```

Open http://127.0.0.1:8000. Without `DATABASE_URL` it uses SQLite so you can run it immediately.

## Use PostgreSQL

```bash
createdb medicare
export DATABASE_URL=postgres://USER:PASSWORD@localhost:5432/medicare
python manage.py migrate
```

## Run the tests

```bash
python manage.py test core      # 21 tests: stock maths, three dose states, caregiver read-only, pages
```

## Reminders and push notifications

Doses become *Due now* and then *Unconfirmed* by themselves when anyone opens the app. For push notifications
and refill alerts to go out while nobody has the app open, run the tick job **every minute**:

```bash
python manage.py tick               # cron: * * * * *   cd /path/to/medicare && .venv/bin/python manage.py tick
python manage.py tick --loop        # or keep one process running
```

Push setup (browsers only allow it on HTTPS or localhost):

```bash
python manage.py genvapid           # prints VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY
export VAPID_PUBLIC_KEY=... VAPID_PRIVATE_KEY=... VAPID_CLAIM_EMAIL=you@example.com
```

Then sign in on your deployment's stable HTTPS URL. Open **Notifications**, select
**Turn on notifications**, and then **Send a test**. On iPhone or iPad,
add the site to your Home Screen and open it from there first. Web Push
subscriptions are specific to the website origin, so repeat setup after
switching domains. The test checks device delivery independently of the
scheduler. Keep both VAPID keys from the same pair. After a key rotation,
turn notifications on again on each device.

### Scheduling reminders on Vercel

An always-on scheduler must call `/api/cron/tick/` every minute for timely
reminders. Set `CRON_SECRET` in the deployment and send
`Authorization: Bearer <CRON_SECRET>` with each request. The endpoint accepts
POST from an external scheduler and GET from Vercel Cron. Use the stable
Preview URL and a Preview-only secret for testing. If Vercel Deployment
Protection is enabled, the scheduler also needs authorized access to the
deployment.

Use a scheduler that supports the required frequency and authorization
header. Vercel Cron can call the endpoint when the project's plan supports
the frequency. No cron schedule is enabled by default. The endpoint reports
how many pushes the provider accepted, which can be zero when no
notifications are due. A successful test push alone does not verify that
the scheduled endpoint is being called.

## Deploy (HTTPS)

1. Copy `.env.example` and set `DJANGO_DEBUG=0`, a long `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`,
   `DJANGO_CSRF_ORIGINS=https://your.domain`, and `DATABASE_URL`.
2. `python manage.py migrate && python manage.py collectstatic --noinput`
3. `gunicorn medicare.wsgi` behind a TLS-terminating proxy that sends `X-Forwarded-Proto: https`
   (Render, Railway, Fly.io, nginx + Let's Encrypt, ...). With `DJANGO_DEBUG=0` the app redirects to HTTPS,
   sets secure cookies and HSTS.
4. Schedule `python manage.py tick` every minute.
5. Optional: enable gzip/brotli for HTML at the proxy (static files are already pre-compressed by WhiteNoise).

## Pages (12)

| # | Page | URL |
|---|------|-----|
| 1 | Landing / Sign in | `/` |
| 2 | Register (patient or caregiver) | `/register/` |
| 3 | Dashboard: today's doses, refill alerts | `/dashboard/` |
| 4 | Medicine list | `/medications/` |
| 5 | Add / edit medicine | `/medications/add/` |
| 6 | Reminders: times, missed-dose window, notifications | `/reminders/` |
| 7 | Dose history (Taken / Skipped / Unconfirmed) | `/history/` |
| 8 | Refill & stock | `/refills/` |
| 9 | BMI calculator (nothing stored) | `/bmi/` |
| 10 | Blood pressure log | `/bp/` |
| 11 | Caregiver access: grant / revoke, patient list | `/caregivers/` |
| 12 | Caregiver's read-only patient view | `/caregivers/view/<id>/` |

## How it works

- **Remaining stock** = quantity received − (doses marked *Taken* × units per dose). *Skipped* and *Unconfirmed* never reduce stock.
- **Days left** = remaining ÷ (units per dose × doses per day from the reminder times).
- **Refill alert** fires when remaining is at or below the threshold, set per medicine in days or in units.
- **Dose states:** a reminder time creates a dose that is *Due now*. Answer *Taken* or *Skipped*. If there is no answer within
  the grace window (default 30 min, adjustable on the Reminders page) it becomes *Unconfirmed*. You can still change any dose later.
- **Caregivers** have their own account type. The patient grants access by the caregiver's username and picks what is shared
  (medicines and doses, blood pressure). Every create/change/delete route is patient-only on the server, and the caregiver
  view only reads. Access can be removed at any time.

## Mobile, speed and contrast rules (as built)

- **Mobile-first:** single column on phones, Bootstrap grid for two columns from 768px, bottom navigation bar on phones that becomes a top bar on desktop, no horizontal scroll (checked at 375px on every page).
- **Touch and type:** body text 18px system sans-serif, every button, link, field and nav item at least 48px tall; nav labels and badges are 16px bold. Card layout; status badges always show icon + text, never colour alone.
- **Contrast:** teal `#0F6B6B` and dark text `#1A1A1A`; all text/background pairs measured at 5.8:1 or better (WCAG AA needs 4.5:1), input borders 4.4:1 (needs 3:1).
- **Fast loading:** one CSS file (68 KB, 10.8 KB gzipped; Bootstrap reboot + grid + components), one 2 KB deferred JS file, an SVG logo and no other images, system fonts, content-hashed static files cached for a year, no JS framework. Only the Reminders page runs notification code.

Rebuild the CSS after editing `assets/css/app.css`: `python build_static.py`.

## Project layout

```
medicare/          settings, urls, wsgi
core/              models, views, forms, services (dose logic, push), tests
core/management/   tick, genvapid, seed_demo
templates/         12 page templates + base, form and dose partials, sw.js
assets/css/        CSS sources (Bootstrap reboot/grid + app.css)
static/            built bundle.min.css, app.js, logo.svg
build_static.py    builds the single CSS bundle
```

## Limits to know about

- Unconfirmed marking for days when nobody opened the app and `tick` was not running only catches up for yesterday and today.
- Push needs a running `tick` job, HTTPS, and a browser that supports Web Push (iOS needs the site added to the Home Screen).
- BMI uses general adult ranges and is not stored; the BP log records numbers only and does not classify them.
- Not a medical device. It does not check drug interactions or doses.

## Patient monitor

Run `python manage.py migrate` after updating. The read-only monitor is at
`/monitor/`. Superusers can open it immediately. To give a doctor access,
open Users in Django admin, create or select their account, set the role
to Doctor, and grant the user permission **Can monitor all patient records**.
They can sign in through the normal app login. Staff status is unnecessary.
Granting this permission gives access across the patient directory.
Remove the permission (including any group grant) to withdraw access.

The monitor shows today's scheduled doses and their statuses, estimated refill
stock, and the latest blood pressure reading with its timestamp. Refresh the
page to load updated records. The date and time use the configured app timezone.

## Appointments and printable visit reports

Install requirements and run migrations when upgrading. Patients can record an
already-arranged visit under Appointments, save a preparation checklist and
questions, add notes after their visit, and prefill a same-clinic follow-up.
Editing or cancelling an entry updates the patient's own planner.
The existing Web Push setup, device subscription and scheduled tick command
are required for opted-in one-day reminders. In caregiver access settings
patients can share appointment times, clinics, doctors and locations.

Download the printable PDF from Appointments or from a patient card in
Patient monitor. The report includes upcoming visits, the next visit's saved
questions, current medication schedules, and seven calendar days of recorded
dose history and blood pressure readings through export time. Use the PDF
reader's Print action for a paper copy. Only the patient and accounts with the
patient-monitor permission can export the complete report.
