import json
import math
import streamlit as st
import folium
from streamlit_folium import st_folium
from streamlit_geolocation import streamlit_geolocation
import osmnx as ox
import networkx as nx

# 1. 페이지 초기 설정
st.set_page_config(
    page_title="원주 인프라 탐색",
    page_icon="🗺️",
    layout="centered",
    initial_sidebar_state="collapsed",
)

# 전체화면 반응형 지도 및 오버레이 CSS 스타일 정의
st.markdown("""
<style>
#MainMenu, header, footer, [data-testid="stToolbar"] { visibility: hidden; height: 0; }
.block-container { padding: 0px !important; max-width: 100% !important; }
div[data-testid="stElementContainer"] { margin-bottom: 0px; }

/* 하단 인터랙티브 제어 패널 스타일 */
.control-panel {
    background: white;
    padding: 24px 20px;
    border-radius: 20px 20px 0 0;
    box-shadow: 0 -6px 24px rgba(0,0,0,0.09);
    position: relative;
    z-index: 999;
    margin-top: -15px;
}
/* 랭킹 리포트 카드 레이아웃 */
.rank-item {
    display: flex; align-items: center; gap: 12px;
    background: #f8fafc; border-radius: 12px;
    padding: 12px 14px; margin-bottom: 8px;
    border-left: 4px solid #3b82f6;
    box-shadow: 0 2px 4px rgba(0,0,0,0.02);
}
.rank-num {
    width:24px; height:24px; border-radius:50%; background:#3b82f6;
    display:flex; align-items:center; justify-content:center;
    font-size:12px; font-weight:700; color:white; flex-shrink:0;
}
.rank-name { font-size:14px; font-weight:700; color:#1e293b; }
.rank-dist { font-size:14px; font-weight:700; color:#4361ee; margin-left: auto; }

/* 가로 칩 필터용 버튼 스타일 스타일링 정의 */
div[data-testid="stColumn"] button {
    border-radius: 20px !important;
    padding: 6px 14px !important;
    font-weight: 600 !important;
    font-size: 13px !important;
    transition: all 0.2s ease;
}
</style>
""", unsafe_allow_html=True)

# ─────────────────────────────────────────
# 데이터 셋 및 세션 독립 제어 시스템 초기화
# ─────────────────────────────────────────
CATEGORY_MAP = {
    "hospital":"의료", "clinic":"의료",
    "townhall":"행정", "government":"행정",
    "school":"교육", "university":"교육",
    "library":"공공시설", "park":"공공시설",
    "police":"안전", "fire_station":"안전",
}
COLORS = {"의료":"#3b82f6", "행정":"#a855f7", "교육":"#f97316", "공공시설":"#22c55e", "안전":"#ef4444"}
ALL_CATS = ["의료", "행정", "교육", "공공시설", "안전"]
WALK_SPEED = 80

def meters_to_time(m):
    return f"약 {max(1, round(m / WALK_SPEED))}분"

# 세션 기본값 선언 (렌더링 루프에서 증발하지 않도록 유지)
if "center_lat" not in st.session_state: st.session_state.center_lat = 37.3422
if "center_lon" not in st.session_state: st.session_state.center_lon = 127.9202
if "clicked_lat" not in st.session_state: st.session_state.clicked_lat = None
if "clicked_lon" not in st.session_state: st.session_state.clicked_lon = None
if "confirmed" not in st.session_state: st.session_state.confirmed = False
if "active_cats" not in st.session_state: st.session_state.active_cats = set(ALL_CATS)
if "results" not in st.session_state: st.session_state.results = []

@st.cache_data
def load_facilities():
    try:
        with open("data.geojson", encoding="utf-8") as f:
            geo = json.load(f)
        result = []
        for feat in geo["features"]:
            props, geom = feat["properties"], feat["geometry"]
            cat = None
            for key in ["amenity","leisure","office","building"]:
                if props.get(key,"") in CATEGORY_MAP:
                    cat = CATEGORY_MAP[props[key]]; break
            if not cat: continue
            if geom["type"] == "Point": lon, lat = geom["coordinates"]
            elif geom["type"] == "Polygon": lon, lat = geom["coordinates"][0][0]
            else: continue
            result.append({"name":props.get("name","이름없음"), "category":cat, "lat":float(lat), "lon":float(lon)})
        return result
    except:
        return [{"name": "원주 세브란스병원", "category": "의료", "lat": 37.3458, "lon": 127.9215}]

@st.cache_resource
def load_graph():
    try: return ox.load_graphml("wonju_walk.graphml")
    except:
        G = ox.graph_from_point((37.3422,127.9202), dist=3000, network_type="walk", simplify=True)
        ox.save_graphml(G, "wonju_walk.graphml")
        return G

def haversine(la1,lo1,la2,lo2):
    R=6371000; dl=math.radians(la2-la1); dn=math.radians(lo2-lo1)
    a=math.sin(dl/2)**2+math.cos(math.radians(la1))*math.cos(math.radians(la2))*math.sin(dn/2)**2
    return R*2*math.atan2(math.sqrt(a),math.sqrt(1-a))

def road_path(G,olat,olon,dlat,dlon):
    try:
        o=ox.nearest_nodes(G,olon,olat); d=ox.nearest_nodes(G,dlon,dlat)
        ns=nx.shortest_path(G,o,d,weight="length")
        coords=[(G.nodes[n]["y"],G.nodes[n]["x"]) for n in ns]
        dist=sum(G[ns[i]][ns[i+1]][0].get("length",0) for i in range(len(ns)-1))
        return coords,round(dist)
    except: return None,None

facilities = load_facilities()

# ─────────────────────────────────────────
# 1. Folium 지도 카메라 및 요소 구성
# ─────────────────────────────────────────
view_lat = st.session_state.clicked_lat if st.session_state.clicked_lat else st.session_state.center_lat
view_lon = st.session_state.clicked_lon if st.session_state.clicked_lon else st.session_state.center_lon

m = folium.Map(location=[view_lat, view_lon], zoom_start=15, tiles="CartoDB positron", zoom_control=False)

# 인프라 고유 마커 렌더링
for fac in facilities:
    if fac["category"] not in st.session_state.active_cats: continue
    color = COLORS.get(fac["category"], "#888")
    folium.CircleMarker(
        [fac["lat"], fac["lon"]], radius=5,
        color=color, fill=True, fill_color=color, fill_opacity=0.8, weight=1
    ).add_to(m)

# 지도를 클릭했을 때 임시 핀 렌더링
if st.session_state.clicked_lat and not st.session_state.confirmed:
    clat, clon = st.session_state.clicked_lat, st.session_state.clicked_lon
    popup_html = """
    <div style="font-family:'Malgun Gothic',sans-serif; text-align:center; width:140px; padding:5px 0;">
        <div style="font-size:12px; font-weight:bold; margin-bottom:6px; color:#e67e22;">📍 임시 선택 지점</div>
        <div style="font-size:11px; color:#475569; line-height:1.4;">하단 패널에서<br><b>최종 확정</b>을 누르세요.</div>
    </div>
    """
    folium.Marker(
        [clat, clon],
        popup=folium.Popup(popup_html, max_width=180, show=True),
        icon=folium.Icon(color="orange", icon="info-sign")
    ).add_to(m)

# 최종 분석 위치 확정 시 시각화 요소 배치
if st.session_state.confirmed:
    cc_lat, cc_lon = st.session_state.center_lat, st.session_state.center_lon
    folium.Marker([cc_lat, cc_lon], icon=folium.Icon(color="red", icon="star")).add_to(m)
    folium.Circle([cc_lat, cc_lon], radius=800, color="#3b82f6", weight=1.5, fill=True, fill_opacity=0.03).add_to(m)

    path_colors = ["#3b82f6", "#ef4444", "#10b981", "#f59e0b", "#6366f1"]
    for i, r in enumerate(st.session_state.results[:5]):
        if r.get("path_coords"):
            folium.PolyLine(r["path_coords"], color=path_colors[i % 5], weight=5, opacity=0.85).add_to(m)

# 2. 네이버 스타일 상단 플로팅 카드
naver_ui_html = f"""
<div style="
    position: fixed; top: 20px; left: 50%; transform: translateX(-50%);
    width: 88%; max-width: 440px;
    background: rgba(255, 255, 255, 0.98);
    box-shadow: 0 4px 22px rgba(0,0,0,0.16);
    border-radius: 14px; padding: 14px; z-index: 1000;
    font-family: 'Apple SD Gothic Neo', sans-serif;
">
    <div style="font-size: 16px; font-weight: bold; color: #1e293b; margin-bottom: 2px;">🗺️ 원주 인프라 내비게이터</div>
    <div style="font-size: 11px; color: #94a3b8; margin-bottom: 10px;">원하는 지도상의 위치를 클릭해 보세요.</div>
    <div style="display: flex; justify-content: space-between; align-items: center; background: #f8fafc; padding: 8px 12px; border-radius: 8px;">
        <span style="font-size: 12px; font-weight: 600; color: #475569;">📍 확정된 중심 좌표</span>
        <span style="font-size: 12px; font-weight: 700; color: #3b82f6;">{st.session_state.center_lat:.4f}, {st.session_state.center_lon:.4f}</span>
    </div>
</div>
"""
m.get_root().html.add_child(folium.Element(naver_ui_html))

# 지도 드로잉 실행
map_data = st_folium(m, width="100%", height=500, returned_objects=["last_clicked"], key="wonju_map")

# 지도 클릭 액션 제어 루프
if map_data and map_data.get("last_clicked"):
    c = map_data["last_clicked"]
    nlat, nlon = round(c["lat"], 6), round(c["lng"], 6)
    if nlat != st.session_state.clicked_lat or nlon != st.session_state.clicked_lon:
        st.session_state.clicked_lat = nlat
        st.session_state.clicked_lon = nlon
        st.session_state.confirmed = False
        st.rerun()


# ─────────────────────────────────────────
# 3. 하단 인터랙티브 제어 및 확정 패널
# ─────────────────────────────────────────
st.markdown('<div class="control-panel">', unsafe_allow_html=True)

# 클릭 좌표가 유효할 때 최종 확정 버튼 패널 활성화
if st.session_state.clicked_lat and not st.session_state.confirmed:
    st.warning(f"선택된 타깃 좌표: ({st.session_state.clicked_lat}, {st.session_state.clicked_lon})")
    if st.button("🚨 이 위치로 확정 및 도보 800m 최단경로 분석", use_container_width=True, type="primary"):
        st.session_state.center_lat = st.session_state.clicked_lat
        st.session_state.center_lon = st.session_state.clicked_lon
        st.session_state.confirmed = True
        
        with st.spinner("🚶 원주시 도보 도로망 그래프 네트워크 연산 중..."):
            G = load_graph()
            nearby = [{**fac, "straight_dist": round(haversine(st.session_state.center_lat, st.session_state.center_lon, fac["lat"], fac["lon"]))}
                      for fac in facilities if fac["category"] in st.session_state.active_cats]
            nearby = [f for f in nearby if f["straight_dist"] <= 800]
            nearby = sorted(nearby, key=lambda x: x["straight_dist"])[:8]
            
            analyzed_results = []
            for fac in nearby:
                coords, rd = road_path(G, st.session_state.center_lat, st.session_state.center_lon, fac["lat"], fac["lon"])
                if rd and rd <= 800:
                    analyzed_results.append({**fac, "path_coords": coords, "road_dist": rd})
            analyzed_results.sort(key=lambda x: x["road_dist"])
            st.session_state.results = analyzed_results
        st.rerun()
else:
    if not st.session_state.confirmed:
        st.info("💡 위의 지도 화면을 터치(클릭)하시면 해당 위치에 확정 버튼 패널이 생성됩니다.")

# GPS 컨트롤 컴포넌트
col_gps, col_blank = st.columns([1, 1])
with col_gps:
    location = streamlit_geolocation()
    if location and location.get("latitude"):
        glat, glon = round(location["latitude"], 6), round(location["longitude"], 6)
        if glat != st.session_state.center_lat or glon != st.session_state.center_lon:
            st.session_state.clicked_lat = glat
            st.session_state.clicked_lon = glon
            st.session_state.confirmed = False
            st.rerun()


# 💡 [요청 반영 섹션]: 가로형 칩 필터 인터페이스 (동그란 색상 점 아이콘 포함)
st.markdown("<p style='font-size:13px; font-weight:700; color:#475569; margin-bottom:8px;'>🔍 인프라 카테고리 필터링</p>", unsafe_allow_html=True)

# 카테고리 개수만큼 가로 칸(Column) 나누기
cat_cols = st.columns(len(ALL_CATS))

for index, cat_name in enumerate(ALL_CATS):
    with cat_cols[index]:
        # 선택 여부에 따른 동그라미 아이콘 색상 및 레이블 정의
        is_active = cat_name in st.session_state.active_cats
        dot_color = COLORS[cat_name] if is_active else "#cbd5e1"
        
        # 버튼 텍스트에 HTML로 컬러 동그라미 유니코드(●) 주입
        button_text = f"● {cat_name}" if is_active else f"○ {cat_name}"
        button_type = "secondary" if is_active else "primary" 
        
        # 버튼을 렌더링하고 클릭 시 상태 반전(토글)
        if st.button(button_text, key=f"btn_cat_{cat_name}", use_container_width=True):
            if is_active:
                st.session_state.active_cats.remove(cat_name) # 포함되어 있으면 제거
            else:
                st.session_state.active_cats.add(cat_name)    # 포함되어 있지 않으면 추가
            st.session_state.confirmed = False  # 필터 변경 시 결과 리셋
            st.rerun()


# 결과 리포트 출력 창
if st.session_state.confirmed and st.session_state.results:
    st.markdown("<h5 style='margin-top:15px; color:#3b82f6; font-weight:700;'>🏃 반경 800m 실제 도보 최단거리 결과</h5>", unsafe_allow_html=True)
    for i, r in enumerate(st.session_state.results[:3]):
        rd = r.get("road_dist", 0)
        st.markdown(f"""
        <div class="rank-item">
            <div class="rank-num">{i+1}</div>
            <div class="rank-name">{r['name']} ({r['category']})</div>
            <div class="rank-dist">{rd}m ({meters_to_time(rd)})</div>
        </div>
        """, unsafe_allow_html=True)
elif st.session_state.confirmed:
    st.error("⚠️ 반경 800m 이내에 선택한 카테고리의 시설이 없거나 도보 도로망 진입이 불가능한 고립 지대입니다.")

st.markdown('</div>', unsafe_allow_html=True)
