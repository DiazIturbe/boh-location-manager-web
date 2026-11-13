"""BOH Location Manager web staging — reconciled read-only release."""
from __future__ import annotations
import os
import html
import json
import re
from pathlib import Path
from urllib.parse import quote
from contextlib import closing
import psycopg
from psycopg.rows import dict_row
import streamlit as st

st.set_page_config(page_title="BOH Location Manager",page_icon="📦",layout="wide")

APP_VERSION = "Web Staging 0.5 · Mobile interface · Read only"
NAVY, GREEN = "#23384b", "#176d52"
BASE_DIR = Path(__file__).resolve().parent
MAP_CONFIG = json.loads((BASE_DIR / "boh_map.json").read_text(encoding="utf-8"))
LOCATION_RE = re.compile(r"^BOH-([ABC])-([FM]\d+)-S(\d+)-C(\d+)-L(\d+)$")
AREA_COLOURS = {"A":"#0b5ea8", "B":"#087a49", "C":"#a20a50", "D":"#b56608", "E":"#7045a8"}

def database_url():
    try: return str(st.secrets["DATABASE_URL"])
    except (KeyError, FileNotFoundError): return os.environ.get("DATABASE_URL", "")

@st.cache_data(ttl=30, show_spinner=False)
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

def report_location_contents(scope="Entire store", location_filter=""):
    clauses=["a.active"]
    params=[]
    if scope=="BOH storage — Areas A–C": clauses.append("a.location_id like 'BOH-%'")
    elif scope=="FOH storage — Area D": clauses.append("a.location_id like 'FOH-D-%'")
    elif scope=="Clear boxes — Area E": clauses.append("a.location_id like 'E-B%'")
    elif scope=="One location" and location_filter.strip():
        clauses.append("a.location_id=%s"); params.append(location_filter.strip().upper())
    return query(f"""select a.location_id location,
      case when a.location_id like 'FOH-D-%%' then 'Area D' when a.location_id like 'E-B%%' then 'Area E' else 'BOH' end area,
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
    return query("""select scanned_at occurred_at,location_id location,normalized_upc upc,raw_upc,
      case when duplicate_scan then 'Duplicate scan' else 'Scan' end action
      from observations where %s='' or location_id ilike %s or normalized_upc ilike %s or raw_upc ilike %s
      order by scanned_at desc limit 2000""",(term.strip(),wildcard,wildcard,wildcard))

def report_html(title, rows):
    headers=list(rows[0].keys()) if rows else []
    head=''.join(f'<th>{html.escape(str(value).replace("_"," ").title())}</th>' for value in headers)
    body=''.join('<tr>'+''.join(f'<td>{html.escape(str(row.get(value,"")))}</td>' for value in headers)+'</tr>' for row in rows)
    return f'''<!doctype html><html><head><meta charset="utf-8"><title>{html.escape(title)}</title><style>
    @page{{size:letter landscape;margin:10mm}}body{{font:11px -apple-system,BlinkMacSystemFont,"Helvetica Neue",Arial;color:#23384b;margin:0}}
    header{{border-left:7px solid #176d52;background:#eef7f2;padding:12px 16px;border-radius:0 10px 10px 0;margin-bottom:12px}}
    h1{{margin:0 0 4px;font-size:24px}}p{{margin:0;color:#65788b}}table{{width:100%;border-collapse:collapse}}th,td{{padding:6px 7px;border-bottom:1px solid #dce3e6;text-align:left;vertical-align:top}}th{{background:#edf1f2}}tr:nth-child(even){{background:#f8fafb}}
    @media print{{thead{{display:table-header-group}}tr{{break-inside:avoid}}}}</style></head><body><header><h1>{html.escape(title)}</h1><p>BOH Location Manager · {len(rows)} record(s) · Scan observations are not physical inventory quantities.</p></header><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></body></html>'''

def location_parts(location_id):
    match=LOCATION_RE.match(location_id or "")
    if not match: return None
    area,fixture,side,column,level=match.groups()
    return {"area":area,"fixture":fixture,"side":side,"column":column,"level":level}

def fixture_id(location_id):
    parts=location_parts(location_id)
    return f"{parts['area']}-{parts['fixture']}" if parts else None

def boh_map_svg(highlight_locations=(), selected_location=None, page="Locations"):
    highlighted={fixture_id(value) for value in highlight_locations if fixture_id(value)}
    selected_fixture=fixture_id(selected_location)
    canvas=MAP_CONFIG["canvas"]
    out=[f'<svg class="floor-svg" viewBox="0 0 {canvas["width"]} {canvas["height"]}" role="img" aria-label="Interactive BOH floor map">',
         f'<rect width="100%" height="100%" rx="16" fill="{canvas.get("background","#fbfbfa")}"/>']
    for wall in MAP_CONFIG.get("walls",[]):
        out.append(f'<line x1="{wall[0]}" y1="{wall[1]}" x2="{wall[2]}" y2="{wall[3]}" stroke="#53606a" stroke-width="2"/>')
    for area in MAP_CONFIG.get("areas",[]):
        colour=area.get("color",AREA_COLOURS.get(area["id"],"#65788b"))
        out.append(f'<rect x="{area["x"]}" y="{area["y"]}" width="{area["width"]}" height="{area["height"]}" rx="12" fill="{colour}" fill-opacity=".045" stroke="{colour}" stroke-opacity=".35"/>')
        out.append(f'<text x="{area["x"]+12}" y="{area["y"]+24}" fill="{colour}" font-size="17" font-weight="700">{html.escape(area["label"])}</text>')
    for fixture in MAP_CONFIG.get("fixtures",[]):
        fid=fixture["id"]; colour=AREA_COLOURS[fixture["area"]]
        active=fid in highlighted or fid==selected_fixture
        fill=colour if active else "#eef2f3"; opacity=".88" if active else "1"
        href=f'?page={quote(page)}&area={fixture["area"]}&fixture={quote(fid)}'
        out.append(f'<a href="{href}" target="_self" aria-label="Open {fid}"><g class="map-hit">')
        out.append(f'<rect x="{fixture["x"]}" y="{fixture["y"]}" width="{fixture["width"]}" height="{fixture["height"]}" rx="7" fill="{fill}" fill-opacity="{opacity}" stroke="{colour if active else "#9aa7ae"}" stroke-width="{4 if active else 1.5}"/>')
        tx=fixture["x"]+fixture["width"]/2; ty=fixture["y"]+22
        out.append(f'<text x="{tx}" y="{ty}" text-anchor="middle" fill="{"white" if active else NAVY}" font-size="15" font-weight="750">{html.escape(fixture["label"])}</text>')
        if active:
            count=sum(1 for value in highlight_locations if fixture_id(value)==fid)
            if count:
                out.append(f'<circle cx="{fixture["x"]+fixture["width"]-9}" cy="{fixture["y"]+10}" r="10" fill="white"/><text x="{fixture["x"]+fixture["width"]-9}" y="{fixture["y"]+14}" text-anchor="middle" fill="{colour}" font-size="10" font-weight="800">{count}</text>')
        out.append('</g></a>')
    out.append(f'<a href="?page={quote(page)}&area=D" target="_self"><rect x="35" y="405" width="250" height="52" rx="10" fill="#fff6e7" stroke="{AREA_COLOURS["D"]}" stroke-width="3"/><text x="160" y="437" text-anchor="middle" fill="{AREA_COLOURS["D"]}" font-size="16" font-weight="750">AREA D · FOH STORAGE →</text></a>')
    out.append(f'<a href="?page={quote(page)}&area=E" target="_self"><rect x="35" y="470" width="250" height="52" rx="10" fill="#f5effc" stroke="{AREA_COLOURS["E"]}" stroke-width="3"/><text x="160" y="502" text-anchor="middle" fill="{AREA_COLOURS["E"]}" font-size="16" font-weight="750">AREA E · CLEAR BOXES →</text></a>')
    out.append('<text x="900" y="535" text-anchor="middle" fill="#526a82" font-size="15" font-weight="700">STORE FRONT</text><path d="M900 545v30m-8-10 8 10 8-10" stroke="#526a82" stroke-width="2" fill="none"/>')
    out.append('</svg>')
    return ''.join(out)

def foh_map_svg(highlight_locations=(), selected_location=None, page="Locations"):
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
        out.append(f'<a href="{href}" target="_self"><circle class="map-dot" cx="{position["x"]}" cy="{position["y"]}" r="{13 if active else 9}" fill="{colour}" stroke="white" stroke-width="3"/>')
        if active: out.append(f'<text x="{position["x"]+16}" y="{position["y"]-12}" fill="{colour}" font-size="15" font-weight="800">{html.escape(position["fixture"])}</text>')
        out.append('</a>')
    out.append(f'<text x="380" y="34" text-anchor="middle" fill="{AREA_COLOURS["D"]}" font-size="19" font-weight="800">AREA D · FOH STORAGE</text>')
    out.append(f'<text x="380" y="880" text-anchor="middle" fill="{AREA_COLOURS["D"]}" font-size="17" font-weight="800">STORE ENTRANCE</text></svg>')
    return ''.join(out)

def render_maps(highlight_locations=(), selected_location=None, page="Locations"):
    default="Store map (FOH)" if (selected_location or "").startswith("FOH-D-") else "BOH overview"
    if any(str(value).startswith("FOH-D-") for value in highlight_locations): default="Store map (FOH)"
    view=st.radio("MAP VIEW",["BOH overview","Store map (FOH)"],index=1 if default.startswith("Store") else 0,horizontal=True,key=f"map_view_{page}")
    if view=="BOH overview": st.markdown(boh_map_svg(highlight_locations,selected_location,page),unsafe_allow_html=True)
    else: st.markdown(foh_map_svg(highlight_locations,selected_location,page),unsafe_allow_html=True)
    st.caption("Click a fixture to inspect its grid. On the FOH map, click a position to open its contents.")

def fixture_locations(fid):
    area,fixture=fid.split("-",1)
    return query("""select location_id,display_name from location_metadata where active and location_id like %s order by location_id""",(f"BOH-{area}-{fixture}-%",))

def render_compartment_grid(fid, selected_location=None, page="Locations"):
    rows=fixture_locations(fid)
    parsed=[(row,location_parts(row["location_id"])) for row in rows]
    parsed=[item for item in parsed if item[1]]
    if not parsed:
        st.info("No exact compartments are registered for this fixture."); return
    area,fixture=fid.split("-",1); colour=AREA_COLOURS[area]
    st.markdown(f"#### Compartment grid · Area {area} / {fixture}")
    side_values=sorted({p["side"] for _,p in parsed})
    side=st.radio("Face",side_values,horizontal=True,key=f"side_{fid}")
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
                if cell.button(label,key=f"grid_{code}",use_container_width=True,type="primary" if code==selected_location else "secondary"):
                    st.query_params["page"]=page; st.query_params["area"]=area; st.query_params["location"]=code; st.query_params["fixture"]=fid; st.rerun()
            else: cell.write("—")
    st.markdown(f'<div class="map-note" style="border-left-color:{colour}">Selected face: Side {side}. Exact cells open the location in this read-only release.</div>',unsafe_allow_html=True)

st.markdown(f"""<style>
:root{{color-scheme:light!important}}
html,body,.stApp,[data-testid="stAppViewContainer"],[data-testid="stMain"]{{background:#f7f8fa!important;color:{NAVY}!important;color-scheme:light!important}}
[data-testid="stHeader"],header{{background:#f7f8fa!important;color:{NAVY}!important}}
[data-testid="stToolbar"],[data-testid="stToolbar"] button{{color:{NAVY}!important}}
[data-testid="stToolbar"] svg,header svg{{fill:{NAVY}!important;color:{NAVY}!important}}
.boh-header{{padding:1.05rem 1.3rem;background:white;border-radius:14px;border:1px solid #e2e7eb;margin-bottom:.8rem}}
.boh-kicker{{color:#526a82;font-size:.76rem;letter-spacing:.09em}}
.boh-title{{color:{NAVY};font-size:1.7rem;font-weight:760;margin:.12rem 0}}
.boh-subtitle{{color:#65788b}}
.read-only{{background:#eef7f2;color:{NAVY}!important;border-left:5px solid {GREEN};padding:.7rem 1rem;border-radius:8px;margin:.5rem 0 1rem}}
h1,h2,h3,h4,h5,h6,p,span,li,[data-testid="stCaptionContainer"]{{color:{NAVY}}}
[data-testid="stWidgetLabel"] p,[data-testid="stRadio"] label p,[data-testid="stSelectbox"] label p,[data-testid="stTextInput"] label p{{color:#526a82!important;font-weight:650!important}}
[data-testid="stRadio"] div[role="radiogroup"] label{{background:white!important;border:1px solid #dce3e6!important;border-radius:9px!important;padding:.42rem .65rem!important;margin:.08rem!important}}
[data-testid="stRadio"] div[role="radiogroup"] label:has(input:checked){{background:#eef7f2!important;border-color:{GREEN}!important}}
[data-testid="stRadio"] div[role="radiogroup"] label:has(input:checked) p{{color:{GREEN}!important;font-weight:750!important}}
div[data-baseweb="select"]>div,[data-testid="stTextInput"] input{{background:white!important;color:{NAVY}!important;border-color:#cfd8dd!important;-webkit-text-fill-color:{NAVY}!important}}
div[data-baseweb="select"] svg{{fill:{NAVY}!important}}
div[role="listbox"],div[role="option"]{{background:white!important;color:{NAVY}!important}}
div[role="option"]:hover,div[role="option"][aria-selected="true"]{{background:#eef7f2!important;color:{GREEN}!important}}
[data-testid="stTextInput"] input::placeholder{{color:#8a99a5!important;-webkit-text-fill-color:#8a99a5!important}}
[data-testid="stMetric"]{{background:white;border:1px solid #e2e7eb;padding:.7rem 1rem;border-radius:10px}}
[data-testid="stMetric"] *{{color:{NAVY}!important}}
.floor-svg,.foh-svg{{width:100%;height:auto;max-height:520px;background:white;border:1px solid #e2e7eb;border-radius:14px;padding:.45rem}}
.map-hit,.map-dot{{cursor:pointer;transition:filter .15s ease,opacity .15s ease}}.map-hit:hover,.map-dot:hover{{filter:brightness(.88)}}
.map-note{{background:white;color:{NAVY};border-left:5px solid #526a82;padding:.65rem .8rem;border-radius:7px;margin-top:.6rem}}
button,[data-testid="stBaseButton-secondary"]{{color:{NAVY}!important;background:white!important;border-color:#cfd8dd!important}}
[data-testid="stBaseButton-primary"]{{color:white!important;background:{GREEN}!important;border-color:{GREEN}!important}}
[data-testid="stBaseButton-primary"] *{{color:white!important}}
@media(max-width:700px){{
  .block-container{{padding:.65rem .75rem 5rem!important;max-width:100%!important}}
  [data-testid="stHeader"]{{height:2.6rem!important}}
  .boh-header{{padding:.75rem .85rem!important;border-radius:10px!important;margin-bottom:.6rem!important}}
  .boh-kicker{{font-size:.64rem!important;letter-spacing:.07em!important}}
  .boh-title{{font-size:1.32rem!important;line-height:1.18!important;margin:.18rem 0!important}}
  .boh-subtitle{{font-size:.88rem!important;line-height:1.35!important}}
  .read-only{{font-size:.88rem!important;line-height:1.38!important;padding:.65rem .75rem!important}}
  h1{{font-size:1.7rem!important}} h2{{font-size:1.45rem!important}} h3{{font-size:1.2rem!important}}
  [data-testid="stRadio"] div[role="radiogroup"]{{display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:.35rem!important}}
  [data-testid="stRadio"] div[role="radiogroup"] label{{width:100%!important;margin:0!important;padding:.48rem .55rem!important}}
  [data-testid="stRadio"] div[role="radiogroup"] label p{{font-size:.86rem!important;line-height:1.2!important}}
  [data-testid="stHorizontalBlock"]{{gap:.65rem!important}}
  div[data-baseweb="select"]>div,[data-testid="stTextInput"] input{{min-height:2.8rem!important;font-size:1rem!important}}
  .floor-svg,.foh-svg{{max-height:none!important;border-radius:10px!important}}
}}
</style>
<section class="boh-header"><div class="boh-kicker">ONLINE STAGING ENVIRONMENT</div><div class="boh-title">BOH LOCATION MANAGER</div><div class="boh-subtitle">Style-colour coverage and compartment management · {APP_VERSION}</div></section>""",unsafe_allow_html=True)

ok,message,counts=status()
if not ok: st.error(message); st.stop()
st.markdown('<div class="read-only"><b>Validated read-only staging.</b> Search and inspection are enabled. Scanning, movement and removal remain disabled.</div>',unsafe_allow_html=True)
pages=["Deployment status","Find Product","Locations","Reports"]
requested=st.query_params.get("page","Deployment status")
if requested not in pages: requested="Deployment status"
page=st.radio("Navigation",pages,index=pages.index(requested),horizontal=True,label_visibility="collapsed")
if page!=requested:
    st.query_params["page"]=page
    for key in ("fixture","location","area"):
        if key in st.query_params: del st.query_params[key]

if page=="Deployment status":
    cols=st.columns(4)
    for column,(label,key) in zip(cols,(("Observations","observations"),("Active assignments","current_assignments"),("Area E boxes","storage_containers"),("Catalogue UPCs","catalogue_products"))): column.metric(label,f"{counts.get(key,0):,}")
    checks=reconciliation(); st.subheader("Relationship reconciliation"); check_cols=st.columns(3)
    for column,(label,key) in zip(check_cols,(("Assignments without catalogue data","unmapped_assignments"),("Assignments with invalid locations","invalid_locations"),("Invalid container placements","invalid_container_placements"))):
        value=checks[key]; column.metric(label,value,"OK" if value==0 else "Review required")

elif page=="Find Product":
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
        if locations:
            st.dataframe(locations,use_container_width=True,hide_index=True)
            known=[row["physical_location"] for row in locations if row.get("physical_location")]
            st.markdown("#### Location visualization")
            render_maps(known,known[0] if known else None,"Find Product")
            requested_fixture=st.query_params.get("fixture")
            if requested_fixture:
                preview_location=st.query_params.get("location") or (known[0] if len(known)==1 else None)
                render_compartment_grid(requested_fixture,preview_location,"Find Product")
                if preview_location:
                    preview_contents=location_contents(preview_location)
                    st.markdown(f"#### Selected compartment · `{preview_location}`")
                    if preview_contents: st.dataframe(preview_contents,use_container_width=True,hide_index=True)
                    else: st.info("This compartment currently has no direct merchandise assignments.")
        else: st.info("This catalogue product has no active location assignment.")
    elif submitted: st.info("No catalogue products matched that search.")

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
        st.markdown(f"### {selected['location_id']}"); st.write(f"{selected['classification']} · {selected['display_name'] or 'No display name'}")
        contents=location_contents(selected_id); st.markdown(f"#### Current merchandise · {len(contents)} distinct UPC(s)")
        if contents: st.dataframe(contents,use_container_width=True,hide_index=True)
        else: st.info("This location has no current merchandise assignments.")
        st.markdown("#### Location visualization")
        render_maps([selected_id],selected_id,"Locations")
        requested_fixture=st.query_params.get("fixture") or fixture_id(selected_id)
        if requested_fixture: render_compartment_grid(requested_fixture,selected_id,"Locations")

elif page=="Reports":
    st.subheader("Printable storage maps and operational reports")
    st.caption("Review live PostgreSQL records, sort the preview by selecting a column heading, and download a staff-ready HTML report for printing.")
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
    if report_type=="Location & Contents Sheets": rows=report_location_contents(scope,report_filter)
    elif report_type=="Product Location List": rows=report_product_locations(report_filter)
    elif report_type=="Data Quality Check": rows=report_data_quality()
    else: rows=report_activity(report_filter)
    st.markdown(f"#### Report preview · {len(rows):,} row(s)")
    if rows:
        st.dataframe(rows,use_container_width=True,hide_index=True,height=520)
    else: st.info("No records match the selected report and filter.")
    printable=report_html(report_type,rows)
    st.download_button("Download printable HTML",printable,file_name=re.sub(r'[^A-Za-z0-9]+','_',report_type).strip('_')+'.html',mime="text/html",type="primary")
    st.caption("Open the downloaded HTML in Safari or Chrome and choose Print. The online report is generated from the same live records shown above.")
