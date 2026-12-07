"""Data model for the Parlato CRM.

Everything the app knows about its tables lives here: the server builds the
database from it, the browser builds its screens from it, and the monday
importer maps columns onto it. To add a field, add one F(...) line and
restart the server. The database is upgraded automatically.

Field types: text, long, num, money, pct, date, select, bool, phone, email.
"""


def F(key, label, type="text", **kw):
    return dict(key=key, label=label, type=type, **kw)


# Option lists start from the labels used on the monday boards. They are
# suggestions, not limits: any value typed in a select field is kept and
# offered again next time.
PROPERTY_CLASS = [
    "401", "402", "403", "405", "419", "499", "599", "4 to 19",
    "4 to 19 Family Apartments", "PSC401", "PSC402", "PSC403", "Apartments",
    "Family", "Family Apartments", "BTR SF", "Condo Portfolio",
    "Duplex Portfolio", "Home Portfolio", "MHC", "LIHTC", "Extended Stay",
    "Motel", "Charitable", "Government Owned", "Under Construction", "Retail",
    "Other",
]
PROPERTY_TYPE = [
    "MR", "LIHTC", "Senior", "Student", "RD", "Section 8", "HAP",
    "Trailer Park", "Government Owned", "Charity Owned", "STR", "SFH",
    "Proposed", "Construction",
]
PROPERTY_SOURCE = [
    "Assessor", "Myself", "Visual Inspection", "Online Listing",
    "Other Broker", "PRC + Boone 4+", "Boone 4+ only (no PRC)",
]
MARKETS = [
    "Central & Southern Indiana", "Northern Indiana & Michigan", "Kentucky",
]
CONTACT_TYPE = [
    "Owner", "Client", "Buyer", "Company", "Company Representative",
    "Company Representative- Secondary", "Partnership", "Trust", "REIT",
    "Family", "Manager", "Outside Partner", "Broker", "Other Broker",
    "Owner-Competing Broker", "Owner-Unsuscribed", "Attorney", "Lender",
    "Appraiser", "Wholesaler", "Non Profit", "College", "Government Agency",
    "County Assesor", "Weak Link", "Dinosaur", "Others",
]
CONTACT_GROUPS = [
    "Contacts on Mailing List", "Other Owners", "Non-Mailer Contacts",
    "Entities", "Non-Owner Contacts",
]
DEALFLOW_GROUPS = [
    "Hot Leads", "On Market Indiana", "On Market Kentucky",
    "On Market in Other States", "Under Contract", "Sold On Market",
    "Sold Off Market", "Expired Listings", "Unclear Market Status",
]
DEALFLOW_SOURCE = [
    "LoopNet", "Drive By", "WOM", "Zillow", "Broker Portal",
]
LISTING_FIRMS = [
    "Off Market", "FSBO", "CBRE", "Colliers Wetzel", "Colliers Johnston",
    "Walker & Dunlop", "Woodward", "XMark", "Matthews", "IPO", "SVN",
    "Ellsbury", "NAI", "GREA", "Marcus", "VWRea", "Kuroiwa Group", "TKC",
    "Other Commecial Broker", "Residential Broker",
]
PIPELINE_STAGES = [
    "Information Gathered", "Proposals", "Listings", "Pocket Listed",
    "Under Contract", "Closed", "Expired",
]
PIPELINE_STATUS = [
    "Proposal", "Active Listing", "Off-Market", "Under Contract",
    "Expired Listing", "Other Broker Listing",
]
CALL_STATUS = [
    "To Call", "Called", "Left Voicemail", "Connected", "Follow Up",
    "Not Interested",
]
PRIORITY = ["High", "Medium", "Low"]
TASK_STATUS = ["To Do", "In Progress", "Done"]
TASK_SOURCE = [
    "Manual", "Activity Follow-Up", "4-Month Listing Check",
    "6-Month Listing Check",
]
ACTIVITY_TYPE = ["Call", "Email", "Mailer", "Meeting", "Text"]
ACTIVITY_OUTCOME = [
    "Interested", "Not Interested", "No Answer", "Call Back", "Sent Info",
]
DUP_CHECK = ["Unchecked", "Possible dup", "Confirmed unique"]

# Share of list price shown as Fee on the pipeline. Copied from the monday
# formula ({List Price} * 0.2). Change it here if that was a placeholder.
PIPELINE_FEE_RATE = 0.2


ENTITIES = {
    "properties": dict(
        label="Properties", singular="Property", group_label="List",
        fields=[
            F("name", "Name"),
            F("market", "Market", "select", options=MARKETS, filter=True),
            F("grp", "List", "select", options=[], filter=True),
            F("units", "Units", "num"),
            F("class", "Class", "select", options=PROPERTY_CLASS, filter=True),
            F("type", "Type", "select", options=PROPERTY_TYPE, filter=True),
            F("property_name", "Property name"),
            F("property_address", "Property address"),
            F("city", "City"),
            F("county", "County", filter=True),
            F("state", "State"),
            F("zip", "Zip"),
            F("parcel_id", "Parcel ID"),
            F("year_built", "Year built"),
            F("rsf", "RSF", "num"),
            F("last_sale_date", "Last sale date", "date"),
            F("last_sale_price", "Last sale price", "money"),
            F("recorded_buyer", "Recorded buyer"),
            F("recorded_seller", "Recorded seller"),
            F("seller", "Seller"),
            F("owner_name_1", "Property owner 1"),
            F("owner_name_2", "Property owner 2"),
            F("owner_address_1", "Owner address 1"),
            F("owner_address_2", "Owner address 2"),
            F("owner_city", "Owner city"),
            F("owner_state", "Owner state"),
            F("owner_zip", "Owner zip"),
            F("av_2024", "2024 assessed value", "money"),
            F("av_2025", "2025 assessed value", "money"),
            F("av_2026", "2026 assessed value", "money"),
            F("source", "Source", "select", options=PROPERTY_SOURCE),
            F("dup_check", "Dup check", "select", options=DUP_CHECK),
            F("notes", "Notes", "long"),
        ],
        computed=[
            dict(key="per_door", label="Last sale $/door", type="money"),
            dict(key="per_sf", label="Last sale $/SF", type="money"),
        ],
        columns=["name", "grp", "units", "class", "type", "@owner",
                 "property_address", "city", "county", "last_sale_date",
                 "last_sale_price", "per_door"],
        sort="name",
    ),
    "contacts": dict(
        label="Contacts", singular="Contact", group_label="Group",
        fields=[
            F("name", "Name"),
            F("grp", "Group", "select", options=CONTACT_GROUPS, filter=True),
            F("type", "Type of contact", "select", options=CONTACT_TYPE,
              filter=True),
            F("phone", "Phone", "phone"),
            F("phone_verified", "Phone verified", "bool"),
            F("email", "Email", "email"),
            F("email_verified", "Email verified", "bool"),
            F("alt_phone", "Alternative phone", "phone"),
            F("alt_email", "Alternative email", "email"),
            F("first_name", "First name"),
            F("middle_name", "Middle name"),
            F("last_name", "Last name"),
            F("company", "Company"),
            F("title", "Title"),
            F("mailing_address", "Primary mailing address"),
            F("home_address", "Home address"),
            F("office_address", "Office address"),
            F("alt_address", "Alternative address"),
        ],
        columns=["name", "grp", "type", "phone", "email", "company",
                 "@owner", "mailing_address"],
        sort="name",
    ),
    "dealflow": dict(
        label="Dealflow", singular="Deal", group_label="Status",
        fields=[
            F("name", "Name"),
            F("grp", "Status", "select", options=DEALFLOW_GROUPS, filter=True,
              inline=True),
            F("list_price", "List price", "money"),
            F("going_in_cap", "Going in cap", "pct"),
            F("listed", "Listed", "date"),
            F("four_months_out", "4 months out", "date"),
            F("six_months_out", "6 months out", "date"),
            F("sale_price", "Sale price", "money"),
            F("sale_date", "Sale date", "date"),
            F("source", "Source", "select", options=DEALFLOW_SOURCE),
            F("listing_firm", "Listing firm", "select", options=LISTING_FIRMS,
              filter=True),
            F("listing_broker", "Listing broker"),
            F("notes", "Notes", "long"),
        ],
        computed=[
            dict(key="list_per_unit", label="List price/unit", type="money"),
        ],
        columns=["name", "grp", "building.units", "building.class",
                 "list_price", "list_per_unit", "going_in_cap", "listed",
                 "listing_firm", "listing_broker", "sale_price", "sale_date"],
        sort="name",
    ),
    "pipeline": dict(
        label="Pipeline", singular="Deal", group_label="Stage",
        board="grp",
        fields=[
            F("name", "Name"),
            F("grp", "Stage", "select", options=PIPELINE_STAGES, filter=True),
            F("status", "Status", "select", options=PIPELINE_STATUS),
            F("valuation", "Valuation", "money"),
            F("list_price", "List price", "money"),
        ],
        computed=[dict(key="fee", label="Fee", type="money")],
        columns=["name", "grp", "status", "@pipeline_property", "valuation",
                 "list_price", "fee"],
        sort="name",
    ),
    "calls": dict(
        label="Call lists", singular="Call", group_label="Call list",
        fields=[
            F("name", "Name"),
            F("grp", "Call list", "select", options=[], filter=True),
            F("call_status", "Call status", "select", options=CALL_STATUS,
              filter=True, inline=True),
            F("priority", "Priority", "select", options=PRIORITY, filter=True,
              inline=True),
            F("next_follow_up", "Next follow-up", "date", inline=True),
            F("assigned_to", "Assigned to"),
            F("call_notes", "Call notes", "long"),
        ],
        columns=["name", "call_status", "priority", "next_follow_up",
                 "call_property.owner_name_1", "call_property.units",
                 "call_property.class", "call_property.county",
                 "call_property.property_address",
                 "call_property.last_sale_price", "call_notes"],
        sort="name",
    ),
    "tasks": dict(
        label="Follow-up tasks", singular="Task", group_label=None,
        fields=[
            F("name", "Name"),
            F("status", "Status", "select", options=TASK_STATUS, filter=True,
              inline=True),
            F("priority", "Priority", "select", options=PRIORITY, filter=True,
              inline=True),
            F("due_date", "Due date", "date", inline=True),
            F("source", "Source", "select", options=TASK_SOURCE),
            F("notes", "Notes", "long"),
        ],
        columns=["name", "status", "priority", "due_date", "@task_building",
                 "@task_contact", "@task_deal", "source"],
        sort="due_date",
    ),
    "activities": dict(
        label="Activity log", singular="Activity", group_label=None,
        fields=[
            F("name", "Name"),
            F("type", "Type", "select", options=ACTIVITY_TYPE, filter=True),
            F("outcome", "Outcome", "select", options=ACTIVITY_OUTCOME,
              filter=True),
            F("date", "Date", "date"),
            F("notes", "Notes", "long"),
            F("follow_up_needed", "Follow-up needed", "bool"),
            F("follow_up_date", "Follow-up date", "date"),
            F("follow_up_note", "Follow-up note"),
        ],
        columns=["name", "date", "type", "outcome", "@activity_contact",
                 "@activity_building", "notes", "follow_up_needed",
                 "follow_up_date"],
        sort="-date",
    ),
}

# Links between records. "a" holds the link, "b" is what it points at.
# a_label is the heading shown on an "a" record, b_label on a "b" record.
RELATIONS = [
    dict(key="owner", a="properties", b="contacts",
         a_label="Owner", b_label="Properties"),
    dict(key="seller", a="properties", b="contacts",
         a_label="Seller contact", b_label="Properties sold"),
    dict(key="building", a="dealflow", b="properties",
         a_label="Building", b_label="Dealflow"),
    dict(key="deal_seller", a="dealflow", b="contacts",
         a_label="Seller", b_label="Dealflow as seller"),
    dict(key="pipeline_property", a="pipeline", b="properties",
         a_label="Property", b_label="Pipeline"),
    dict(key="call_property", a="calls", b="properties",
         a_label="Property", b_label="Call lists", single=True),
    dict(key="task_building", a="tasks", b="properties",
         a_label="Building", b_label="Follow-up tasks"),
    dict(key="task_contact", a="tasks", b="contacts",
         a_label="Contact", b_label="Follow-up tasks"),
    dict(key="task_deal", a="tasks", b="pipeline",
         a_label="Deal", b_label="Follow-up tasks"),
    dict(key="task_dealflow", a="tasks", b="dealflow",
         a_label="Dealflow", b_label="Follow-up tasks"),
    dict(key="activity_building", a="activities", b="properties",
         a_label="Building", b_label="Activity log"),
    dict(key="activity_contact", a="activities", b="contacts",
         a_label="Contact", b_label="Activity log"),
    dict(key="activity_deal", a="activities", b="pipeline",
         a_label="Deal", b_label="Activity log"),
]

REL = {r["key"]: r for r in RELATIONS}
SQL_TYPES = {"num": "REAL", "money": "REAL", "pct": "REAL", "bool": "INTEGER"}


def field(entity, key):
    for f in ENTITIES[entity]["fields"]:
        if f["key"] == key:
            return f
    return None
