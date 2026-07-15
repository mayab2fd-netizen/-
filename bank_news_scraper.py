# -*- coding: utf-8 -*-
"""
신한은행 vs 국민은행 구글 뉴스 수집 & 언급 키워드 비교 (초중급용)

사용 라이브러리: requests, BeautifulSoup(bs4), Selenium, pandas
- 1차 수집: 구글 뉴스 RSS (news.google.com/rss/search)를 기간별로 분할 검색해서 최대한 많이 모음
- 2차 보완: RSS로 목표치(1000개)를 못 채우면 Selenium으로 news.google.com 실검색 페이지를 스크롤하며 추가 수집
- User-Agent는 Mac(Intel) 크롬으로 위장

※ 참고: 구글 뉴스 특성상 검색어에 따라 실제 결과가 1000건이 안 될 수 있습니다.
   그 경우 코드는 "구할 수 있는 만큼" 모으고 몇 건 모였는지 알려줍니다.
"""

import time
import random
import re
from datetime import date, timedelta
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup
import pandas as pd

# Selenium (보완 수집용)
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By

# ----------------------------------------------------------------------
# 공통 설정
# ----------------------------------------------------------------------

# Mac(Intel) 크롬으로 위장하는 User-Agent
MAC_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

HEADERS = {
    "User-Agent": MAC_USER_AGENT,
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

TARGET_COUNT = 1000          # 은행별 목표 수집 건수
REQUEST_DELAY = (1.0, 2.0)   # 요청 사이 랜덤 대기(초) - 차단 방지용
MAX_MONTHS_BACK = 36         # 최대 몇 개월 전까지 거슬러 올라갈지


def sleep_a_bit():
    time.sleep(random.uniform(*REQUEST_DELAY))


# ----------------------------------------------------------------------
# 1) 구글 뉴스 RSS로 기간별 수집
# ----------------------------------------------------------------------

def fetch_rss_by_period(keyword: str, start: date, end: date) -> list[dict]:
    """
    구글 뉴스 RSS에서 특정 기간(start~end) 동안의 keyword 관련 기사를 가져온다.
    RSS는 after:YYYY-MM-DD before:YYYY-MM-DD 연산자를 지원한다.
    """
    query = f'{keyword} after:{start.isoformat()} before:{end.isoformat()}'
    url = f"https://news.google.com/rss/search?q={quote(query)}&hl=ko&gl=KR&ceid=KR:ko"

    try:
        res = requests.get(url, headers=HEADERS, timeout=10)
        res.raise_for_status()
    except requests.RequestException as e:
        print(f"  [RSS 요청 실패] {start}~{end}: {e}")
        return []

    soup = BeautifulSoup(res.text, "xml")
    items = soup.find_all("item")

    results = []
    for item in items:
        title = item.title.get_text(strip=True) if item.title else ""
        # RSS의 description에는 요약 + 출처 링크가 섞여 들어있어 태그만 제거해서 사용
        summary_raw = item.description.get_text(strip=True) if item.description else ""
        summary = BeautifulSoup(summary_raw, "html.parser").get_text(strip=True)
        link = item.link.get_text(strip=True) if item.link else ""
        pub_date = item.pubDate.get_text(strip=True) if item.pubDate else ""
        source = item.source.get_text(strip=True) if item.source else ""

        results.append({
            "은행": keyword,
            "제목": title,
            "요약": summary,
            "링크": link,
            "발행일": pub_date,
            "출처": source,
            "수집방식": "RSS",
        })

    return results


def collect_via_rss(keyword: str, target_count: int = TARGET_COUNT) -> pd.DataFrame:
    """
    최근 날짜부터 한 달 단위로 기간을 쪼개면서 RSS를 반복 호출해
    목표 건수(target_count)에 도달할 때까지(또는 최대 개월 수만큼) 수집한다.
    """
    print(f"\n=== [{keyword}] RSS 기간분할 수집 시작 ===")
    all_rows = []
    seen_links = set()

    today = date.today()

    for i in range(MAX_MONTHS_BACK):
        period_end = today - timedelta(days=30 * i)
        period_start = period_end - timedelta(days=30)

        rows = fetch_rss_by_period(keyword, period_start, period_end)

        new_count = 0
        for row in rows:
            if row["링크"] and row["링크"] not in seen_links:
                seen_links.add(row["링크"])
                all_rows.append(row)
                new_count += 1

        print(f"  {period_start} ~ {period_end} : 신규 {new_count}건 (누적 {len(all_rows)}건)")

        sleep_a_bit()

        if len(all_rows) >= target_count:
            break

    df = pd.DataFrame(all_rows[:target_count])
    print(f"=== [{keyword}] RSS 수집 완료: 총 {len(df)}건 ===")
    return df


# ----------------------------------------------------------------------
# 2) Selenium 보완 수집 (RSS로 목표치를 못 채웠을 때)
# ----------------------------------------------------------------------

def build_driver():
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument(f"user-agent={MAC_USER_AGENT}")
    options.add_argument("--window-size=1280,1600")
    options.add_argument("--lang=ko-KR")
    options.add_argument("--disable-blink-features=AutomationControlled")
    driver = webdriver.Chrome(options=options)
    return driver


def collect_via_selenium(keyword: str, need_count: int) -> pd.DataFrame:
    """
    news.google.com 실검색 페이지를 스크롤하며 제목/요약을 추가로 긁어온다.
    (구글 뉴스 페이지 구조는 자주 바뀌므로, 클래스명이 안 맞으면
     개발자도구(F12)로 article 태그 구조를 확인 후 셀렉터를 수정해야 할 수 있습니다.)
    """
    print(f"\n=== [{keyword}] Selenium 보완 수집 시작 (목표 추가 {need_count}건) ===")
    url = f"https://news.google.com/search?q={quote(keyword)}&hl=ko&gl=KR&ceid=KR:ko"

    driver = build_driver()
    rows = []
    seen_links = set()

    try:
        driver.get(url)
        time.sleep(3)

        last_height = driver.execute_script("return document.body.scrollHeight")
        no_growth_count = 0

        while len(rows) < need_count and no_growth_count < 5:
            articles = driver.find_elements(By.TAG_NAME, "article")

            for art in articles:
                try:
                    title_el = art.find_elements(By.TAG_NAME, "a")
                    text = art.text.strip()
                    if not text:
                        continue

                    # article 블록의 첫 줄을 제목, 나머지를 요약 텍스트로 단순 처리
                    lines = [l for l in text.split("\n") if l.strip()]
                    title = lines[0] if lines else ""
                    summary = " ".join(lines[1:3]) if len(lines) > 1 else ""

                    link = ""
                    if title_el:
                        href = title_el[0].get_attribute("href")
                        link = href or ""

                    if link and link not in seen_links and title:
                        seen_links.add(link)
                        rows.append({
                            "은행": keyword,
                            "제목": title,
                            "요약": summary,
                            "링크": link,
                            "발행일": "",
                            "출처": "",
                            "수집방식": "Selenium",
                        })
                except Exception:
                    continue

            driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
            time.sleep(random.uniform(1.5, 2.5))

            new_height = driver.execute_script("return document.body.scrollHeight")
            if new_height == last_height:
                no_growth_count += 1
            else:
                no_growth_count = 0
            last_height = new_height

            print(f"  스크롤 중... 누적 {len(rows)}건")

    finally:
        driver.quit()

    df = pd.DataFrame(rows[:need_count])
    print(f"=== [{keyword}] Selenium 보완 수집 완료: 총 {len(df)}건 ===")
    return df


# ----------------------------------------------------------------------
# 3) 은행별 전체 수집 (RSS 우선 + 부족분 Selenium 보완)
# ----------------------------------------------------------------------

def collect_bank_news(keyword: str, target_count: int = TARGET_COUNT) -> pd.DataFrame:
    df_rss = collect_via_rss(keyword, target_count)

    remaining = target_count - len(df_rss)
    if remaining > 0:
        df_selenium = collect_via_selenium(keyword, remaining)
        df_all = pd.concat([df_rss, df_selenium], ignore_index=True)
    else:
        df_all = df_rss

    df_all = df_all.drop_duplicates(subset="링크").reset_index(drop=True)
    return df_all


# ----------------------------------------------------------------------
# 4) 간단 키워드 빈도 비교 (초중급 수준: 형태소분석기 없이 단순 토큰화)
# ----------------------------------------------------------------------

STOPWORDS = {
    "은행", "관련", "이번", "위해", "대한", "기자", "오늘", "지난",
    "있다", "했다", "한다", "이다", "것으로", "따르면", "밝혔다",
    "신한은행", "국민은행", "신한", "국민", "the", "a", "of", "to",
}


def extract_keywords(text: str) -> list[str]:
    # 한글/영문 단어만 남기고 나머지는 공백 처리
    text = re.sub(r"[^가-힣a-zA-Z0-9\s]", " ", text)
    words = text.split()
    words = [w for w in words if len(w) >= 2 and w not in STOPWORDS]
    return words


def compare_keywords(df: pd.DataFrame, top_n: int = 20) -> pd.DataFrame:
    """
    은행별로 제목+요약에서 키워드를 뽑아 빈도수 상위 top_n개를 비교표로 만든다.
    """
    result = {}
    for bank, group in df.groupby("은행"):
        all_words = []
        for _, row in group.iterrows():
            combined = f"{row['제목']} {row['요약']}"
            all_words.extend(extract_keywords(combined))
        freq = pd.Series(all_words).value_counts().head(top_n)
        result[bank] = freq

    compare_df = pd.DataFrame(result)
    return compare_df


# ----------------------------------------------------------------------
# 실행부
# ----------------------------------------------------------------------

if __name__ == "__main__":
    keywords = ["신한은행", "국민은행"]

    all_dfs = []
    for kw in keywords:
        df_bank = collect_bank_news(kw, TARGET_COUNT)
        all_dfs.append(df_bank)

    df_total = pd.concat(all_dfs, ignore_index=True)

    # 원본 데이터 저장
    df_total.to_csv("bank_news_raw.csv", index=False, encoding="utf-8-sig")
    print(f"\n전체 수집 결과: {len(df_total)}건 -> bank_news_raw.csv 저장 완료")
    print(df_total["은행"].value_counts())

    # 키워드 비교표 저장
    df_compare = compare_keywords(df_total, top_n=20)
    df_compare.to_csv("bank_news_keyword_compare.csv", encoding="utf-8-sig")
    print("\n키워드 비교표 -> bank_news_keyword_compare.csv 저장 완료")
    print(df_compare)
