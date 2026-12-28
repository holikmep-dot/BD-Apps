Pipeline Tracker (Python 3 + SQLite)
1) pip install openpyxl
2) python app.py  -> open http://localhost:8000
Default login: admin / admin123  (change it in Admin > Users)
Roles: admin (all), pic (only rows matching PIC name), viewer (read-only)
Charts use the bundled chart.js (works offline). Delete pipeline.db to re-import data.xlsx.

Public Display (TV): http://<server-ip>:8000/public-display  (no login needed)
Show/Hide project value: Admin > Public Display, or the button on the display page when signed in as admin.

UPDATING THE APP WITHOUT LOSING DATA:
- Your data lives in pipeline.db (same folder as app.py). Never delete it.
- To update: stop the app, replace app.py / index.html / public.html / chart.js only (or copy pipeline.db into the new folder), then start again.
- Missing tables/columns are added automatically; a backup copy is made in backups/ at every start.

If you replace pipeline.db while the app is running, it is repaired automatically on the next request (restart is still recommended).

OPTIONS: a lead is always counted ONCE using its most expensive offer. Link an option to its Master Lead via the field "Link to Master Lead ID" (LD-xxxx number).
INVOICE TRACKING: Pending / Paid / Hold lists are derived from Billing Status (set Paid -> moves to Paid list automatically).

BUSINESS DEVELOPMENT - WORKING LIST & TEAM ACTIVITY MONITORING
URL: http://<server-ip>:8000/busdev  (login required; sidebar > Public Display > Business Development)
Files: worklist.py (backend) + busdev.html (page). Data lives in pipeline.db (tables wl_*). Attachments are saved in the folder "attachments/" (back it up together with pipeline.db).
Default PICs: Rizal (BDM), Holik (Presales), Rama (Product Manager), Dannia (Admin Project), Fitri (Admin Post Sales). Add more in Business Development > PICs.
Login mapping: a user works in a PIC workspace when username or "PIC name" (Admin > Users) equals the PIC name, or via Business Development > PICs > linked login.
Roles: admin/manager = all PICs, pic = own working lists (owner or additional PIC), viewer = read-only. Delete = Admin only.
All deadline/follow-up calculations use Asia/Jakarta (UTC+7). Old Kanban cards are converted automatically to Working Lists (once); old bd_* tables are left untouched.

ACCOUNTS, ACCESS RULES & ONLINE STATUS
- Business Development > "PICs & Access": create a login account per PIC (Admin by default), reset passwords, and tick the Access Rules checklist per role (Admin always has full access).
- Default: PIC = own working lists only and cannot edit application configuration; Manager = all PICs; Viewer = read-only. Each user can change their own password with the key button.
- Online status: a PIC is "Online" if their account was active in the last 75 seconds (in-memory; resets when the app restarts).

LEAD PAGES: Pipeline Board + choose from existing data
- Lead Team Project / Lead Team Sales show a "Pipeline Board" (status columns, one card per unique lead; click a card to edit; Hide/Show button). Leads without a status appear in a "No status" column.
- "+ Add" lead: Source, PIC Sales, Category, End User, SPH Status and Option Group are combo boxes fed by data entered before (type a new value or pick an old one). Invoice form: project/customer/PIC likewise.
- "Add work to an existing lead": pick a lead -> customer, Source and PIC Sales are filled. Unticked = ADDITIONAL work (counted separately). Ticked = ALTERNATIVE offer (linked to the master lead; only the highest option is counted).

PHONES (Android / iPhone) + NOTIFICATIONS: see deploy/PANDUAN_DEPLOY_FUNNEL_DAN_HP.txt (HTTPS required: tailscale serve/funnel). Install: pip install openpyxl pywebpush

PERSONAL INSTALL LINKS (auto sign-in on Android / iPhone)
- Business Development > PICs & Access > "Install link" (needs the "Create / reset PIC login accounts" right, Admin by default). The link /i/<token> signs the phone in to THAT account, then guides the installation.
- The installed app keeps a device token in its start URL (iPhone home-screen apps do not share cookies with Safari). Sign out or "Revoke all devices" disconnects it. Tokens are stored hashed; the console log hides them.
- Public Display can require an access key (Admin > Public Display) - recommended when exposed through Tailscale Funnel.
- Full guide: deploy/PANDUAN_DEPLOY_FUNNEL_DAN_HP.txt
