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

## Working faster

- **Search everything.** Press Ctrl+K (Cmd+K on a Mac) or "/" anywhere, or click Search. Type a name, address, owner, phone, or email. Arrow keys move, Enter opens the record.
- **Change many records at once.** Tick rows on any table (or tick the box in the header, then "Select all that match" to take everything the current search and filters find). The black bar that appears can change a field on all of them, delete them, or, on Properties, add them to a call list. A backup is saved automatically before a delete of more than 20 records.
- **Build a call list.** Filter Properties (for example a county and a minimum unit count), select the rows, and choose "Add to call list". Properties already on that list are skipped.
- **Work a call list.** On Call lists, pick a list and press "Start calling". Each entry shows the owner's phone number, the property facts, and earlier notes. Type what was said, set a follow-up date if you want one, and click how it went. That one click updates the entry, adds a dated line to its notes, writes the call to the Activity log, and moves to the next entry.

## Connect Claude or another AI assistant

The CRM has two doors for AI tools. Both work only on this computer and neither needs the internet.

### 1. The connector (best for Claude)

`mcp_server.py` is a small program that an AI app starts on its own. It speaks MCP, the standard way AI assistants plug into tools, and it reads and writes the same `data/crm.db` file. The CRM window does not need to be open.

The assistant can then answer things like "who owns the most units in Hamilton County", "what is overdue", "log a call with Dana and set a follow-up for Friday", or "add a note to 100 Sample St".

**Claude Desktop** (Mac or Windows): open Settings, then Developer, then "Edit Config", and add this to `claude_desktop_config.json`. Use the real path to this folder. Restart Claude Desktop afterwards.

```json
{
  "mcpServers": {
    "parlato-crm": {
      "command": "python3",
      "args": ["/full/path/to/crm/mcp_server.py"]
    }
  }
}
```

On Windows use `"command": "python"` and a path like `"C:\\Users\\you\\crm\\mcp_server.py"`.

**Claude Code** (terminal):

```
claude mcp add parlato-crm -- python3 /full/path/to/crm/mcp_server.py
```

Other assistants that support MCP (many do) take the same command and path.

What the assistant gets:

| Tool | What it does |
| --- | --- |
| `crm_overview` | Tables, fields, dropdown values, link types, record counts |
| `crm_find` | Search every table at once |
| `crm_list` | Filter, sort, and page through one table |
| `crm_get` | One record with its links and notes |
| `crm_today` | Tasks due, call follow-ups due, pipeline by stage, recent activity |
| `crm_sql` | Read-only SQL for counts and totals |
| `crm_create`, `crm_update` | Add or change a record |
| `crm_link` | Link or unlink two records |
| `crm_add_note` | Add a note to a record |
| `crm_log_call` | Record the result of a call list entry |

Safety:

- There is no delete tool. An assistant cannot remove records through the connector.
- To let an assistant look but change nothing, add `"--read-only"` after the path in `args`.
- Your records stay in the file on this computer. Whatever the assistant reads in order to answer you is sent to that assistant's provider as part of the conversation, the same as anything else you show it. Use `--read-only`, or do not connect it, if that is not acceptable for some data.
- Claude on the web (claude.ai in a browser) cannot reach a program on your computer. Use Claude Desktop or Claude Code.

### 2. The local web API (for scripts and anything else)

While the CRM is running, everything the screens do is available at `http://localhost:8765/api/`. Open `http://localhost:8765/api/help` for the full list. Examples:

```
curl "http://localhost:8765/api/find?q=meridian"
curl "http://localhost:8765/api/list/properties?f.county=Hamilton&min.units=50&sort=-units"
curl -X POST http://localhost:8765/api/record/tasks \
  -H "Content-Type: application/json" \
  -d '{"name": "Send valuation", "due_date": "2027-01-15", "status": "To Do"}'
```

The CRM does not need Claude or any AI to work. These are optional.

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
mcp_server.py      connector for Claude and other AI assistants
schema.py          tables, fields, dropdown options, links
import_monday.py   one-time copy from monday
static/            what the browser shows
tests/             automatic checks
data/              your database and backups (created on first start)
```
