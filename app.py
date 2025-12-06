import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import pydeck as pdk
import altair as alt
import datetime

# --------------------------------------------------------------------------------
# 0. 공통 함수 정의
# --------------------------------------------------------------------------------
def get_env_from_date(d: datetime.date):
    """
    날짜(연중 일수)에 따라 기온/습도를 부드럽게 변화시키는 가상 모델.
    - temp: 대략 0 ~ 30 ℃ (겨울엔 0도 근처, 여름엔 30도 근처)
    - humidity: 대략 35 ~ 90 %
    """
    doy = d.timetuple().tm_yday  # 1~365

    # ★ 온도: 여름(7~8월) 최고, 겨울(1~2월) 최저가 되도록 위상/범위 조정
    # 15 + 15*sin(...)  -> 겨울 약 0℃, 여름 약 30℃
    temp = 15 + 15 * np.sin(2 * np.pi * (doy - 119) / 365.0)

    # ★ 습도: 여름에 높고 겨울에 낮게
    # 60 + 25*sin(...)  -> 겨울 약 35%, 여름 약 85% 근처
    hum_raw = 60 + 25 * np.sin(2 * np.pi * (doy - 119) / 365.0)

    temp = float(np.round(temp, 1))
    hum = 65 + 25 * np.sin(2 * np.pi * (doy - 120) / 365.0)
    hum = int(np.clip(hum, 40, 90))   # ⬅ 최소 40% 고정, 최대 90%


    # 시즌 라벨은 월 기준
    m = d.month
    if 3 <= m <= 5:
        season = "봄 (Spring)"
    elif 6 <= m <= 8:
        season = "여름 (Summer)"
    elif 9 <= m <= 11:
        season = "가을 (Autumn)"
    else:
        season = "겨울 (Winter)"

    return temp, hum, season


    # 반환용 정리
    temp = float(np.round(temp, 1))
    hum = int(np.clip(hum, 30, 95))

    # 시즌 라벨은 월 기준으로 그대로 사용
    m = d.month
    if 3 <= m <= 5:
        season = "봄 (Spring)"
    elif 6 <= m <= 8:
        season = "여름 (Summer)"
    elif 9 <= m <= 11:
        season = "가을 (Autumn)"
    else:
        season = "겨울 (Winter)"

    return temp, hum, season


def get_auto_indices_from_date(d: datetime.date):
    """
    날짜(연중 일수)에 따라 재료별 추가 변수의 '자동 기본값'을 생성.
    - concrete_depth: 0~1 사이 탄산화 깊이 지수
    - rebar_salinity: 0~50 mg/L
    - paint_uv: 0~15 (자외선 지수)
    - waterproof_rain: 0~1 강우량 지수
    """
    doy = d.timetuple().tm_yday

    # 각 변수도 사인 곡선으로 계절성 부여
    concrete_depth = 0.35 + 0.25 * np.sin(2 * np.pi * (doy - 100) / 365.0)
    concrete_depth = float(np.clip(concrete_depth, 0.05, 0.95))

    rebar_salinity = 15 + 12 * np.sin(2 * np.pi * (doy + 10) / 365.0)
    rebar_salinity = float(np.clip(rebar_salinity, 0, 50))

    paint_uv = 7 + 6 * np.sin(2 * np.pi * (doy - 172) / 365.0)
    paint_uv = float(np.clip(paint_uv, 0, 15))

    waterproof_rain = 0.5 + 0.35 * np.sin(2 * np.pi * (doy + 60) / 365.0)
    waterproof_rain = float(np.clip(waterproof_rain, 0.0, 1.0))

    return {
        "concrete_depth": concrete_depth,
        "rebar_salinity": rebar_salinity,
        "paint_uv": paint_uv,
        "waterproof_rain": waterproof_rain,
    }


def compute_lcc_for_t(
    t_replace,
    predicted_rul,
    part_cost,
    labor_cost,
    dt_cost,
    penalty_daily,
    risk_daily,
):
    """LCC(생애주기비용) 및 RUL 오차 계산 함수"""
    # Case 1: 고장 전 교체 (잔여 수명 손실)
    if t_replace <= predicted_rul:
        remaining_life = predicted_rul - t_replace
        lcc = part_cost + labor_cost + (2 * dt_cost) + (remaining_life * penalty_daily)
    # Case 2: 고장 후 교체 (리스크 비용)
    else:
        overrun = t_replace - predicted_rul
        lcc = part_cost + labor_cost + (12 * dt_cost) + (overrun * risk_daily)
    rul_error = abs(t_replace - predicted_rul)
    return lcc, rul_error


# --------------------------------------------------------------------------------
# 1. 페이지 설정 및 세션 초기화
# --------------------------------------------------------------------------------
st.set_page_config(
    page_title="IoT-BIM PdM Platform",
    page_icon="🏗️",
    layout="wide",
)

if "selected_material" not in st.session_state:
    st.session_state.selected_material = None

# 날짜 변화 체크용
if "prev_date" not in st.session_state:
    st.session_state.prev_date = None

# --------------------------------------------------------------------------------
# 2. 인트로 화면 (재료 선택 페이지)
# --------------------------------------------------------------------------------
if st.session_state.selected_material is None:
    st.title("🏗️ IoT-BIM 디지털 트윈을 활용한 재료 수명 예측 및 유지보수 최적화(PdM) 플랫폼")
    st.markdown("### 분석할 **구조 / 비구조 재료**를 선택해주세요.")
    st.info(
        "본 플랫폼은 **BIM 기반 디지털 트윈**과 **LCC 최적화 알고리즘**을 "
        "통합하여 최적의 유지보수 의사결정을 지원합니다."
    )
    st.markdown("---")

    col_a, col_b = st.columns(2)

    # ----- 구조 재료 -----
    with col_a:
        st.subheader("🔩 구조 재료")
        st.markdown("**대상:** 콘크리트, 철근\n\n**열화:** 탄산화 / 부식")

        if st.button("콘크리트 구조체 (Concrete)", use_container_width=True):
            st.session_state.selected_material = "Concrete"
            st.rerun()

        if st.button("철근 구조체 (Rebar)", use_container_width=True):
            st.session_state.selected_material = "Rebar"
            st.rerun()

    # ----- 비구조 재료 -----
    with col_b:
        st.subheader("🎨 비구조 재료")
        st.markdown("**대상:** 외벽 페인트, 방수재\n\n**열화:** 변색 / 누수")

        if st.button("외벽 페인트 (Exterior Paint)", use_container_width=True):
            st.session_state.selected_material = "Paint"
            st.rerun()

        if st.button("방수재 (Waterproofing)", use_container_width=True):
            st.session_state.selected_material = "Waterproof"
            st.rerun()

    st.markdown("---")
    st.image(
        "https://images.unsplash.com/photo-1503387762-592deb58ef4e",
        caption="Smart Construction Management",
        use_column_width=True,
    )

# --------------------------------------------------------------------------------
# 3. 메인 대시보드 화면
# --------------------------------------------------------------------------------
else:
    material = st.session_state.selected_material

    # ================= [사이드바] 환경 & 재료별 변수 =================
    with st.sidebar:
        if st.button("⬅️ 재료 다시 선택하기"):
            st.session_state.selected_material = None
            st.rerun()

        st.markdown("---")
        st.header("📅 환경 변수 제어")

        # 날짜 선택
        selected_date = st.date_input(
            "점검 날짜 선택", datetime.date(2025, 7, 15)
        )
        # 날짜 기반 기온/습도
        temp, humidity, season = get_env_from_date(selected_date)

        st.success(f"**계절:** {season}")
        c1, c2 = st.columns(2)
        c1.metric("🌡️ 기온 (°C)", f"{temp:.1f}")
        c2.metric("💧 습도 (%)", f"{humidity}")

        if humidity >= 80:
            st.error("☔ 고습도 경보 (열화 가속 가능)")

        # 날짜 기반 자동 인덱스 계산
        auto_idx = get_auto_indices_from_date(selected_date)

        st.markdown("---")
        st.subheader(f"🎛️ {material} 추가 변수")

        # 날짜가 바뀌면 해당 재료 변수의 기본값을 자동 갱신
        date_changed = (
            st.session_state.prev_date is None
            or st.session_state.prev_date != selected_date
        )

        # Concrete
        if material == "Concrete":
            if "carbon_depth" not in st.session_state or date_changed:
                st.session_state.carbon_depth = auto_idx["concrete_depth"]

            carbon_depth = st.slider(
                "🧪 탄산화 깊이 지수",
                0.0,
                1.0,
                float(st.session_state.carbon_depth),
                step=0.05,
                key="carbon_depth",
            )

            decay_rate = (
                0.00015 * (1 + carbon_depth * 2)
                + (max(temp, 0) / 200)
                + (humidity / 3000)
            )
            page_title = "🧱 콘크리트 구조체 탄산화 / 열화 모니터링"
            y_label = "상대 압축강도 (%)"
            chart_color = "royalblue"

        # Rebar
        elif material == "Rebar":
            if "rebar_salinity" not in st.session_state or date_changed:
                st.session_state.rebar_salinity = auto_idx["rebar_salinity"]

            salinity = st.slider(
                "🧂 염분 농도 (mg/L)",
                0,
                50,
                int(st.session_state.rebar_salinity),
                key="rebar_salinity",
            )

            decay_rate = 0.0005 * (1 + (temp / 50)) + (salinity / 1000)
            if humidity >= 80:
                decay_rate *= 3.0  # 장마철 가속
            else:
                decay_rate += (humidity / 2000)
            page_title = "🔩 철근 부식 모니터링"
            y_label = "잔존 단면적 (%)"
            chart_color = "firebrick"

        # Paint
        elif material == "Paint":
            if "paint_uv" not in st.session_state or date_changed:
                st.session_state.paint_uv = auto_idx["paint_uv"]

            uv_index = st.slider(
                "☀️ 자외선 지수",
                0,
                15,
                int(st.session_state.paint_uv),
                key="paint_uv",
            )

            decay_rate = 0.0002 * (1 + uv_index) + (abs(temp) / 100)
            if uv_index >= 8:
                decay_rate *= 2.5
            page_title = "🎨 외벽 도장 변색 모니터링"
            y_label = "광택 유지율 (%)"
            chart_color = "deeppink"

        # Waterproof
        else:  # Waterproof
            if "water_rain" not in st.session_state or date_changed:
                st.session_state.water_rain = auto_idx["waterproof_rain"]

            rainfall = st.slider(
                "🌧️ 최근 30일 강우량 지수",
                0.0,
                1.0,
                float(st.session_state.water_rain),
                step=0.05,
                key="water_rain",
            )

            decay_rate = 0.00018 * (1 + rainfall * 3) + (humidity / 2500)
            page_title = "💧 옥상 방수층 누수 위험 모니터링"
            y_label = "방수 성능 지수 (%)"
            chart_color = "teal"

        # 이번 렌더링의 날짜를 기록
        st.session_state.prev_date = selected_date

    # RUL(잔존수명) 계산 (임계점 70% 도달 시간)
    predicted_rul_days = (
        int(np.log(70 / 100) / -decay_rate) if decay_rate > 0 else 3650
    )

    # ================= [메인 레이아웃] =================
    st.title(page_title)
    st.markdown(
        f"**점검일:** {selected_date}  |  "
        f"**AI 예측 RUL:** **{predicted_rul_days} 일**"
    )

    col1, col2 = st.columns([3, 2])

    # -------------------------------------------------------------------------
    # [왼쪽] 디지털 트윈 2D 지도 (pydeck)
    # -------------------------------------------------------------------------
    with col1:
        st.subheader("🗺️ Digital Twin : 2D 상태 매핑")

        # 서울과학기술대학교 다산관 좌표 (대략)
        BUILDING_LAT, BUILDING_LON = 37.632463, 127.078041

        # 가상 센서 데이터 생성
        num_sensors = 220
        prob_critical = min(decay_rate * 500, 0.6)
        prob_warning = 0.2 + prob_critical / 2
        prob_normal = max(0.0, 1 - prob_critical - prob_warning)
        probs = np.array([prob_normal, prob_warning, prob_critical])
        probs = probs / probs.sum()

        status_list = np.random.choice(
            ["Normal", "Warning", "Critical"],
            num_sensors,
            p=probs,
        )
        color_map = {
            "Normal": [0, 200, 120, 200],
            "Warning": [255, 200, 0, 220],
            "Critical": [255, 0, 0, 255],
        }
        colors = [color_map[s] for s in status_list]

        # 다산관 주변 작은 직사각형 안에만 센서 배치
        sensor_data = pd.DataFrame(
            {
                "lat": BUILDING_LAT + np.random.uniform(-0.00018, 0.00018, num_sensors),
                "lon": BUILDING_LON + np.random.uniform(-0.00025, 0.00025, num_sensors),
                "status": status_list,
                "color": colors,
            }
        )

        # 2D 위에서 내려다보는 뷰
        view_state = pdk.ViewState(
            latitude=BUILDING_LAT,
            longitude=BUILDING_LON,
            zoom=18,
            pitch=0,   # 2D top view
            bearing=0,
        )

        layer = pdk.Layer(
            "ScatterplotLayer",
            data=sensor_data,
            get_position="[lon, lat]",
            get_color="color",
            get_radius=6,
            radius_min_pixels=4,
            radius_max_pixels=20,
            pickable=True,
            opacity=0.9,
            stroked=True,
            filled=True,
        )

        r = pdk.Deck(
            layers=[layer],
            initial_view_state=view_state,
            tooltip={"text": "{status}"},
            map_provider="carto",
            map_style="light",   # 밝은 2D 지도
        )

        st.pydeck_chart(r)

    # -------------------------------------------------------------------------
    # [오른쪽] 열화 예측 그래프
    # -------------------------------------------------------------------------
    with col2:
        st.subheader("📉 AI 열화 예측 곡선")

        days = np.arange(0, 365 * 10, 30)
        health_index = 100 * np.exp(-decay_rate * days)

        fig_line = go.Figure()
        fig_line.add_trace(
            go.Scatter(
                x=days,
                y=health_index,
                mode="lines",
                line=dict(color=chart_color, width=3),
                name="성능 곡선",
            )
        )

        # 간단한 신뢰구간 표현
        upper = health_index + 5
        lower = health_index - 5
        fig_line.add_trace(
            go.Scatter(x=days, y=upper, line=dict(width=0), showlegend=False)
        )
        fig_line.add_trace(
            go.Scatter(
                x=days,
                y=lower,
                fill="tonexty",
                fillcolor="rgba(0,100,80,0.15)",
                line=dict(width=0),
                name="95% 신뢰구간",
            )
        )

        fig_line.add_hline(
            y=70,
            line_dash="dash",
            annotation_text="교체 임계점 (70%)",
        )
        fig_line.update_layout(
            height=400,
            margin=dict(t=30, b=0, l=0, r=0),
            yaxis_range=[0, 110],
            xaxis_title="경과 시간 (일)",
            yaxis_title=y_label,
        )
        st.plotly_chart(fig_line, use_container_width=True)

    st.markdown("---")

    # ========================================================================
    # LCC(생애주기비용) 최적화 섹션
    # ========================================================================
    st.header("🧮 LCC(생애주기비용) 최적화 시뮬레이션")

    with st.expander("💡 경제성 분석 파라미터 설정 (열어서 수정 가능)", expanded=True):
        c1, c2, c3 = st.columns(3)
        with c1:
            cost_part = st.number_input(
                "부품/시공 비용 (원)", value=1_500_000, step=100_000
            )
            cost_labor = st.number_input(
                "인건비 (원)", value=500_000, step=50_000
            )
        with c2:
            cost_dt = st.number_input(
                "시간당 다운타임 손실 (원)", value=200_000, step=10_000
            )
            penalty = st.number_input(
                "잔여수명 손실 패널티 (원/일)", value=5_000
            )
        with c3:
            risk = st.number_input(
                "고장/안전 리스크 비용 (원/일)", value=50_000
            )
            horizon = st.slider("분석 기간 (일)", 365, 3650, 2000)

    if st.button("🚀 최적 교체 시기 분석 실행", type="primary"):
        # 1. 가능한 날짜별 비용 계산 (10일 단위)
        t_values = np.arange(1, horizon + 1, 10)
        results = []
        for t in t_values:
            lcc, err = compute_lcc_for_t(
                t,
                predicted_rul_days,
                cost_part,
                cost_labor,
                cost_dt,
                penalty,
                risk,
            )
            results.append({"t_replace": t, "lcc": lcc, "rul_error": err})

        df_res = pd.DataFrame(results)

        # 2. 결과 분석
        best_cost = df_res.loc[df_res["lcc"].idxmin()]  # 비용 최소
        best_bal = df_res.loc[
            (df_res["lcc"] + df_res["rul_error"] * 1000).idxmin()
        ]  # 단순 균형점

        # 3. 결과 시각화
        st.markdown("### 📊 분석 결과")

        res_col1, res_col2 = st.columns([1, 2])

        with res_col1:
            st.success("**💰 비용 최소 전략**")
            st.write(f"- 추천 교체일: **{int(best_cost['t_replace'])}일 후**")
            st.write(f"- 예상 총비용: **{int(best_cost['lcc']):,} 원**")

            st.info("**⚖️ 균형(비용+안전) 전략**")
            st.write(f"- 추천 교체일: **{int(best_bal['t_replace'])}일 후**")

            if predicted_rul_days < 365:
                st.error(
                    f"⚠️ 현재 RUL({predicted_rul_days}일)이 짧아 "
                    "빠른 교체가 필요합니다."
                )

        with res_col2:
            base = alt.Chart(df_res).encode(
                x=alt.X("t_replace", title="교체 시점 (일)")
            )

            line_lcc = base.mark_line(color="blue").encode(
                y=alt.Y("lcc", title="생애주기비용 (원)"),
                tooltip=["t_replace", "lcc"],
            )

            line_err = base.mark_line(color="red", strokeDash=[5, 5]).encode(
                y=alt.Y("rul_error", title="RUL 예측 오차 (일)"),
                tooltip=["rul_error"],
            )

            chart = (
                alt.layer(line_lcc, line_err)
                .resolve_scale(y="independent")
                .properties(
                    title="교체 시점에 따른 비용(파란색) vs RUL 오차(빨간색) 변화"
                )
            )
            st.altair_chart(chart, use_container_width=True)

    st.markdown("---")
