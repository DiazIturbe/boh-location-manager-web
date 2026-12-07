"""Merchandise Location Manager web — public reference plus controlled staff scanning."""
from __future__ import annotations
import os
import html
import json
import re
import uuid
import hmac
import base64
import hashlib
import time
import csv
import io
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote
from contextlib import closing
import psycopg
from psycopg.rows import dict_row
import streamlit as st
import streamlit.components.v1 as components
import extra_streamlit_components as stx

st.set_page_config(page_title="Merchandise Location Manager",page_icon="📦",layout="wide")

APP_VERSION = "Web 0.16.8 · Mobile compact-header clearance"
NAVY, GREEN = "#23384b", "#176d52"
BASE_DIR = Path(__file__).resolve().parent
MAP_CONFIG = json.loads((BASE_DIR / "boh_map.json").read_text(encoding="utf-8"))

def map_overlay_css():
    """Position native Streamlit controls over the static SVG maps."""
    canvas=MAP_CONFIG["canvas"]
    rules=[]
    for fixture in MAP_CONFIG.get("fixtures",[]):
        safe_id=re.sub(r"[^A-Za-z0-9_]","_",fixture["id"])
        left=100*fixture["x"]/canvas["width"]
        top=100*fixture["y"]/canvas["height"]
        width=100*fixture["width"]/canvas["width"]
        height=100*fixture["height"]/canvas["height"]
        if str(fixture.get("label","")).upper().startswith("M"):
            for side,side_left in (("2",left),("1",left+width/2)):
                rules.append(
                  f'.st-key-map_fixture_{safe_id}_S{side}{{position:absolute!important;left:{side_left:.3f}%!important;top:{top:.3f}%!important;width:{width/2:.3f}%!important;height:{height:.3f}%!important;z-index:12!important;opacity:.001!important;margin:0!important;pointer-events:auto!important}}'
                  f'.st-key-map_fixture_{safe_id}_S{side} [data-testid="stButton"],.st-key-map_fixture_{safe_id}_S{side} button{{width:100%!important;height:100%!important;min-height:100%!important;margin:0!important;padding:0!important}}'
                )
        else:
            rules.append(
              f'.st-key-map_fixture_{safe_id}{{position:absolute!important;left:{left:.3f}%!important;top:{top:.3f}%!important;width:{width:.3f}%!important;height:{height:.3f}%!important;z-index:8!important;opacity:.001!important;margin:0!important}}'
              f'.st-key-map_fixture_{safe_id} [data-testid="stButton"],.st-key-map_fixture_{safe_id} button{{width:100%!important;height:100%!important;min-height:100%!important;margin:0!important;padding:0!important}}'
            )
    foh_canvas=MAP_CONFIG["foh"]["canvas"]
    for position in MAP_CONFIG["foh"].get("positions",[]):
        safe_id=re.sub(r"[^A-Za-z0-9_]","_",position["fixture"])
        left=100*(position["x"]-17)/foh_canvas["width"]
        top=100*(position["y"]-17)/foh_canvas["height"]
        rules.append(
          f'.st-key-map_foh_{safe_id}{{position:absolute!important;left:{left:.3f}%!important;top:{top:.3f}%!important;width:34px!important;height:34px!important;z-index:8!important;opacity:.001!important;margin:0!important}}'
          f'.st-key-map_foh_{safe_id} [data-testid="stButton"],.st-key-map_foh_{safe_id} button{{width:100%!important;height:100%!important;min-height:100%!important;margin:0!important;padding:0!important}}'
        )
    for area_id,x,y,width,height in (("D",35,405,250,52),("E",35,470,250,52)):
        rules.append(
          f'.st-key-map_area_{area_id}{{position:absolute!important;left:{100*x/canvas["width"]:.3f}%!important;top:{100*y/canvas["height"]:.3f}%!important;width:{100*width/canvas["width"]:.3f}%!important;height:{100*height/canvas["height"]:.3f}%!important;z-index:9!important;opacity:.001!important;margin:0!important}}'
          f'.st-key-map_area_{area_id} [data-testid="stButton"],.st-key-map_area_{area_id} button{{width:100%!important;height:100%!important;min-height:100%!important;margin:0!important;padding:0!important}}'
        )
    return ''.join(rules)

MAP_OVERLAY_CSS = map_overlay_css()

def choose_scan_fixture(fid,side=None):
    """Select a fixture inside the scan fragment without navigating the page."""
    st.session_state.scan_fixture_detail=fid
    st.session_state.scan_fixture_picker=fid
    st.session_state.scan_area_context="BOH"
    if side:
        st.session_state.scan_fixture_side=side
        st.session_state[f"side_{fid}"]=side
        # Force the grid to accept a face change even when the fixture itself did not change.
        st.session_state.pop(f"_side_context_{fid}",None)

def remember_scan_fixture_side(fid):
    """Keep the map face highlight synchronized with the grid face control."""
    chosen=st.session_state.get(f"side_{fid}")
    if chosen:
        st.session_state.scan_fixture_side=chosen

def choose_scan_map_area(area_id):
    """Open the operational control associated with Area D or Area E."""
    st.session_state.scan_area_context=area_id
    if area_id=="D":
        st.session_state["map_view_Scan & Update"]="Store map (FOH)"
    else:
        st.session_state["map_view_Scan & Update"]="BOH overview"

def choose_scan_foh_location(location):
    """Activate an exact FOH position from the in-page store map."""
    st.session_state.active_scan_location=location
    st.session_state.scan_area_context="D"
    st.session_state.scan_feedback=f"Active destination changed to {location}."
    st.session_state.scan_destination_revision=st.session_state.get("scan_destination_revision",0)+1

def activate_scan_destination(location):
    """Activate an exact destination before Streamlit redraws the scan fragment."""
    st.session_state.active_scan_location=location
    st.session_state.scan_area_context=("E" if location.startswith("E-B") else "D" if location.startswith("FOH-D-") else "BOH")
    st.session_state.scan_feedback=f"Active destination changed to {location}."
    st.session_state.scan_destination_revision=st.session_state.get("scan_destination_revision",0)+1
    parts=location_parts(location)
    fid=fixture_id(location)
    if fid:
        st.session_state.scan_fixture_detail=fid
        st.session_state.scan_fixture_picker=fid
        if parts and parts.get("side"):
            st.session_state.scan_fixture_side=parts["side"]
            st.session_state[f"side_{fid}"]=parts["side"]

def choose_grid_destination(state_key,location):
    """Store a grid choice before its fragment redraws."""
    st.session_state[state_key]=location

def asset_data_uri(relative_path, mime_type):
    """Return an embedded asset without allowing optional artwork to stop startup."""
    path=BASE_DIR / relative_path
    if not path.is_file(): return ""
    return f"data:{mime_type};base64," + base64.b64encode(path.read_bytes()).decode("ascii")

LOGO_URI = asset_data_uri("assets/ddi_logo_transparent.png", "image/png")
CREATOR_LOGO_HTML = f'<img class="creator-logo" src="{LOGO_URI}" alt="Diego Díaz Iturbe">' if LOGO_URI else ""
PRODUCT_ICON_HTML = '''<svg class="product-logo" viewBox="0 0 64 64" role="img" aria-label="Merchandise Location Manager"><path class="product-parcel-top" d="M8 33 31 22l25 10-24 12Z"/><path class="product-parcel-line" d="M8 33 32 44l24-12M8 33v14l24 11 24-12V32M32 44v14"/><path class="product-pin" d="M32 4c-8 0-14 6-14 14 0 10 14 22 14 22s14-12 14-22C46 10 40 4 32 4Z"/><circle class="product-pin-hole" cx="32" cy="18" r="5"/><path class="product-pin" d="m23 39 9 4 9-4-9-4Z"/></svg>'''
REPORT_CREATOR_IMAGE = f'<img src="{LOGO_URI}" alt="">' if LOGO_URI else ''
REPORT_CREATOR_FOOTER = f'''<footer class="creator-credit"><div>{REPORT_CREATOR_IMAGE}<span>Designed and developed by <b>Diego Díaz Iturbe</b></span></div><span>Merchandise Location Manager</span></footer>'''
HEADER_ART_HTML = '''
<div class="boh-spatial-art" aria-hidden="true">
  <div class="boh-scan-beam"></div>
  <svg viewBox="0 0 430 150" role="presentation" focusable="false">
    <path class="spatial-grid" d="M34 116 206 42l190 70-176 74zM119 80l190 73M163 61l190 72M77 98l181 75"/>
    <g class="rack rack-back">
      <path d="m139 76 72-31 31 12-73 32z"/><path d="m139 76 30 13v38l-30-12z"/><path d="m169 89 73-32v39l-73 31z"/>
      <path class="shelf-line" d="m139 96 30 12 73-31"/>
      <path class="active-box" d="m178 68 26-11 15 6-27 12z"/><path class="active-box-dark" d="m178 68 14 7v12l-14-6z"/>
    </g>
    <g class="rack rack-front">
      <path d="m207 104 89-37 38 14-90 39z"/><path d="m207 104 37 16v43l-37-15z"/><path d="m244 120 90-39v44l-90 38z"/>
      <path class="shelf-line" d="m207 126 37 15 90-38"/>
      <path class="neutral-box" d="m251 118 27-12 15 6-28 12z"/><path class="neutral-box-side" d="m251 118 14 6v12l-14-6z"/>
      <path class="active-box" d="m289 91 29-12 16 6-30 13z"/><path class="active-box-dark" d="m289 91 15 7v14l-15-7z"/>
    </g>
    <g class="spatial-pin pin-one"><circle class="pin-pulse" cx="199" cy="61" r="7"/><path d="M199 23c-8 0-14 6-14 14 0 10 14 21 14 21s14-11 14-21c0-8-6-14-14-14Z"/><circle cx="199" cy="36" r="4"/></g>
    <g class="spatial-pin pin-two"><circle class="pin-pulse pin-delay" cx="312" cy="82" r="7"/><path d="M312 40c-8 0-14 6-14 14 0 10 14 21 14 21s14-11 14-21c0-8-6-14-14-14Z"/><circle cx="312" cy="53" r="4"/></g>
  </svg>
</div>'''
LOCATION_RE = re.compile(r"^BOH-([ABC])-([FM]\d+)-S(\d+)-C(\d+)-L(\d+)$")
AREA_COLOURS = {"A":"#0b5ea8", "B":"#087a49", "C":"#a20a50", "D":"#b56608", "E":"#7045a8"}

def database_url():
    try: return str(st.secrets["DATABASE_URL"])
    except (KeyError, FileNotFoundError): return os.environ.get("DATABASE_URL", "")

def staff_access_code():
    try: return str(st.secrets["STAFF_ACCESS_CODE"])
    except (KeyError, FileNotFoundError): return os.environ.get("STAFF_ACCESS_CODE", "")

def staff_authorized():
    return bool(st.session_state.get("staff_authorized"))

TRUST_COOKIE = "boh_staff_session"
TRUST_HOURS = 8
cookie_manager = stx.CookieManager(key="boh_staff_cookie_manager")

def trusted_session_token(expires_at):
    """Create a signed bearer token without storing the staff access code."""
    payload=f"{int(expires_at)}:{uuid.uuid4().hex}"
    signature=hmac.new(staff_access_code().encode("utf-8"),payload.encode("utf-8"),hashlib.sha256).hexdigest()
    return base64.urlsafe_b64encode(f"{payload}:{signature}".encode("utf-8")).decode("ascii")

def valid_trusted_session(token):
    if not token or not staff_access_code(): return False
    try:
        decoded=base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
        expires,nonce,signature=decoded.split(":",2)
        payload=f"{expires}:{nonce}"
        expected=hmac.new(staff_access_code().encode("utf-8"),payload.encode("utf-8"),hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature,expected) and int(expires)>int(time.time())
    except (ValueError,TypeError,UnicodeError):
        return False

def restore_trusted_session():
    """Restore authorization after Streamlit reconnects to the same browser."""
    if staff_authorized(): return
    cookies=cookie_manager.get_all() or {}
    if valid_trusted_session(cookies.get(TRUST_COOKIE)):
        st.session_state.staff_authorized=True
        st.session_state.staff_session_restored=True

@st.cache_data(ttl=30, show_spinner=False)
def query(statement, parameters=()):
    if not database_url(): raise RuntimeError("Database secret not configured")
    with closing(psycopg.connect(database_url(), connect_timeout=8, row_factory=dict_row)) as connection:
        connection.read_only = True
        with connection.cursor() as cursor:
            cursor.execute(statement, parameters)
            return list(cursor.fetchall())

def write_transaction(callback):
    """Run one operational change atomically, then invalidate read caches."""
    if not database_url(): raise RuntimeError("Database secret not configured")
    with psycopg.connect(database_url(), connect_timeout=8, row_factory=dict_row) as connection:
        with connection.transaction():
            with connection.cursor() as cursor: result=callback(cursor)
    query.clear()
    return result

def normalize_upc(value):
    value=(value or "").strip()
    return value[1:] if value.isdigit() and len(value)==13 and value.startswith("0") else value

def normalize_location(value):
    value=(value or "").strip().upper()
    return value[4:] if value.startswith("LOC:") else value

def valid_location(location):
    return bool(query("""select 1 ok from location_metadata where active and location_id=%s
      union all select 1 from storage_containers where active and container_id=%s limit 1""",(location,location)))

def record_scan(location, raw_upc, session_id):
    raw=(raw_upc or "").strip(); code=normalize_upc(raw)
    if not (code.isdigit() and len(code) in (12,13)): raise ValueError("Merchandise barcodes must contain 12 or 13 digits.")
    def operation(cursor):
        cursor.execute("select active from current_assignments where location_id=%s and normalized_upc=%s for update",(location,code))
        prior=cursor.fetchone(); duplicate=bool(prior and prior["active"])
        cursor.execute("insert into observations(scanned_at,location_id,upc,session_id) values(now(),%s,%s,%s)",(location,raw,session_id))
        cursor.execute("""insert into current_assignments(location_id,normalized_upc,raw_upc,active,updated_at)
          values(%s,%s,%s,true,now()) on conflict(location_id,normalized_upc) do update
          set raw_upc=excluded.raw_upc,active=true,updated_at=excluded.updated_at""",(location,code,raw))
        cursor.execute("select description,style_colour from catalogue_products where normalized_upc=%s",(code,))
        product=cursor.fetchone()
        return duplicate,code,dict(product) if product else None
    return write_transaction(operation)

def remove_assignment(location, normalized_upc, session_id):
    """Deactivate one current assignment while preserving scans and audit history."""
    code=normalize_upc(normalized_upc)
    def operation(cursor):
        cursor.execute("""select raw_upc from current_assignments
          where location_id=%s and normalized_upc=%s and active for update""",(location,code))
        row=cursor.fetchone()
        if not row: return False
        cursor.execute("""update current_assignments set active=false,updated_at=now()
          where location_id=%s and normalized_upc=%s""",(location,code))
        cursor.execute("""insert into assignment_events(occurred_at,location_id,upc,action_type,session_id,details)
          values(now(),%s,%s,'REMOVE',%s,%s)""",
          (location,row["raw_upc"] or code,session_id,f"Current assignment removed; normalized UPC {code}"))
        return True
    return write_transaction(operation)

def clear_assignments(location, session_id):
    """Deactivate every current assignment in a location as one audited action."""
    def operation(cursor):
        cursor.execute("select normalized_upc from current_assignments where location_id=%s and active for update",(location,))
        quantity=len(cursor.fetchall())
        if not quantity: return 0
        cursor.execute("update current_assignments set active=false,updated_at=now() where location_id=%s and active",(location,))
        cursor.execute("""insert into assignment_events(occurred_at,location_id,upc,action_type,session_id,details)
          values(now(),%s,null,'CLEAR',%s,%s)""",
          (location,session_id,f"{quantity} distinct current assignments cleared"))
        return quantity
    return write_transaction(operation)

def container_placement(container_id):
    """Return the direct parent and resolved physical host of an Area E box."""
    rows=query("""with recursive chain(container_id,parent_type,parent_id,depth) as (
      select container_id,parent_type,parent_id,1 from current_container_placements where container_id=%s
      union all
      select cp.container_id,cp.parent_type,cp.parent_id,chain.depth+1
      from chain join current_container_placements cp
        on chain.parent_type='CONTAINER' and cp.container_id=chain.parent_id
      where chain.depth<20)
      select (select parent_type from chain order by depth limit 1) parent_type,
             (select parent_id from chain order by depth limit 1) parent_id,
             (select parent_id from chain where parent_type='LOCATION' order by depth limit 1) physical_host""",(container_id,))
    return dict(rows[0]) if rows else {"parent_type":None,"parent_id":None,"physical_host":None}

def place_container(container_id, destination, session_id):
    """Place or move a registered Area E box into an exact fixed location."""
    def operation(cursor):
        cursor.execute("select 1 from storage_containers where container_id=%s and active for update",(container_id,))
        if not cursor.fetchone(): raise ValueError("The selected Area E box is not active.")
        cursor.execute("select 1 from location_metadata where location_id=%s and active",(destination,))
        if not cursor.fetchone(): raise ValueError("Select an exact active storage compartment.")
        cursor.execute("select parent_type,parent_id from current_container_placements where container_id=%s for update",(container_id,))
        previous=cursor.fetchone(); action="MOVE" if previous else "PLACE"
        if previous and previous["parent_type"]=="LOCATION" and previous["parent_id"]==destination: return "UNCHANGED"
        detail=(f"{previous['parent_id']} → {destination}" if previous and previous["parent_id"] else f"Placed in {destination}")
        cursor.execute("""insert into current_container_placements(container_id,parent_type,parent_id,updated_at)
          values(%s,'LOCATION',%s,now()) on conflict(container_id) do update set
          parent_type=excluded.parent_type,parent_id=excluded.parent_id,updated_at=excluded.updated_at""",(container_id,destination))
        cursor.execute("""insert into container_placement_events
          (occurred_at,container_id,parent_type,parent_id,action_type,session_id,details)
          values(now(),%s,'LOCATION',%s,%s,%s,%s)""",(container_id,destination,action,session_id,detail))
        return action
    return write_transaction(operation)

def unplace_container(container_id, session_id):
    """Remove a box's current placement while retaining contents and history."""
    def operation(cursor):
        cursor.execute("select parent_type,parent_id from current_container_placements where container_id=%s for update",(container_id,))
        previous=cursor.fetchone()
        if not previous: return False
        cursor.execute("delete from current_container_placements where container_id=%s",(container_id,))
        cursor.execute("""insert into container_placement_events
          (occurred_at,container_id,parent_type,parent_id,action_type,session_id,details)
          values(now(),%s,'UNPLACED',null,'UNPLACE',%s,%s)""",
          (container_id,session_id,f"Removed from {previous['parent_id']}"))
        return True
    return write_transaction(operation)

def status():
    try:
        row=query("""select (select count(*) from observations) observations,
          (select count(*) from current_assignments where active) current_assignments,
          (select count(distinct normalized_upc) from current_assignments where active) distinct_products_located,
          (select count(*) from (select normalized_upc from current_assignments where active group by normalized_upc having count(distinct location_id)>1) multi) multi_location_products,
          (select count(distinct location_id) from current_assignments where active) occupied_locations,
          (select count(*) from storage_containers where active) storage_containers,
          (select count(*) from current_container_placements) placed_containers,
          (select count(*) from catalogue_products) catalogue_products""")[0]
        return True,"Connected to production copy",dict(row)
    except Exception as exc: return False,f"Connection failed: {exc}",{}

def reconciliation():
    return dict(query("""select
      (select count(*) from current_assignments a left join catalogue_products p on p.normalized_upc=a.normalized_upc where a.active and p.normalized_upc is null) unmapped_assignments,
      (select count(*) from current_assignments a left join location_metadata l on l.location_id=a.location_id left join storage_containers c on c.container_id=a.location_id where a.active and l.location_id is null and c.container_id is null) invalid_locations,
      (select count(*) from current_container_placements cp left join storage_containers c on c.container_id=cp.container_id where c.container_id is null) invalid_container_placements""")[0])

def home_spatial_locations():
    """Return occupied fixed locations, including physical hosts of placed boxes."""
    rows=query("""select distinct location_id from current_assignments
      where active and location_id like %s
      union select distinct parent_id location_id from current_container_placements
      where parent_type='LOCATION' and parent_id like %s
      order by location_id""",("BOH-%","BOH-%"))
    return [row["location_id"] for row in rows]

def storage_coverage_profile():
    """Current coverage by area without exposing individual activity timestamps."""
    row=query("""select
      (select count(*) from location_metadata where active and location_id like %s) a_capacity,
      (select count(distinct location_id) from current_assignments where active and location_id like %s) a_occupied,
      (select count(*) from location_metadata where active and location_id like %s) b_capacity,
      (select count(distinct location_id) from current_assignments where active and location_id like %s) b_occupied,
      (select count(*) from location_metadata where active and location_id like %s) c_capacity,
      (select count(distinct location_id) from current_assignments where active and location_id like %s) c_occupied,
      (select count(*) from location_metadata where active and location_id like %s) d_capacity,
      (select count(distinct location_id) from current_assignments where active and location_id like %s) d_occupied,
      (select count(*) from storage_containers where active) e_capacity,
      (select count(*) from current_container_placements) e_occupied""",
      ("BOH-A-%","BOH-A-%","BOH-B-%","BOH-B-%","BOH-C-%","BOH-C-%","FOH-D-%","FOH-D-%"))[0]
    return dict(row)

def product_search(term):
    wildcard=f"%{term.strip()}%"
    return query("""select normalized_upc,raw_upc,style_colour,description,department,collection,colour
      from catalogue_products where normalized_upc=%s or raw_upc=%s or description ilike %s
      or style_colour ilike %s or department ilike %s or collection ilike %s or colour ilike %s
      order by description,style_colour,normalized_upc limit 100""",
      (normalize_upc(term),term.strip(),wildcard,wildcard,wildcard,wildcard,wildcard))

def product_locations(upc):
    return query("""with recursive placement(container_id,parent_type,parent_id,physical_host,depth) as (
      select cp.container_id,cp.parent_type,cp.parent_id,case when cp.parent_type='LOCATION' then cp.parent_id end,1 from current_container_placements cp
      union all select p.container_id,cp.parent_type,cp.parent_id,case when cp.parent_type='LOCATION' then cp.parent_id end,p.depth+1
      from placement p join current_container_placements cp on p.parent_type='CONTAINER' and cp.container_id=p.parent_id where p.depth<20),
      resolved as (select distinct on(container_id) container_id,physical_host from placement where physical_host is not null order by container_id,depth)
      select a.location_id logical_location,coalesce(r.physical_host,a.location_id) physical_location,
      case when c.container_id is not null then 'Area E container' else l.classification end location_type,
      coalesce(c.display_name,l.display_name,'') display_name,a.updated_at
      from current_assignments a left join storage_containers c on c.container_id=a.location_id
      left join resolved r on r.container_id=a.location_id left join location_metadata l on l.location_id=a.location_id
      where a.active and a.normalized_upc=%s order by a.location_id""",(upc,))

def location_search(term,area):
    wildcard=f"%{term.strip()}%"; pattern="%" if area=="All" else ("FOH-D-%" if area=="D" else f"BOH-{area}-%")
    rows=query("""select location_id,classification,display_name,'Fixed location' kind from location_metadata
      where active and location_id like %s and (location_id ilike %s or display_name ilike %s or classification ilike %s)
      order by location_id limit 500""",(pattern,wildcard,wildcard,wildcard))
    if area in ("All","E"):
        rows+=query("""select container_id location_id,'Area E container' classification,display_name,'Portable container' kind
          from storage_containers where active and (container_id ilike %s or display_name ilike %s) order by container_id limit 200""",(wildcard,wildcard))
    return rows

def location_contents(location_id):
    return query("""select coalesce(nullif(p.description,''),'UNMAPPED UPC') description,
      coalesce(p.style_colour,'') style_colour,coalesce(p.department,'') department,
      coalesce(p.collection,'') collection,coalesce(p.colour,'') colour,
      a.normalized_upc upc,a.updated_at last_scanned from current_assignments a
      left join catalogue_products p on p.normalized_upc=a.normalized_upc
      where a.active and a.location_id=%s order by description,a.normalized_upc""",(location_id,))

def report_location_contents(scope="Entire store", location_filter=""):
    clauses=["a.active"]
    params=[]
    # Bind wildcard patterns as values. Embedding percent characters in
    # psycopg SQL can otherwise be interpreted as malformed placeholders.
    if scope=="BOH storage — Areas A–C":
        clauses.append("a.location_id like %s"); params.append("BOH-%")
    elif scope=="FOH storage — Area D":
        clauses.append("a.location_id like %s"); params.append("FOH-D-%")
    elif scope=="Clear boxes — Area E":
        clauses.append("a.location_id like %s"); params.append("E-B%")
    elif scope=="One location" and location_filter.strip():
        clauses.append("a.location_id=%s"); params.append(location_filter.strip().upper())
    return query(f"""select a.location_id location,
      case when left(a.location_id,6)='FOH-D-' then 'Area D'
           when left(a.location_id,3)='E-B' then 'Area E' else 'BOH' end area,
      coalesce(nullif(p.description,''),'UNMAPPED UPC') description,
      coalesce(p.style_colour,'—') style_colour,coalesce(p.collection,'—') collection,
      coalesce(p.department,'—') department,a.normalized_upc upc,a.updated_at last_scanned
      from current_assignments a left join catalogue_products p on p.normalized_upc=a.normalized_upc
      where {' and '.join(clauses)} order by a.location_id,description,a.normalized_upc""",tuple(params))

def report_product_locations(term=""):
    wildcard=f"%{term.strip()}%"
    return query("""select coalesce(nullif(p.description,''),'UNMAPPED UPC') description,
      coalesce(p.style_colour,'—') style_colour,a.normalized_upc upc,
      coalesce(p.collection,'—') collection,coalesce(p.department,'—') department,
      a.location_id location,a.updated_at last_scanned
      from current_assignments a left join catalogue_products p on p.normalized_upc=a.normalized_upc
      where a.active and (%s='' or p.description ilike %s or p.style_colour ilike %s or
      p.collection ilike %s or p.department ilike %s or a.normalized_upc ilike %s)
      order by description,a.location_id""",(term.strip(),wildcard,wildcard,wildcard,wildcard,wildcard))

def report_data_quality():
    return query("""select 'Missing catalogue mapping' issue,a.location_id location,a.normalized_upc reference,
      'Add this UPC to the product catalogue' action
      from current_assignments a left join catalogue_products p on p.normalized_upc=a.normalized_upc
      where a.active and p.normalized_upc is null
      union all
      select 'Invalid assignment location',a.location_id,a.normalized_upc,'Review or remove the assignment'
      from current_assignments a left join location_metadata l on l.location_id=a.location_id
      left join storage_containers c on c.container_id=a.location_id
      where a.active and l.location_id is null and c.container_id is null
      order by issue,location""")

def report_activity(term=""):
    wildcard=f"%{term.strip()}%"
    return query("""select * from (
      select scanned_at occurred_at,location_id location,upc,'SCAN' action,session_id,'' details
      from observations
      union all
      select occurred_at,location_id location,coalesce(upc,''),action_type action,session_id,details
      from assignment_events
      union all
      select occurred_at,destination_location location,raw_upc upc,'MOVE' action,session_id,
        source_location||' → '||destination_location details from movement_events
      ) activity where %s='' or location ilike %s or upc ilike %s or action ilike %s
      order by occurred_at desc limit 2000""",(term.strip(),wildcard,wildcard,wildcard))

def report_html(title, rows):
    headers=list(rows[0].keys()) if rows else []
    head=''.join(f'<th>{html.escape(str(value).replace("_"," ").title())}</th>' for value in headers)
    body=''.join('<tr>'+''.join(f'<td>{html.escape(str(row.get(value,"")))}</td>' for value in headers)+'</tr>' for row in rows)
    return f'''<!doctype html><html><head><meta charset="utf-8"><title>{html.escape(title)}</title><style>
    @page{{size:letter landscape;margin:10mm}}body{{font:11px -apple-system,BlinkMacSystemFont,"Helvetica Neue",Arial;color:#23384b;margin:0}}
    header{{border-left:7px solid #176d52;background:#eef7f2;padding:12px 16px;border-radius:0 10px 10px 0;margin-bottom:12px}}
    h1{{margin:0 0 4px;font-size:24px}}p{{margin:0;color:#65788b}}table{{width:100%;border-collapse:collapse}}th,td{{padding:6px 7px;border-bottom:1px solid #dce3e6;text-align:left;vertical-align:top}}th{{background:#edf1f2}}tr:nth-child(even){{background:#f8fafb}}.creator-credit{{margin-top:12px;padding-top:8px;border-top:1px solid #dce3e6;display:flex;align-items:center;justify-content:space-between;color:#65788b;font-size:8px}}.creator-credit div{{display:flex;align-items:center;gap:6px}}.creator-credit img{{width:22px;height:22px;object-fit:contain}}
    @media print{{thead{{display:table-header-group}}tr{{break-inside:avoid}}}}</style></head><body><header><h1>{html.escape(title)}</h1><p>Merchandise Location Manager · {len(rows)} record(s) · Scan observations are not physical inventory quantities.</p></header><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>{REPORT_CREATOR_FOOTER}</body></html>'''

def operational_report_html(title, rows):
    """V6.17-style printable layouts for product, quality, and audit reports."""
    generated=__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M')
    css='''<style>@page{size:letter landscape;margin:8mm}:root{--navy:#23384b;--green:#176d52;--border:#dce3e6;--muted:#64748b}*{box-sizing:border-box}body{margin:0;background:#f5f7f8;color:var(--navy);font:10px -apple-system,BlinkMacSystemFont,"Helvetica Neue",Arial}.cover,.page{padding:9mm;max-width:280mm;margin:8px auto;background:#fff}.cover{border-top:7px solid var(--green);break-after:page}.page{break-after:page}.head{display:flex;justify-content:space-between;align-items:center;padding:10px 13px;border-left:7px solid var(--accent);background:var(--tint);border-radius:0 9px 9px 0}.head h2,.head p{margin:2px 0}.eyebrow{font-size:8px;font-weight:800;letter-spacing:1px;color:var(--accent)}.route{font:700 10px ui-monospace;padding:7px 10px;background:#fff;border:1px solid #ccd6db;border-radius:6px}.green{--accent:#176d52;--tint:#edf7f1}.magenta{--accent:#9d174d;--tint:#faedf3}.blue{--accent:#175f9e;--tint:#eaf4fc}.summary{display:flex;gap:7px;margin:8px 0}.summary div{flex:1;padding:8px;border:1px solid var(--border);border-radius:7px}.summary strong{display:block;font-size:17px}.summary span{color:var(--muted);font-size:8px;text-transform:uppercase}.product{padding:7px 0 10px;border-bottom:2px solid var(--border);break-inside:avoid}.product h3{margin:0 0 4px;font-size:15px}.meta{color:var(--muted)}table{width:100%;border-collapse:collapse;margin-top:7px}th,td{padding:5px 6px;border-bottom:1px solid var(--border);text-align:left;vertical-align:top}th{background:#edf1f2;color:#42576a}tr:nth-child(even){background:#f8fafb}.issue{margin:8px 0;border:1px solid var(--border);border-radius:8px;overflow:hidden}.issue h3{margin:0;padding:8px;background:#f4f6f7}.action{font-weight:750;color:var(--accent)}.code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}.creator-credit{max-width:280mm;margin:8px auto;padding:8px 9mm;background:#fff;border-top:1px solid var(--border);display:flex;align-items:center;justify-content:space-between;color:var(--muted);font-size:8px}.creator-credit div{display:flex;align-items:center;gap:6px}.creator-credit img{width:22px;height:22px;object-fit:contain}@media print{body{background:#fff}.cover,.page{margin:0;max-width:none}.page:last-child{break-after:auto}thead{display:table-header-group}tr,.product,.issue{break-inside:avoid}.creator-credit{margin:0;max-width:none}}</style>'''
    cover=f'<section class="cover"><h1>Merchandise Location Manager</h1><h2>{html.escape(title)}</h2><p>Generated {generated} · {len(rows):,} record(s)</p><p>Operational location records. Scan counts represent observations, not physical inventory quantities.</p></section>'
    sections=[]
    if title=='Product Location List':
        grouped={}
        for row in rows: grouped.setdefault((row['description'],row['style_colour'],row['upc']),[]).append(row)
        blocks=[]
        for (description,style,upc),items in sorted(grouped.items(),key=lambda item:(str(item[0][0]).casefold(),item[0][2])):
            locations=''.join(f'<tr><td class="code">{html.escape(str(item["location"]))}</td><td>{html.escape(str(item.get("collection","—")))}</td><td>{html.escape(str(item.get("department","—")))}</td><td>{html.escape(str(item.get("last_scanned","")))}</td></tr>' for item in items)
            blocks.append(f'<article class="product"><h3>{html.escape(str(description))}</h3><p class="meta"><b>Style–Colour:</b> {html.escape(str(style))} · <b>UPC:</b> {html.escape(str(upc))}</p><table><thead><tr><th>Location</th><th>Collection</th><th>Department</th><th>Last scanned</th></tr></thead><tbody>{locations}</tbody></table></article>')
        sections.append(f'<section class="page green"><div class="head"><div><span class="eyebrow">STAFF PICKING REFERENCE</span><h2>Product Location List</h2><p>Current logical locations grouped by merchandise</p></div><div class="route">{len(grouped)} PRODUCTS</div></div>'+''.join(blocks)+'</section>')
    elif title=='Data Quality Check':
        grouped={}
        for row in rows: grouped.setdefault(row['issue'],[]).append(row)
        issues=[]
        for issue,items in sorted(grouped.items(),key=lambda value:(-len(value[1]),value[0])):
            body=''.join(f'<tr><td class="code">{html.escape(str(item["location"]))}</td><td>{html.escape(str(item["reference"]))}</td><td class="action">{html.escape(str(item["action"]))}</td></tr>' for item in items)
            issues.append(f'<section class="issue"><h3>{html.escape(str(issue))} · {len(items)}</h3><table><thead><tr><th>Location</th><th>Reference</th><th>Required action</th></tr></thead><tbody>{body}</tbody></table></section>')
        sections.append('<section class="page magenta"><div class="head"><div><span class="eyebrow">MANAGER REVIEW</span><h2>Data Quality Check</h2><p>Exceptions requiring operational review</p></div><div class="route">'+str(len(rows))+' ISSUES</div></div>'+(''.join(issues) if issues else '<p>No current data-quality issues found.</p>')+'</section>')
    else:
        actions={}
        for row in rows: actions[row['action']]=actions.get(row['action'],0)+1
        summary=''.join(f'<div><strong>{count}</strong><span>{html.escape(str(action))}</span></div>' for action,count in sorted(actions.items()))
        body=''.join(f'<tr><td>{html.escape(str(row["occurred_at"]))}</td><td>{html.escape(str(row["action"]))}</td><td class="code">{html.escape(str(row["location"]))}</td><td class="code">{html.escape(str(row["upc"]))}</td><td>{html.escape(str(row.get("details","")))}</td></tr>' for row in rows)
        sections.append(f'<section class="page blue"><div class="head"><div><span class="eyebrow">AUDIT REFERENCE</span><h2>Activity History</h2><p>Scanning and assignment events</p></div><div class="route">{len(rows)} EVENTS</div></div><div class="summary">{summary}</div><table><thead><tr><th>Occurred</th><th>Action</th><th>Location</th><th>UPC</th><th>Details</th></tr></thead><tbody>{body}</tbody></table></section>')
    return '<!doctype html><html><head><meta charset="utf-8"><title>'+html.escape(title)+'</title>'+css+'</head><body>'+cover+''.join(sections)+REPORT_CREATOR_FOOTER+'</body></html>'

CODE128_PATTERNS=('212222','222122','222221','121223','121322','131222','122213','122312','132212','221213','221312','231212','112232','122132','122231','113222','123122','123221','223211','221132','221231','213212','223112','312131','311222','321122','321221','312212','322112','322211','212123','212321','232121','111323','131123','131321','112313','132113','132311','211313','231113','231311','112133','112331','132131','113123','113321','133121','313121','211331','231131','213113','213311','213131','311123','311321','331121','312113','312311','332111','314111','221411','431111','111224','111422','121124','121421','141122','141221','112214','112412','122114','122411','142112','142211','241211','221114','413111','241112','134111','111242','121142','121241','114212','124112','124211','411212','421112','421211','212141','214121','412121','111143','111341','131141','114113','114311','411113','411311','113141','114131','311141','411131','211412','211214','211232','2331112')

def code128_svg(payload):
    if not payload or any(ord(char)<32 or ord(char)>126 for char in payload): return ''
    values=[104]+[ord(char)-32 for char in payload]; values.extend(((104+sum(i*v for i,v in enumerate(values[1:],1)))%103,106))
    x=10; bars=[]
    for pattern in (CODE128_PATTERNS[value] for value in values):
        black=True
        for width in map(int,pattern):
            if black: bars.append(f'<rect x="{x}" y="0" width="{width}" height="32"/>')
            x+=width; black=not black
    return f'<svg class="barcode" viewBox="0 0 {x+10} 32">'+''.join(bars)+'</svg>'

def latest_storage_report_html(scope, rows):
    reference_css='''<style>.report-intro{display:grid;grid-template-columns:minmax(0,.72fr) minmax(270px,.28fr);gap:12px;align-items:center}.report-intro h1,.report-intro h2,.report-intro p{margin:4px 0}.boh-reference{border:1px solid var(--border);border-radius:8px;padding:4px;background:#fbfcfc}.boh-reference b{display:block;margin:0 0 2px 4px;font-size:8px;text-transform:uppercase;color:#64748b}.boh-reference svg{display:block;width:100%;height:34mm}</style>'''
    """Staff-ready sheets: BOH front views and mapped Area D/E contents."""
    generated=__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M')
    grouped={}; foh=[]; boxes=[]
    for row in rows:
        loc=row['location']; parts=location_parts(loc)
        if parts: grouped.setdefault((parts['area'],parts['fixture'],parts['side']),[]).append(row)
        elif loc.startswith('FOH-D-'): foh.append(row)
        elif loc.startswith('E-B'): boxes.append(row)
    css='''<style>@page{size:letter landscape;margin:8mm}:root{--navy:#23384b;--green:#176d52;--border:#dce3e6}*{box-sizing:border-box}body{margin:0;background:#f5f7f8;color:var(--navy);font:10px -apple-system,BlinkMacSystemFont,"Helvetica Neue",Arial}.cover,.page{padding:9mm;max-width:280mm;margin:8px auto;background:#fff}.cover{border-top:7px solid var(--green)}.page{break-after:page}.head{display:flex;justify-content:space-between;align-items:center;padding:9px 13px;border-left:7px solid var(--area);background:var(--tint);border-radius:0 9px 9px 0}.head h2,.head p{margin:2px 0}.route{font:700 10px ui-monospace;padding:7px;background:#fff;border:1px solid #ccd6db;border-radius:6px}.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:7px;margin:8px 0}.kpis div{padding:7px;border:1px solid var(--border);border-radius:7px}.kpis strong{display:block;font-size:17px}.kpis span{font-size:8px;color:#64748b;text-transform:uppercase}.front{border-collapse:separate;border-spacing:4px;width:100%}.front td{height:15mm;padding:5px;border:1px solid var(--border);border-radius:6px;vertical-align:top}.front th{text-align:left;color:#64748b}.collection{display:block;color:var(--area);font-weight:800}.count{font-size:8px;color:#64748b}.contents{width:100%;border-collapse:collapse;margin-top:8px}.contents th,.contents td{padding:4px 5px;border-bottom:1px solid var(--border);text-align:left}.contents th{background:#edf1f2}.contents tr:nth-child(even){background:#f8fafb}.bin{font-weight:800;color:var(--area)}.area-a{--area:#175f9e;--tint:#eaf4fc}.area-b{--area:#18764b;--tint:#edf7f1}.area-c{--area:#9d174d;--tint:#faedf3}.area-d{--area:#b56608;--tint:#fff4df}.area-e{--area:#7045a8;--tint:#f1ecfb}.code{font:7px ui-monospace}.empty{color:#9aa5aa;font-style:italic}.foh-sheet{display:grid;grid-template-columns:minmax(0,.9fr) minmax(0,1.25fr);gap:10px;align-items:start;margin-top:9px}.foh-map{padding:7px;border:1px solid #e4c48d;border-radius:8px;background:#fffcf5}.foh-map svg{display:block;width:100%;max-height:150mm}.position-summary{display:grid;grid-template-columns:repeat(3,1fr);gap:7px;margin-bottom:8px}.position-summary div{padding:8px;border:1px solid var(--border);border-radius:7px}.position-summary strong{display:block;font-size:18px;color:var(--area)}.position-directory{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-top:8px}.position-chip{border:1px solid #e4c48d;border-left:5px solid var(--area);border-radius:6px;padding:6px;break-inside:avoid}.position-chip b{font-size:13px;color:var(--area)}.position-heading td{padding:7px 6px;background:#fff4df!important;border-top:2px solid #d48a27;border-bottom:1px solid #e4c48d;color:#8f5007;font-weight:800}.position-heading small{margin-left:8px;color:#64748b;font-weight:500}.foh-directory .position-code{font-size:12px;font-weight:800;color:#a45d07;white-space:nowrap}.foh-directory tbody tr:not(.position-heading) td{padding-top:5px;padding-bottom:5px}.creator-credit{max-width:280mm;margin:8px auto;padding:8px 9mm;background:#fff;border-top:1px solid var(--border);display:flex;align-items:center;justify-content:space-between;color:#64748b;font-size:8px}.creator-credit div{display:flex;align-items:center;gap:6px}.creator-credit img{width:22px;height:22px;object-fit:contain}@media print{body{background:#fff}.cover,.page{margin:0;max-width:none;box-shadow:none}.cover{break-after:auto;padding-bottom:2mm}.cover+.page{padding-top:2mm}thead{display:table-header-group}tr,.position-chip,.position-heading{break-inside:avoid}.creator-credit{margin:0;max-width:none}}</style>'''
    sections=[]
    for (area,fixture,side),items in sorted(grouped.items()):
        locations=fixture_locations(f'{area}-{fixture}'); parsed=[location_parts(x['location_id']) for x in locations]; cols=sorted({int(x['column']) for x in parsed}); levels=sorted({int(x['level']) for x in parsed},reverse=True)
        byloc={};
        for row in items: byloc.setdefault(row['location'],[]).append(row)
        cells=[]
        for level in levels:
            line=[f'<th>L{level:02d}</th>']
            for col in cols:
                code=f'BOH-{area}-{fixture}-S{side}-C{col}-L{level:02d}'; products=byloc.get(code,[]); collections=sorted({r['collection'] for r in products if r['collection']!='—'})
                label='<span class="collection">'+html.escape(' · '.join(collections))+'</span><span class="count">'+str(len(products))+' distinct UPCs</span>' if products else '<span class="empty">Empty</span>'
                line.append(f'<td><span class="code">C{col} · L{level:02d}</span>{label}</td>')
            cells.append('<tr>'+''.join(line)+'</tr>')
        details=[]
        for row in sorted(items,key=lambda r:(r['location'],r['collection'],r['description'])):
            p=location_parts(row['location']); details.append(f'<tr><td class="bin">C{p["column"]} · L{int(p["level"]):02d}</td><td>{html.escape(str(row["collection"]))}</td><td>{html.escape(str(row["description"]))}</td><td>{html.escape(str(row["style_colour"]))}</td><td class="code">{html.escape(str(row["upc"]))}</td></tr>')
        occupied=len(byloc); sections.append(f'<section class="page area-{area.lower()}"><div class="head"><div><small>BOH STORAGE SHEET</small><h2>Area {area} · {fixture} · Side {side}</h2><p>Collections and merchandise by compartment</p></div><div class="route">BOH-{area}-{fixture}-S{side}</div></div><div class="kpis"><div><strong>{occupied}</strong><span>Occupied</span></div><div><strong>{len(locations)-occupied}</strong><span>Empty</span></div><div><strong>{len({r["upc"] for r in items})}</strong><span>Distinct UPCs</span></div><div><strong>{len({r["collection"] for r in items if r["collection"]!="—"})}</strong><span>Collections</span></div></div><table class="front"><thead><tr><th>Level</th>'+''.join(f'<th>C{x}</th>' for x in cols)+'</tr></thead><tbody>'+''.join(cells)+'</tbody></table><table class="contents"><thead><tr><th>Compartment</th><th>Collection</th><th>Description</th><th>Style–Colour</th><th>UPC</th></tr></thead><tbody>'+''.join(details)+'</tbody></table></section>')
    if foh:
        bypos={}
        for row in foh: bypos.setdefault(row['location'],[]).append(row)
        occupied=sorted(bypos)
        distinct_upcs=len({row['upc'] for row in foh})
        collections=sorted({row['collection'] for row in foh if row['collection']!='—'})
        overview_map=foh_map_svg(occupied,None,"Reports",show_active_labels=False,show_position_numbers=True)
        directory=[]
        for loc in occupied:
            products=bypos[loc]; number=loc.rsplit('P',1)[1]
            names=' · '.join(sorted({str(row['collection']) for row in products if row['collection']!='—'})) or 'Unmapped merchandise'
            directory.append(f'<div class="position-chip"><b>P{number}</b><br>{len(products)} distinct UPCs<br>{html.escape(names)}</div>')
        sections.append(f'<section class="page area-d"><div class="head"><div><small>FOH POSITION DIRECTORY</small><h2>Area D · Current Contents</h2><p>Occupied store positions and their merchandise</p></div><div class="route">{len(occupied)} OCCUPIED</div></div><div class="foh-sheet"><div class="foh-map">{overview_map}</div><div><div class="position-summary"><div><strong>{len(occupied)}</strong>Occupied positions</div><div><strong>{distinct_upcs}</strong>Distinct UPCs</div><div><strong>{len(collections)}</strong>Collections</div></div><div class="position-directory">{"".join(directory)}</div></div></div></section>')
        detail_groups=[]
        for loc in occupied:
            products=sorted(bypos[loc],key=lambda row:(str(row['collection']),str(row['description']),str(row['style_colour'])))
            number=loc.rsplit('P',1)[1]
            position_collections=sorted({str(row['collection']) for row in products if row['collection']!='—'})
            collection_label=' · '.join(position_collections) or 'Unmapped merchandise'
            detail_groups.append(f'<tr class="position-heading"><td colspan="5">Position P{number}<small>{len(products)} distinct UPCs · {html.escape(collection_label)}</small></td></tr>')
            for row in products:
                detail_groups.append(f'<tr><td class="position-code">P{number}</td><td>{html.escape(str(row["collection"]))}</td><td>{html.escape(str(row["description"]))}</td><td>{html.escape(str(row["style_colour"]))}</td><td class="code">{html.escape(str(row["upc"]))}</td></tr>')
        sections.append(f'<section class="page area-d"><div class="head"><div><small>FOH CONTENTS DIRECTORY</small><h2>Area D · Merchandise by Position</h2><p>Compact reference grouped by occupied store position</p></div><div class="route">{len(occupied)} POSITIONS</div></div><table class="contents foh-directory"><thead><tr><th>Position</th><th>Collection</th><th>Description</th><th>Style–Colour</th><th>UPC</th></tr></thead><tbody>{"".join(detail_groups)}</tbody></table></section>')
    if boxes:
        bybox={}
        for row in boxes: bybox.setdefault(row['location'],[]).append(row)
        for box,items in sorted(bybox.items()):
            detail=''.join(f'<tr><td>{html.escape(str(r["collection"]))}</td><td>{html.escape(str(r["description"]))}</td><td>{html.escape(str(r["style_colour"]))}</td><td class="code">{r["upc"]}</td></tr>' for r in items)
            sections.append(f'<section class="page area-e"><div class="head"><div><small>CLEAR BOX CONTENTS SHEET</small><h2>Area E · {box}</h2><p>Portable container contents</p></div><div class="route">{box}</div></div><table class="contents"><thead><tr><th>Collection</th><th>Description</th><th>Style–Colour</th><th>UPC</th></tr></thead><tbody>{detail}</tbody></table></section>')
    boh_reference=boh_map_svg((),None,"Reports",interactive=False)
    cover='<section class="cover"><div class="report-intro"><div><h1>Merchandise Location Manager</h1><h2>Location & Contents Sheets</h2><p>'+html.escape(scope)+' · Generated '+generated+'</p><p>Operational location records. Scan observations are not physical inventory quantities.</p></div><div class="boh-reference"><b>BOH reference map</b>'+boh_reference+'</div></div></section>'
    return '<!doctype html><html><head><meta charset="utf-8"><title>Location & Contents Sheets</title>'+css+reference_css+'</head><body>'+cover+''.join(sections)+REPORT_CREATOR_FOOTER+'</body></html>'

@st.cache_data(ttl=60)
def collection_names():
    rows=query("""select distinct trim(collection) collection from catalogue_products
      where nullif(trim(coalesce(collection,'')),'') is not null order by 1""")
    return [row["collection"] for row in rows]

@st.cache_data(ttl=30)
def collection_plan_data(collection):
    catalogue=query("""select normalized_upc,style_colour,description,department,collection
      from catalogue_products where lower(trim(coalesce(collection,'')))=lower(trim(%s))""",(collection,))
    assigned=query("""select a.location_id,a.normalized_upc,a.updated_at,
      coalesce(p.style_colour,'') style_colour,coalesce(p.description,'') description,
      coalesce(p.department,'') department,coalesce(p.collection,'') collection
      from current_assignments a join catalogue_products p on p.normalized_upc=a.normalized_upc
      where a.active and lower(trim(coalesce(p.collection,'')))=lower(trim(%s))
      order by a.location_id,p.description,a.normalized_upc""",(collection,))
    groups={}
    areas=set()
    for row in assigned:
        logical=row["location_id"]
        physical=logical
        parts=location_parts(logical)
        if parts:
            key=f"Area {parts['area']} · {parts['fixture']} · Side {parts['side']} · Column {parts['column']}"
            area=parts["area"]
        elif logical.startswith("FOH-D-"):
            key=f"Area D · Position {logical.rsplit('-',1)[-1]}"
            area="D"
        elif logical.startswith("E-B"):
            placement=container_placement(logical)
            physical=placement.get("physical_host") or ""
            key=f"Area E · Clear Box {logical.replace('E-','')}"
            area="E"
        else:
            key=logical; area="Other"
        areas.add(area)
        group=groups.setdefault(key,{"area":area,"styles":set(),"upcs":set(),"locations":set(),"physical_locations":set(),"rows":[]})
        group["styles"].add(row["style_colour"] or row["normalized_upc"])
        group["upcs"].add(row["normalized_upc"])
        group["locations"].add(logical)
        if physical: group["physical_locations"].add(physical)
        group["rows"].append(dict(row,physical_location=physical))
    return {
      "catalogue_styles":len({row["style_colour"] or row["normalized_upc"] for row in catalogue}),
      "assigned_locations":len({row["location_id"] for row in assigned}),
      "areas":areas,"groups":groups,
    }

def collection_movement_csv(collection, groups):
    stream=io.StringIO(); writer=csv.writer(stream)
    writer.writerow(["Collection","Storage group","Logical location","Physical location","UPC","Style-Colour","Description","Department"])
    for group_name,group in groups.items():
        for row in group["rows"]:
            writer.writerow([collection,group_name,row["location_id"],row.get("physical_location","") or "",row["normalized_upc"],row["style_colour"],row["description"],row["department"]])
    return stream.getvalue().encode("utf-8-sig")

def render_collection_planner():
    st.subheader("Collection footprint and fragmentation")
    st.caption("Read-only movement planning. Review where a collection is concentrated before changing any assignments.")
    names=collection_names()
    if not names:
        st.info("No named collections are available in the catalogue."); return
    collection=st.selectbox("Collection",names,key="collection_planning_collection")
    plan=collection_plan_data(collection); groups=plan["groups"]
    metric_values=[
      ("Catalogue styles",plan["catalogue_styles"]),("Assigned locations",plan["assigned_locations"]),
      ("Areas used",len(plan["areas"])),("Storage groups",len(groups)),
      ("Isolated groups",sum(1 for value in groups.values() if len(value["upcs"])==1)),
    ]
    for column,(label,value) in zip(st.columns(5),metric_values): column.metric(label,value)
    st.download_button("Export movement plan",collection_movement_csv(collection,groups),
      file_name=f"collection_{re.sub(r'[^A-Za-z0-9]+','_',collection).strip('_')}_movement_plan.csv",mime="text/csv")
    if not groups:
        st.info("This collection has catalogue styles but no current storage assignments."); return
    group_names=sorted(groups,key=lambda name:(groups[name]["area"],name))
    chosen=st.selectbox("Concentration by fixture, side and column",group_names,key="collection_planning_group")
    selected_group=groups[chosen]
    all_physical=sorted({location for group in groups.values() for location in group["physical_locations"]})
    selected_physical=sorted(selected_group["physical_locations"])
    left,right=st.columns([.9,1.35])
    with left:
        st.markdown("#### Collection footprint")
        render_maps(all_physical,selected_physical[0] if selected_physical else None,"Collection Planning",interactive=False)
    with right:
        table=[{"Storage group":name,"Styles":len(group["styles"]),"UPCs":len(group["upcs"]),"Locations":len(group["locations"]),"Area":group["area"]} for name,group in groups.items()]
        st.dataframe(table,use_container_width=True,hide_index=True,height=300)
        st.markdown(f"#### Selected concentration · {chosen}")
        st.write(f"{len(selected_group['styles'])} style(s) · {len(selected_group['upcs'])} UPC(s) · {len(selected_group['locations'])} location(s)")
        st.caption("Locations: "+", ".join(sorted(selected_group["locations"])))
        boh_locations=[location for location in selected_physical if location_parts(location)]
        if boh_locations:
            render_product_front_views(boh_locations)
        elif selected_group["area"]=="D":
            st.info("This concentration is in FOH storage. Use the highlighted store-map position as the picking reference.")
        elif selected_group["area"]=="E":
            hosts=sorted(selected_group["physical_locations"])
            st.info("Clear-box collection group"+(f" · physical host: {', '.join(hosts)}" if hosts else " · currently unplaced"))

def location_parts(location_id):
    match=LOCATION_RE.match(location_id or "")
    if not match: return None
    area,fixture,side,column,level=match.groups()
    return {"area":area,"fixture":fixture,"side":side,"column":column,"level":level}

def fixture_id(location_id):
    parts=location_parts(location_id)
    return f"{parts['area']}-{parts['fixture']}" if parts else None

def location_area(location_id):
    """Return the visual area for fixed locations and logical containers."""
    if (location_id or "").startswith("E-B"): return "E"
    if (location_id or "").startswith("FOH-D-"): return "D"
    return (location_parts(location_id) or {}).get("area")

def boh_map_svg(highlight_locations=(), selected_location=None, page="Locations", interactive=True):
    highlighted={fixture_id(value) for value in highlight_locations if fixture_id(value)}
    selected_fixture=fixture_id(selected_location)
    selected_parts=location_parts(selected_location) or {}
    selected_area=selected_parts.get("area")
    if not selected_area and highlighted:
        selected_area=next(iter(highlighted)).split("-",1)[0]
    canvas=MAP_CONFIG["canvas"]
    out=[f'<svg class="floor-svg" viewBox="0 0 {canvas["width"]} {canvas["height"]}" role="img" aria-label="Interactive BOH floor map">',
         f'<rect width="100%" height="100%" rx="16" fill="{canvas.get("background","#fbfbfa")}"/>']
    for wall in MAP_CONFIG.get("walls",[]):
        out.append(f'<line x1="{wall[0]}" y1="{wall[1]}" x2="{wall[2]}" y2="{wall[3]}" stroke="#53606a" stroke-width="2"/>')
    for area in MAP_CONFIG.get("areas",[]):
        area_id=area["id"]
        base_colour=area.get("color",AREA_COLOURS.get(area_id,"#65788b"))
        colour=base_colour if not selected_area or area_id==selected_area else "#9aa7ae"
        fill_opacity=".075" if area_id==selected_area else (".025" if selected_area else ".045")
        stroke_opacity=".55" if area_id==selected_area else (".24" if selected_area else ".35")
        out.append(f'<rect x="{area["x"]}" y="{area["y"]}" width="{area["width"]}" height="{area["height"]}" rx="12" fill="{colour}" fill-opacity="{fill_opacity}" stroke="{colour}" stroke-opacity="{stroke_opacity}"/>')
        out.append(f'<text x="{area["x"]+12}" y="{area["y"]+24}" fill="{colour}" font-size="17" font-weight="700">{html.escape(area["label"])}</text>')
    for fixture in MAP_CONFIG.get("fixtures",[]):
        fid=fixture["id"]; area_id=fixture["area"]; area_colour=AREA_COLOURS[area_id]
        active=fid in highlighted or fid==selected_fixture
        is_mobile=str(fixture.get("label","")).upper().startswith("M")
        related_sides={
            parts["side"] for value in highlight_locations
            if (parts:=location_parts(value)) and fixture_id(value)==fid
        }
        selected_side=selected_parts.get("side") if fid==selected_fixture else None
        lit_sides={selected_side} if selected_side else related_sides
        in_selected_area=not selected_area or area_id==selected_area
        colour=area_colour if in_selected_area else "#aab3b8"
        fill=("#eef2f3" if is_mobile else area_colour) if active else (area_colour if selected_area and area_id==selected_area else "#eef2f3")
        opacity=("1" if is_mobile else ".90") if active else (".10" if selected_area and area_id==selected_area else "1")
        href=f'?page={quote(page)}&area={fixture["area"]}&fixture={quote(fid)}'
        wrapper=(f'<a href="{href}" target="_self" aria-label="Open {fid}">' if interactive and not is_mobile else '')
        out.append(wrapper+'<g class="map-hit">')
        out.append(f'<rect x="{fixture["x"]}" y="{fixture["y"]}" width="{fixture["width"]}" height="{fixture["height"]}" rx="7" fill="{fill}" fill-opacity="{opacity}" stroke="{colour if active else "#9aa7ae"}" stroke-width="{4 if active else 1.5}"/>')
        tx=fixture["x"]+fixture["width"]/2; ty=fixture["y"]+22
        if is_mobile:
            # Local operational convention: Side 2 is shown on the left and Side 1 on the right.
            half=fixture["width"]/2
            for side,side_x in (("2",fixture["x"]+2),("1",fixture["x"]+half)):
                face_active=side in lit_sides
                face_fill=area_colour if face_active else (area_colour if active else "#eef2f3")
                face_opacity=".92" if face_active else (".13" if active else "0")
                out.append(f'<rect x="{side_x}" y="{fixture["y"]+2}" width="{half-2}" height="{fixture["height"]-4}" rx="5" fill="{face_fill}" fill-opacity="{face_opacity}"/>')
                out.append(f'<text x="{side_x+(half-2)/2}" y="{fixture["y"]+fixture["height"]-9}" text-anchor="middle" fill="{"white" if face_active else colour}" font-size="10" font-weight="800">S{side}</text>')
            out.append(f'<line x1="{fixture["x"]+half}" y1="{fixture["y"]+5}" x2="{fixture["x"]+half}" y2="{fixture["y"]+fixture["height"]-5}" stroke="{colour}" stroke-opacity=".38"/>')
            out.append(f'<rect x="{tx-21}" y="{fixture["y"]+7}" width="42" height="21" rx="6" fill="white" fill-opacity=".92"/>')
            out.append(f'<text x="{tx}" y="{ty}" text-anchor="middle" fill="{colour}" font-size="14" font-weight="800">{html.escape(fixture["label"])}</text>')
        else:
            out.append(f'<text x="{tx}" y="{ty}" text-anchor="middle" fill="{"white" if active else NAVY}" font-size="15" font-weight="750">{html.escape(fixture["label"])}</text>')
        if active:
            count=sum(1 for value in highlight_locations if fixture_id(value)==fid)
            if count:
                out.append(f'<circle cx="{fixture["x"]+fixture["width"]-9}" cy="{fixture["y"]+10}" r="10" fill="white"/><text x="{fixture["x"]+fixture["width"]-9}" y="{fixture["y"]+14}" text-anchor="middle" fill="{colour}" font-size="10" font-weight="800">{count}</text>')
        out.append('</g>'+('</a>' if interactive and not is_mobile else ''))
        if interactive and is_mobile:
            half=fixture["width"]/2
            for side,side_x in (("2",fixture["x"]),("1",fixture["x"]+half)):
                side_href=f'{href}&side={side}'
                out.append(
                    f'<a href="{side_href}" target="_self" aria-label="Open {fid} Side {side}" '
                    f'style="cursor:pointer"><rect x="{side_x}" y="{fixture["y"]}" width="{half}" '
                    f'height="{fixture["height"]}" fill="white" fill-opacity="0.001" '
                    f'pointer-events="all"><title>{html.escape(fid)} · Side {side}</title></rect></a>'
                )
    d_open=f'<a href="?page={quote(page)}&area=D" target="_self">' if interactive else ''
    e_open=f'<a href="?page={quote(page)}&area=E" target="_self">' if interactive else ''
    close='</a>' if interactive else ''
    out.append(f'{d_open}<rect x="35" y="405" width="250" height="52" rx="10" fill="#fff6e7" stroke="{AREA_COLOURS["D"]}" stroke-width="3"/><text x="160" y="437" text-anchor="middle" fill="{AREA_COLOURS["D"]}" font-size="16" font-weight="750">AREA D · FOH STORAGE →</text>{close}')
    out.append(f'{e_open}<rect x="35" y="470" width="250" height="52" rx="10" fill="#f5effc" stroke="{AREA_COLOURS["E"]}" stroke-width="3"/><text x="160" y="502" text-anchor="middle" fill="{AREA_COLOURS["E"]}" font-size="16" font-weight="750">AREA E · CLEAR BOXES →</text>{close}')
    out.append('<text x="900" y="535" text-anchor="middle" fill="#526a82" font-size="15" font-weight="700">STORE FRONT</text><path d="M900 545v30m-8-10 8 10 8-10" stroke="#526a82" stroke-width="2" fill="none"/>')
    out.append('</svg>')
    return ''.join(out)

def foh_map_svg(highlight_locations=(), selected_location=None, page="Locations",show_active_labels=True,show_position_numbers=False,interactive=True):
    config=MAP_CONFIG["foh"]; canvas=config["canvas"]
    highlighted=set(highlight_locations); out=[f'<svg class="foh-svg" viewBox="0 0 {canvas["width"]} {canvas["height"]}" role="img" aria-label="Interactive Area D store map">',
      '<rect x="8" y="8" width="744" height="884" rx="16" fill="#fffcf5" stroke="#5d6870" stroke-width="3"/>']
    for item in config.get("fixtures",[]):
        tag="ellipse" if item.get("shape")=="ellipse" else "rect"
        if tag=="ellipse": out.append(f'<ellipse cx="{item["x"]+item["width"]/2}" cy="{item["y"]+item["height"]/2}" rx="{item["width"]/2}" ry="{item["height"]/2}" fill="#f1f4f5" stroke="#9aa7ae" stroke-width="2"/>')
        else: out.append(f'<rect x="{item["x"]}" y="{item["y"]}" width="{item["width"]}" height="{item["height"]}" rx="8" fill="#f1f4f5" stroke="#9aa7ae" stroke-width="2"/>')
    for position in config.get("positions",[]):
        location=position["location_id"]; active=location in highlighted or location==selected_location
        colour = "#176d52" if active else AREA_COLOURS["D"]
        href=f'?page={quote(page)}&area=D&location={quote(location)}'
        marker_radius=15 if active else (13 if show_position_numbers else 9)
        wrapper=f'<a href="{href}" target="_self">' if interactive else ''
        out.append(wrapper+f'<circle class="map-dot" cx="{position["x"]}" cy="{position["y"]}" r="{marker_radius}" fill="{colour}" stroke="white" stroke-width="3"/>')
        if show_position_numbers:
            out.append(f'<text x="{position["x"]}" y="{position["y"]+3.4}" text-anchor="middle" fill="white" font-size="9.5" font-weight="850" pointer-events="none">{html.escape(position["fixture"])}</text>')
        elif active and show_active_labels:
            out.append(f'<text x="{position["x"]+16}" y="{position["y"]-12}" fill="{colour}" font-size="15" font-weight="800">{html.escape(position["fixture"])}</text>')
        if interactive: out.append('</a>')
    out.append(f'<text x="380" y="34" text-anchor="middle" fill="{AREA_COLOURS["D"]}" font-size="19" font-weight="800">AREA D · FOH STORAGE</text>')
    out.append(f'<text x="380" y="880" text-anchor="middle" fill="{AREA_COLOURS["D"]}" font-size="17" font-weight="800">STORE ENTRANCE</text></svg>')
    return ''.join(out)

def render_maps(highlight_locations=(), selected_location=None, page="Locations", interactive=True):
    map_location=selected_location
    requested_fixture=st.query_params.get("fixture")
    requested_side=st.query_params.get("side")
    if requested_fixture and requested_side:
        fixture_rows=fixture_locations(requested_fixture)
        side_row=next((row for row in fixture_rows if (location_parts(row["location_id"]) or {}).get("side")==requested_side),None)
        if side_row: map_location=side_row["location_id"]
    elif not map_location and requested_fixture:
        fixture_rows=fixture_locations(requested_fixture)
        map_location=fixture_rows[0]["location_id"] if fixture_rows else None
    default="Store map (FOH)" if (selected_location or "").startswith("FOH-D-") else "BOH overview"
    if any(str(value).startswith("FOH-D-") for value in highlight_locations): default="Store map (FOH)"
    view=st.radio("MAP VIEW",["BOH overview","Store map (FOH)"],index=1 if default.startswith("Store") else 0,horizontal=True,key=f"map_view_{page}")
    if view=="BOH overview":
        selected_area=(location_parts(map_location) or {}).get("area")
        selected_fixture=fixture_id(map_location)
        if selected_area:
            fixtures=[item for item in MAP_CONFIG.get("fixtures",[]) if item["area"]==selected_area]
            if interactive:
                chips=''.join(f'<a class="mobile-fixture-chip {"active" if item["id"]==selected_fixture else ""}" href="?page={quote(page)}&area={selected_area}&fixture={quote(item["id"])}" target="_self">{html.escape(item["label"])}</a>' for item in fixtures)
            else:
                chips=''.join(f'<span class="mobile-fixture-chip {"active" if item["id"]==selected_fixture else ""}">{html.escape(item["label"])}</span>' for item in fixtures)
            st.markdown(f'<div class="mobile-map-context" style="--area:{AREA_COLOURS[selected_area]}"><b>Area {selected_area}</b><span>Choose a fixture</span><div>{chips}</div></div>',unsafe_allow_html=True)
        if page=="Scan & Update" and not interactive:
            with st.container(key="fast_boh_map"):
                st.markdown('<div class="floor-map-shell">'+boh_map_svg(highlight_locations,map_location,page,interactive=False)+'</div>',unsafe_allow_html=True)
                for fixture in MAP_CONFIG.get("fixtures",[]):
                    safe_id=re.sub(r"[^A-Za-z0-9_]","_",fixture["id"])
                    if str(fixture.get("label","")).upper().startswith("M"):
                        for side in ("2","1"):
                            st.button(
                                f"Select {fixture['id']} Side {side}",
                                key=f"map_fixture_{safe_id}_S{side}",
                                on_click=choose_scan_fixture,
                                args=(fixture["id"],side),
                            )
                    else:
                        st.button(
                            f"Select {fixture['id']}",
                            key=f"map_fixture_{safe_id}",
                            on_click=choose_scan_fixture,
                            args=(fixture["id"],),
                        )
                st.button("Open Area D FOH map",key="map_area_D",on_click=choose_scan_map_area,args=("D",))
                st.button("Open Area E clear boxes",key="map_area_E",on_click=choose_scan_map_area,args=("E",))
        else:
            st.markdown('<div class="floor-map-shell">'+boh_map_svg(highlight_locations,map_location,page,interactive=interactive)+'</div>',unsafe_allow_html=True)
    else:
        if page=="Scan & Update" and not interactive:
            with st.container(key="fast_foh_map"):
                st.markdown(foh_map_svg(highlight_locations,selected_location,page,interactive=False),unsafe_allow_html=True)
                for position in MAP_CONFIG["foh"].get("positions",[]):
                    safe_id=re.sub(r"[^A-Za-z0-9_]","_",position["fixture"])
                    st.button(
                        f"Activate {position['fixture']}",
                        key=f"map_foh_{safe_id}",
                        on_click=choose_scan_foh_location,
                        args=(position["location_id"],),
                    )
        else:
            st.markdown(foh_map_svg(highlight_locations,selected_location,page),unsafe_allow_html=True)
    st.caption("Click a fixture to inspect its grid. On the FOH map, click a position to open its contents.")
    return view

def fixture_locations(fid):
    area,fixture=fid.split("-",1)
    return query("""select location_id,display_name from location_metadata where active and location_id like %s order by location_id""",(f"BOH-{area}-{fixture}-%",))

def product_front_view_html(fid,highlight_locations):
    """Compact read-only fixture front view with every product location lit."""
    parsed=[(row,location_parts(row["location_id"])) for row in fixture_locations(fid)]
    parsed=[item for item in parsed if item[1]]
    if not parsed: return ""
    active=set(highlight_locations); area,fixture=fid.split("-",1); colour=AREA_COLOURS[area]
    highlighted_sides=sorted({parts["side"] for row,parts in parsed if row["location_id"] in active})
    sides=highlighted_sides or sorted({parts["side"] for _,parts in parsed})[:1]
    panels=[]
    for side in sides:
        side_rows=[item for item in parsed if item[1]["side"]==side]
        columns=sorted({int(parts["column"]) for _,parts in side_rows})
        levels=sorted({int(parts["level"]) for _,parts in side_rows},reverse=True)
        registered={row["location_id"] for row,_ in side_rows}
        head=''.join(f'<th>C{column}</th>' for column in columns)
        body=[]
        for level in levels:
            cells=[]
            for column in columns:
                code=f"BOH-{area}-{fixture}-S{side}-C{column}-L{level:02d}"
                if code not in registered: cells.append('<td class="missing">—</td>')
                elif code in active: cells.append(f'<td class="product-hit" style="background:{colour};border-color:{colour}"><b>PRODUCT</b><small>C{column} · L{level:02d}</small></td>')
                else: cells.append(f'<td><span>·</span><small>C{column} · L{level:02d}</small></td>')
            body.append(f'<tr><th>L{level:02d}</th>{"".join(cells)}</tr>')
        panels.append(f'<section class="mini-face"><div class="mini-face-title">Area {area} · {fixture} · Side {side}</div><table><thead><tr><th>Level</th>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></section>')
    return '<div class="mini-front-wrap">'+''.join(panels)+'</div>'

def render_product_front_views(highlight_locations):
    fixtures=[]
    for location in highlight_locations:
        fid=fixture_id(location)
        if fid and fid not in fixtures: fixtures.append(fid)
    if not fixtures: return
    st.markdown("#### Fixture front view")
    st.caption("Every highlighted cell is a current picking location for this product.")
    columns=st.columns(min(2,len(fixtures)))
    for index,fid in enumerate(fixtures):
        with columns[index % len(columns)]:
            st.markdown(product_front_view_html(fid,highlight_locations),unsafe_allow_html=True)

def render_compartment_grid(fid, selected_location=None, page="Locations",activate_scan=False,selection_key=None,preferred_side=None):
    rows=fixture_locations(fid)
    parsed=[(row,location_parts(row["location_id"])) for row in rows]
    parsed=[item for item in parsed if item[1]]
    if not parsed:
        st.info("No exact compartments are registered for this fixture."); return
    area,fixture=fid.split("-",1); colour=AREA_COLOURS[area]
    with st.container(key=f"compartment_grid_{area}"):
        st.markdown(f"#### Compartment grid · Area {area} / {fixture}")
        side_values=sorted({p["side"] for _,p in parsed})
        side_key=f"side_{fid}"
        selected_side=(location_parts(selected_location) or {}).get("side")
        requested_side=st.query_params.get("side")
        context_side=preferred_side or requested_side or selected_side
        context_token=(fid,selected_location,preferred_side,requested_side)
        marker_key=f"_side_context_{fid}"
        if context_side in side_values and st.session_state.get(marker_key)!=context_token:
            st.session_state[side_key]=context_side
            st.session_state[marker_key]=context_token
        elif st.session_state.get(side_key) not in side_values:
            st.session_state[side_key]=side_values[0]
        radio_options={}
        if page=="Scan & Update":
            radio_options={"on_change":remember_scan_fixture_side,"args":(fid,)}
        side=st.radio("Face",side_values,horizontal=True,key=side_key,**radio_options)
        side_rows=[item for item in parsed if item[1]["side"]==side]
        columns=sorted({int(p["column"]) for _,p in side_rows})
        levels=sorted({int(p["level"]) for _,p in side_rows},reverse=True)
        header=st.columns([.55]+[1]*len(columns)); header[0].markdown("**Level**")
        for cell,column in zip(header[1:],columns): cell.markdown(f"**C{column}**")
        by_code={row["location_id"]:row for row,_ in side_rows}
        for level in levels:
            cells=st.columns([.55]+[1]*len(columns)); cells[0].markdown(f"**L{level:02d}**")
            for cell,column in zip(cells[1:],columns):
                code=f"BOH-{area}-{fixture}-S{side}-C{column}-L{level:02d}"
                if code in by_code:
                    label="ACTIVE" if code==selected_location else "Select"
                    button_args=dict(label=label,key=f"grid_{code}",use_container_width=True,type="primary" if code==selected_location else "secondary")
                    if selection_key:
                        cell.button(**button_args,on_click=choose_grid_destination,args=(selection_key,code))
                    elif activate_scan:
                        cell.button(**button_args,on_click=activate_scan_destination,args=(code,))
                    elif cell.button(**button_args):
                        st.query_params["page"]=page; st.query_params["area"]=area; st.query_params["location"]=code; st.query_params["fixture"]=fid; st.rerun()
                else: cell.write("—")
        behaviour=("Click an exact cell to choose it as the box's physical host." if selection_key else ("Click an exact cell to activate it immediately as the scanning destination." if page=="Scan & Update" else "Exact cells open the location for inspection without changing the scan destination."))
        st.markdown(f'<div class="map-note" style="border-left-color:{colour}">Selected face: Side {side}. {behaviour}</div>',unsafe_allow_html=True)

banner_page=st.query_params.get("page","Home")
if banner_page=="Deployment status": banner_page="Home"
if banner_page=="Help & Demo": banner_page="How it works"
if banner_page not in ("Home","Find Product","Scan & Update","Locations","Reports","How it works"): banner_page="Home"
banner_context=html.escape(banner_page)
st.markdown('<div id="boh-banner-anchor" aria-hidden="true"></div>',unsafe_allow_html=True)
st.markdown(f"""<style>
:root{{color-scheme:light!important}}
html,body,.stApp,[data-testid="stAppViewContainer"],[data-testid="stMain"]{{background:#f7f8fa!important;color:{NAVY}!important;color-scheme:light!important}}
[data-testid="stHeader"],header{{background:#f7f8fa!important;color:{NAVY}!important}}
[data-testid="stToolbar"],[data-testid="stToolbar"] button{{color:{NAVY}!important}}
[data-testid="stToolbar"] svg,header svg{{fill:{NAVY}!important;color:{NAVY}!important}}
#boh-banner-anchor,#scanner-dock-anchor{{height:1px;width:1px;pointer-events:none}}
@keyframes boh-float{{0%,100%{{transform:translateY(0)}}50%{{transform:translateY(-4px)}}}}
@keyframes boh-pin-one{{0%,100%{{transform:translate(0,0) rotate(0)}}38%{{transform:translate(-3px,-6px) rotate(-1deg)}}72%{{transform:translate(2px,-2px) rotate(.7deg)}}}}
@keyframes boh-pin-two{{0%,100%{{transform:translate(0,-1px) rotate(0)}}34%{{transform:translate(3px,3px) rotate(1deg)}}70%{{transform:translate(-2px,-5px) rotate(-.7deg)}}}}
@keyframes boh-radar{{0%{{opacity:.55;transform:scale(.35)}}75%,100%{{opacity:0;transform:scale(2.25)}}}}
@keyframes boh-sweep{{0%,18%{{transform:translateX(-125%) skewX(-18deg);opacity:0}}32%{{opacity:1}}82%{{opacity:.85}}100%{{transform:translateX(420%) skewX(-18deg);opacity:0}}}}
.boh-header{{position:relative;isolation:isolate;min-height:104px;padding:.85rem 1.25rem;background:linear-gradient(115deg,#fff 0%,#fff 58%,#f1faf6 100%);border-radius:15px;border:1px solid #dce6e1;margin-bottom:.65rem;display:flex;align-items:center;justify-content:space-between;overflow:hidden;box-shadow:0 8px 24px rgba(35,56,75,.045)}}
.boh-context-label{{display:none;align-items:center;gap:.45rem;color:{GREEN};font-size:.84rem;font-weight:800;white-space:nowrap}}.boh-context-label:before{{content:"";display:block;width:1px;height:22px;background:#cad8d2;margin:0 .25rem}}
.boh-compact-rail{{position:fixed;top:3.1rem;left:50%;width:min(1540px,calc(100vw - 3rem));height:42px;z-index:995;display:flex;align-items:center;padding:.25rem .75rem;background:rgba(255,255,255,.965);border:1px solid #dce6e1;border-top:0;border-left:5px solid {GREEN};border-radius:0 0 11px 11px;box-shadow:0 9px 24px rgba(35,56,75,.14);backdrop-filter:blur(12px);opacity:0;pointer-events:none;transform:translate(-50%,-135%);transition:transform .38s cubic-bezier(.2,.78,.22,1),opacity .26s ease;will-change:transform,opacity}}
.boh-compact-rail.visible{{opacity:1;pointer-events:auto;transform:translate(-50%,0)}}.compact-brand{{display:flex;align-items:center;gap:.55rem;min-width:0}}.compact-logo{{width:27px;height:27px;display:grid;place-items:center}}.compact-logo .product-logo{{width:25px;height:25px}}.compact-title{{font-size:.88rem;font-weight:820;color:{NAVY};white-space:nowrap}}.compact-divider{{width:1px;height:22px;background:#cad8d2;margin:0 .18rem}}.compact-section{{font-size:.84rem;font-weight:800;color:{GREEN};white-space:nowrap}}
.boh-header:before{{content:"";position:absolute;inset:0 auto 0 0;width:5px;background:linear-gradient(180deg,#176d52,#49a47f);z-index:3}}
.boh-header:after{{content:"";position:absolute;inset:-12%;z-index:0;pointer-events:none;background:radial-gradient(circle at 68% 34%,rgba(57,165,124,.12),transparent 29%),radial-gradient(circle at 91% 70%,rgba(11,94,168,.07),transparent 24%),repeating-linear-gradient(135deg,rgba(23,109,82,.025) 0 1px,transparent 1px 18px);opacity:.9;transform:translate3d(0,var(--boh-scroll-offset,0px),0) scale(1.04);transition:transform .08s linear;will-change:transform}}
.boh-brand{{display:flex;align-items:center;gap:.78rem;min-width:0;position:relative;z-index:4}}
.boh-logo-tile{{width:46px;height:46px;display:grid;place-items:center;flex:0 0 auto}}
.product-logo{{width:42px;height:42px;display:block;overflow:visible;flex:0 0 auto}}.product-parcel-top{{fill:#eef7f2}}.product-parcel-line{{fill:none;stroke:{GREEN};stroke-width:2;stroke-linecap:round;stroke-linejoin:round}}.product-pin{{fill:{GREEN}}}.product-pin-hole{{fill:white}}
.boh-identity-copy{{padding-left:.78rem;border-left:1px solid #d7e3de;min-width:0}}
.boh-kicker{{display:flex;align-items:center;gap:.38rem;color:{GREEN};font-size:.64rem;font-weight:850;letter-spacing:.12em;text-transform:uppercase;margin-bottom:.22rem}}
.boh-kicker i{{display:block;width:15px;height:2px;border-radius:2px;background:{GREEN}}}
.boh-title{{color:{NAVY};font-size:1.55rem;font-weight:800;line-height:1.08;margin:0;letter-spacing:-.015em}}
.boh-subtitle{{color:#65788b;font-size:.86rem;margin-top:.22rem}}
.boh-spatial-art{{position:absolute;right:.55rem;bottom:-.3rem;width:min(38%,515px);height:110px;z-index:1;pointer-events:none;user-select:none;opacity:.94;overflow:hidden;transform:translate3d(0,var(--boh-art-offset,0px),0);transition:transform .08s linear;will-change:transform}}
.boh-spatial-art svg{{width:100%;height:100%;overflow:visible;filter:drop-shadow(0 9px 12px rgba(35,56,75,.08))}}
.spatial-grid{{fill:rgba(23,109,82,.035);stroke:#b8d1c7;stroke-width:1.2}}
.rack>path{{fill:#f8fbfa;stroke:#809c92;stroke-width:1.2}}.rack .shelf-line{{fill:none;stroke:#9fb5ad}}
.rack-back{{opacity:.78}}.rack-front{{animation:boh-float 6s ease-in-out infinite}}
.rack .active-box{{fill:#39a57c;stroke:#176d52}}.rack .active-box-dark{{fill:#176d52;stroke:#0f513d}}
.rack .neutral-box{{fill:#dce8e3;stroke:#78968b}}.rack .neutral-box-side{{fill:#b9cec6;stroke:#78968b}}
.rack-back{{translate:0 var(--boh-rack-back-offset,0px);transition:translate .08s linear}}.rack-front{{translate:0 var(--boh-rack-front-offset,0px);animation-duration:7.5s;animation-timing-function:cubic-bezier(.45,0,.2,1)}}
.spatial-pin{{fill:#176d52;stroke:white;stroke-width:1.6;transform-box:fill-box;transform-origin:center;translate:0 var(--boh-pin-offset,0px);transition:translate .08s linear}}.pin-one{{animation:boh-pin-one 5.8s cubic-bezier(.45,0,.2,1) infinite}}.pin-two{{animation:boh-pin-two 6.7s cubic-bezier(.45,0,.2,1) -2.4s infinite}}
.spatial-pin circle:not(.pin-pulse){{fill:white;stroke:none}}.spatial-pin .pin-pulse{{fill:none;stroke:#39a57c;stroke-width:2;transform-box:fill-box;transform-origin:center;animation:boh-radar 2.5s ease-out infinite}}.spatial-pin .pin-delay{{animation-delay:1.2s}}
.boh-scan-beam{{position:absolute;z-index:3;top:0;bottom:0;left:0;width:18%;background:linear-gradient(90deg,transparent,rgba(60,184,139,.12),transparent);animation:boh-sweep 8s ease-in-out infinite;pointer-events:none;opacity:0;mask-image:linear-gradient(90deg,transparent 0 48%,#000 64% 91%,transparent 100%);animation-delay:1.2s}}
.read-only{{background:#eef7f2;color:{NAVY}!important;border-left:5px solid {GREEN};padding:.7rem 1rem;border-radius:8px;margin:.5rem 0 1rem}}
.session-row{{display:flex;justify-content:flex-end;margin:.15rem 0 .45rem}}
.session-pill{{display:inline-flex;align-items:center;gap:.38rem;background:white;border:1px solid #dce3e6;border-radius:999px;padding:.3rem .65rem;color:#526a82;font-size:.78rem;font-weight:750}}
.session-pill.unlocked{{background:#eef7f2;border-color:#b9decd;color:{GREEN}}}.session-pill svg{{width:15px;height:15px;stroke:currentColor}}
.home-label{{color:#526a82;font-size:.72rem;font-weight:800;letter-spacing:.09em;margin:.55rem 0 .35rem}}
.home-metrics{{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:.65rem;margin:.75rem 0}}
.home-metric{{background:linear-gradient(145deg,#fff,#f7faf9);border:1px solid #dce3e6;border-radius:12px;padding:.72rem .8rem;display:flex;align-items:center;gap:.68rem;min-height:82px;box-shadow:5px 5px 13px rgba(35,56,75,.07),-5px -5px 13px rgba(255,255,255,.9)}}
.home-metric svg{{width:28px;height:28px;stroke:{GREEN};fill:none;stroke-width:1.8;flex:0 0 auto}}.home-metric.warning svg{{stroke:#b56608}}
.home-metric span{{display:block;color:#526a82;font-size:.78rem}}.home-metric strong{{display:block;color:{NAVY};font-size:1.45rem;line-height:1.05;margin-top:.12rem}}
.data-health{{margin-top:.55rem;padding:.6rem .75rem;background:white;border-top:1px solid #dce3e6;color:#526a82;font-size:.86rem}}.data-health b{{color:{NAVY}}}.data-health.review{{border-left:4px solid #b56608;background:#fffaf0}}
.home-section-title{{font-size:1rem;font-weight:800;color:{NAVY};margin:.9rem 0 .45rem}}.home-map-card,.coverage-card{{background:white;border:1px solid #dce3e6;border-radius:14px;padding:.75rem;box-shadow:0 7px 18px rgba(35,56,75,.05)}}.home-map-card .floor-svg{{max-height:360px}}
.coverage-row{{display:grid;grid-template-columns:72px 1fr 92px;gap:.65rem;align-items:center;padding:.58rem .15rem;border-bottom:1px solid #edf1f2}}.coverage-row:last-of-type{{border-bottom:0}}.coverage-area{{font-size:.78rem;font-weight:850;color:var(--area)!important}}.coverage-track{{height:9px;background:#edf1f2;border-radius:999px;overflow:hidden}}.coverage-fill{{display:block;height:100%;width:var(--coverage);background:var(--area);border-radius:999px;min-width:3px}}.coverage-value{{font-size:.72rem;color:#526a82!important;text-align:right}}.coverage-insight{{margin-top:.7rem;padding:.65rem .75rem;background:#f3f8f6;border-left:5px solid {GREEN};border-radius:6px;font-size:.8rem;color:#526a82!important}}.coverage-insight b{{color:{GREEN}!important}}
.home-overview-intro{{display:flex;justify-content:space-between;align-items:end;gap:1rem;margin:.9rem 0 .2rem}}.home-overview-intro small{{display:block;color:{GREEN}!important;font-size:.65rem;font-weight:850;letter-spacing:.11em;margin-bottom:.25rem}}.home-overview-intro h2{{font-size:1.35rem;margin:0}}.home-overview-intro p{{color:#526a82!important;font-size:.84rem;line-height:1.45;margin:.25rem 0 0;max-width:800px}}
.home-capabilities{{background:white;border:1px solid #dce3e6;border-radius:14px;padding:.75rem;box-shadow:0 7px 18px rgba(35,56,75,.05)}}.home-capability{{display:grid;grid-template-columns:30px 1fr;gap:.65rem;padding:.68rem .25rem;border-bottom:1px solid #edf1f2;align-items:start}}.home-capability:last-of-type{{border-bottom:0}}.home-capability svg{{width:23px;height:23px;stroke:{GREEN};fill:none;stroke-width:1.8}}.home-capability b{{display:block;color:{NAVY}!important;font-size:.85rem;margin-bottom:.15rem}}.home-capability p{{margin:0;color:#526a82!important;font-size:.76rem;line-height:1.4}}.home-promise{{margin-top:.7rem;padding:.7rem .75rem;background:#eef7f2;border-left:5px solid {GREEN};border-radius:7px}}.home-promise small{{display:block;color:{GREEN}!important;font-size:.64rem;font-weight:850;letter-spacing:.09em;margin-bottom:.2rem}}.home-promise p{{margin:0;color:{NAVY}!important;font-size:.8rem;line-height:1.4}}
.st-key-main_navigation [data-testid="stHorizontalBlock"]{{display:grid!important;grid-template-columns:repeat(6,minmax(0,1fr))!important;gap:.7rem!important;width:100%!important}}
.st-key-main_navigation [data-testid="stHorizontalBlock"]>[data-testid="stColumn"],.st-key-main_navigation [data-testid="stHorizontalBlock"]>[data-testid="column"]{{width:100%!important;min-width:0!important;max-width:none!important;flex:unset!important}}
.st-key-main_navigation [data-testid="stButton"],.st-key-main_navigation [data-testid="stButton"]>div,.st-key-main_navigation button{{display:flex!important;min-height:48px!important;width:100%!important;max-width:none!important;white-space:nowrap!important}}
.st-key-main_navigation button{{display:flex!important;justify-content:center!important;align-items:center!important;gap:.38rem!important}}
.st-key-main_navigation [data-testid="stBaseButton-primary"]{{position:relative!important;overflow:hidden!important;background:linear-gradient(135deg,#176d52,#145f48)!important;border-color:#176d52!important;box-shadow:0 7px 17px rgba(23,109,82,.17),inset 0 1px 0 rgba(255,255,255,.18)!important}}
.st-key-main_navigation [data-testid="stBaseButton-primary"] p,.st-key-main_navigation [data-testid="stBaseButton-primary"] span,.st-key-main_navigation [data-testid="stBaseButton-primary"] svg{{position:relative;z-index:2;color:white!important;fill:currentColor!important}}
.st-key-fast_boh_map,.st-key-fast_foh_map{{position:relative!important;width:100%!important}}
.st-key-fast_boh_map>.stElementContainer,.st-key-fast_foh_map>.stElementContainer{{margin:0!important}}
{MAP_OVERLAY_CSS}
.scan-active{{background:white;border:1px solid #dce3e6;border-left:7px solid {GREEN};padding:.75rem 1rem;border-radius:0 10px 10px 0;margin:.35rem 0 .75rem}}.scan-active h3{{margin:.15rem 0;color:{NAVY}}}.scan-active small{{color:#526a82;font-weight:750;letter-spacing:.06em}}
.st-key-scanner_dock{{position:relative;background:#f7f8fa;border:1px solid #bfd4ca;border-top:4px solid {GREEN};border-radius:14px;padding:.65rem .8rem .55rem;margin:.55rem 0 1rem;box-shadow:0 8px 22px rgba(35,56,75,.08)}}
.st-key-scanner_dock.scanner-floating{{position:fixed!important;left:50%!important;right:auto!important;bottom:.65rem!important;top:auto!important;transform:translateX(-50%)!important;width:min(610px,calc(100vw - 2rem))!important;z-index:999!important;display:grid!important;grid-template-columns:minmax(110px,190px) minmax(280px,1fr)!important;gap:.4rem!important;align-items:center!important;padding:.34rem .42rem!important;margin:0!important;background:rgba(247,248,250,.975);border-top-width:3px!important;box-shadow:0 12px 28px rgba(35,56,75,.16);backdrop-filter:blur(12px)}}
.st-key-scanner_dock [data-testid="stForm"]{{background:white;border:1px solid #d7e2de;border-radius:11px;padding:.55rem .65rem!important}}
.st-key-scanner_dock [data-testid="stTextInput"] input{{min-height:3rem!important;font-size:1.02rem!important;border:2px solid #a9c9bb!important;background:#fff!important;box-shadow:0 0 0 4px rgba(23,109,82,.06)!important}}
.st-key-scanner_dock.scanner-floating .scanner-ready{{padding:.3rem .45rem!important;margin:0!important;min-height:2.45rem!important;max-width:190px!important;overflow:hidden!important}}
.st-key-scanner_dock.scanner-floating .scanner-ready>div>span,.st-key-scanner_dock.scanner-floating .scanner-ready>span{{display:none!important}}
.st-key-scanner_dock.scanner-floating .scanner-ready strong{{display:block!important;max-width:170px!important;overflow:hidden!important;text-overflow:ellipsis!important;white-space:nowrap!important;font-size:.7rem!important;line-height:1.2!important}}
.st-key-scanner_dock.scanner-floating .scan-last{{display:none!important}}
.st-key-scanner_dock.scanner-floating [data-testid="stForm"]{{display:block!important;padding:.24rem .3rem!important;margin:0!important}}
.st-key-scanner_dock.scanner-floating [data-testid="stForm"]>[data-testid="stElementContainer"]{{margin:0!important}}
.st-key-scanner_dock.scanner-floating [data-testid="stWidgetLabel"]{{display:none!important}}
.st-key-scanner_dock.scanner-floating [data-testid="stTextInput"] input{{min-height:2.45rem!important;font-size:.86rem!important;box-shadow:none!important}}
.st-key-scanner_dock.scanner-floating [data-testid="stFormSubmitButton"],.st-key-scanner_dock.scanner-floating form button{{display:none!important}}
.scanner-ready{{display:flex;align-items:center;justify-content:space-between;gap:.7rem;background:#eef7f2;border-left:6px solid var(--scan-colour);border-radius:8px;padding:.58rem .72rem;margin:0 0 .55rem}}
.scanner-ready strong{{display:block;color:var(--scan-colour)!important;font-size:.98rem}}.scanner-ready span{{color:#526a82!important;font-size:.74rem}}.scanner-ready code{{color:{NAVY};font-weight:800}}
.scanner-empty{{background:#fff8e9;border-left-color:#b56608}}.scanner-empty strong{{color:#8f5007!important}}
.scan-last{{font-size:.78rem;color:#526a82;margin:.1rem 0 .35rem}}.scan-last b{{color:{NAVY}}}
.guide-intro{{max-width:900px;color:#526a82!important;font-size:.95rem;line-height:1.55;margin:.1rem 0 .9rem}}
.help-grid{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.7rem;margin:.7rem 0 1rem}}.help-card{{position:relative;background:white;border:1px solid #dce3e6;border-radius:14px;padding:1rem;min-height:170px;box-shadow:0 7px 18px rgba(35,56,75,.06);overflow:hidden}}.help-card:after{{content:"";position:absolute;inset:auto -30px -35px auto;width:100px;height:100px;border-radius:50%;background:rgba(23,109,82,.045)}}.help-card b{{display:block;color:{GREEN}!important;margin:.4rem 0 .35rem;font-size:1rem}}.help-card p{{font-size:.86rem;line-height:1.45;margin:0;color:#526a82!important}}.help-step{{display:inline-grid;place-items:center;width:25px;height:25px;border-radius:50%;background:#eef7f2;color:{GREEN}!important;font-weight:850;vertical-align:middle}}.help-icon{{width:32px;height:32px;float:right;stroke:{GREEN};fill:none;stroke-width:1.8;position:relative;z-index:2}}
.guide-visual{{background:white;border:1px solid #dce3e6;border-radius:14px;padding:.75rem;box-shadow:0 6px 18px rgba(35,56,75,.05)}}.guide-visual-title{{font-weight:800;color:{NAVY};margin:0 0 .35rem}}.guide-visual-note{{color:#65788b;font-size:.8rem;margin-top:.35rem}}
.guide-detail{{display:grid;grid-template-columns:52px 1fr;gap:.8rem;align-items:start;background:linear-gradient(135deg,#fff,#f4faf7);border:1px solid #d6e5de;border-left:6px solid {GREEN};border-radius:10px;padding:.85rem 1rem;margin:.7rem 0}}.guide-detail svg{{width:38px;height:38px;stroke:{GREEN};fill:none;stroke-width:1.7}}.guide-detail b{{display:block;color:{GREEN}!important;margin-bottom:.25rem}}.guide-detail p{{margin:0;color:#526a82!important;line-height:1.45}}
.creator-credit-card{{display:flex;align-items:center;gap:.8rem;margin:1.1rem 0 .2rem;padding:.8rem 1rem;background:#eef7f2;border-radius:10px;border:1px solid #d6e5de}}.creator-credit-card .creator-logo{{width:38px;height:38px;object-fit:contain;flex:0 0 auto}}.creator-credit-card small{{display:block;color:#65788b!important;font-size:.65rem;letter-spacing:.08em}}.creator-credit-card b{{display:block;color:{NAVY}!important;font-size:.9rem;margin:.1rem 0}}.creator-credit-card p{{margin:0;color:#526a82!important;font-size:.74rem}}
.home-creator-footer{{display:flex;align-items:center;justify-content:center;gap:.65rem;margin:1.25rem 0 .15rem;padding:.75rem 1rem;border-top:1px solid #dbe5e0;color:#65788b}}.home-creator-footer .creator-logo{{width:28px;height:28px;object-fit:contain;flex:0 0 auto}}.home-creator-footer span{{font-size:.72rem;letter-spacing:.015em}}.home-creator-footer b{{color:{NAVY}!important;font-weight:700}}@media(max-width:640px){{.home-creator-footer{{justify-content:flex-start;padding:.7rem .2rem}}.home-creator-footer span{{font-size:.68rem}}}}
h1,h2,h3,h4,h5,h6,p,span,li,[data-testid="stCaptionContainer"]{{color:{NAVY}}}
[data-testid="stWidgetLabel"] p,[data-testid="stRadio"] label p,[data-testid="stSelectbox"] label p,[data-testid="stTextInput"] label p{{color:#526a82!important;font-weight:650!important}}
[data-testid="stRadio"] div[role="radiogroup"] label{{background:white!important;border:1px solid #dce3e6!important;border-radius:9px!important;padding:.42rem .65rem!important;margin:.08rem!important}}
[data-testid="stRadio"] div[role="radiogroup"] label:has(input:checked){{background:#eef7f2!important;border-color:{GREEN}!important}}
[data-testid="stRadio"] div[role="radiogroup"] label:has(input:checked) p{{color:{GREEN}!important;font-weight:750!important}}
div[data-baseweb="select"]>div,[data-testid="stTextInput"] input{{background:#fbfcfc!important;color:{NAVY}!important;border-color:#cfd8dd!important;-webkit-text-fill-color:{NAVY}!important;box-shadow:inset 2px 2px 5px rgba(35,56,75,.06),inset -2px -2px 5px rgba(255,255,255,.95)!important}}
div[data-baseweb="select"] svg{{fill:{NAVY}!important}}
div[role="listbox"],div[role="option"]{{background:white!important;color:{NAVY}!important}}
div[role="option"]:hover,div[role="option"][aria-selected="true"]{{background:#eef7f2!important;color:{GREEN}!important}}
[data-testid="stTextInput"] input::placeholder{{color:#8a99a5!important;-webkit-text-fill-color:#8a99a5!important}}
[data-testid="InputInstructions"]{{display:none!important}}
[data-testid="stTextInput"] input[type="password"]{{padding-right:3rem!important}}
[data-testid="stMetric"]{{background:linear-gradient(145deg,#fff,#f7f9f9);border:1px solid #e2e7eb;padding:.7rem 1rem;border-radius:12px;box-shadow:4px 4px 11px rgba(35,56,75,.055),-4px -4px 11px rgba(255,255,255,.9)}}
[data-testid="stMetric"] *{{color:{NAVY}!important}}
.floor-svg,.foh-svg{{width:100%;height:auto;max-height:520px;background:white;border:1px solid #e2e7eb;border-radius:14px;padding:.45rem}}
.floor-map-shell{{width:100%;overflow-x:auto;overscroll-behavior-inline:contain}}
.mobile-map-context{{display:none}}
.map-hit,.map-dot{{cursor:pointer;transition:filter .15s ease,opacity .15s ease}}.map-hit:hover,.map-dot:hover{{filter:brightness(.88)}}
.map-note{{background:white;color:{NAVY};border-left:5px solid #526a82;padding:.65rem .8rem;border-radius:7px;margin-top:.6rem}}
.mini-front-wrap{{display:grid;gap:.7rem}}.mini-face{{background:linear-gradient(145deg,#fff,#f8faf9);border:1px solid #dce3e6;border-radius:12px;padding:.65rem;overflow:hidden;box-shadow:4px 4px 12px rgba(35,56,75,.055),-4px -4px 12px rgba(255,255,255,.9)}}.mini-face-title{{font-weight:800;color:{NAVY};margin:0 0 .45rem}}.mini-face table{{border-collapse:separate;border-spacing:4px;width:100%;table-layout:fixed}}.mini-face th{{font-size:.72rem;color:#526a82;text-align:center}}.mini-face td{{height:39px;background:#f1f4f5;border:1px solid #d6dee2;border-radius:5px;text-align:center;color:{NAVY};font-size:.78rem}}.mini-face td span{{font-size:1.05rem}}.mini-face td small{{display:block;font-size:.58rem;color:#738494}}.mini-face td.product-hit,.mini-face td.product-hit small{{color:white!important}}.mini-face td.product-hit b{{font-size:.65rem;letter-spacing:.03em}}.mini-face td.missing{{background:#fafafa;color:#b7c0c5}}
button,[data-testid="stBaseButton-secondary"]{{color:{NAVY}!important;background:linear-gradient(145deg,#fff,#f5f7f7)!important;border-color:#d3dce0!important;box-shadow:3px 3px 8px rgba(35,56,75,.075),-3px -3px 8px rgba(255,255,255,.95),inset 0 0 0 rgba(35,56,75,0)!important;transition:transform .16s ease,box-shadow .16s ease,border-color .16s ease!important}}
button:hover,[data-testid="stBaseButton-secondary"]:hover{{transform:translateY(-1px);border-color:#aebfc5!important;box-shadow:5px 5px 11px rgba(35,56,75,.09),-4px -4px 10px rgba(255,255,255,.98)!important}}
button:active,[data-testid="stBaseButton-secondary"]:active{{transform:translateY(0);box-shadow:inset 2px 2px 5px rgba(35,56,75,.11),inset -2px -2px 5px rgba(255,255,255,.9)!important}}
[data-testid="stBaseButton-primary"]{{color:white!important;background:{GREEN}!important;border-color:{GREEN}!important}}
[data-testid="stBaseButton-primary"] *{{color:white!important}}
.st-key-compartment_grid_A{{--area:#0b5ea8}}.st-key-compartment_grid_B{{--area:#087a49}}.st-key-compartment_grid_C{{--area:#a20a50}}
[class*="st-key-compartment_grid_"] .map-note{{border-left-color:var(--area)!important}}
[class*="st-key-compartment_grid_"] [data-testid="stBaseButton-primary"]{{background:var(--area)!important;border-color:var(--area)!important}}
[class*="st-key-compartment_grid_"] [data-testid="stRadio"] label:has(input:checked){{background:color-mix(in srgb,var(--area) 10%,white)!important;border-color:var(--area)!important}}
[class*="st-key-compartment_grid_"] [data-testid="stRadio"] label:has(input:checked) p{{color:var(--area)!important}}
.area-e-identity{{background:#f5effc;border-left:6px solid #7045a8;border-radius:8px;padding:.7rem .85rem;margin:.35rem 0}}
.area-e-identity b{{color:#7045a8!important}}.area-e-host{{margin-top:.45rem;padding:.48rem .65rem;border-left:5px solid var(--host);background:white;border-radius:5px}}
.st-key-product_search_empty{{max-width:900px;margin:1.5rem auto 2rem}}
.st-key-product_search_empty h2{{text-align:center}}
@media(max-width:700px){{
  .block-container{{padding:3.25rem .75rem 5rem!important;max-width:100%!important}}
  [data-testid="stHeader"]{{height:2.6rem!important}}
  .boh-header{{min-height:86px!important;padding:.68rem .75rem .68rem .9rem!important;border-radius:11px!important;margin-bottom:.55rem!important;background:linear-gradient(135deg,#fff 68%,#eef7f2)!important;overflow:hidden!important}}
  .boh-compact-rail{{top:3.75rem!important;left:.45rem!important;right:.45rem!important;width:auto!important;height:42px!important;padding:.25rem .55rem!important;border-radius:0 0 10px 10px!important;transform:translateY(-135%)!important}}
  .boh-compact-rail.visible{{transform:translateY(0)!important}}.compact-title,.compact-divider{{display:none!important}}.compact-section{{font-size:.82rem!important}}
  .boh-header:after{{opacity:.42!important;inset:-8%!important;transform:none!important}}
  .boh-brand{{width:100%!important;align-items:center!important}}
  .boh-logo-tile{{width:37px!important;height:37px!important;border-radius:9px!important}}
  .product-logo{{width:32px!important;height:32px!important}}
  .boh-identity-copy{{padding-left:.58rem!important}}
  .boh-kicker{{font-size:.52rem!important;letter-spacing:.08em!important;margin-bottom:.14rem!important}}
  .boh-kicker i{{width:10px!important}}
  .boh-title{{font-size:1.08rem!important;line-height:1.12!important;margin:0!important;white-space:nowrap!important}}
  .boh-subtitle{{font-size:.71rem!important;line-height:1.25!important;margin-top:.14rem!important;white-space:nowrap!important}}
  .boh-spatial-art{{display:none!important}}
  .session-row{{margin:.1rem 0 .5rem!important}}
  .st-key-main_navigation [data-testid="stHorizontalBlock"]{{grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:.4rem!important}}
  .st-key-main_navigation button{{min-height:43px!important;justify-content:flex-start!important;padding:.42rem .65rem!important;font-size:.83rem!important}}
  .st-key-scanner_dock [data-testid="stForm"]{{padding:.42rem!important}}
  .st-key-scanner_dock [data-testid="stTextInput"] input{{min-height:2.9rem!important;font-size:.97rem!important}}
  .st-key-scanner_dock.scanner-floating{{left:.45rem!important;right:.45rem!important;bottom:.4rem!important;transform:none!important;width:auto!important;grid-template-columns:minmax(88px,120px) minmax(0,1fr)!important;padding:.3rem!important;border-radius:12px!important}}
  .st-key-scanner_dock.scanner-floating .scanner-ready{{max-width:120px!important;padding:.25rem .32rem!important}}
  .st-key-scanner_dock.scanner-floating .scanner-ready strong{{max-width:105px!important;font-size:.62rem!important}}
  .st-key-scanner_dock.scanner-floating [data-testid="stForm"]{{padding:.2rem!important}}
  .st-key-scanner_dock.scanner-floating [data-testid="stTextInput"] input{{min-height:2.35rem!important;font-size:.78rem!important}}
  .scanner-ready{{padding:.48rem .58rem!important}}.scanner-ready strong{{font-size:.86rem!important}}.scanner-ready span{{font-size:.69rem!important}}
  .help-grid{{grid-template-columns:1fr!important}}
  .home-metrics{{grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:.5rem!important}}
  .home-metric{{min-height:72px!important;padding:.6rem!important}}
  .home-metric svg{{width:24px!important;height:24px!important}}
  .read-only{{font-size:.88rem!important;line-height:1.38!important;padding:.65rem .75rem!important}}
  h1{{font-size:1.7rem!important}} h2{{font-size:1.45rem!important}} h3{{font-size:1.2rem!important}}
  [data-testid="stRadio"] div[role="radiogroup"]{{display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:.35rem!important}}
  [data-testid="stRadio"] div[role="radiogroup"] label{{width:100%!important;margin:0!important;padding:.48rem .55rem!important}}
  [data-testid="stRadio"] div[role="radiogroup"] label p{{font-size:.86rem!important;line-height:1.2!important}}
  [data-testid="stHorizontalBlock"]{{gap:.65rem!important}}
  div[data-baseweb="select"]>div,[data-testid="stTextInput"] input{{min-height:2.8rem!important;font-size:1rem!important}}
  .floor-map-shell{{overflow:visible!important}}
  .floor-map-shell .floor-svg{{min-width:0!important;width:100%!important;max-width:100%!important;height:auto!important;max-height:none!important;border-radius:10px!important;padding:.25rem!important}}
  .foh-svg{{max-height:none!important;border-radius:10px!important}}
  .mobile-map-context{{display:block;background:white;border-left:5px solid var(--area);border-radius:8px;padding:.65rem;margin:.35rem 0 .55rem}}
  .mobile-map-context>b{{display:block;color:var(--area)!important;font-size:1rem}}.mobile-map-context>span{{display:block;color:#65788b;font-size:.75rem;margin:.1rem 0 .4rem}}
  .mobile-map-context>div{{display:flex;gap:.35rem;overflow-x:auto;padding-bottom:.2rem}}
  .mobile-fixture-chip{{flex:0 0 auto;text-decoration:none;color:{NAVY}!important;border:1px solid #cfd8dd;border-radius:7px;background:white;padding:.4rem .6rem;font-size:.82rem;font-weight:750}}
  .mobile-fixture-chip.active{{background:var(--area);border-color:var(--area);color:white!important}}
  [class*="st-key-compartment_grid_"] [data-testid="stHorizontalBlock"]{{display:flex!important;flex-direction:row!important;gap:.22rem!important;flex-wrap:nowrap!important;width:100%!important}}
  [class*="st-key-compartment_grid_"] [data-testid="stColumn"],[class*="st-key-compartment_grid_"] [data-testid="column"]{{display:block!important;min-width:0!important;width:0!important;flex:1 1 0!important}}
  [class*="st-key-compartment_grid_"] [data-testid="stColumn"]:first-child,[class*="st-key-compartment_grid_"] [data-testid="column"]:first-child{{width:42px!important;min-width:42px!important;max-width:42px!important;flex:0 0 42px!important}}
  [class*="st-key-compartment_grid_"] button{{min-width:0!important;width:100%!important;padding:.32rem .12rem!important;font-size:.72rem!important;min-height:38px!important}}
  [class*="st-key-compartment_grid_"] p{{font-size:.76rem!important}}
  .st-key-product_search_empty{{margin:.7rem 0 1.2rem!important;max-width:none!important}}
}}
@media(min-width:701px) and (max-width:1050px){{.boh-spatial-art{{width:34%;opacity:.7}}.boh-title{{font-size:1.35rem}}}}
@media(prefers-reduced-motion:reduce){{.rack-front,.spatial-pin,.pin-pulse,.boh-scan-beam,.boh-header:after,.boh-context-label,.boh-compact-rail{{animation:none!important;transition:none!important}}.boh-scan-beam{{display:none!important}}button,[data-testid="stBaseButton-secondary"]{{transition:none!important}}}}
</style>
<section class="boh-header"><div class="boh-brand"><div class="boh-logo-tile">{PRODUCT_ICON_HTML}</div><div class="boh-identity-copy"><div class="boh-kicker"><i></i>Spatial Inventory Control</div><div class="boh-title">MERCHANDISE LOCATION MANAGER</div><div class="boh-subtitle">Know what is stored—and exactly where.</div></div></div>{HEADER_ART_HTML}</section>
<section class="boh-compact-rail" aria-label="Current workspace"><div class="compact-brand"><div class="compact-logo">{PRODUCT_ICON_HTML}</div><div class="compact-title">MERCHANDISE LOCATION MANAGER</div><div class="compact-divider"></div><div class="compact-section">{banner_context}</div></div></section>""",unsafe_allow_html=True)
components.html(
    """<script>
    (() => {
      try {
        const parentWindow = window.parent;
        const parentDocument = parentWindow.document;
        const scrollSurface = parentDocument.querySelector('[data-testid="stMain"]') || parentDocument.querySelector('[data-testid="stAppViewContainer"]') || parentWindow;
        let scheduled = false;
        const update = () => {
          scheduled = false;
          const header = parentDocument.querySelector('.boh-header');
          const compactRail = parentDocument.querySelector('.boh-compact-rail');
          const anchor = parentDocument.querySelector('#boh-banner-anchor');
          if (!header || !compactRail || !anchor) return;
          const scrollTop = scrollSurface.scrollTop || parentWindow.scrollY || 0;
          const floating = anchor.getBoundingClientRect().top < -82;
          compactRail.classList.toggle('visible', floating);
          const y = floating ? 0 : Math.max(-12, Math.min(20, scrollTop * .12));
          header.style.setProperty('--boh-scroll-offset', `${y}px`);
          header.style.setProperty('--boh-art-offset', `${-y * .55}px`);
          const transition = floating ? 1 : Math.max(0, Math.min(1, scrollTop / 120));
          header.style.setProperty('--boh-rack-back-offset', `${-transition * 5}px`);
          header.style.setProperty('--boh-rack-front-offset', `${-transition * 9}px`);
          header.style.setProperty('--boh-pin-offset', `${-transition * 15}px`);
        };
        const requestUpdate = () => {
          if (!scheduled) {
            scheduled = true;
            parentWindow.requestAnimationFrame(update);
          }
        };
        if (!parentWindow.__bohChromeV5Installed) {
          parentWindow.__bohChromeV5Installed = true;
          scrollSurface.addEventListener('scroll', requestUpdate, {passive:true});
          parentWindow.addEventListener('scroll', requestUpdate, {passive:true});
          parentWindow.addEventListener('resize', requestUpdate, {passive:true});
        }
        if (parentWindow.__bohBannerObserver) parentWindow.__bohBannerObserver.disconnect();
        try {
          parentWindow.__bohBannerObserver = new parentWindow.IntersectionObserver(
            () => update(),
            {threshold:[0,1],rootMargin:'-82px 0px 0px 0px'}
          );
          const bannerAnchor = parentDocument.querySelector('#boh-banner-anchor');
          if (bannerAnchor) parentWindow.__bohBannerObserver.observe(bannerAnchor);
        } catch (error) {}
        update();
      } catch (error) {}
    })();
    </script>""",
    height=0,
)

@st.fragment
def scan_workspace():
    """Operational workspace: rerun only this section for routine scan changes."""
    configured_code=staff_access_code()
    just_unlocked=False
    if not staff_authorized():
        st.subheader("Staff scanning access")
        if not configured_code:
            st.error("Scanning is locked because STAFF_ACCESS_CODE has not been configured in Streamlit Secrets. Public browsing remains available.")
            return
        with st.form("staff_sign_in",clear_on_submit=True):
            entered=st.text_input("Staff access code",type="password",autocomplete="off")
            remember=st.checkbox(f"Remember this trusted device for {TRUST_HOURS} hours",value=True)
            sign_in=st.form_submit_button("Unlock scanning",type="primary")
        if sign_in:
            if hmac.compare_digest(entered,configured_code):
                st.session_state.staff_authorized=True
                if remember:
                    expires_at=int(time.time()+TRUST_HOURS*3600)
                    cookie_manager.set(TRUST_COOKIE,trusted_session_token(expires_at),expires_at=datetime.now()+timedelta(hours=TRUST_HOURS),key="set_staff_cookie")
                    st.session_state.staff_session_remembered=True
                st.session_state.scan_feedback="Scanning unlocked."
                # Do not rerun here: the browser component needs this render to
                # finish so the trusted-device cookie is actually written.
                just_unlocked=True
            else: st.error("That access code is not valid.")
        if not just_unlocked:
            st.info("No data can be changed until scanning is unlocked. Do not share the staff code publicly.")
            return

    top_left,top_right=st.columns([4,1])
    with top_left:
        if st.session_state.pop("staff_session_restored",False): st.success(f"Trusted-device session restored. It remains valid for up to {TRUST_HOURS} hours.")
        elif st.session_state.get("staff_session_remembered"): st.caption(f"Trusted device · authorization remembered for up to {TRUST_HOURS} hours")
    with top_right:
        if st.button("Lock staff session",use_container_width=True):
            if TRUST_COOKIE in (cookie_manager.get_all() or {}):
                cookie_manager.delete(TRUST_COOKIE,key="delete_staff_cookie")
            st.session_state.staff_authorized=False
            st.session_state.pop("staff_session_remembered",None)
            st.session_state.pop("active_scan_location",None)
            st.rerun(scope="fragment")

    requested_location=normalize_location(st.query_params.get("location",""))
    if requested_location and requested_location!=st.session_state.get("last_requested_scan_location") and valid_location(requested_location):
        st.session_state.active_scan_location=requested_location
        st.session_state.scan_destination_revision=st.session_state.get("scan_destination_revision",0)+1
        st.session_state.last_requested_scan_location=requested_location
        requested_location_fixture=fixture_id(requested_location)
        if requested_location_fixture: st.session_state.scan_fixture_detail=requested_location_fixture
    requested_fixture_param=st.query_params.get("fixture")
    if requested_fixture_param and requested_fixture_param!=st.session_state.get("last_requested_scan_fixture"):
        st.session_state.scan_fixture_detail=requested_fixture_param
        st.session_state.last_requested_scan_fixture=requested_fixture_param
    active=st.session_state.get("active_scan_location")
    st.subheader("Scan and update locations")
    feedback=st.session_state.pop("scan_feedback",None)
    if feedback: st.success(feedback)
    st.markdown('<div id="scanner-dock-anchor" aria-hidden="true"></div>',unsafe_allow_html=True)
    with st.container(key="scanner_dock"):
        if active:
            active_area=location_area(active) or "A"
            colour=AREA_COLOURS.get(active_area,GREEN)
            placement=container_placement(active) if active_area=="E" else {}
            host=placement.get("physical_host")
            host_area=location_area(host) if host else None
            host_text=(f" · Stored at {host or 'unplaced'}" if active_area=="E" else "")
            st.markdown(f'<div class="scanner-ready" style="--scan-colour:{colour}"><div><span>READY FOR SCANS · AREA {active_area}</span><strong><code>{html.escape(active)}</code>{html.escape(host_text)}</strong></div><span>Every merchandise scan below is saved here</span></div>',unsafe_allow_html=True)
        else:
            st.markdown('<div class="scanner-ready scanner-empty" style="--scan-colour:#b56608"><div><span>SCANNER PAUSED</span><strong>Select or scan an exact location first</strong></div><span>No merchandise can be saved yet</span></div>',unsafe_allow_html=True)
        last_scan=st.session_state.get("last_scan_summary")
        if last_scan:
            st.markdown(f'<div class="scan-last"><b>Last scan:</b> {html.escape(last_scan)}</div>',unsafe_allow_html=True)
        with st.form("scanner_form",clear_on_submit=True):
            scanned=st.text_input("Scan merchandise or location",placeholder="Scanner ready — scan a location label or merchandise UPC…",key="scanner_value",autocomplete="off")
            submit=st.form_submit_button("Process scan",type="primary",use_container_width=True)
        components.html(
            """<script>
            const parentWindow = window.parent;
            const root = parentWindow.document;
            const scrollSurface = root.querySelector('[data-testid="stAppViewContainer"]') || parentWindow;
            const updateScannerDock = () => {
              try {
                const anchor = root.querySelector('#scanner-dock-anchor');
                const dock = root.querySelector('.st-key-scanner_dock');
                if (!anchor || !dock) return;
                dock.classList.toggle('scanner-floating', anchor.getBoundingClientRect().top < 42);
              } catch (error) {}
            };
            if (!parentWindow.__bohScannerDockV2Installed) {
              parentWindow.__bohScannerDockV2Installed = true;
              scrollSurface.addEventListener('scroll', updateScannerDock, {passive:true});
              parentWindow.addEventListener('scroll', updateScannerDock, {passive:true});
              parentWindow.addEventListener('resize', updateScannerDock, {passive:true});
            }
            if (parentWindow.__bohScannerObserver) parentWindow.__bohScannerObserver.disconnect();
            try {
              parentWindow.__bohScannerObserver = new parentWindow.IntersectionObserver(
                () => updateScannerDock(),
                {threshold:[0,1],rootMargin:'-42px 0px 0px 0px'}
              );
              const anchor = root.querySelector('#scanner-dock-anchor');
              if (anchor) parentWindow.__bohScannerObserver.observe(anchor);
            } catch (error) {}
            const focusScanner = () => {
              try {
                const inputs = [...root.querySelectorAll('input')];
                const scanner = inputs.find((input) => (input.placeholder || '').startsWith('Scanner ready'));
                if (scanner && root.activeElement !== scanner) scanner.focus({preventScroll:true});
              } catch (error) {}
            };
            window.setTimeout(updateScannerDock, 80);
            window.setTimeout(focusScanner, 140);
            </script>""",
            height=0,
        )
    if submit and scanned.strip():
        candidate=normalize_location(scanned)
        if valid_location(candidate):
            st.session_state.active_scan_location=candidate
            st.session_state.scan_destination_revision=st.session_state.get("scan_destination_revision",0)+1
            st.session_state.scan_area_context=("E" if candidate.startswith("E-B") else "D" if candidate.startswith("FOH-D-") else "BOH")
            candidate_fixture=fixture_id(candidate)
            if candidate_fixture:
                st.session_state.scan_fixture_detail=candidate_fixture
                candidate_side=(location_parts(candidate) or {}).get("side")
                if candidate_side:
                    st.session_state.scan_fixture_side=candidate_side
                    st.session_state[f"side_{candidate_fixture}"]=candidate_side
            st.session_state.scan_feedback=f"Active destination changed to {candidate}."
            st.rerun(scope="fragment")
        elif not st.session_state.get("active_scan_location"): st.error("Scan or select a valid location first. No merchandise was saved.")
        else:
            confirmed_destination=st.session_state.get("active_scan_location")
            try:
                duplicate,code,product=record_scan(confirmed_destination,scanned,st.session_state.scan_session)
                description=(product or {}).get("description") or "UNMAPPED UPC"
                st.session_state.last_scan_summary=f"{description} · {code} → {confirmed_destination}"
                if duplicate: st.warning(f"Duplicate scan recorded: {description} · {code}. The current assignment remains one distinct product.")
                else: st.success(f"Saved: {description} · {code} → {confirmed_destination}")
            except ValueError as exc: st.error(str(exc))
            except Exception as exc: st.error(f"The scan was not saved: {exc}")

    active=st.session_state.get("active_scan_location")
    if active and active.startswith("E-B") and st.session_state.get("box_placement_context")!=active:
        initial_placement=container_placement(active)
        initial_host=initial_placement.get("physical_host")
        st.session_state.box_placement_context=active
        st.session_state.box_host_destination=initial_host
        initial_fixture=fixture_id(initial_host) if initial_host else None
        if initial_fixture: st.session_state.scan_fixture_detail=initial_fixture

    fixture_ids=[item["id"] for item in MAP_CONFIG.get("fixtures",[])]
    if fixture_ids:
        current_fixture=st.session_state.get("scan_fixture_detail")
        if current_fixture not in fixture_ids:
            current_fixture=fixture_id(active) if fixture_id(active) in fixture_ids else fixture_ids[0]
            st.session_state.scan_fixture_detail=current_fixture
        if st.session_state.get("scan_fixture_picker") not in fixture_ids:
            st.session_state.scan_fixture_picker=current_fixture
        st.markdown("#### Choose a BOH fixture")
        picked_fixture=st.pills(
            "Fixture",
            fixture_ids,
            key="scan_fixture_picker",
            label_visibility="collapsed",
        )
        if picked_fixture:
            if picked_fixture!=st.session_state.get("scan_fixture_detail"):
                picked_rows=fixture_locations(picked_fixture)
                picked_side=(location_parts(picked_rows[0]["location_id"]) or {}).get("side") if picked_rows else None
                if picked_side: st.session_state.scan_fixture_side=picked_side
            st.session_state.scan_fixture_detail=picked_fixture
            st.session_state.scan_area_context="BOH"
        requested_fixture=st.session_state.get("scan_fixture_detail")
    else:
        requested_fixture=None
    preview_rows=fixture_locations(requested_fixture) if requested_fixture else []
    preview_side=st.session_state.get("scan_fixture_side")
    preview_row=next((row for row in preview_rows if (location_parts(row["location_id"]) or {}).get("side")==preview_side),None)
    preview_location=(preview_row or (preview_rows[0] if preview_rows else {})).get("location_id") or active

    left,right=st.columns([1.08,1])
    with left:
        st.markdown("#### Select a fixture or FOH position")
        map_view=render_maps([active] if active else [],preview_location,"Scan & Update",interactive=False)
    with right:
        area_context=st.session_state.get("scan_area_context","BOH")
        if map_view=="Store map (FOH)":
            st.markdown("#### Area D · FOH storage")
            st.info("Choose an exact numbered position on the FOH map to activate it as the scanning destination.")
            if active and active.startswith("FOH-D-"):
                st.success(f"Active FOH position: {active}")
        elif area_context=="E" and not (active and active.startswith("E-B")):
            st.markdown("#### Area E · Clear boxes")
            st.info("Choose a clear box below, then activate it as the scanning destination.")
        elif active and active.startswith("E-B"):
            placement=container_placement(active)
            current_host=placement.get("physical_host")
            st.markdown(f"#### Place or move `{active}`")
            st.write(f"Current physical host: `{current_host or 'Unplaced'}`")
            chosen_host=st.session_state.get("box_host_destination")
            if requested_fixture:
                render_compartment_grid(requested_fixture,chosen_host,"Scan & Update",selection_key="box_host_destination",preferred_side=preview_side)
            if chosen_host:
                st.caption(f"Selected destination: {chosen_host}")
                place_col,unplace_col=st.columns(2)
                with place_col:
                    verb="Move" if current_host else "Place"
                    if st.button(f"{verb} box here",type="primary",use_container_width=True,key=f"place_{active}"):
                        try:
                            result=place_container(active,chosen_host,st.session_state.scan_session)
                            message=(f"{active} is already stored at {chosen_host}." if result=="UNCHANGED" else f"{active} placed at {chosen_host}. Box contents remain assigned to the box.")
                            st.session_state.scan_feedback=message
                            st.rerun(scope="fragment")
                        except Exception as exc: st.error(f"The box was not moved: {exc}")
                with unplace_col:
                    if current_host and st.button("Mark box unplaced",use_container_width=True,key=f"unplace_{active}"):
                        st.session_state.pending_box_unplace=active
                        st.rerun(scope="fragment")
            if st.session_state.get("pending_box_unplace")==active:
                st.warning(f"Mark `{active}` as unplaced? Its merchandise will remain assigned to the box and placement history will be preserved.")
                confirm_col,cancel_col=st.columns(2)
                with confirm_col:
                    if st.button("Confirm unplace",type="primary",use_container_width=True):
                        changed=unplace_container(active,st.session_state.scan_session)
                        st.session_state.pop("pending_box_unplace",None)
                        st.session_state.pop("box_host_destination",None)
                        st.session_state.scan_feedback=(f"{active} marked unplaced. Contents preserved." if changed else f"{active} was already unplaced.")
                        st.rerun(scope="fragment")
                with cancel_col:
                    if st.button("Cancel",use_container_width=True,key="cancel_box_unplace"):
                        st.session_state.pop("pending_box_unplace",None)
                        st.rerun(scope="fragment")
        elif requested_fixture: render_compartment_grid(requested_fixture,active,"Scan & Update",activate_scan=True,preferred_side=preview_side)
        else: st.info("Choose a BOH fixture on the map, then click its exact compartment.")
        boxes=location_search("","E")
        if boxes:
            box_ids=[row["location_id"] for row in boxes]
            selected_box=st.selectbox("Area E clear-box destination",box_ids,index=box_ids.index(active) if active in box_ids else 0)
            if st.button("Activate selected clear box",use_container_width=True):
                st.session_state.active_scan_location=selected_box
                st.session_state.scan_destination_revision=st.session_state.get("scan_destination_revision",0)+1
                st.session_state.scan_area_context="E"
                st.session_state.pop("box_host_destination",None)
                st.session_state.scan_feedback=f"Active destination changed to {selected_box}."
                st.rerun(scope="fragment")
    active=st.session_state.get("active_scan_location")
    if active:
        contents=location_contents(active); st.markdown(f"#### Compartment merchandise · {len(contents)} distinct UPC(s)")
        if contents:
            st.dataframe(contents,use_container_width=True,hide_index=True,height=330)
            product_labels={
              f"{row['description']} · {row['style_colour'] or 'No style'} · UPC {row['upc']}":row
              for row in contents
            }
            selected_label=st.selectbox("Product to manage",list(product_labels),key=f"manage_product_{active}")
            selected_product=product_labels[selected_label]
            remove_col,clear_col,_=st.columns([1,1,3])
            with remove_col:
                if st.button("Remove selected",use_container_width=True,key=f"remove_{active}"):
                    st.session_state.pending_assignment_action={
                      "type":"REMOVE","location":active,"upc":selected_product["upc"],
                      "description":selected_product["description"]
                    }
                    st.rerun(scope="fragment")
            with clear_col:
                if st.button("Clear compartment",use_container_width=True,key=f"clear_{active}"):
                    st.session_state.pending_assignment_action={"type":"CLEAR","location":active,"count":len(contents)}
                    st.rerun(scope="fragment")
        else: st.info("This destination currently has no merchandise assignments.")

        pending=st.session_state.get("pending_assignment_action")
        if pending and pending.get("location")==active:
            if pending["type"]=="REMOVE":
                st.warning(f"Remove **{pending['description']}** (UPC `{pending['upc']}`) from `{active}`? The scan history will be preserved.")
            else:
                st.warning(f"Clear all **{pending['count']} distinct UPC(s)** from `{active}`? Historical observations will be preserved.")
            confirm_col,cancel_col,_=st.columns([1,1,3])
            with confirm_col:
                if st.button("Confirm",type="primary",use_container_width=True,key="confirm_assignment_action"):
                    try:
                        if pending["type"]=="REMOVE":
                            changed=remove_assignment(active,pending["upc"],st.session_state.scan_session)
                            message=(f"Removed {pending['description']} from {active}. History preserved."
                              if changed else "That assignment was already inactive.")
                        else:
                            changed=clear_assignments(active,st.session_state.scan_session)
                            message=f"Cleared {changed} distinct assignment(s) from {active}. History preserved."
                        st.session_state.pop("pending_assignment_action",None)
                        st.session_state.scan_feedback=message
                        st.rerun(scope="fragment")
                    except Exception as exc: st.error(f"No assignments were changed: {exc}")
            with cancel_col:
                if st.button("Cancel",use_container_width=True,key="cancel_assignment_action"):
                    st.session_state.pop("pending_assignment_action",None)
                    st.rerun(scope="fragment")
        elif pending:
            st.session_state.pop("pending_assignment_action",None)

ok,message,counts=status()
if not ok: st.error(message); st.stop()
if "scan_session" not in st.session_state: st.session_state.scan_session="WEB-"+uuid.uuid4().hex
restore_trusted_session()
is_authorized=staff_authorized()
session_icon=(
  '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="10" width="14" height="10" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M8 10V7a4 4 0 0 1 7.7-1.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>'
  if is_authorized else
  '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="10" width="14" height="10" rx="2" fill="none" stroke="currentColor" stroke-width="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>'
)
session_text="Scanning unlocked" if is_authorized else "Scanning locked"
session_class="session-pill unlocked" if is_authorized else "session-pill"
st.markdown(f'<div class="session-row"><span class="{session_class}">{session_icon}{session_text}</span></div>',unsafe_allow_html=True)
pages=["Home","Find Product","Scan & Update","Locations","Reports","How it works"]
requested=st.query_params.get("page","Home")
if requested=="Deployment status": requested="Home"
if requested=="Help & Demo": requested="How it works"
if requested not in pages: requested="Home"
page=requested
navigation=(
  ("Home",":material/home:"),
  ("Find Product",":material/search:"),
  ("Scan & Update",":material/barcode_scanner:"),
  ("Locations",":material/location_on:"),
  ("Reports",":material/description:"),
  ("How it works",":material/auto_stories:"),
)
with st.container(key="main_navigation"):
    nav_columns=st.columns(len(navigation))
    for column,(destination,icon) in zip(nav_columns,navigation):
        with column:
            if st.button(destination,icon=icon,type="primary" if destination==page else "secondary",use_container_width=True,key=f"nav_{destination}"):
                if destination!=page:
                    st.query_params["page"]=destination
                    for key in ("fixture","location","area"):
                        if key in st.query_params: del st.query_params[key]
                    st.rerun()

if page=="Home":
    checks=reconciliation()
    review_count=sum(int(checks.get(key,0) or 0) for key in ("unmapped_assignments","invalid_locations","invalid_container_placements"))
    st.markdown('''<div class="home-overview-intro"><div><small>THE STORE'S SPATIAL KNOWLEDGE</small><h2>Every product connected to an exact place.</h2><p>The system joins merchandise to precise BOH compartments, FOH storage positions and placed clear boxes—then turns that shared location language into search, scanning and staff-ready reports.</p></div></div>''',unsafe_allow_html=True)
    st.markdown(f'''<div class="home-metrics">
      <div class="home-metric"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6"/><path d="m16 16 4 4M8 11h6M11 8v6"/></svg><div><span>Distinct products located</span><strong>{counts.get("distinct_products_located",0):,}</strong></div></div>
      <div class="home-metric"><svg viewBox="0 0 24 24"><path d="M4 18V7l8-3 8 3v11M8 18v-7h8v7M3 20h18"/><circle cx="17.5" cy="8.5" r="2.5"/></svg><div><span>Known location links</span><strong>{counts.get("current_assignments",0):,}</strong></div></div>
      <div class="home-metric"><svg viewBox="0 0 24 24"><path d="M6 4v5a3 3 0 0 0 3 3h6a3 3 0 0 1 3 3v5M6 20v-5a3 3 0 0 1 3-3M3 4h6M3 20h6M15 20h6"/></svg><div><span>Products in multiple locations</span><strong>{counts.get("multi_location_products",0):,}</strong></div></div>
      <div class="home-metric warning"><svg viewBox="0 0 24 24"><path d="M12 3 2.5 20h19L12 3Zm0 6v5m0 3v.5"/></svg><div><span>Records needing review</span><strong>{review_count:,}</strong></div></div>
    </div>''',unsafe_allow_html=True)
    map_column,activity_column=st.columns([1.45,.8])
    with map_column:
        st.markdown('<div class="home-section-title">The store location system</div>',unsafe_allow_html=True)
        st.markdown('<div class="home-map-card"><div class="floor-map-shell">'+boh_map_svg([],None,"Home",interactive=False)+'</div></div>',unsafe_allow_html=True)
    with activity_column:
        st.markdown('<div class="home-section-title">What the system makes possible</div>',unsafe_allow_html=True)
        st.markdown('''<div class="home-capabilities">
          <div class="home-capability"><svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6"/><path d="m16 16 4 4"/></svg><div><b>Find every known position</b><p>Locate merchandise across BOH compartments, FOH storage and clear boxes.</p></div></div>
          <div class="home-capability"><svg viewBox="0 0 24 24"><path d="M4 5v14M8 5v14M11 5v14M16 5v14M20 5v14"/></svg><div><b>Update the exact destination</b><p>Scan to a fixture, side, column and level rather than only a general area.</p></div></div>
          <div class="home-capability"><svg viewBox="0 0 24 24"><path d="M3 6l6-3 6 3 6-3v15l-6 3-6-3-6 3V6Zm6-3v15m6-12v15"/></svg><div><b>Understand the spatial context</b><p>Connect each detailed location to its physical place in the store.</p></div></div>
          <div class="home-capability"><svg viewBox="0 0 24 24"><path d="M6 3h9l3 3v15H6zM14 3v4h4M9 12h6m-6 4h6"/></svg><div><b>Share operational views</b><p>Produce maps and storage sheets from the same live location structure.</p></div></div>
          <div class="home-promise"><small>THE PRODUCT PROMISE</small><p>Find merchandise faster, place it accurately and preserve a shared location language.</p></div>
        </div>''',unsafe_allow_html=True)
    st.markdown(f'''<footer class="home-creator-footer">{CREATOR_LOGO_HTML}<span>Designed and developed by <b>Diego Díaz Iturbe</b> · Retail systems · Spatial inventory control</span></footer>''',unsafe_allow_html=True)

elif page=="Find Product":
    products=st.session_state.get("product_results",[])
    with st.container(key="product_search_results" if products else "product_search_empty"):
        st.subheader("Find a product"); st.caption("Search by UPC, style-colour, description, department, collection or colour.")
        with st.form("product_search"):
            search_text=st.text_input("Product search",label_visibility="collapsed",placeholder="Scan a UPC or search product details…")
            submitted=st.form_submit_button("Search",type="primary",use_container_width=not products)
    if submitted:
        st.session_state.product_results=product_search(search_text) if search_text.strip() else []
        products=st.session_state.product_results
    if products:
        st.caption(f"{len(products)} match(es); first 100 maximum.")
        choices={f"{r['description'] or 'No description'} · {r['style_colour'] or 'No style'} · UPC {r['normalized_upc']}":r for r in products}
        product=choices[st.selectbox("Select product",choices)]
        st.markdown(f"### {product['description'] or 'No description'}")
        st.write(" · ".join(filter(None,[product['style_colour'],product['department'],product['collection'],product['colour']])))
        locations=product_locations(product['normalized_upc']); st.markdown(f"#### Known picking locations · {len(locations)}")
        if locations:
            st.dataframe(locations,use_container_width=True,hide_index=True)
            known=[row["physical_location"] for row in locations if row.get("physical_location")]
            st.markdown("#### Location visualization")
            map_view=render_maps(known,known[0] if known else None,"Find Product")
            if map_view=="BOH overview": render_product_front_views(known)
            requested_fixture=st.query_params.get("fixture")
            if map_view=="BOH overview" and requested_fixture:
                preview_location=st.query_params.get("location") or (known[0] if len(known)==1 else None)
                render_compartment_grid(requested_fixture,preview_location,"Find Product")
                if preview_location:
                    preview_contents=location_contents(preview_location)
                    st.markdown(f"#### Selected compartment · `{preview_location}`")
                    if preview_contents: st.dataframe(preview_contents,use_container_width=True,hide_index=True)
                    else: st.info("This compartment currently has no direct merchandise assignments.")
        else: st.info("This catalogue product has no active location assignment.")
    elif submitted: st.info("No catalogue products matched that search.")

elif page=="Scan & Update":
    scan_workspace()

elif page=="Locations":
    st.subheader("Browse storage locations"); left,right=st.columns([1,4])
    requested_area=st.query_params.get("area")
    area_options=["All","A","B","C","D","E"]
    with left: area=st.selectbox("Area",area_options,index=area_options.index(requested_area) if requested_area in area_options else 0)
    with right: location_term=st.text_input("Location filter",placeholder="Location code, name or classification…")
    rows=location_search(location_term,area); st.caption(f"{len(rows)} matching locations.")
    if rows:
        choices={f"{r['location_id']} · {r['display_name'] or r['classification']}":r for r in rows}
        labels=list(choices); requested_location=st.query_params.get("location")
        selected_index=next((i for i,label in enumerate(labels) if choices[label]["location_id"]==requested_location),0)
        selected=choices[st.selectbox("Select location",labels,index=selected_index)]
        selected_id=selected["location_id"]
        selected_area=location_area(selected_id) or "A"
        selected_colour=AREA_COLOURS.get(selected_area,GREEN)
        st.markdown(f'<div class="scan-active" style="border-left-color:{selected_colour}"><small>SELECTED LOCATION · AREA {selected_area}</small><h3 style="color:{selected_colour}">{html.escape(selected_id)}</h3><b>{html.escape(selected["classification"])} · {html.escape(selected["display_name"] or "No display name")}</b></div>',unsafe_allow_html=True)
        visual_location=selected_id
        if selected_id.startswith("E-B"):
            placement=container_placement(selected_id)
            direct_parent=placement.get("parent_id")
            physical_host=placement.get("physical_host")
            host_area=(location_parts(physical_host) or {}).get("area") if physical_host else None
            host_colour=AREA_COLOURS.get(host_area,"#9aa7ae")
            st.markdown(f'<div class="area-e-identity"><b>Area E container identity</b><br><code>{html.escape(selected_id)}</code><div class="area-e-host" style="--host:{host_colour}"><b>Physical host{f" · Area {host_area}" if host_area else ""}</b><br><code>{html.escape(physical_host or "Unplaced")}</code></div></div>',unsafe_allow_html=True)
            if physical_host:
                st.caption(f"Resolved physical host: {physical_host}. The map and grid below show the box's current shelf while its merchandise remains assigned to {selected_id}.")
                visual_location=physical_host
            else:
                st.caption("This box does not currently have a physical host. Activate it in Scan & Update to place it in an exact BOH compartment.")
        contents=location_contents(selected_id); st.markdown(f"#### Current merchandise · {len(contents)} distinct UPC(s)")
        if contents: st.dataframe(contents,use_container_width=True,hide_index=True)
        else: st.info("This location has no current merchandise assignments.")
        st.markdown("#### Location visualization")
        map_view=render_maps([visual_location] if visual_location else [],visual_location,"Locations")
        requested_fixture=st.query_params.get("fixture") or fixture_id(visual_location)
        if map_view=="BOH overview" and requested_fixture: render_compartment_grid(requested_fixture,visual_location,"Locations")

elif page=="Reports":
    report_workspace=st.radio(
        "Reports workspace",
        ["Printable reports","Collection planning"],
        horizontal=True,
        label_visibility="collapsed",
        key="reports_workspace",
    )
    if report_workspace=="Collection planning":
        render_collection_planner()
        st.stop()
    st.subheader("Printable storage maps and operational reports")
    st.caption("Choose the report and range, then review the staff-ready printout. Source records remain available below when detailed inspection is needed.")
    report_types=["Location & Contents Sheets","Product Location List","Data Quality Check","Activity History"]
    control_a,control_b,control_c=st.columns([1.4,1.3,2.2])
    with control_a: report_type=st.selectbox("Report",report_types)
    scope="Entire store"; report_filter=""
    with control_b:
        if report_type=="Location & Contents Sheets":
            scope=st.selectbox("Print range",["Entire store","BOH storage — Areas A–C","FOH storage — Area D","Clear boxes — Area E","One location"])
        else: st.text_input("Print range",value="Entire store",disabled=True)
    with control_c:
        filter_label="Location code" if scope=="One location" else ("Filter products" if report_type=="Product Location List" else "Optional filter")
        report_filter=st.text_input(filter_label,placeholder="Enter a location, UPC, collection, description, or department…",disabled=report_type=="Data Quality Check")
    report_error=None
    try:
        if report_type=="Location & Contents Sheets": rows=report_location_contents(scope,report_filter)
        elif report_type=="Product Location List": rows=report_product_locations(report_filter)
        elif report_type=="Data Quality Check": rows=report_data_quality()
        else: rows=report_activity(report_filter)
    except Exception as exc:
        rows=[]
        report_error=str(exc)
    if report_error:
        st.error("The report could not be generated. No data was changed. Please retry after the application update finishes deploying.")
    printable=latest_storage_report_html(scope,rows) if report_type=="Location & Contents Sheets" else operational_report_html(report_type,rows)
    st.markdown("#### Printable report preview")
    preview_action,preview_note=st.columns([1,3])
    with preview_action:
        st.download_button(
            "Download printable HTML",
            printable,
            file_name=re.sub(r'[^A-Za-z0-9]+','_',report_type).strip('_')+'.html',
            mime="text/html",
            type="primary",
            use_container_width=True,
        )
    with preview_note:
        st.caption(f"{len(rows):,} source record(s) included. Open the downloaded file in Safari or Chrome and choose Print.")
    if rows:
        components.html(printable,height=760,scrolling=True)
    else:
        st.info("No records match the selected report and filter.")

    with st.expander(f"View report data · {len(rows):,} row(s)",expanded=False):
        st.caption("Use this source-data view for checking details, sorting columns, or exporting records. It does not change the printable report.")
        if rows:
            data_view=st.radio(
                "Table size",
                ["Compact view","Expanded view"],
                horizontal=True,
                label_visibility="collapsed",
                key="report_data_view",
            )
            table_height=300 if data_view=="Compact view" else 700
            st.dataframe(rows,use_container_width=True,hide_index=True,height=table_height)
            stream=io.StringIO()
            writer=csv.DictWriter(stream,fieldnames=list(rows[0].keys()))
            writer.writeheader(); writer.writerows(rows)
            st.download_button(
                "Download report data (CSV)",
                stream.getvalue().encode("utf-8-sig"),
                file_name=re.sub(r'[^A-Za-z0-9]+','_',report_type).strip('_')+'.csv',
                mime="text/csv",
            )
        else:
            st.caption("There is no source data to display for the current selection.")

elif page=="How it works":
    st.subheader("How it works")
    st.markdown('<div class="guide-intro">A visual guide to the core workflow—from choosing an exact storage position to confirming the result. Explore each topic below without changing operational records.</div>',unsafe_allow_html=True)
    st.markdown('''<div class="help-grid">
      <div class="help-card"><svg class="help-icon" viewBox="0 0 24 24"><path d="M12 21s7-6.2 7-12a7 7 0 1 0-14 0c0 5.8 7 12 7 12Z"/><circle cx="12" cy="9" r="2.3"/></svg><span class="help-step">1</span><b>Choose the exact destination</b><p>Navigate from area to fixture, face, column and level. The scanner activates only after an exact storage position is confirmed.</p></div>
      <div class="help-card"><svg class="help-icon" viewBox="0 0 24 24"><path d="M3 5v4m0-4h4M21 5v4m0-4h-4M3 19v-4m0 4h4m14 0v-4m0 4h-4M7 9v6m3-7v8m3-8v8m4-7v6"/></svg><span class="help-step">2</span><b>Scan merchandise</b><p>Scan each UPC into the fixed scanner dock. The exact destination remains visible while you work elsewhere on the page.</p></div>
      <div class="help-card"><svg class="help-icon" viewBox="0 0 24 24"><path d="m4 12 5 5L20 6"/><path d="M21 12a9 9 0 1 1-5.3-8.2"/></svg><span class="help-step">3</span><b>Verify the result</b><p>Confirm the last-scan message, inspect the compartment contents, or locate the product across every known storage position.</p></div>
    </div>''',unsafe_allow_html=True)

    example_fixture=next((item["id"] for item in MAP_CONFIG.get("fixtures",[]) if item["id"]=="C-F03"),MAP_CONFIG.get("fixtures",[{}])[0].get("id"))
    example_rows=fixture_locations(example_fixture) if example_fixture else []
    example_locations=[row["location_id"] for row in example_rows[:2]]
    example_selected=example_locations[0] if example_locations else None
    visual_map,visual_front=st.columns([1.05,1])
    with visual_map:
        st.markdown('<div class="guide-visual-title">Understand the BOH map</div>',unsafe_allow_html=True)
        st.markdown('<div class="guide-visual"><div class="floor-map-shell">'+boh_map_svg(example_locations,example_selected,"How it works",interactive=False)+'</div><div class="guide-visual-note">Colour identifies the area; the stronger highlight identifies the selected fixture.</div></div>',unsafe_allow_html=True)
    with visual_front:
        st.markdown('<div class="guide-visual-title">Read the fixture front view</div>',unsafe_allow_html=True)
        if example_fixture:
            st.markdown('<div class="guide-visual">'+product_front_view_html(example_fixture,example_locations)+'<div class="guide-visual-note">Face, column and level combine to form one exact scannable destination.</div></div>',unsafe_allow_html=True)

    guide=st.radio("Explore a workflow",["Scan workflow","Find merchandise","Boxes & FOH","Reports"],horizontal=True,label_visibility="collapsed",key="help_guide")
    if guide=="Scan workflow":
        st.markdown('''<div class="guide-detail"><svg viewBox="0 0 24 24"><path d="M3 5v4m0-4h4M21 5v4m0-4h-4M3 19v-4m0 4h4m14 0v-4m0 4h-4M7 9v6m3-7v8m3-8v8m4-7v6"/></svg><div><b>Scan with confidence</b><p>Unlock the staff session, activate an exact destination, confirm it in the green scanner dock, then scan the UPC. The dock shows the last saved product and location before you move on.</p></div></div>''',unsafe_allow_html=True)
    elif guide=="Find merchandise":
        st.markdown('''<div class="guide-detail"><svg viewBox="0 0 24 24"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 5 5"/></svg><div><b>Locate every known position</b><p>Search by UPC, style-colour, description, department, collection or colour. The result connects the product record to maps and fixture front views.</p></div></div>''',unsafe_allow_html=True)
    elif guide=="Boxes & FOH":
        st.markdown('''<div class="guide-detail"><svg viewBox="0 0 24 24"><path d="m4 8 8-4 8 4-8 4-8-4Zm0 0v8l8 4 8-4V8M12 12v8"/></svg><div><b>Understand Areas D and E</b><p>Area D identifies front-of-house storage positions. Area E boxes keep their own identity and contents while also recording the exact BOH compartment that physically hosts each box.</p></div></div>''',unsafe_allow_html=True)
    else:
        st.markdown('''<div class="guide-detail"><svg viewBox="0 0 24 24"><path d="M6 3h9l4 4v14H6z"/><path d="M15 3v5h5M9 12h7M9 16h7"/></svg><div><b>Produce staff-ready reports</b><p>Select the report and print range, inspect the visual preview, then download the printable HTML. Collection planning remains read-only and supports better movement decisions.</p></div></div>''',unsafe_allow_html=True)

    st.markdown(f'''<div class="creator-credit-card">{CREATOR_LOGO_HTML}<div><small>DESIGNED AND DEVELOPED BY</small><b>Diego Díaz Iturbe</b><p>Retail systems · Spatial inventory control</p></div></div>''',unsafe_allow_html=True)
