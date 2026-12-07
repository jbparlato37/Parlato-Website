# Parlato CRM

A CRM that runs on your own computer. It mirrors the structure of the monday.com workspace "Multifamily Brokerage" and keeps every record in one file that you own.

- No subscription, no account, no internet needed to use it.
- Needs only Python 3.9 or newer. Nothing else to install.
- Does not depend on Claude, monday, or any other service to keep working.
- Internal tool. It is separate from the public website and is never deployed with it.

## Start it

1. Install Python once if you do not have it: https://www.python.org/downloads/ (on Windows, tick "Add python.exe to PATH" in the installer).
2. Start the CRM:
   - Mac: double-click `Start CRM.command`
   - Windows: double-click `Start CRM.bat`
   - Any terminal: `python3 server.py`
3. Your browser opens http://localhost:8765. Leave the small terminal window open while you work. Close it, or press Ctrl+C, to stop.

The CRM only answers on this computer (127.0.0.1). Other machines on your network cannot reach it.

## What is in it

| Screen | Comes from this monday board | Notes |
| --- | --- | --- |
| Properties | Central & Southern Indiana, Northern Indiana and Michigan, Kentucky Multifamily | One table. The board becomes "Market", the board group becomes "List". |
| Contacts | Multifamily Contacts | Groups kept (Mailing List, Other Owners, Entities, and so on). |
| Dealflow | Dealflow | Groups become "Status". List price per unit is calculated. |
| Pipeline | Pipeline | Board view by stage with drag and drop, or table view. |
| Call lists | Property Call Lists | Each group is a call list. Status, priority, and follow-up date edit in place. |
| Follow-up tasks | Follow-Up Tasks | Sorted into Overdue, Today, This week, Upcoming, Done from the due date. |
| Activity log | Activity Log (and the Log a Touchpoint form) | "Log activity" and "Log call" buttons on records do the form's job. |

Links between boards work the same way: a property has owners and seller contacts, a deal has a building and a seller, a call entry has a property, tasks and activities point at buildings, contacts, and deals. Open any record to see and edit its links from either side.

The monday automations are rebuilt:

- Ticking "Follow-up needed" on an activity creates a follow-up task with the same links.
- A dealflow "Listed" date fills in "4 months out" and "6 months out".
- When one of those dates arrives, a "4-Month Check-In" or "6-Month Check-In" task appears. Sold deals are skipped.
- A task marked Done moves to the Done section.

Formulas are rebuilt: last sale $/door, last sale $/SF, list price/unit, and pipeline fee.

Not carried over: the Single Family Homes workspace, the Vibe test boards, the empty Quotes & Invoices board, subitem boards (all empty), and file attachments.

## Bring your data over from monday

Do this once the empty app looks right to you.

1. In monday: click your profile picture, then Developers, then "My access tokens". Copy the token.
2. In a terminal in this folder:

   ```
   python3 import_monday.py --dry-run
   ```

   Paste the token when asked (typing is hidden). The dry run reads everything and reports counts without writing anything.
3. If the counts look right:

   ```
   python3 import_monday.py
   ```

Expect roughly 10,500 properties, 3,500 contacts, 2,200 call list entries, and 160 dealflow records. It takes several minutes.

Good to know:

- The import only reads from monday. It changes nothing there.
- The token is used for that run only. It is never written to disk.
- It is safe to run again. Records already imported are left alone, so changes you made locally are kept. Use `--refresh` only if you want monday's values to overwrite local ones.
- Columns that have no matching field (the long list of extra text columns on the property boards) are kept on each record under "Other imported columns" and are included in CSV exports. Nothing is dropped.
- monday item updates (comments) come over as notes on the record.

## Your data and backups

- Everything is in `data/crm.db`, a standard SQLite file. Any SQLite tool can open it, now or in twenty years.
- A backup is saved to `data/backups/` the first time you start the CRM each day, before every import, and whenever you press "Back up now". The newest 30 are kept.
- To restore: stop the CRM, copy a backup over `data/crm.db`, start again.
- To move to another computer: copy this whole folder.
- "Export CSV" on any screen downloads that table with every field, for Excel or a mail merge.
- Keep a copy of the `data` folder somewhere else too (external drive or your Google Drive). The app does not do that for you.

`data/` is listed in `.gitignore`. Contact and deal data must never be committed to a git repository.

## Change it

- Add or rename a field, add a dropdown option, or add a new link type: edit `schema.py`, then restart. The database upgrades itself. New dropdown values can also be added from any dropdown with "Add new...".
- Pipeline fee rate: `PIPELINE_FEE_RATE` in `schema.py`. It is 0.2 because the monday formula was List Price x 0.2. Confirm that is what you want.
- Screens: `static/app.js` and `static/app.css`. Plain JavaScript and CSS, no build step.
- Server and automations: `server.py`.
- Check that everything still works after a change: `python3 -m unittest discover -s tests`

## Files

```
server.py          the app (web server, database, automations)
schema.py          tables, fields, dropdown options, links
import_monday.py   one-time copy from monday
static/            what the browser shows
tests/             automatic checks
data/              your database and backups (created on first start)
```
