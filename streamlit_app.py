"""BOH Location Manager web staging — reconciled read-only release."""
from __future__ import annotations
import os
from contextlib import closing
import psycopg
from psycopg.rows import dict_row
import streamlit as st

APP_VERSION = "Web Staging 0.2 · Read only"
NAVY, GREEN = "#23384b", "#176d52"

def database_url():
    try: return str(st.secrets["DATABASE_URL"])
    except (KeyError, FileNotFoundError): return os.environ.get("DATABASE_URL", "")

def query(statement, parameters=()):
    if not database_url(): raise RuntimeError("Database secret not configured")
    with closing(psycopg.connect(database_url(), connect_timeout=8, row_factory=dict_row)) as connection:
        connection.read_only = True
        with connection.cursor() as cursor:
            cursor.execute(statement, parameters)
            return list(cursor.fetchall())

def normalize_upc(value):
    value=(value or "").strip()
    return value[1:] if value.isdigit() and len(value)==13 and value.startswith("0") else value

def status():
    try:
        row=query("""select (select count(*) from observations) observations,
          (select count(*) from current_assignments where active) current_assignments,
          (select count(*) from storage_containers where active) storage_containers,
          (select count(*) from catalogue_products) catalogue_products""")[0]
        return True,"Connected to production copy",dict(row)
    except Exception as exc: return False,f"Connection failed: {exc}",{}

def reconciliation():
    return dict(query("""select
      (select count(*) from current_assignments a left join catalogue_products p on p.normalized_upc=a.normalized_upc where a.active and p.normalized_upc is null) unmapped_assignments,
      (select count(*) from current_assignments a left join location_metadata l on l.location_id=a.location_id left join storage_containers c on c.container_id=a.location_id where a.active and l.location_id is null and c.container_id is null) invalid_locations,
      (select count(*) from current_container_placements cp left join storage_containers c on c.container_id=cp.container_id where c.container_id is null) invalid_container_placements""")[0])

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

st.set_page_config(page_title="BOH Location Manager",page_icon="📦",layout="wide")
st.markdown(f"""<style>.stApp{{background:#f7f8fa;color:{NAVY}}}.boh-header{{padding:1.05rem 1.3rem;background:white;border-radius:14px;border:1px solid #e2e7eb;margin-bottom:.8rem}}.boh-kicker{{color:#526a82;font-size:.76rem;letter-spacing:.09em}}.boh-title{{color:{NAVY};font-size:1.7rem;font-weight:760;margin:.12rem 0}}.boh-subtitle{{color:#65788b}}.read-only{{background:#eef7f2;border-left:5px solid {GREEN};padding:.7rem 1rem;border-radius:8px;margin:.5rem 0 1rem}}div[data-testid="stMetric"]{{background:white;border:1px solid #e2e7eb;padding:.7rem 1rem;border-radius:10px}}</style>
<section class="boh-header"><div class="boh-kicker">ONLINE STAGING ENVIRONMENT</div><div class="boh-title">BOH LOCATION MANAGER</div><div class="boh-subtitle">Style-colour coverage and compartment management · {APP_VERSION}</div></section>""",unsafe_allow_html=True)

ok,message,counts=status()
if not ok: st.error(message); st.stop()
st.markdown('<div class="read-only"><b>Validated read-only staging.</b> Search and inspection are enabled. Scanning, movement and removal remain disabled.</div>',unsafe_allow_html=True)
status_tab,find_tab,locations_tab=st.tabs(["Deployment status","Find Product","Locations"])

with status_tab:
    cols=st.columns(4)
    for column,(label,key) in zip(cols,(("Observations","observations"),("Active assignments","current_assignments"),("Area E boxes","storage_containers"),("Catalogue UPCs","catalogue_products"))): column.metric(label,f"{counts.get(key,0):,}")
    checks=reconciliation(); st.subheader("Relationship reconciliation"); check_cols=st.columns(3)
    for column,(label,key) in zip(check_cols,(("Assignments without catalogue data","unmapped_assignments"),("Assignments with invalid locations","invalid_locations"),("Invalid container placements","invalid_container_placements"))):
        value=checks[key]; column.metric(label,value,"OK" if value==0 else "Review required")

with find_tab:
    st.subheader("Locate a product"); st.caption("Search UPC, style-colour, description, department, collection or colour.")
    with st.form("product_search"):
        search_text=st.text_input("Product search",label_visibility="collapsed",placeholder="Scan UPC or enter product details…")
        submitted=st.form_submit_button("Search",type="primary")
    if submitted: st.session_state.product_results=product_search(search_text) if search_text.strip() else []
    products=st.session_state.get("product_results",[])
    if products:
        st.caption(f"{len(products)} match(es); first 100 maximum.")
        choices={f"{r['description'] or 'No description'} · {r['style_colour'] or 'No style'} · UPC {r['normalized_upc']}":r for r in products}
        product=choices[st.selectbox("Select product",choices)]
        st.markdown(f"### {product['description'] or 'No description'}")
        st.write(" · ".join(filter(None,[product['style_colour'],product['department'],product['collection'],product['colour']])))
        locations=product_locations(product['normalized_upc']); st.markdown(f"#### Known picking locations · {len(locations)}")
        if locations: st.dataframe(locations,use_container_width=True,hide_index=True)
        else: st.info("This catalogue product has no active location assignment.")
    elif submitted: st.info("No catalogue products matched that search.")

with locations_tab:
    st.subheader("Browse storage locations"); left,right=st.columns([1,4])
    with left: area=st.selectbox("Area",["All","A","B","C","D","E"])
    with right: location_term=st.text_input("Location filter",placeholder="Location code, name or classification…")
    rows=location_search(location_term,area); st.caption(f"{len(rows)} matching locations.")
    if rows:
        choices={f"{r['location_id']} · {r['display_name'] or r['classification']}":r for r in rows}
        selected=choices[st.selectbox("Select location",choices)]
        st.markdown(f"### {selected['location_id']}"); st.write(f"{selected['classification']} · {selected['display_name'] or 'No display name'}")
        contents=location_contents(selected['location_id']); st.markdown(f"#### Current merchandise · {len(contents)} distinct UPC(s)")
        if contents: st.dataframe(contents,use_container_width=True,hide_index=True)
        else: st.info("This location has no current merchandise assignments.")
