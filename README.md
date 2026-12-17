# RedEye Digi Guard — Django website + admin panel

The public website (same design as the static site) with its content managed in
the Django admin. Every form on the site is saved to the database.

## What the admin manages

| Admin section | What it controls on the website |
|---|---|
| **Site settings** | Company name, phone, email, address, **price per camera per month** (all prices and plan totals), **Type A / Type B asset price** (fixed equipment cost in the Subscription form), page title/description |
| **Contact persons** | Extra emails in the Contact section (Director · Abhirup, HR, …) |
| **Sectors** | Cards in "Sectors we protect" — title, text, icon, photo, order, show/hide |
| **Brand films / videos** | "See RedEye DigiGuard in action" — streaming link (long videos in S3, see below), preview clip, running time, video file (or YouTube link) and poster |
| **Service rules** | "Service rules & customer responsibilities" |
| **Job openings** | Careers table — position, department, type (Full-Time, Full-Time / Contractual / Case-to-case contract, Part-Time, …), freshers/experienced, date, summary, **monthly salary, duty timing, shift, responsibilities, required qualities** (one per line; shown in the job details and sent to Google for Jobs), **job description PDF** |
| **Why join us — points** | Cards on the Careers page |
| **HR Section** (Super Admin + ERP HR logins; also in the ERP at `/erp/hr/`) | Employee records: personal & contact details, address (district → police station, PIN), post, PAN / voter / Aadhaar / passport numbers + documents, police verification (mandatory or within 1 month for CCTV Monitoring Executive), education document, photo, blood group, experience, skills. Creates the executive code shown in the Subscription form |
| **Distributor programme settings** | Distributor page: applications open/closed, commissions, target, dates, contact hours, English + Bengali brochure PDFs |
| **Districts (West Bengal) / Police stations** | Distributor form dropdowns: 23 districts → 540 police stations grouped by police unit. Add, rename, hide or move stations here. Loaded from `website/seed/wb_police_stations.json` (official West Bengal Police and Kolkata Police directories, Nov 2026) |
| **Distributor applications** | Applications with photo, CV, district, police station, PIN code; status New → Shortlisted → Meeting → Approved / Not moving forward |
| **Enquiries / Subscriptions / Job applications** | Everything visitors submit, with payment proofs and CVs |

### Demo logins — every user type (LOCAL TEST DATABASE ONLY)

> These logins exist **only in `db.sqlite3` on the developer's computer** (made with
> `scratchpad/demo_data.py`). They are **not** on the live website and must never be created there.
> On production, HR / the Super Admin create real logins; each person sets their own password at first login.

Open **http://127.0.0.1:8000/erp/login/** (`python manage.py runserver`). Password for every demo staff login:
**`Demo-Pass-2026`**.

| User type (role) | Name | Mobile number (login) | Employee code | Sees / does |
|---|---|---|---|---|
| Super Admin | admin | username **`admin`** (your own local password) | — | Everything; Roles; Admin panel |
| HR | Demo HR | 7894561230 | REDG-HR-DEMO-104 | Staff logins, Vendors, hiring alerts, **HR Section** (`/erp/hr/`: employee records + documents), **Salary sheets** (prepare + approve) |
| Manager | Demo Manager | 9100000002 | REDG-MGR-DEMO-105 | Clients (start, stock or **vendor proposal**, fitter, onboard), **Stock by Type A / B kit**, work orders, all visits, sales, charts |
| Accounts | Demo Accounts | 9100000006 | REDG-ACC-DEMO-109 | New clients with full Subscription form + payment files; approve / reject; **vendor payments**; **pay approved salary sheets**; turnover charts |
| Technical Head | Demo Tech Head | 9100000007 | REDG-TECH-DEMO-110 | Client details; upload installation photos; **approve vendor proposals** (technical) |
| System Administrator | Demo System Admin | 9100000011 | REDG-SYS-DEMO-114 | Client details (notified when a job starts); **approve vendor proposals** (system) |
| CCTV Observer | Demo Observer One | 9100000009 | REDG-OBS-DEMO-112 | Own cameras (max 20), new-customer notices |
| CCTV Observer | Demo Observer Two | 9100000010 | REDG-OBS-DEMO-113 | (second observer, for the 20-camera rule) |
| CCTV Technician / Fitter | Demo Fitter | 9100000008 | REDG-FIT-DEMO-111 | Own installation jobs |
| Field Marketing Executive | Demo Field Exec | 9100000003 | REDG-FME-DEMO-106 | New visit (photo, GPS, time), my visits, my sales |
| Field Marketing Executive | Rohan Sen | 9100000004 | REDG-FME-ROHAN-107 | (more demo sales data) |
| Field Marketing Executive | Puja Das | 9100000005 | REDG-FME-PUJA-108 | (more demo sales data) |

HR works on employee records in the ERP's own **HR Section** (`/erp/hr/`): add / edit records, upload and view the 7 documents, police-verification due dates, search, filters and CSV export (Aadhaar masked). It uses the same form checks as the admin panel. The HR demo login can still open **/admin/** (HR Section only) with the same mobile number and password.

### West Bengal map (dashboards of the Super Admin and the Manager, admin home page)
`{% wb_map %}` (`erp/templatetags/erp_map.py`, rules in `erp/geo.py`) shows where the employees, distributors, clients
and vendors are from: districts shaded by number, one dot per village / town, names on a click, search and a table.
A vendor's place is typed on the vendor's page (*Where the firm is from*). A white dot = only the PIN code or the
district is known. Records without a West Bengal address are listed under the map. The map files are made by
`docs/build_wb_map.py` (geoBoundaries ODbL, OpenStreetMap ODbL, GeoNames CC BY; keep the credit line).

### Client workflow & notifications (ERP)
1. Website **Subscription form** (with the Field Marketing code) → **Accounts**: "New client" + every form field and both payment files.
2. Accounts approves → **Manager**: "Payment granted" (and the executive). Reject → executive, with the reason.
3. Manager **sends to System Admin + Technical Head** → both notified.
4. Manager checks **stock** against the Type A / Type B **kit recipe**: in stock → reserve + assign a **CCTV Fitter**;
   otherwise → **vendor proposal** (below): the vendor supplies and installs only after both approvals and the work order.
5. **Technical Head uploads the installation photos** → Manager: "check the details and onboard".
6. Manager **onboards** → cameras go automatically to a **CCTV Observer** (max 20 each, a client's cameras kept
   together, >20 split) → observer notified. No space → waiting + urgent alert; a new observer picks it up automatically.
7. When the **last observer reaches 10 cameras → HR: "Hire a CCTV Observer"**.
Every step is recorded in the client's timeline; a step cannot run twice. Bell icon = notifications.

### Stock by kit (`/erp/stock/`, Manager)
The Subscription form sells **Type A** (wired IP: IP Camera, NVR, Hard disk, Switch / SMPS, Speaker, Wire) or
**Type B** (Wi-Fi: Wi-Fi Camera, Memory card, Wire). Each type has a **kit recipe** (N per camera, per site, or
"1 for every 8 cameras"; editable on the page and in the admin). The page shows **how many complete client sets**
the store can build for a camera count (starts at the usual count in the forms), which item limits it, and what
to buy for one more set; plus what the clients waiting for material need. Stock changes only through
**Update stock** (received with bill no. / returned / damaged / physical count) or when stock is used for a
client — every change is in the **stock history** (who, when, why, CSV).

### Vendor proposals (`/erp/proposals/`, and on each client page)
1. **Manager** picks a vendor — those whose areas match the client's PIN / police station / town come first —
   checks the kit's material list, types **this vendor's prices** (starts from the last price agreed with that
   vendor; prices can be different for every vendor and every proposal), installation / transport, GST, dates,
   and sends. The vendor gets an email from info@redeyedigiguard.com with the **bill PDF** (letterhead) and a link.
   The vendor sees only the area, not the client's address or phone.
2. On the link the vendor **accepts**, **declines**, or **sends their own prices**. Own prices → Manager accepts
   them (bill re-issued as Rev. 2, first offer kept for comparison) or closes it and asks another vendor.
3. **Technical Head** and **System Admin** each approve (or refuse with a reason), seeing the first offer next to
   the agreed prices.
4. Manager sends the **work order** (email + PDF with the client's address and phone) → client job goes to
   installation by the vendor → **Accounts** is asked to pay.
5. **Accounts** records the payment (amount, date, mode, UTR, optional proof) → vendor gets a payment advice email,
   Manager is told. Every email is kept (sent / saved / failed).

### Salary sheets (`/erp/salary/`)
**HR** prepares the month's sheet (every active staff login and HR record), sets monthly salary, days paid,
allowance and deductions (the salary starts from last month or the offer letter), then **approves** it →
Accounts is told. **Field Marketing incentive: ₹500 per client whose payment Accounts approved in that month**,
counted from the Subscription form / client data by the executive's code — field visits never count, unchecked or
rejected payments don't count; the clients counted are listed on the sheet, and each executive sees "My incentive"
on the dashboard. **Accounts** sees only approved sheets and marks them paid (date, mode, bank reference) → HR and
each employee are told. CSV download. Approved sheets are locked (HR can reopen until paid).

All of these are also in **/admin/** for the Super Admin: Kit parts, Stock movements (add one to change the stock),
Vendor proposals & payments (with emails and PDFs), Salary sheets (lines editable while draft; approve action).

### Attendance (`/erp/attendance/`)
Every staff member checks in and out (server time + phone GPS). Duty: **CCTV Observer 10:30 PM – 6:30 AM**, everyone
else **10:00 AM – 6:00 PM** (Super Admin changes hours, late-after minutes and the allowed work places per role under
Attendance → Times & locations). Check-in opens 1 hour before duty and must be on time (late after the grace
minutes; HR is told); check-out opens when the duty ends (HR can set an earlier one) — hours worked = check-out − check-in. A forgotten check-out is closed
automatically at the end of duty (12 hours later) and HR / the Super Admin can enter or correct the time in the
attendance table. **Without a check-in (and after check-out) staff can view their pages but not change
anything** (no saving, sending, approving or uploading). HR and the Super Admin see the day table (with map links) and month totals (hours worked), with CSV.

### Automatic alerts (`python manage.py erp_alerts`, every 5 minutes)
Sent once each, from the server timer (cron, set up by `deploy/server-setup.sh`) and also from normal web traffic:
hourly check due (10 min into the hour) and missed hours (observer + managers); clients with fewer than 3 messages
(reminder to the observer at 4:30 AM, summary to the managers after 6:30 AM); staff not checked in (to the person and
a list to HR); check-out reminder 30 min after duty; forgotten check-outs closed at the end of duty (HR told).
Switch off with `ERP_AUTO_ALERTS=0`.

### CCTV Observer night shift (`/erp/shift/`)
Every hour 10:30 PM – 6:30 AM: a photo of the observer + a photo of the cameras on screen + a remark ("All okay").
Server time only; one check per hour; on time = first 15 minutes, later = late, none = missed; old gallery photos
refused; "not okay" alerts the Manager. **Leave & duty cover** (`/erp/cover/`): one form for leave (whole nights) or a
short time; the cover (another / standby observer) does the checks and watches those cameras. The Manager, System
Admin, Technical Head and Super Admin see the night report and the covers.

### Client portal (`/client/`)
Clients log in with their Subscription form mobile number and the first password (`ERP_DEFAULT_PASSWORD` in `.env`), set their own
password once, and see their plan, Type A / B, cameras, status, the CCTV Observer watching them, and the night
messages. Observers send "All okay, we are watching" to each client **at least 3 times a night** (one per hour).
Forgot the password? "Forgot your password?" on the login page emails a one-time reset link (3 days) to the
Subscription form's email (`CLIENT_EMAIL_RESET=0` switches it off).

### Live stream (`/erp/live/`, Manager · System Admin · Super Admin)
One live picture from the control room to **every client** (one to many), free: the open-source **MediaMTX**
streaming server runs next to the site (no fees; only internet traffic counts — CloudFront has 1 TB/month free).
- **Start live** (needs a check-in), the browser sends the camera picture; any of the three can **Stop live for
  everyone** (always possible, also before check-in). It **stops by itself at 6:30 AM**. "Broadcast from this
  computer" takes over from another computer; the page reconnects by itself and keeps the screen on.
- Clients with a live subscription see a red **Watch live** button on their portal **10:30 PM – 6:30 AM** (the CCTV
  Observer hours) — one click and they watch, about 5 seconds behind, on phone or computer. Each device gets its own
  pass; it stops working when the page stops reporting in, at 6:30 AM, when the stream is stopped or the login is
  blocked (a copied link is useless).
- Point the camera at the **control room**, not at the monitors: every client sees the same picture.
- Alerts: "Live stream: started / stopped …", and "no picture since …" when the broadcasting computer goes off.
- Admin panel: *Live stream sessions* (with viewers, "Stop the stream now") and *Live stream viewers*.
- **On your computer:** run `..\mediamtx\start-live-server.bat` (MediaMTX v1.21.4, outside the project) next to
  `python manage.py runserver`. To try it in the daytime: `set LIVE_ANY_TIME=1` before `runserver` (testing only).
- **Settings file:** `python manage.py live_config --out <file>` (writes the address + secret MediaMTX uses to ask
  the site who may send / watch: `/live/auth/`). Settings: `LIVE_ENABLED`, `LIVE_WEBRTC_URL`, `LIVE_HLS_URL`,
  `LIVE_API_URL`, `LIVE_AUTH_SECRET` (defaults derive from the secret key).
- **On the server** `deploy/server-setup.sh` installs MediaMTX (service `redeye-live`, checked against its published
  checksum), writes its settings with `live_config`, and nginx serves it at `/live-hls/` (watch) and `/live-rtc/`
  (send) through CloudFront (`deploy/nginx-redeye-live.conf`). The viewing pass travels in the address
  (`?pass=…`), because CloudFront does not pass the `Authorization` header on GET requests. Needs: port 8189 UDP + TCP
  open, `127.0.0.1` in `DJANGO_ALLOWED_HOSTS` (for `/live/auth/`), and `LIVE_*` in `.env`.

### Logins & passwords (`/erp/logins/`, Super Admin)
Staff and clients set their own password once (first password: `ERP_DEFAULT_PASSWORD` in `.env`); after that only the Super Admin can
reset it. The Super Admin can also edit details, **block a login** (signed out at once, data kept) and
**deactivate / activate** accounts. Same actions in the admin panel.

### Observer assignments (`/erp/observers/`)
Which CCTV Observer watches which client, with every camera name (`<client> – Cam 01`, numbered across the
whole client, so a split client reads Cam 01–20 with one observer and Cam 21–30 with the next), load out of 20,
free places, and clients waiting for an observer. Super Admin, Manager, System Admin, Technical Head see all;
an observer sees only their own ("My cameras").

### Who sees what (tested in `erp/tests_workflow.py`)
Each role sees only its own work — e.g. HR never sees payments, turnover or sales; Accounts never sees staff,
vendors or observers; Technical Head / System Admin see clients only from the moment the Manager sends the job.
The Super Admin sees and can do everything.

### Dashboard charts (live data, refresh every 2 minutes)
Yearly turnover (financial year April–March), sales closed per month, monthly turnover, new clients (30 days),
visited vs payment completed per month (with conversion %), field visits per day vs team target, demand by
shop type, client pipeline, top executives this month, observer load (hire at 10, full at 20). Each role sees
only the charts for its own work; every chart has hover details and a "Show as table" view.

### ERP staff portal (`erp/`, address `/erp/`)
* **Login:** website footer → *Staff login* (`/erp/login/`). Staff log in with their **mobile number**; the first
  password is `ERP_DEFAULT_PASSWORD` (set in `.env`, never in the code) and must be changed at the first login. 5 wrong
  passwords lock that number for 15 minutes. The Super Admin can also log in there with the admin username.
* **Roles** (`/erp/roles/`, Super Admin only): HR, MGR, ACC, TECH, SYS, OBS, FIT, FME are created automatically;
  the Super Admin can create more and tick what each can do (company dashboard, manage staff, submit visits,
  see all visits). A role switched off loses its access at once.
* **Staff logins** (`/erp/staff/`): HR creates logins for roles marked "HR can create logins" (e.g. Field Marketing),
  never HR or Manager logins; the Super Admin can create any. Code: `REDG-<ROLE>-<FIRST NAME>-<number>`
  (numbers shared with HR employee codes, never reused). Reset password / deactivate on the login's page.
  Field Marketing codes appear automatically in the website's Subscription form.
* **Field visits** (Field Marketing, target `ERP_DAILY_VISIT_TARGET` = 6 a day): camera photo (shrunk to 1600 px,
  private), owner name, shop / property type, GPS location + address (OpenStreetMap), remarks; the date & time is
  the server's and cannot be edited; a double tap never saves twice. Managers and the Super Admin see every visit
  (filters, CSV download); an executive sees only their own. Super Admin also sees them in the admin (read-only).
* **HR Section** (`/erp/hr/`, HR + Super Admin) has three tabs: **Employees** (records + 7 documents),
  **Job openings** (the website's Careers table: add / edit / hide, JD PDF, application counts) and
  **Job applications** (from the Careers form: status New → In progress → Done / Rejected, internal notes, CV,
  *Create HR record* pre-fills the employee form and marks the application Done). HR gets a bell alert for every
  new application.
* **Vendors** (`/erp/vendors/`, HR + Super Admin): firm, contact, what they supply, and **Areas served** (at least
  one required): districts (zone), **police stations** (picked from the stations of the ticked districts, with
  search), **towns**, **localities** and **PIN codes** (tag boxes — type and press Enter; PINs must be valid West
  Bengal 6-digit codes). When the Manager requests a vendor for a client, vendors whose police station, town,
  locality or PIN code match the client's address are listed first.
* **Dashboard** (HR + Super Admin) also shows Active vendors, Job openings on website and Job applications (with
  the number of new ones).
* **Recruitment** (on each job application, HR + Super Admin), from info@redeyedigiguard.com:
  1. *Interview email* — date, time, offline (address + Google Maps link) or online (meeting link), documents to
     bring, note. Can be rescheduled (sends a "rescheduled" email).
  2. *Offer letter* — HR fills position, salary, joining date, place, hours, probation, accept-by date (pre-filled
     from the job opening and settings), can **Preview PDF**, then sends. The PDF is made on the company letterhead
     (`erp/letters/letterhead.jpg`) with the applicant's name, salary in figures and words, reference
     `RDG/HR/OL/<year>/<no>` and the e-signature. The email has an **Accept / decline** link
     (`/offer/<secret>/`, no login; expires on the accept-by date). HR gets a bell alert with the answer; HR can
     also mark it accepted / declined after a phone call.
  3. *Joining letter* — after acceptance, same details + reporting date, time, address and documents; PDF
     `RDG/HR/JL/<year>/<no>`. Then *Create HR record* fills the employee form from the application.
  4. *Changing an accepted offer* (Super Admin only) — “Change the accepted offer” on the job application or
     “Change the offer” on the HR record: salary, joining date, place of work and the rest. The offer stays
     accepted, the employee is emailed a revised letter (and the joining letter again, if it was sent), the old
     letters are kept, and the new salary is used from the next salary sheet prepared.
  When a candidate accepts an offer, a pop-up appears for HR and the Super Admin on any ERP or admin page.
  Every email is kept (HR Section → *Letters & email*, and in the admin under *Emails sent*).
* **Letters & email settings** (`/erp/hr/letters/`): signatory name and designation, **e-signature image**,
  company address, interview address, documents lists, default probation / offer validity / reporting time.
* **Email set-up (server `.env`)** — until this is done, emails are only *saved* (`private_media/sent-emails/`)
  and the ERP says "Email not set up":
  `EMAIL_HOST=<mail server of info@redeyedigiguard.com>`, `EMAIL_PORT=465` (SSL) or `587` (TLS),
  `EMAIL_HOST_USER=info@redeyedigiguard.com`, `EMAIL_HOST_PASSWORD=<mailbox password>`; optional
  `DEFAULT_FROM_EMAIL="RedEye Digi Guard <info@redeyedigiguard.com>"`. PDFs need `reportlab` (in requirements.txt).
* **Admin panel parity:** everything in the ERP is also in `/admin/` for the Super Admin — Roles, Staff logins,
  Field visits, Field executive sales, Vendors (add / edit, with areas), Stock items (edit quantities in the list),
  Client jobs (read-only, with timeline, installation photos and observer assignments; steps are done in the
  staff portal), Observer assignments, Notifications, and the HR Section (Employees, Job openings, Job applications).
* Tests: `python manage.py test erp website`.

### Executive codes
Add an employee (first name, last name, mobile, email) and the code is created
automatically: `REDG-EMP-<FIRST NAME>-101`, then `-102`, `-103`, …
(first name in capitals, letters/digits only, e.g. `REDG-EMP-ABHIRUP-101`).

* Active employees appear at once in **Request a Quote → Subscription form → RedEye executive code**.
* Untick **Show in subscription form** when someone leaves — the code stays reserved.
* Numbers are never reused, even after deleting an employee. A code never changes after it is created.
* Only the code is shown on the website — mobile numbers and emails stay private.

### Search engines (SEO) — `website/seo.py`
* **Google title / description** of the home page: Admin › Site settings › Search engines
  (about 60 / 150 characters; mention CCTV monitoring and Kolkata).
* **Real addresses** for the sections, each with its own title, description, preview image and canonical URL:
  `/` · `/careers/` · `/careers/<job-name>/` · `/distributor/`. Visitors are shown the usual `/#careers`, `/#distributor`.
  The nav and footer link to these addresses, so Google can follow them.
* **Structured data (JSON-LD):** LocalBusiness (name, logo, address, phone, hours, area served), WebSite (site name in
  Google), BreadcrumbList, and **JobPosting** on every job page (Google for Jobs). A hidden/closed job's page returns 404.
* **`/robots.txt`** (blocks /admin/, /api/, private files) and **`/sitemap.xml`** (home, Careers, Distributor, open jobs).
* **Logo in Google results:** `/favicon.ico` + `website/static/website/icons/` (red-eye icon for small sizes,
  three-phone mark for 192/512 app icons, apple-touch-icon).
* Only `www.redeyedigiguard.com` is indexed: any other host name (origin.…, the IP) and the admin / API answer with
  `X-Robots-Tag: noindex` (`website/middleware.py`, setting `DJANGO_CANONICAL_HOST`).
* Speed: the logos and video poster are now image files (`website/static/website/img/`) instead of being embedded
  in app.js and the page (page HTML ~150 KB → ~5 KB, app.js 382 KB → 213 KB).

### Sharing jobs (WhatsApp / social media)
Every job has a **Share** button (in the Careers table and in the job details); the Careers page has one too.
Visitors can share on WhatsApp, Facebook, LinkedIn, X, Telegram, email, the phone's own share menu, or copy the link.

* Job link: `https://www.redeyedigiguard.com/careers/<job-name>/` (e.g. `/careers/cctv-technician-cctv-fitter/`),
  Careers page link: `/careers/`. The job name comes from the position title — renaming a position changes its link
  (old links then open the Careers list).
* These pages carry the preview (Open Graph / Twitter tags): logo image, job title, type, department and summary.
  A person who clicks the link lands on `/#careers` with that job's details open. Closed (hidden) jobs open the Careers list (HTTP 404 for search engines).
* Preview images: `website/static/website/share/site-card.jpg` (home page) and `careers-card.jpg` (jobs), 1200×630.
  WhatsApp and Facebook cache previews; to refresh one after a change use
  [Facebook Sharing Debugger](https://developers.facebook.com/tools/debug/) → Scrape Again.

### Asset cost payment
The Subscription form has two separate, required payments:
1. **Subscription payment** — the monitoring plan (rate × months × cameras).
2. **Asset cost payment** — the equipment, a fixed price for the chosen asset type
   (Admin › Site settings › Pricing). It has its own payment type, date, transaction no., UTR and proof.

In Admin › Subscriptions each entry shows the subscription amount, asset cost, the total and both
payment proofs (private, staff only). Set the two asset prices before going live — while a price is 0
the form shows "Asset cost: confirmed by our team".

### Long videos — S3 + CloudFront streaming (HLS)
Long films are not uploaded through the admin (limit 200 MB, and visitors would download the whole file).
They are converted to HLS (1080p / 720p / 480p, 6-second pieces) and stored in a private S3 bucket
under `video/<name>/`. CloudFront serves them at `https://www.redeyedigiguard.com/video/...` (a `/video/*`
behaviour with origin access control; the bucket is not public). The player loads hls.js only when someone presses play; iPhones play HLS natively.
Each visitor gets the quality their screen and connection can handle.

New video — use a **new folder name** each time (files are cached for a year):
```bash
# 1. convert (ffmpeg): 3 qualities + a 10-second silent preview + a poster
ffmpeg -i film.mp4 -filter_complex "[0:v]split=3[a][b][c];[a]scale=-2:1080[a1];[b]scale=-2:720[b1];[c]scale=-2:480[c1]" \
  -map "[a1]" -map "[b1]" -map "[c1]" -map 0:a -map 0:a -map 0:a -c:v libx264 -preset medium -profile:v high \
  -pix_fmt yuv420p -g 48 -keyint_min 48 -sc_threshold 0 \
  -b:v:0 4500k -maxrate:v:0 4950k -bufsize:v:0 9000k -b:v:1 2500k -maxrate:v:1 2750k -bufsize:v:1 5000k \
  -b:v:2 1100k -maxrate:v:2 1200k -bufsize:v:2 2200k -c:a aac -b:a 128k -ac 2 \
  -f hls -hls_time 6 -hls_playlist_type vod -hls_flags independent_segments -hls_segment_filename "%v/seg_%03d.ts" \
  -master_pl_name master.m3u8 -var_stream_map "v:0,a:0,name:1080p v:1,a:1,name:720p v:2,a:2,name:480p" "%v/index.m3u8"
ffmpeg -t 10 -i film.mp4 -an -vf scale=-2:720 -c:v libx264 -crf 26 -movflags +faststart preview.mp4
# (-g 48 = 2 seconds at 24 fps; use 2 × the film's frame rate)
# 2. upload with the right types (S3 guesses .ts wrongly)
CC="public, max-age=31536000, immutable"; DST=s3://<your-video-bucket>/video/<name>
aws s3 sync . $DST --exclude "*" --include "*.ts"   --content-type video/mp2t --cache-control "$CC"
aws s3 sync . $DST --exclude "*" --include "*.m3u8" --content-type application/vnd.apple.mpegurl --cache-control "$CC"
aws s3 sync . $DST --exclude "*" --include "*.mp4"  --content-type video/mp4 --cache-control "$CC"
```
3. Admin › Brand films / videos: **Streaming link** `/video/<name>/master.m3u8`, **Preview clip link**
   `/video/<name>/preview.mp4`, **Running time** (e.g. 2:48), and a poster image.

The same files can also be kept on the server, in `media/films/<name>/` (links `/media/films/<name>/master.m3u8`),
as for `jewellery-shop-v1` and `college-v1`. Tick **Opens by itself on the home page** on one film.

Current film: `/video/brand-film-v7/` (from Red_Eye_Digi_Guard_V7.mp4, 2:48; also `brand-film-720p.mp4`, a 32 MB
single-file copy, and `poster.jpg`).

### Files
* **Public media** (`media/`): sector photos, films, job PDFs — uploaded in the admin, visible on the site.
* **Private media** (`private_media/`): CVs and payment proofs — **never public**. In the admin, open a
  submission and use **Open / Download**; the link only works for logged-in staff.
* Visitor uploads are limited to 5 MB and checked by content: payment proof = JPG/PNG/WEBP/PDF, CV = PDF/DOC/DOCX.

## Run on your computer (Windows)

```powershell
cd redeye-digiguard-website
pip install -r requirements.txt        # Django 4.2, Pillow, WhiteNoise, reportlab
copy .env.example .env                 # then set DJANGO_DEBUG=1 and your own ERP_DEFAULT_PASSWORD
python manage.py migrate               # create the database (also the ERP roles, kits, working hours)
python manage.py seed_site             # load the current website content (only fills empty sections)
python manage.py createsuperuser       # your admin login (the Super Admin of the ERP too)
python manage.py runserver
```

* Website: http://127.0.0.1:8000/ · Admin: http://127.0.0.1:8000/admin/
* Staff portal (ERP): http://127.0.0.1:8000/erp/ · Client portal: http://127.0.0.1:8000/client/
* Live stream on your computer: run MediaMTX next to the site (see *Live stream* above).

Run all the tests with `python manage.py test` (website + ERP).

## Databases
* **Your computer:** SQLite (`db.sqlite3`) — the default, nothing to install. `requirements.txt` is enough.
* **Production server:** MySQL 8. Selected by `DJANGO_DB_ENGINE=mysql` plus `DJANGO_DB_NAME/USER/PASSWORD/HOST/PORT`
  in the server's `.env` (see `.env.example`); needs `requirements-production.txt` (adds `mysqlclient`).
* `deploy/mysql-migrate.sh` is the one-time script that moved the server from SQLite to MySQL and verified
  every record. Nightly backups (`deploy/backup-db.sh`) use `mysqldump` → `/srv/redeye/backups/db-YYYY-MM-DD.sql.gz` (14 days).

## How the live site runs
```
visitor ──HTTPS──> CloudFront (www.redeyedigiguard.com)
                     ├─ /static/*, /media/*  → cached at the edge
                     └─ everything else      → not cached (pages, forms, /admin, /erp, /client, /live-hls)
                                   │ HTTPS
                                   ▼
                   origin server (Ubuntu, nginx + Let's Encrypt) → gunicorn → Django → MySQL
                                                                 → MediaMTX (live stream)
```
* `deploy/cloudfront-viewer-request.js` redirects `redeyedigiguard.com` → `www` and passes the visitor's domain
  to Django (`X-Forwarded-Host`).
* **Update the code** on the server: build a bundle of the project (without `.env`, `db.sqlite3`, `media/`,
  `private_media/`), take the script out of it (`tar -xzf bundle.tgz deploy/server-setup.sh`, so the new version
  runs and not the older copy on the server) and run `sudo bash deploy/server-setup.sh bundle.tgz -`. It replaces the code only and keeps
  the server's database, media, private files and `.env`; it applies the migrations, collects the static files,
  sets up the live stream (MediaMTX) and the timers (nightly database backup, ERP alerts every 5 minutes).
  **Back up the database first.** The site keeps answering during an update: the new code is loaded without
  closing the port, and gunicorn, nginx and the live stream are restarted only when their own settings changed.
* After a code update that changes images in `media/` under the same file name, run a CloudFront invalidation
  for `/media/*` (CSS/JS are versioned automatically with `?v=`).
* The server's own details (addresses, IDs, keys) are kept privately — not in this repository.

* **The bank's test website** (HDFC UAT, for their security audit) is a separate copy on the same server:
  `sudo bash deploy/uat-setup.sh bundle.tgz uat.redeyedigiguard.com uat.env` (`uat.env`: the HDFC **test** keys, first
  time only; updates need just the first two). It has its own Linux user, folder, database and `.env`, email is off, and
  it refuses any mode but `uat`. Never copy live client data there, and never set `uat` on the live site.
* **HDFC payments**: a payment counts as paid only after HDFC's order status API confirms the order number and amount
  and the bank's transaction number is new. With `HDFC_SG_RESPONSE_KEY` set, the signature of the browser's return is
  checked too. The 5-minute timer settles payments whose client never came back from the bank's page.

## Put it live on a new server
1. Ubuntu 24.04 server; copy the project bundle and a `.env` made from `.env.example` (`DJANGO_DEBUG=0`, a new
   `DJANGO_SECRET_KEY`, your domains, the MySQL settings, `ERP_DEFAULT_PASSWORD`, the email settings).
2. `sudo bash deploy/server-setup.sh bundle.tgz .env` — installs Python, nginx, MySQL client, the app, gunicorn,
   MediaMTX and the timers.
3. `python manage.py seed_site` and `python manage.py createsuperuser`; HTTPS with `certbot --nginx`.
4. Live stream: open port **8189 (UDP + TCP)** for the broadcasting browser; set `LIVE_PUBLIC_HOST` (the server's
   public IP) and `LIVE_ORIGIN` (`https://www.…`) in `.env`.
5. **Never** let nginx serve `private_media/`. Back up the database, `media/` and `private_media/` regularly —
   together they are all the data.

## Changing the website design
* Page template: `website/templates/website/index.html`
* Styles: `website/static/website/css/site.css`
* Website code (React, no build step): `website/static/website/js/app.js`
  Content lists (sectors, jobs, …) come from `SITE` (JSON from `website/views.py → build_site_data`).
* Option lists shared by the forms and the server checks are in `website/catalog.py`
  and must match the same lists in `app.js`.





