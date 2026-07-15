# -*- coding: utf-8 -*-
"""
신한은행 vs 국민은행 구글 뉴스 수집 & 키워드 비교 - Streamlit 대시보드

실행 방법:
    streamlit run streamlit_app.py

주의:
- 같은 폴더에 bank_news_scraper.py 가 있어야 합니다 (거기 있는 수집 함수들을 그대로 가져다 씁니다).
- Selenium 보완 수집을 켜면 로컬에 Chrome + ChromeDriver가 설치되어 있어야 합니다.
- 1000건 수집은 시간이 꽤 걸릴 수 있습니다 (요청 사이 딜레이 포함).
"""

import time
import pandas as pd
import streamlit as st

from bank_news_scraper import (
    fetch_rss_by_period,
    collect_via_rss,
    collect_via_selenium,
    extract_keywords,
    STOPWORDS,
)
from datetime import date, timedelta

# ----------------------------------------------------------------------
# 페이지 기본 설정
# ----------------------------------------------------------------------

st.set_page_config(
    page_title="은행 뉴스 키워드 비교",
    layout="wide",
)

st.title("🏦 은행별 구글 뉴스 키워드 비교 대시보드")
st.caption("신한은행 vs 국민은행 (또는 원하는 은행 두 곳) 뉴스 제목/요약을 수집해 언급 키워드를 비교합니다.")

# ----------------------------------------------------------------------
# 세션 상태 초기화 (재실행돼도 결과 유지)
# ----------------------------------------------------------------------

if "df_total" not in st.session_state:
    st.session_state.df_total = pd.DataFrame()


# ----------------------------------------------------------------------
# 사이드바: 수집 설정
# ----------------------------------------------------------------------

st.sidebar.header("⚙️ 수집 설정")

bank_a = st.sidebar.text_input("비교 대상 1", value="신한은행")
bank_b = st.sidebar.text_input("비교 대상 2", value="국민은행")

target_count = st.sidebar.slider(
    "은행별 목표 수집 건수",
    min_value=50,
    max_value=1000,
    value=300,
    step=50,
    help="너무 크게 잡으면 수집 시간이 오래 걸립니다. 먼저 200~300건으로 테스트해보세요.",
)

use_selenium = st.sidebar.checkbox(
    "RSS로 목표치 부족 시 Selenium 보완 수집",
    value=False,
    help="로컬에 Chrome/ChromeDriver가 설치되어 있어야 동작합니다.",
)

top_n = st.sidebar.slider("키워드 비교 상위 개수", min_value=5, max_value=50, value=20, step=5)

run_button = st.sidebar.button("🔍 뉴스 수집 시작", type="primary")


# ----------------------------------------------------------------------
# 진행상황을 화면에 보여주면서 수집하는 함수
# (bank_news_scraper.collect_via_rss 로직을 화면 출력용으로 다시 감쌈)
# ----------------------------------------------------------------------

def collect_bank_news_with_progress(keyword: str, target: int, use_selenium_fallback: bool,
                                     log_area, progress_bar) -> pd.DataFrame:
    all_rows = []
    seen_links = set()
    today = date.today()
    max_months_back = 36

    for i in range(max_months_back):
        period_end = today - timedelta(days=30 * i)
        period_start = period_end - timedelta(days=30)

        rows = fetch_rss_by_period(keyword, period_start, period_end)

        new_count = 0
        for row in rows:
            if row["링크"] and row["링크"] not in seen_links:
                seen_links.add(row["링크"])
                all_rows.append(row)
                new_count += 1

        log_area.write(f"[{keyword}] {period_start} ~ {period_end} : 신규 {new_count}건 (누적 {len(all_rows)}건)")
        progress_bar.progress(min(len(all_rows) / target, 1.0))

        time.sleep(1.0)  # 요청 간 최소 대기

        if len(all_rows) >= target:
            break

    df_rss = pd.DataFrame(all_rows[:target])

    remaining = target - len(df_rss)
    if remaining > 0 and use_selenium_fallback:
        log_area.write(f"[{keyword}] RSS만으로 부족 ({len(df_rss)}/{target}) → Selenium 보완 수집 시작")
        df_selenium = collect_via_selenium(keyword, remaining)
        df_all = pd.concat([df_rss, df_selenium], ignore_index=True)
    else:
        df_all = df_rss

    df_all = df_all.drop_duplicates(subset="링크").reset_index(drop=True)
    progress_bar.progress(1.0)
    return df_all


def compare_keywords(df: pd.DataFrame, top_n: int) -> pd.DataFrame:
    result = {}
    for bank, group in df.groupby("은행"):
        all_words = []
        for _, row in group.iterrows():
            combined = f"{row['제목']} {row['요약']}"
            all_words.extend(extract_keywords(combined))
        freq = pd.Series(all_words).value_counts().head(top_n)
        result[bank] = freq
    return pd.DataFrame(result)


# ----------------------------------------------------------------------
# 수집 실행
# ----------------------------------------------------------------------

if run_button:
    if not bank_a.strip() or not bank_b.strip():
        st.error("비교 대상 은행명을 두 개 모두 입력해주세요.")
    else:
        keywords = [bank_a.strip(), bank_b.strip()]
        all_dfs = []

        for kw in keywords:
            st.subheader(f"📡 수집 로그 - {kw}")
            log_area = st.container(height=200)
            progress_bar = st.progress(0.0)

            df_bank = collect_bank_news_with_progress(
                kw, target_count, use_selenium, log_area, progress_bar
            )
            all_dfs.append(df_bank)
            st.success(f"[{kw}] 수집 완료: {len(df_bank)}건")

        df_total = pd.concat(all_dfs, ignore_index=True)
        st.session_state.df_total = df_total


# ----------------------------------------------------------------------
# 결과 화면
# ----------------------------------------------------------------------

df_total = st.session_state.df_total

if df_total.empty:
    st.info("왼쪽 사이드바에서 설정을 확인하고 '뉴스 수집 시작' 버튼을 눌러주세요.")
else:
    st.header("📊 수집 결과")

    col1, col2 = st.columns(2)
    with col1:
        st.metric("전체 수집 건수", len(df_total))
    with col2:
        st.write(df_total["은행"].value_counts())

    tab1, tab2, tab3 = st.tabs(["📰 원본 데이터", "🔑 키워드 비교", "📈 키워드 차트"])

    # --- 탭 1: 원본 데이터 ---
    with tab1:
        selected_bank = st.selectbox("은행 필터", options=["전체"] + df_total["은행"].unique().tolist())
        if selected_bank == "전체":
            st.dataframe(df_total, use_container_width=True)
        else:
            st.dataframe(df_total[df_total["은행"] == selected_bank], use_container_width=True)

        csv_raw = df_total.to_csv(index=False, encoding="utf-8-sig")
        st.download_button(
            "원본 데이터 CSV 다운로드",
            data=csv_raw,
            file_name="bank_news_raw.csv",
            mime="text/csv",
        )

    # --- 탭 2: 키워드 비교표 ---
    with tab2:
        df_compare = compare_keywords(df_total, top_n)
        st.dataframe(df_compare, use_container_width=True)

        csv_compare = df_compare.to_csv(encoding="utf-8-sig")
        st.download_button(
            "키워드 비교표 CSV 다운로드",
            data=csv_compare,
            file_name="bank_news_keyword_compare.csv",
            mime="text/csv",
        )

    # --- 탭 3: 차트 ---
    with tab3:
        df_compare = compare_keywords(df_total, top_n)
        for bank in df_compare.columns:
            st.subheader(f"{bank} 상위 키워드")
            series = df_compare[bank].dropna().sort_values(ascending=False)
            st.bar_chart(series)
