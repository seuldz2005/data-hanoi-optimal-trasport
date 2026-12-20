"""Build docs/index.html: 126 communes + vaccination sites + OSM lower-secondary schools (self-contained)."""
import csv, json, pathlib
R = pathlib.Path(__file__).resolve().parents[1]
rd = lambda p: list(csv.DictReader(open(R / p, encoding="utf-8-sig")))
sites = [dict(n=r["ten_co_so"], a=r["dia_chi"], lat=float(r["lat"]), lon=float(r["lon"]), q=r["do_chinh_xac"]) for r in rd("data/appendix/vaccination_sites.csv")]
schools = [dict(n=r["ten"] or "(unnamed)", lat=float(r["lat"]), lon=float(r["lon"])) for r in rd("data/appendix/truong_thcs_hanoi.csv")]
geo = (R / "data/boundaries/hanoi_126_communes.geojson").read_text(encoding="utf-8")
html = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Hanoi - 126 communes, vaccination sites, schools</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<style>html,body,#m{height:100%;margin:0}.n{position:absolute;z-index:999;bottom:8px;left:8px;background:#fff;padding:4px 8px;font:12px sans-serif;max-width:420px}</style></head>
<body><div id="m"></div><div class="n">Boundaries: thanglequoc/vietnamese-provinces-database @8b78ba5 (MIT, unofficial). Sites: Hanoi open data 2025, geocoded with Google Maps. Schools: OpenStreetMap (ODbL), may be incomplete.</div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script><script>
const G=__GEO__,S=__SITES__,H=__SCHOOLS__;
const m=L.map('m').setView([21.03,105.85],10);
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'&copy; OpenStreetMap contributors'}).addTo(m);
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const b=L.geoJSON(G,{style:f=>({color:f.properties.type=='ward'?'#1d4ed8':'#047857',weight:1,fillOpacity:.08}),
 onEachFeature:(f,l)=>l.bindTooltip(esc(f.properties.full_name)+' ('+f.properties.area_km2+' km2)')}).addTo(m);
const col={full:'#16a34a',street:'#ca8a04',area:'#ea580c',ward:'#dc2626'};
const sv=L.layerGroup(S.map(s=>L.circleMarker([s.lat,s.lon],{radius:4,color:col[s.q]||'#000',weight:1,fillOpacity:.8}).bindPopup('<b>'+esc(s.n)+'</b><br>'+esc(s.a)+'<br>precision: '+esc(s.q)))).addTo(m);
const sc=L.layerGroup(H.map(s=>L.circleMarker([s.lat,s.lon],{radius:3,color:'#7c3aed',weight:1,fillOpacity:.7}).bindPopup(esc(s.n)))).addTo(m);
L.control.layers(null,{'Communes (126)':b,'Vaccination sites (477; green=full, yellow=street, orange=area, red=ward)':sv,'Lower-secondary schools (630)':sc},{collapsed:false}).addTo(m);
</script></body></html>"""
html = html.replace("__GEO__", geo).replace("__SITES__", json.dumps(sites, ensure_ascii=False)).replace("__SCHOOLS__", json.dumps(schools, ensure_ascii=False))
(R / "docs").mkdir(exist_ok=True)
(R / "docs/index.html").write_text(html, encoding="utf-8")
print(len(html) / 1e6, "MB")
