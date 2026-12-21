#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
이미징 레이더 / 자율주행 / 로봇택시 뉴스 자동 수집 + HTML 생성
【완전 무료 버전 - API 키 불필요】
"""

import json
import datetime
import hashlib
import html as html_mod
import os
import re
import time
import urllib.error
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from pathlib import Path

DATA_DIR     = Path("data")
DOCS_DIR     = Path("docs")
HISTORY_FILE = DATA_DIR / "seen_articles.json"

MAX_NEW_ARTICLES    = 15
MAX_RECENT_ARTICLES = 10   # 신규 기사가 없을 때 보여줄 최근 기사 수
VISIBLE_COUNT       = 5    # 처음부터 보여줄 기사 수 (나머지는 '더보기'로 펼침)
RECENT_DAYS_KEEP    = 7

# 어떤 주제든 공통으로 걸러낼 키워드 (제목에 포함되면 제외)
EXCLUDE_KEYWORDS = [
    "영화", "드라마", "배우", "예고편", "티저", "ost",
    "연예", "아이돌", "콘서트", "앨범", "뮤직비디오",
    "recipe", "cooking", "fashion", "celebrity", "trailer",
    # 중고차·신차 구매/견적 등 소비자 자동차 판매 기사
    "견적", "가격비교", "중고차", "신차 구매", "장기렌트", "렌터카", "자동차 리스", "신차 리스",
    "자동차보험", "다이렉트 보험", "차량 할인", "특가", "무이자 할부",
]


# ── 정부과제 · 입찰 관련 설정 ─────────────────────────────
GOV_KEY = "gov_bids"
GOV_PATTERN = re.compile(
    r"정부\s?과제|국책\s?과제|국가\s?과제|연구개발\s?과제|R&D\s?과제|과제\s?(?:공고|공모|선정)|"
    r"공모|입찰|발주|공고|사업자\s?선정|수행기관|주관기관|실증\s?사업|시범\s?사업|지원\s?사업|"
    r"나라장터|조달청|NTIS|IITP|KIAT|"
    r"기술\s?개발\s?(?:과제|사업)|(?<![A-Za-z])R&D|연구\s?개발|과제\s?(?:참여|수행|착수|공고)|"
    r"컨소시엄|참여\s?기업|사업\s?참여|테스트베드|"
    r"\b(?:grant|grants|funding|tender|RFP|RFQ|solicitation|BAA|Horizon Europe|call for proposals)\b",
    re.IGNORECASE,
)

# 나라장터(공공데이터포털) 공식 공고 조회 — 키가 없으면 자동으로 건너뜀
G2B_KEY_ENV = "DATA_GO_KR_KEY"
G2B_KEYWORDS = ["레이더", "자율주행", "로봇", "AMR", "라이다"]
G2B_BASES = [
    "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02",   # 포털 End Point (참고문서 v1.3)
]
G2B_OPERATIONS = [
    "getBidPblancListInfoServcPPSSrch02",   # 나라장터검색조건에 의한 입찰공고 용역조회
    "getBidPblancListInfoThngPPSSrch02",    # 나라장터검색조건에 의한 입찰공고 물품조회
]
# 공식 공고에서 제목에 이 단어가 있으면 제외 (사업과 무관한 일반 용역)
G2B_EXCLUDE = [
    "경비", "청소", "시설관리", "급식", "식자재", "폐기물", "방역", "소독", "세탁",
    "조경", "도색", "누수", "보안관제", "청사", "관리용역", "인력파견", "차량임차",
]
# ── 관심 프로필 (data/interest_profile.txt 를 GitHub에서 직접 수정하면 코드 변경 없이 반영) ──
PROFILE_FILE = DATA_DIR / "interest_profile.txt"
DEFAULT_PRODUCT_DESC = (
    "AFI920: 자동차·로봇·산업용 4D 이미징 레이더 제품. 자율주행/ADAS, 로보택시, 로봇·AMR, "
    "산업 센서, 레이더 시뮬레이션·검증(RIDE) 사업과 연계되는 공고가 관심 대상."
)

# ── AI 연계도 판정 (Google Gemini 무료 한도 사용. 키가 없거나 실패하면 키워드 방식으로 자동 대체) ──
AI_KEY_ENV   = "GEMINI_API_KEY"
AI_MODEL     = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")   # 단종되면 아래에서 자동으로 최신 flash 모델을 찾음
AI_ENDPOINT  = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
AI_MIN_SCORE = 5      # 0~10점 중 이 점수 이상만 표시
AI_CHUNK     = 20     # 한 번에 판정할 공고 수
AI_TIMEOUT   = 90     # 한 번 호출 최대 대기(초)
G2B_DAYS = 6   # 참고문서 v1.3: 조회기간 최대 7일 → 여유 있게 6일 전 0시 ~ 현재


# 과제·사업 소식을 찾는 뉴스 검색어 (data/interest_profile.txt 의 [과제검색어] 에 줄을 추가하면 함께 사용됨)
GOV_EXTRA_QUERIES = [
    "스마트항만 자율주행 기술개발 과제",
    "자율주행 기술개발 과제 선정 컨소시엄",
    "산업통상부 자율주행 R&D 과제 공고",
    "레이더 센서 기술개발 과제 선정",
    "자율주행 로봇 R&D 과제 참여",
    "국토교통부 자율주행 실증 사업 참여기업 모집",
    "해양수산부 스마트항만 R&D 과제",
]


# '해당 공고 확인' 버튼이 검색할 R&D·조달 공고 사이트 (NTIS, 부처·전문기관, 나라장터, 기업마당 등)
GOV_SEARCH_SITES = [
    "ntis.go.kr", "keit.re.kr", "iitp.kr", "kaia.re.kr", "kimst.re.kr", "kiat.or.kr",
    "smtech.go.kr", "motir.go.kr", "molit.go.kr", "mof.go.kr", "msit.go.kr", "g2b.go.kr", "bizinfo.go.kr",
]


def find_notice_urls(art):
    """과제 기사에서 '지난 공고'를 찾는 구글 검색 링크 2개 (공고 사이트 한정 / 전체 웹).
    본문에서 과제명·부처가 추출됐으면 정확 일치(따옴표) 검색, 아니면 AI 검색어/제목 사용."""
    proj = (art.get("ai_project") or "").strip()
    agency = (art.get("ai_agency") or "").strip()
    if proj:
        q = f'"{proj}" 공고'
        q_web = f'"{proj}" {agency} 공고 OR 공모 OR 과제'.strip()
    else:
        q = (art.get("ai_query") or "").strip()
        if not q:
            q = re.sub(r"\s+", " ", re.sub(r"[\"'“”‘’\[\]「」『』…·,]", " ", art.get("title", ""))).strip()[:60] + " 공고"
        q_web = q
    sites = " OR ".join(f"site:{d}" for d in GOV_SEARCH_SITES)
    base = "https://www.google.com/search?q="
    return (base + urllib.parse.quote(f"{q} ({sites})"), base + urllib.parse.quote(q_web))


def gnews(query, lang="en", country="US"):
    q = urllib.parse.quote(query)
    ceid = f"{country}:{lang}"
    return f"https://news.google.com/rss/search?q={q}&hl={lang}&gl={country}&ceid={ceid}"


TOPICS = {
    GOV_KEY: {
        "label": "정부과제 · 입찰 (Gov Projects & Bids)",
        "gov": True,
        "feeds": [
            gnews('"정부과제" 자율주행 OR 레이더 OR 로봇', lang="ko", country="KR"),
            gnews('"실증사업" 자율주행 공모 OR 선정', lang="ko", country="KR"),
            gnews('"R&D 과제" 레이더 OR 센서 OR 자율주행 선정', lang="ko", country="KR"),
            gnews('자율주행 입찰 OR 발주 OR "사업자 선정"', lang="ko", country="KR"),
            gnews('로봇 실증 공모 OR "지원사업" 모집', lang="ko", country="KR"),
            gnews('NTIS 신규과제 공고 자율주행 OR 로봇 OR 센서', lang="ko", country="KR"),
            gnews('"autonomous vehicle" grant OR funding program', ),
            gnews('"request for proposals" autonomous OR radar OR robotics'),
        ],
    },
    "imaging_radar": {
        "label": "이미징 레이더 (자동차 · 산업 · 로봇)",
        "feeds": [
            gnews('"imaging radar" automotive'),
            gnews('"4D radar" autonomous driving'),
            gnews('"imaging radar" robotics'),
            gnews('"imaging radar" industrial'),
            gnews('"이미징 레이더"', lang="ko", country="KR"),
            gnews('"4D 레이더" 자율주행', lang="ko", country="KR"),
        ],
    },
    "autonomous_driving": {
        "label": "자율주행 (Autonomous Driving)",
        "feeds": [
            gnews('"autonomous driving" technology'),
            gnews('"self-driving" car safety'),
            gnews('"autonomous vehicle" sensor'),
            gnews('"자율주행차" -영화 -드라마 -배우', lang="ko", country="KR"),
            gnews('"자율주행" 기술 -영화 -드라마', lang="ko", country="KR"),
            gnews('"자율주행" ADAS 상용화', lang="ko", country="KR"),
        ],
    },
    "amr_logistics": {
        "label": "자율주행 로봇·물류 (AMR / Logistics)",
        "feeds": [
            gnews('AMR "자율주행" 물류 로봇', lang="ko", country="KR"),
            gnews('"자율주행 플랫폼" 로봇 -영화 -드라마', lang="ko", country="KR"),
            gnews('"자율주행" 항만 OR 물류 OR 스마트팩토리 -영화', lang="ko", country="KR"),
            gnews('"autonomous mobile robot" AMR warehouse'),
            gnews('"autonomous" port OR terminal automation logistics'),
        ],
    },
    "robotaxi_companies": {
        "label": "로보택시 업체 동향 (Robotaxi Companies)",
        "feeds": [
            gnews('Waymo OR Zoox OR "May Mobility" OR Motional OR Nuro robotaxi'),
            gnews('"Pony.ai" OR WeRide OR "Apollo Go" OR Baidu robotaxi'),
            gnews('Tesla Cybercab OR "Tesla robotaxi" OR Wayve OR Mobileye robotaxi'),
            gnews('Uber OR Lyft autonomous partnership robotaxi'),
            gnews('"로보택시" 웨이모 OR 포니AI OR 위라이드 OR 바이두 OR 테슬라', lang="ko", country="KR"),
            gnews('"자율주행 택시" 서울 OR 카카오모빌리티 OR 42dot OR 오토노머스에이투지 OR 라이드플럭스', lang="ko", country="KR"),
        ],
    },
    "robotaxi": {
        "label": "로봇택시 (Robotaxi)",
        "feeds": [
            gnews('"robotaxi" launch OR deploy OR service'),
            gnews('Waymo robotaxi 2026'),
            gnews('Tesla robotaxi autonomous'),
            gnews('"robotaxi" regulation OR policy'),
            gnews('"로봇택시" -영화 -드라마', lang="ko", country="KR"),
            gnews('"자율주행 택시" 상용 -영화', lang="ko", country="KR"),
        ],
    },
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}


def load_seen():
    if HISTORY_FILE.exists():
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return {}
        return data
    return {}


def save_seen(seen):
    cutoff = (datetime.date.today() - datetime.timedelta(days=RECENT_DAYS_KEEP)).isoformat()
    pruned = {k: v for k, v in seen.items() if v >= cutoff}
    DATA_DIR.mkdir(exist_ok=True)
    with open(HISTORY_FILE, "w", encoding="utf-8") as f:
        json.dump(pruned, f, ensure_ascii=False, indent=2)


def make_id(url):
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def normalize_title(title):
    t = title.lower()
    t = re.sub(r"[^\w가-힣]", "", t)
    return t


def is_duplicate_title(title, seen_titles, threshold=0.8):
    norm = normalize_title(title)[:40]
    if not norm:
        return False
    for existing in seen_titles:
        existing_cut = existing[:40]
        if not existing_cut:
            continue
        shorter = min(len(norm), len(existing_cut))
        if shorter == 0:
            continue
        matches = sum(1 for a, b in zip(norm, existing_cut) if a == b)
        if matches / shorter >= threshold:
            return True
    return False


def is_irrelevant(title):
    """제목에 제외 키워드가 포함되면 True"""
    title_lower = title.lower()
    for kw in EXCLUDE_KEYWORDS:
        if kw.isascii():
            # 영문 키워드는 단어 단위로만 매칭 (cost, Boston 등 오탐 방지)
            if re.search(r"\b" + re.escape(kw) + r"\b", title_lower):
                return True
        elif kw in title_lower:
            return True
    return False


def clean_html(text):
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_mod.unescape(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def clean_description(desc, title, source):
    if not desc:
        return ""
    text = desc
    if title:
        title_prefix = re.escape(title[:30])
        text = re.sub(rf"^{title_prefix}.*", "", text, flags=re.DOTALL).strip()
    if source:
        src_escaped = re.escape(source.strip())
        text = re.sub(rf"\s*{src_escaped}\s*$", "", text, flags=re.IGNORECASE).strip()
    if len(text) < 20:
        return ""
    if len(text) > 200:
        text = text[:200].rsplit(" ", 1)[0] + "…"
    return text


def parse_pubdate(pubdate_str):
    """RSS 발행 시각을 한국시간(KST) 기준 날짜(YYYY-MM-DD)로 변환"""
    try:
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(pubdate_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(datetime.timezone(datetime.timedelta(hours=9))).strftime("%Y-%m-%d")
    except Exception:
        pass
    return pubdate_str[:10] if pubdate_str else ""


def fetch_rss(url):
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            content = resp.read()
    except Exception as e:
        print(f"    [경고] 가져오기 실패: {e}")
        return []
    try:
        root = ET.fromstring(content)
    except ET.ParseError as e:
        print(f"    [경고] XML 파싱 실패: {e}")
        return []

    articles = []
    for item in root.findall(".//item"):
        get = lambda tag: (item.find(tag).text or "") if item.find(tag) is not None else ""
        title   = clean_html(get("title"))
        link    = get("link").strip()
        desc    = clean_html(get("description"))
        pubdate = get("pubDate")
        source  = get("source")
        if not title or not link:
            continue
        if source:
            src_escaped = re.escape(source.strip())
            title = re.sub(rf"\s*[-–—]\s*{src_escaped}\s*$", "", title, flags=re.IGNORECASE).strip()
        articles.append({
            "title":     title,
            "url":       link,
            "source":    source,
            "published": parse_pubdate(pubdate),
            "summary":   clean_description(desc, title, source),
        })
    return articles


def load_profile():
    """data/interest_profile.txt 읽기. [섹션명] 아래에 한 줄씩 적고, # 로 시작하는 줄은 주석."""
    sections = {"제품설명": [], "검색키워드": [], "제외키워드": [], "과제검색어": []}
    if PROFILE_FILE.exists():
        cur = None
        for line in PROFILE_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("[") and line.endswith("]"):
                cur = line[1:-1].strip()
                sections.setdefault(cur, [])
                continue
            if cur:
                sections[cur].append(line)
    return sections


def keyword_score(bid, keywords):
    """AI를 못 쓸 때의 대체 판정: 관심 키워드가 제목에 있으면 통과"""
    hit = [k for k in keywords if k.lower() in bid["title"].lower()]
    return (6, f"키워드 일치: {', '.join(hit[:3])}") if hit else (0, "관심 키워드 없음")


def list_gemini_models(key):
    """사용 가능한 flash 계열 모델을 후보 순서대로 반환 (가볍고 한가한 lite 먼저, 최신 버전 우선)"""
    try:
        req = urllib.request.Request(
            "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
            headers={"x-goog-api-key": key})
        with urllib.request.urlopen(req, timeout=30) as resp:
            models = json.loads(resp.read().decode("utf-8")).get("models", [])
    except Exception as e:
        print(f"  [AI판정] 모델 목록 조회 실패: {str(e)[:80]}")
        return []
    cands = []
    for m in models:
        name = m.get("name", "").replace("models/", "")
        mm = re.fullmatch(r"gemini-(\d+(?:\.\d+)?)-flash(-lite)?", name)
        if mm and "generateContent" in m.get("supportedGenerationMethods", []):
            cands.append((0 if mm.group(2) else 1, -float(mm.group(1)), name))
    cands.sort()
    return [c[2] for c in cands]


def resolve_gnews_url(url, timeout=12):
    """구글뉴스 RSS 링크 → 실제 기사 URL. 실패하면 None (구글 쪽 방식 변경 가능성 있음)."""
    if "news.google.com" not in url:
        return url
    try:
        m = re.search(r"/articles/([^?/]+)", url)
        if not m:
            return None
        aid = m.group(1)
        # 구형 링크: base64 안에 URL이 그대로 들어 있음
        try:
            import base64
            raw = base64.urlsafe_b64decode(aid + "=" * (-len(aid) % 4))
            mm = re.search(rb"https?://[\x21-\x7e]+", raw)
            if mm and b"news.google" not in mm.group(0):
                return mm.group(0).decode()
        except Exception:
            pass
        req = urllib.request.Request(f"https://news.google.com/articles/{aid}", headers=HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            html_ = r.read().decode("utf-8", "replace")
        sg = re.search(r'data-n-a-sg="([^"]+)"', html_)
        ts = re.search(r'data-n-a-ts="([^"]+)"', html_)
        if not (sg and ts):
            return None
        inner = ('["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",null,1,null,null,null,null,null,0,1],'
                 f'"X","X",1,[1,1,1],1,1,null,0,0,null,0],"{aid}",{ts.group(1)},"{sg.group(1)}"]')
        freq = json.dumps([[["Fbv4je", inner, None, "generic"]]])
        data = urllib.parse.urlencode({"f.req": freq}).encode()
        req = urllib.request.Request(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute", data=data, method="POST",
            headers={**HEADERS, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", "replace")
        part = body.split("\n\n", 1)[1]
        return json.loads(json.loads(part)[0][2])[1]
    except Exception:
        return None


def fetch_article_text(url, limit=2500, timeout=12):
    """기사 URL의 본문 텍스트(앞부분)를 가져옴. 실패하면 ''."""
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(1_500_000)
            enc = r.headers.get_content_charset() or "utf-8"
        html_ = raw.decode(enc, "replace")
        html_ = re.sub(r"(?is)<(script|style|nav|header|footer|aside)[^>]*>.*?</\1>", " ", html_)
        paras = re.findall(r"(?is)<p[^>]*>(.*?)</p>", html_)
        text = " ".join(re.sub(r"(?s)<[^>]+>", " ", p) for p in paras)
        text = re.sub(r"\s+", " ", html_mod.unescape(text)).strip()
        return text[:limit]
    except Exception:
        return ""


def enrich_gov_news(items, key, max_items=25):
    """과제 뉴스의 본문을 읽고 AI가 과제명·주관부처·전담기관을 추출 → 공고 검색 정확도 향상.
    어느 단계든 실패하면 해당 기사는 기존 방식(제목 기반 검색어)을 그대로 씀."""
    if not key:
        return
    targets = [a for a in items if not a.get("official")][:max_items]
    docs = []
    for a in targets:
        real = resolve_gnews_url(a["url"])
        body = fetch_article_text(real) if real else ""
        if len(body) >= 200:
            docs.append((a, body))
    print(f"  [본문읽기] {len(docs)}/{len(targets)}건 본문 확보")
    if not docs:
        return
    system = (
        "아래 각 기사 본문에서 언급된 정부 R&D 과제·실증사업·지원사업의 정보를 추출한다. "
        "project는 기사에 나온 과제/사업의 정식 명칭(따옴표 안의 명칭 우선, 없으면 빈 문자열), "
        "agency는 주관 부처·기관, 없으면 빈 문자열. 기사에 없는 내용은 절대 추측하지 말 것. "
        "반드시 JSON {\"results\":[{\"id\":번호,\"project\":\"\",\"agency\":\"\"}]} 만 출력한다."
    )
    models = [AI_MODEL]
    tried_list = False
    for i in range(0, len(docs), 8):
        chunk = docs[i:i + 8]
        payload_items = [{"id": n, "title": a["title"], "body": b} for n, (a, b) in enumerate(chunk)]
        while models:
            model = models[0]
            payload = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": json.dumps(payload_items, ensure_ascii=False)}]}],
                "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
            }
            req = urllib.request.Request(
                AI_ENDPOINT.format(model=model), data=json.dumps(payload).encode("utf-8"), method="POST",
                headers={"x-goog-api-key": key, "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=AI_TIMEOUT) as resp:
                    data = json.loads(resp.read().decode("utf-8", "replace"))
                content = data["candidates"][0]["content"]["parts"][0]["text"]
                m = re.search(r"\{.*\}", content, re.DOTALL)
                for r in json.loads(m.group(0) if m else content)["results"]:
                    a = chunk[int(r["id"])][0]
                    a["ai_project"] = str(r.get("project", "")).strip()[:80]
                    a["ai_agency"] = str(r.get("agency", "")).strip()[:40]
                break
            except Exception as e:
                print(f"  [본문읽기 경고] {model}: {str(e)[:80]}")
                models.pop(0)
                if not models and not tried_list:
                    tried_list = True
                    models = [m for m in list_gemini_models(key) if m != model][:3]
    n = sum(1 for a, _ in docs if a.get("ai_project"))
    print(f"  [본문읽기] 과제명 추출 {n}건")


def ai_score_bids(bids, profile, kind="bid"):
    """공고 제목·기관을 AI가 읽고 연계도(0~10)와 이유를 붙임. 한 건이라도 성공하면 True.
    모델이 단종(404)·과부하(503/429)·지연(timeout)이면 다른 flash 계열 모델로 자동 전환."""
    key = os.environ.get(AI_KEY_ENV, "").strip()
    if not bids:
        return False
    if not key:
        print(f"  [AI판정] {AI_KEY_ENV} 없음 → 키워드 방식 사용")
        return False
    desc = " ".join(profile["제품설명"]) or DEFAULT_PRODUCT_DESC
    interests = ", ".join(profile["검색키워드"] or G2B_KEYWORDS)
    if kind == "news":
        system = (
            "너는 레이더 센서 회사의 사업개발 담당을 돕는 뉴스 선별기다. "
            "각 항목은 뉴스 제목(org는 언론사)이다. 정부 R&D 과제·실증사업·지원사업의 공모·선정·참여·착수 소식이면서 "
            "아래 제품·사업과 연계(파트너·경쟁사 동향, 후속 과제 단서 포함)될 가능성을 0~10점으로 평가한다. "
            "과제·사업과 무관한 일반 기사, 교육·행사·홍보성 기사, "
            "조선소·항만·물류·로봇 등 현장 자율주행·센서 과제와 그 참여 기업 소식은 가산(6점 이상). "
            "type은 '공모중', '선정·참여', '정책·계획', '기타' 중 하나. "
            "query는 해당 과제·사업의 원래 공고를 검색할 한국어 검색어(회사명·언론 표현 제외, 과제/사업의 핵심어 2~4개 + '공고'). "
            "반드시 JSON {\"results\":[{\"id\":번호,\"score\":정수,\"type\":\"유형\",\"reason\":\"20자 내외 한국어 이유\",\"query\":\"검색어\"}]} 만 출력한다.\n"
            f"제품·사업: {desc}\n관심 키워드: {interests}"
        )
    else:
        system = (
            "너는 레이더 센서 회사의 사업개발 담당을 돕는 공공조달·정부과제 공고 선별기다. "
            "공고 제목과 기관을 보고, 아래 제품·관심사와 사업화·납품·연구협력으로 연계될 가능성을 0~10점으로 평가한다. "
            "경비·청소·시설관리 같은 일반 용역, 제품과 무관한 구매는 0~2점. "
            "반드시 JSON {\"results\":[{\"id\":번호,\"score\":정수,\"reason\":\"20자 내외 한국어 이유\"}]} 만 출력한다.\n"
            f"제품·사업: {desc}\n관심 키워드: {interests}"
        )
    model = AI_MODEL
    fallbacks = None            # 처음 문제가 생겼을 때 한 번만 목록 조회
    failed = set()
    use_thinking_cfg = True
    ok = 0
    for i in range(0, len(bids), AI_CHUNK):
        chunk = bids[i:i + AI_CHUNK]
        items = [{"id": n, "title": b["title"], "org": b.get("org") or b.get("source", "")} for n, b in enumerate(chunk)]
        done = False
        for attempt in range(5):
            cfg = {"temperature": 0, "responseMimeType": "application/json"}
            if use_thinking_cfg:
                cfg["thinkingConfig"] = {"thinkingBudget": 0}   # 긴 '생각' 단계를 꺼서 응답 속도 향상
            payload = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": json.dumps(items, ensure_ascii=False)}]}],
                "generationConfig": cfg,
            }
            req = urllib.request.Request(
                AI_ENDPOINT.format(model=model), data=json.dumps(payload).encode("utf-8"), method="POST",
                headers={"x-goog-api-key": key, "Content-Type": "application/json"},
            )
            raw = ""
            try:
                with urllib.request.urlopen(req, timeout=AI_TIMEOUT) as resp:
                    raw = resp.read().decode("utf-8", "replace")
                data = json.loads(raw)
                content = data["candidates"][0]["content"]["parts"][0]["text"]
                m = re.search(r"\{.*\}", content, re.DOTALL)
                results = json.loads(m.group(0) if m else content)["results"]
                for r in results:
                    b = chunk[int(r["id"])]
                    b["ai_score"] = max(0, min(10, int(r["score"])))
                    b["ai_reason"] = str(r.get("reason", ""))[:60]
                    if kind == "news":
                        b["ai_type"] = str(r.get("type", ""))[:10]
                        b["ai_query"] = str(r.get("query", ""))[:80]
                    ok += 1
                done = True
                break
            except urllib.error.HTTPError as he:
                body = ""
                try:
                    body = he.read().decode("utf-8", "replace")[:150].replace("\n", " ")
                except Exception:
                    pass
                if he.code == 400 and use_thinking_cfg:
                    use_thinking_cfg = False                      # 이 모델이 옵션을 거부 → 빼고 재시도
                    print("  [AI판정] thinkingConfig 거부됨 → 옵션 없이 재시도")
                    continue
                reason = f"HTTP {he.code} {body}"
                switch = he.code in (404, 429, 500, 502, 503, 504)
            except (TimeoutError, urllib.error.URLError, OSError) as e:
                reason, switch = f"{str(e)[:60]} (응답 지연)", True
            except Exception as e:
                print(f"  [AI판정 경고] 응답 해석 실패: {str(e)[:80]}")
                if raw:
                    print(f"    [AI 원본 응답] {raw[:300]!r}")
                break
            print(f"  [AI판정 경고] {model}: {reason}")
            if not switch:
                break
            failed.add(model)
            if fallbacks is None:
                fallbacks = list_gemini_models(key)
            nxt = next((m for m in fallbacks if m not in failed), None)
            if not nxt:
                break
            print(f"  [AI판정] 모델 변경: {model} → {nxt}")
            model = nxt
            time.sleep(3)
        if not done and not model:
            break
        time.sleep(2)
    print(f"  [AI판정] {ok}/{len(bids)}건 판정 (모델: {model})")
    return ok > 0


def is_gov(art):
    return bool(GOV_PATTERN.search(art["title"] + " " + art.get("summary", "")))


def _g2b_items(data):
    try:
        items = data["response"]["body"]["items"]
    except (KeyError, TypeError):
        return []
    if isinstance(items, dict):
        items = items.get("item", [])
    if isinstance(items, dict):
        items = [items]
    return items or []


def fetch_g2b():
    """나라장터 입찰공고(용역·물품)를 키워드별로 조회. 인증키(DATA_GO_KR_KEY)가 없으면 건너뜀."""
    profile = load_profile()
    keywords = profile["검색키워드"] or G2B_KEYWORDS
    excludes = G2B_EXCLUDE + profile["제외키워드"]
    key = os.environ.get(G2B_KEY_ENV, "").strip()
    if not key:
        print("  [나라장터] DATA_GO_KR_KEY 없음 → 건너뜀")
        return []
    key = urllib.parse.unquote(key)
    now = datetime.datetime.now()
    bgn = now - datetime.timedelta(days=G2B_DAYS)
    out, seen_no = [], set()
    working_base = None
    warned = set()
    for kw in keywords:
        for op in G2B_OPERATIONS:
            bases = [working_base] if working_base else G2B_BASES
            for base in bases:
                params = {
                    "serviceKey": key, "pageNo": 1, "numOfRows": 30, "type": "json",
                    "inqryDiv": 1,
                    "inqryBgnDt": bgn.strftime("%Y%m%d") + "0000",
                    "inqryEndDt": now.strftime("%Y%m%d%H%M"),
                    "bidNtceNm": kw,
                }
                url = f"{base}/{op}?{urllib.parse.urlencode(params)}"
                try:
                    req = urllib.request.Request(url, headers=HEADERS)
                    with urllib.request.urlopen(req, timeout=20) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                except Exception as e:
                    body = ""
                    if hasattr(e, "read"):
                        try:
                            body = e.read().decode("utf-8", "replace")[:300].replace("\n", " ")
                        except Exception:
                            pass
                    tag = (base.split("/")[-1], op)
                    if tag not in warned:      # 같은 주소·기능의 오류는 처음 한 번만 자세히 출력
                        warned.add(tag)
                        print(f"    [나라장터 경고] {base} / {op}: {str(e)[:80]}")
                        if body:
                            print(f"      응답내용: {body}")
                    continue
                working_base = base
                for it in _g2b_items(data):
                    no = str(it.get("bidNtceNo", "")) + str(it.get("bidNtceOrd", ""))
                    name = (it.get("bidNtceNm") or "").strip()
                    if not name or no in seen_no:
                        continue
                    if any(x in name for x in excludes):
                        continue
                    seen_no.add(no)
                    inst = it.get("ntceInsttNm") or it.get("dminsttNm") or ""
                    close = (it.get("bidClseDt") or "")[:16]
                    summary = " · ".join(filter(None, [
                        f"수요기관: {inst}" if inst else "",
                        f"마감: {close}" if close else "",
                    ]))
                    link = it.get("bidNtceDtlUrl") or it.get("bidNtceUrl") or "https://www.g2b.go.kr"
                    out.append({
                        "title": name, "url": link, "source": "나라장터(공식)",
                        "published": (it.get("bidNtceDt") or "")[:10],
                        "summary": summary, "gov": True, "official": True, "deadline": close, "org": inst,
                    })
                break  # 이 base가 응답했으면 다음 base는 시도 안 함
            time.sleep(0.5)
    print(f"  [나라장터] {len(out)}건")
    return out


def gov_sort_key(art):
    """공식 공고(마감 임박순) → 마감일 미표기 공고 → 뉴스(최신순)"""
    if art.get("official"):
        dl = art.get("deadline", "")
        hi = 0 if art.get("ai_score", 0) >= 8 else 1
        if dl:
            return (0, hi, dl, "")
        return (1, hi, "", "")
    # 뉴스: 날짜 최신순이 되도록 날짜 문자열을 뒤집어 정렬
    pub = art.get("published", "")
    return (2, 0, "", "".join(chr(255 - ord(c)) for c in pub))


def is_expired(art, now_str):
    return bool(art.get("official") and art.get("deadline") and art["deadline"] < now_str)


KST_TZ = datetime.timezone(datetime.timedelta(hours=9))
# 탭·섹션 표시 순서 (왼쪽 → 오른쪽 / 위 → 아래)
DISPLAY_ORDER = ["robotaxi", "robotaxi_companies", "autonomous_driving", "amr_logistics", "imaging_radar", GOV_KEY]
ARCHIVE_FIND_MIN = 6   # 지난 기사 목록에서 '공고 확인' 링크를 붙일 최소 AI 점수
MAX_ARCHIVE = 150    # '전체 기사 보기'에 담을 섹션별 최대 기사 수 (최근 30일, 최신순)
BID_VISIBLE = 8     # 공식 공고 목록에서 처음부터 보여줄 개수


def esc(text):
    return html_mod.escape(text or "", quote=True)


def dday_days(deadline, now):
    """마감까지 남은 일수 (오늘 마감=0). 마감일이 없거나 해석 불가면 None"""
    if not deadline:
        return None
    try:
        dt = datetime.datetime.strptime(deadline[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    return (dt.date() - now.date()).days


def _title_tokens(title):
    t = re.sub(r"(\d+(?:\.\d+)?억)원", r"\1", title)
    t = re.sub(r"[^0-9A-Za-z가-힣]+", " ", t)
    return [w for w in t.split() if len(w) >= 2]


GENERIC_TOKENS = {
    "자율주행", "자율주행차", "자율주행차량", "로보택시", "로봇택시", "자율주행택시", "정부", "국책", "국가", "과제", "사업", "실증",
    "기술", "개발", "참여", "선정", "추진", "확대", "도입", "구축", "공모", "지원", "연구", "플랫폼", "스타트업", "투자",
    "레이더", "라이다", "센서", "로봇", "물류", "AMR", "AI", "국토교통부", "산업통상부", "과학기술정보통신부", "해양수산부",
    # 영문 일반어(제목에 흔해서 같은 소식 판단에 쓰면 안 됨)
    "the", "for", "and", "with", "from", "its", "new", "how", "why", "what", "can", "will", "to", "of", "in", "on",
    "at", "by", "as", "is", "are", "after", "into", "over", "more", "than", "this", "that", "has", "have", "says",
    "say", "plans", "plan", "race", "service", "services", "launch", "launches", "expands", "expand", "report",
    "robotaxi", "robotaxis", "taxi", "taxis", "autonomous", "self", "driving", "car", "cars", "vehicle", "vehicles",
    "ride", "rides", "market", "year", "city", "company", "ai", "tech", "news", "first", "next", "deal", "partner",
    "partnership", "gets", "get", "now", "us", "china", "chinese", "american", "global",
    "한국", "서울", "부산", "대전", "대구", "인천", "경기", "제주", "전남", "경남", "경북", "충남", "충북", "전북", "강원",
}


GENERIC_LOWER = {w.lower() for w in GENERIC_TOKENS}


def _same_story(a, b):
    """다른 언론사가 같은 사건을 쓴 기사인지 추정. 흔한 단어를 뺀 고유 단어(기업·기관·사업명·금액 등)를
    2개 이상 공유(그중 3글자 이상 1개 포함)하거나 전체 단어 유사도가 높으면 같은 소식. 발행일 3일 이내만 비교."""
    ta, tb = _title_tokens(a["title"]), _title_tokens(b["title"])
    if not ta or not tb:
        return False
    try:
        da = datetime.date.fromisoformat(a.get("published") or "")
        db = datetime.date.fromisoformat(b.get("published") or "")
        if abs((da - db).days) > 3:
            return False
    except ValueError:
        pass
    sa, sb = set(ta), set(tb)
    if len(sa & sb) / len(sa | sb) >= 0.5:
        return True
    shared = {w for w in sa & sb if w.lower() not in GENERIC_LOWER and not re.fullmatch(r"(19|20)\d\d", w)}
    return len(shared) >= 2 and any(len(w) >= 3 for w in shared)


def group_same_story(arts):
    """같은 소식 기사는 대표 1건만 남기고 나머지는 대표의 dups에 링크로 보관. 대표 = AI 점수 높은 순 → 최신 순."""
    order = sorted(arts, key=lambda a: (a.get("ai_score") or 0, a.get("published") or ""), reverse=True)
    reps = []
    for a in order:
        a["dups"] = []
        for r in reps:
            if _same_story(r, a):
                r["dups"].append({"title": a["title"], "url": a["url"], "source": a.get("source", ""),
                                  "published": a.get("published", "")})
                break
        else:
            reps.append(a)
    keep = {id(r) for r in reps}
    return [a for a in arts if id(a) in keep]


def card_html(art, is_new=False):
    """일반 뉴스 카드 (제목 자체가 링크, 요약은 2줄까지만)"""
    title   = esc(art["title"])
    source  = esc(art.get("source", ""))
    pub     = esc(art.get("published", ""))
    summary = esc(art.get("summary", ""))
    url     = esc(art["url"])
    new_badge = '<span class="badge new">NEW</span>' if is_new else ""
    gov_badge = '<span class="badge">과제·입찰</span>' if art.get("gov") else ""
    meta = " · ".join(filter(None, [source, pub]))
    summary_html = f'<p class="card-summary">{summary}</p>' if summary else ""
    if art.get("dups"):
        links = "".join(
            f'<li><a href="{esc(d["url"])}" target="_blank" rel="noopener">{esc(d["title"])}</a>'
            f'<span> · {esc(d.get("source", ""))}</span></li>' for d in art["dups"])
        summary_html += (f'<details class="dups"><summary>같은 소식 {len(art["dups"])}건 더 보기</summary>'
                         f'<ul>{links}</ul></details>')
    if art.get("ai_type") is not None and art.get("ai_score") is not None:
        lvl = "high" if art["ai_score"] >= 8 else "mid"
        summary_html += (f'<div class="bid-ai {lvl}">{esc(art.get("ai_type", ""))} · '
                         f'{art["ai_score"]}/10 · {esc(art.get("ai_reason", ""))}</div>')
    if art.get("gov") and not art.get("official"):
        u_sites, u_web = find_notice_urls(art)
        summary_html += (f'<div class="find-row"><a class="find-btn" href="{esc(u_sites)}" target="_blank" rel="noopener">해당 공고 확인</a>'
                         f'<a class="find-alt" href="{esc(u_web)}" target="_blank" rel="noopener">웹 전체 검색</a></div>')
    return f"""
<article class="card">
  <h3 class="card-title"><a href="{url}" target="_blank" rel="noopener">{new_badge}{title}</a></h3>
  <div class="card-meta">{gov_badge}{meta}</div>
  {summary_html}
</article>"""


def bid_row_html(art, now, is_new=False):
    """나라장터 공식 공고 한 줄 (제목 · 기관 · 마감 D-n · 연계도 · 바로가기)"""
    title = esc(art["title"])
    url   = esc(art["url"])
    org   = esc(art.get("org", ""))
    dl    = art.get("deadline", "")
    days  = dday_days(dl, now)
    if days is None:
        dd = '<span class="dd none">마감 미표기</span>'
    elif days <= 3:
        dd = f'<span class="dd urgent">D-{days}</span>' if days > 0 else '<span class="dd urgent">오늘 마감</span>'
    else:
        dd = f'<span class="dd">D-{days}</span>'
    meta = " · ".join(filter(None, [org, f"마감 {esc(dl)}" if dl else ""]))
    score = art.get("ai_score")
    ai = ""
    if score is not None:
        lvl = "high" if score >= 8 else "mid"
        ai = f'<div class="bid-ai {lvl}">{score}/10 · {esc(art.get("ai_reason", ""))}</div>'
    new_badge = '<span class="badge new">NEW</span>' if is_new else ""
    return f"""
<li class="bid">
  <div class="bid-main">
    <a class="bid-title" href="{url}" target="_blank" rel="noopener">{new_badge}{title}</a>
    <div class="bid-meta">{meta}</div>
    {ai}
  </div>
  <div class="bid-side">{dd}<a class="bid-btn" href="{url}" target="_blank" rel="noopener">공고 ↗</a></div>
</li>"""


def archive_html(arts, label="전체 기사 더 보기"):
    """이미 위에 보여준 기사를 뺀 나머지를 가벼운 목록(제목·출처·날짜)으로 펼쳐 보기"""
    arts = arts[:MAX_ARCHIVE]
    if not arts:
        return ""
    def find_link(a):
        # 과제 뉴스 중 AI 연계 점수가 높은 지난 기사에도 '공고 확인' 링크를 붙임
        if a.get("gov") and not a.get("official") and (a.get("ai_score") or 0) >= ARCHIVE_FIND_MIN:
            u_sites, _ = find_notice_urls(a)
            return (f'<a class="arch-find" href="{esc(u_sites)}" target="_blank" rel="noopener" '
                    f'title="AI {a["ai_score"]}/10">공고 확인</a>')
        return ""
    rows = "".join(
        f'<li class="arch"><a href="{esc(a["url"])}" target="_blank" rel="noopener">{esc(a["title"])}</a>'
        f'{("<span class=arch-meta>+" + str(len(a["dups"])) + "건 같은 소식</span>") if a.get("dups") else ""}'
        f'{find_link(a)}'
        f'<span class="arch-meta">{esc(" · ".join(filter(None, [a.get("source", ""), a.get("published", "")])))}</span></li>'
        for a in arts
    )
    return f"""
<details class="more archive">
  <summary>{label} ({len(arts)}건) ▼</summary>
  <ul class="archlist">{rows}</ul>
  {collapse_btn()}
</details>"""


def collapse_btn():
    return ("<button type=\"button\" class=\"more-collapse\" "
            "onclick=\"var d=this.closest('details');d.open=false;d.scrollIntoView({block:'center'});\">접기 ▲</button>")


def cards_with_more(arts, new_urls):
    """처음 VISIBLE_COUNT개는 바로, 나머지는 '더보기' (펼치면 맨 아래에 접기 버튼)"""
    first = "".join(card_html(a, a["url"] in new_urls) for a in arts[:VISIBLE_COUNT])
    html = f'<div class="grid">{first}</div>'
    rest = arts[VISIBLE_COUNT:]
    if rest:
        body = "".join(card_html(a, a["url"] in new_urls) for a in rest)
        html += f"""
<details class="more">
  <summary>더보기 ({len(rest)}건) ▼</summary>
  <div class="grid">{body}</div>
  {collapse_btn()}
</details>"""
    return html


def bids_with_more(bids, new_urls, now):
    first = "".join(bid_row_html(a, now, a["url"] in new_urls) for a in bids[:BID_VISIBLE])
    html = f'<ul class="bids">{first}</ul>'
    rest = bids[BID_VISIBLE:]
    if rest:
        body = "".join(bid_row_html(a, now, a["url"] in new_urls) for a in rest)
        html += f"""
<details class="more">
  <summary>공식 공고 더보기 ({len(rest)}건) ▼</summary>
  <ul class="bids">{body}</ul>
  {collapse_btn()}
</details>"""
    return html


SEARCH_SYNONYMS = [
    # ── 로보택시·자율주행 해외 ──
    ["웨이모", "Waymo"], ["죽스", "주스", "Zoox"], ["크루즈", "Cruise"], ["뉴로", "누로", "Nuro"],
    ["모셔널", "Motional"], ["메이모빌리티", "메이 모빌리티", "May Mobility"], ["오로라", "Aurora"],
    ["테슬라", "Tesla"], ["사이버캡", "Cybercab"], ["포니AI", "포니에이아이", "Pony.ai", "Pony AI"],
    ["위라이드", "WeRide"], ["바이두", "Baidu"], ["아폴로고", "아폴로 고", "Apollo Go"],
    ["오토엑스", "AutoX"], ["모멘타", "Momenta"], ["웨이브", "Wayve"], ["모빌아이", "Mobileye"],
    ["엔비디아", "NVIDIA"], ["퀄컴", "Qualcomm"], ["우버", "Uber"], ["리프트", "Lyft"], ["그랩", "Grab"],
    ["아마존", "Amazon"], ["구글", "Google"], ["알파벳", "Alphabet"],
    # ── 국내 로보택시·자율주행 ──
    ["현대차", "현대자동차", "Hyundai"], ["현대모비스", "Hyundai Mobis"], ["기아", "Kia"],
    ["포티투닷", "42dot", "42닷"], ["카카오모빌리티", "카카오 모빌리티", "Kakao Mobility"],
    ["쏘카", "SOCAR"], ["오토노머스에이투지", "Autonomous a2z", "에이투지", "a2z"],
    ["라이드플럭스", "RideFlux"], ["스프링클라우드", "SpringCloud"], ["서울로보틱스", "Seoul Robotics"],
    ["모라이", "MORAI"], ["마음AI", "Maum AI"], ["네이버랩스", "Naver Labs"], ["만도", "Mando"],
    ["에스더블유엠", "SWM"], ["에스유엠", "SUM"], ["트리즈", "TRIZ"], ["아우토크립트", "AUTOCRYPT"],
    ["스트라드비젼", "스트라드비전", "StradVision"], ["토르드라이브", "ThorDrive"], ["에스오에스랩", "SOS LAB"],
    ["현대오토에버", "Hyundai AutoEver"], ["언맨드솔루션", "Unmanned Solution"], ["마스오토", "MARS Auto"],
    ["보스턴다이내믹스", "Boston Dynamics"], ["트위니", "twinny"], ["에이스웍스", "Aceworks"],
    ["베어로보틱스", "Bear Robotics"], ["우아한형제들", "배달의민족", "Woowa Brothers"],
    ["로커스로보틱스", "Locus Robotics"], ["웨어러블에이아이", "WearableAI"],
    # ── 레이더·센서 업체 ──
    ["비트센싱", "Bitsensing"], ["스마트레이더시스템", "SmartRadarSystem", "Smart Radar System"],
    ["아르베", "Arbe", "Arbe Robotics"], ["콘티넨탈", "Continental"], ["보쉬", "Bosch"],
    ["앱티브", "Aptiv"], ["발레오", "Valeo"], ["ZF", "지에프"], ["인피니언", "Infineon"],
    ["NXP", "엔엑스피"], ["텍사스인스트루먼트", "Texas Instruments"], ["루미나", "Luminar"],
    ["벨로다인", "Velodyne"], ["오우스터", "Ouster"], ["헤사이", "Hesai"], ["라이다", "LiDAR"],
    ["레이더", "radar"],
    # ── 일반 용어 ──
    ["로보택시", "로봇택시", "자율주행택시", "자율주행 택시", "robotaxi"],
    ["이미징 레이더", "4D 레이더", "imaging radar", "4D radar"],
    ["자율주행", "autonomous driving", "self-driving"], ["자율주행차", "자율주행 차량", "autonomous vehicle"],
    ["물류로봇", "물류 로봇", "AMR", "autonomous mobile robot"],
]


def search_synonym_groups():
    """검색창용 동의어 묶음: 코드 기본값 + 프로필 [검색동의어] (한 줄에 쉼표로 구분)"""
    groups = [list(g) for g in SEARCH_SYNONYMS]
    for line in load_profile().get("검색동의어", []):
        g = [w.strip() for w in line.split(",") if w.strip()]
        if len(g) >= 2:
            groups.append(g)
    return groups


SHOW_TREND = True      # True: 상단에 '오늘의 기사 트렌드' 카드 (시안 A) / False: 카드 없이 바로 섹션 (시안 B)
TREND_SKIP = {"자율주행차"}


def _syn_heads():
    """검색 동의어 묶음 → [(대표어, [소문자 표기들])]. 한글·영문 표기를 같은 키워드로 합산하는 데 사용"""
    out = []
    for g in search_synonym_groups():
        if g and g[0] not in TREND_SKIP:
            out.append((g[0], [w.lower() for w in g]))
    return out


def _has_term(title_low, term):
    if re.fullmatch(r"[a-z0-9]{1,4}", term):
        return re.search(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])", title_low) is not None
    return term in title_low


def trend_items(all_results, now, min_items=6):
    """트렌드 집계 대상: 오늘 발행 기사(중복 URL 제거). 너무 적으면 최근 3일."""
    def pick(days):
        cut = (now - datetime.timedelta(days=days - 1)).strftime("%Y-%m-%d")
        seen, out = set(), []
        for k, v in all_results.items():
            for a in v:
                if a.get("official") or (a.get("published") or "") < cut or a["url"] in seen:
                    continue
                seen.add(a["url"]); out.append((k, a))
        return out
    items = pick(1)
    return (items, 1) if len(items) >= min_items else (pick(3), 3)


def trend_keywords(items, top=5):
    heads = _syn_heads()
    cnt = {}
    for _, a in items:
        low = a["title"].lower()
        hit = {h for h, terms in heads if any(_has_term(low, t) for t in terms)}
        for h in hit:
            cnt[h] = cnt.get(h, 0) + 1
    ranked = sorted(((c, h) for h, c in cnt.items() if c >= 2), reverse=True)[:top]
    return [(h, c) for c, h in ranked]


def trend_rule_summary(items, days, kws, officials, urgent):
    if not items:
        return "오늘 올라온 기사가 아직 없습니다. 다음 갱신 때 다시 집계합니다."
    per = {}
    for k, _ in items:
        per[k] = per.get(k, 0) + 1
    non_gov = {k: v for k, v in per.items() if k != GOV_KEY}
    when = "오늘" if days == 1 else "최근 3일"
    txt = f"{when} 기사 {len(items)}건 중 "
    if non_gov:
        top = max(non_gov, key=non_gov.get)
        txt += f"{TOPICS[top]['label'].split(' (')[0]} 분야가 {non_gov[top]}건으로 가장 많았습니다."
    else:
        txt += "정부과제 관련 소식이 대부분이었습니다."
    if kws:
        txt += " 자주 언급된 키워드는 " + ", ".join(k for k, _ in kws[:3]) + "입니다."
    if officials:
        txt += f" 진행 중인 공식 공고는 {officials}건이고, 마감이 3일 이내인 공고는 {urgent}건입니다."
    return txt


def ai_trend_summary(titles, key, when="오늘"):
    """Gemini로 2~3문장 요약. 실패하면 None (규칙 기반 문장을 대신 씀)."""
    if not key or len(titles) < 3:
        return None
    system = (f"아래는 {when} 수집된 자율주행·로보택시·레이더·물류로봇·정부과제 뉴스 제목이다. 제목에 나온 사실만 근거로 "
              "한국어 2~3문장으로 흐름을 요약한다. 업체명과 사건을 구체적으로 언급하고, 제목에 없는 내용은 추측하지 말며, "
              "목록·번호·마크다운 없이 평문으로만 쓴다.")
    models = [AI_MODEL]
    tried = False
    while models:
        model = models[0]
        payload = {"systemInstruction": {"parts": [{"text": system}]},
                   "contents": [{"role": "user", "parts": [{"text": "\n".join("- " + t for t in titles[:45])}]}],
                   "generationConfig": {"temperature": 0.3, "maxOutputTokens": 400}}
        req = urllib.request.Request(AI_ENDPOINT.format(model=model), data=json.dumps(payload).encode("utf-8"),
                                     method="POST", headers={"x-goog-api-key": key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=AI_TIMEOUT) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            txt = re.sub(r"[*#`>]", "", data["candidates"][0]["content"]["parts"][0]["text"]).strip()
            txt = re.sub(r"\s+", " ", txt)
            if 20 <= len(txt) <= 500:
                return txt
            return None
        except Exception as e:
            print(f"  [트렌드요약 경고] {model}: {str(e)[:80]}")
            models.pop(0)
            if not models and not tried:
                tried = True
                models = [m for m in list_gemini_models(key) if m != model][:2]
    return None


def trend_html(all_results, new_results, now, trend_text, officials, urgent):
    items, days = trend_items(all_results, now)
    kws = trend_keywords(items)
    text = trend_text or trend_rule_summary(items, days, kws, officials, urgent)
    tag = "AI 요약" if trend_text else "자동 집계"
    today = now.strftime("%Y-%m-%d"); yest = (now - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    uniq = {a["url"]: a for _, a in
            [(k, a) for k, v in all_results.items() for a in v if not a.get("official")]}
    n_today = sum(1 for a in uniq.values() if a.get("published") == today)
    n_yest = sum(1 for a in uniq.values() if a.get("published") == yest)
    n_new = len({a["url"] for v in new_results.values() for a in v if not a.get("official")})
    delta = ""
    if n_yest:
        d = n_today - n_yest
        delta = f'<span>{"+" if d > 0 else ""}{d}</span>' if d else ""
    kw_rows = ""
    if kws:
        mx = kws[0][1]
        kw_rows = "".join(
            f'<div class="kw"><span class="kwn">{esc(k)}</span><div class="bar"><i style="width:{max(8, round(100 * c / mx))}%"></i></div><b>{c}</b></div>'
            for k, c in kws)
    else:
        kw_rows = '<p class="empty">반복해서 나온 키워드가 아직 없습니다.</p>'
    picks = sorted((a for _, a in items), key=lambda a: (len(a.get("dups", [])), a.get("ai_score") or 0), reverse=True)[:2]
    hot = ""
    if picks:
        chips = "".join(f'<a class="chip" href="{esc(a["url"])}" target="_blank" rel="noopener">{esc(a["title"][:44])}</a>' for a in picks)
        hot = f'<div class="hot"><b>주목 기사</b>{chips}</div>'
    when = "오늘" if days == 1 else "최근 3일"
    return f"""
<section class="trend" aria-labelledby="trend-h">
  <div>
    <h2 id="trend-h">{when}의 기사 트렌드<span class="tag">{tag}</span></h2>
    <p class="sumtext">{esc(text)}</p>
    <div class="stats">
      <div class="stat"><small>오늘 기사</small><b>{n_today}</b>{delta}</div>
      <div class="stat"><small>새 기사</small><b>{n_new}</b></div>
      <div class="stat"><small>진행 중 공고</small><b>{officials}</b></div>
    </div>
  </div>
  <div>
    <p class="kwh">많이 나온 키워드</p>
    <div class="kws">{kw_rows}</div>
  </div>
  {hot}
</section>"""


def build_html(new_results, all_results, generated_at, trend_text=None):
    syn_json = json.dumps(search_synonym_groups(), ensure_ascii=False).replace("</", "<\\/")
    now = datetime.datetime.now(KST_TZ).replace(tzinfo=None)

    # ── 상단 요약 수치 ──
    today = now.strftime("%Y-%m-%d")
    today_urls = {a["url"] for k, v in all_results.items() if k != GOV_KEY
                  for a in v if a.get("published") == today}
    total_new = len(today_urls)
    gov_all = all_results.get(GOV_KEY, [])
    officials = [a for a in gov_all if a.get("official")]
    urgent = sum(1 for a in officials if (dday_days(a.get("deadline", ""), now) is not None
                                          and dday_days(a.get("deadline", ""), now) <= 3))
    high = sum(1 for a in officials if a.get("ai_score", 0) >= 8)
    trend_block = trend_html(all_results, new_results, now, trend_text, len(officials), urgent) if SHOW_TREND else ""

    # ── 상단 탭 ──
    order = [k for k in DISPLAY_ORDER if k in TOPICS] + [k for k in TOPICS if k not in DISPLAY_ORDER]
    tabs = "".join(
        f'<a href="#sec-{k}">{esc(TOPICS[k]["label"].split(" (")[0])}<em>{len(all_results.get(k, []))}</em></a>' for k in order
    )

    # ── 섹션 ──
    sections_html = ""
    for topic_key in order:
        info = TOPICS[topic_key]
        new_arts    = new_results.get(topic_key, [])
        all_arts    = all_results.get(topic_key, [])
        new_urls    = {a["url"] for a in new_arts}
        label       = esc(info["label"])
        inner = ""

        if topic_key == GOV_KEY:
            bids = [a for a in all_arts if a.get("official")]
            news = [a for a in all_arts if not a.get("official")]
            today_bids = sum(1 for a in bids if a.get("published") == today)
            if bids:
                extra = f" · 오늘 게시 {today_bids}건" if today_bids else ""
                inner += f'<p class="sub-label">나라장터 공식 공고 <small>(연계도 높은 순 · 마감 임박 순{extra})</small></p>\n'
                inner += bids_with_more(bids, new_urls, now)
            else:
                inner += '<p class="empty">연계 가능한 공식 공고가 아직 없습니다.</p>\n'
            items, label_news, today_n = news, "관련 뉴스", 0
        else:
            items, label_news, today_n = all_arts, None, 0

        by_date = sorted(items, key=lambda a: a.get("published", ""), reverse=True)
        today_items = [a for a in by_date if a.get("published") == today]
        today_n = len(today_items)
        if label_news:
            inner += f'<p class="sub-label">{label_news}</p>\n'
        if today_items:
            inner += f'<p class="sub-label today">오늘 기사 <small>({today_n}건)</small></p>\n'
            inner += cards_with_more(today_items, new_urls)
            shown = today_items
        else:
            inner += '<p class="empty">오늘 기사가 아직 없습니다.</p>\n'
            shown = by_date[:MAX_RECENT_ARTICLES]
            if shown:
                inner += '<p class="sub-label">최근 기사</p>\n'
                inner += cards_with_more(shown, new_urls)
        shown_urls = {a["url"] for a in shown}
        inner += archive_html([a for a in by_date if a["url"] not in shown_urls],
                              "지난 관련 뉴스 전체 보기" if label_news else "지난 기사 전체 보기")
        count = len(items) + (len([a for a in all_arts if a.get("official")]) if label_news else 0)

        sections_html += f"""
<details class="sec" id="sec-{topic_key}"{"" if topic_key == GOV_KEY else " open"}>
  <summary class="topic-title"><span>{label}</span><span class="cnt">오늘 {today_n} · 전체 {count}건</span></summary>
  {inner}
</details>"""

    page = f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Radar News · 레이더 기술 뉴스 트래커</title>
<link rel="icon" type="image/png" href="icon-192.png">
<link rel="apple-touch-icon" href="icon-192.png">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="레이더 뉴스">
<style>
  :root {{
    --bg:#f8f7f4; --sh-l:#ffffff; --sh-d:#d9d5ca; --ink:#2a251c; --muted:#655d4d;
    --accent:#2563eb; --accent-ink:#1d4ed8; --dark:#1e293b; --blue:#2a251c; --line:#e2dfd6;
    --raise:8px 8px 18px var(--sh-d), -8px -8px 18px var(--sh-l);
    --raise-s:4px 4px 9px var(--sh-d), -4px -4px 9px var(--sh-l);
    --inset:inset 5px 5px 10px var(--sh-d), inset -5px -5px 10px var(--sh-l);
    --fs-title:14px; --fs-meta:12px; --fs-body:13px; --lh-title:1.45; --lh-body:1.5; --gap:12px; --pad:12px 14px;
  }}
  * {{ box-sizing: border-box; }}
  html {{ scroll-behavior: smooth; }}
  body {{
    font-family: "Manrope","Noto Sans KR",-apple-system,BlinkMacSystemFont,"Segoe UI","Apple SD Gothic Neo","Malgun Gothic",sans-serif;
    max-width: 1100px; margin: 0 auto; padding: 18px 16px 90px; background: var(--bg); color: var(--ink); line-height: 1.5;
    word-break: keep-all; overflow-wrap: anywhere;
  }}
  a:focus-visible, button:focus-visible, summary:focus-visible, .sbox:focus-visible {{ outline: 3px solid var(--accent); outline-offset: 2px; }}

  header.hero {{ display:flex; justify-content:space-between; align-items:center; gap:18px; background:var(--bg);
    border-radius:30px; padding:22px 24px; box-shadow:var(--raise); margin-bottom:18px; }}
  h1 {{ font-size: 30px; margin: 0 0 6px; letter-spacing:-.02em; }}
  .lede {{ margin:0 0 10px; color:var(--muted); font-size:14px; }}
  .updated span {{ display:inline-block; font-size:12px; font-weight:600; color:var(--muted); padding:5px 12px; border-radius:999px; box-shadow:var(--inset); }}
  .orb {{ flex:0 0 auto; width:132px; height:132px; border-radius:30px; background:var(--dark); overflow:hidden; box-shadow:var(--raise-s); }}
  .orb img {{ display:block; width:132px; height:132px; }}

  nav.tabs {{ position:sticky; top:0; z-index:10; display:flex; gap:10px; overflow-x:auto; padding:12px 6px 14px; margin:0 -6px 6px;
    background:#f8f7f4e6; backdrop-filter: blur(6px); scrollbar-width:none; }}
  nav.tabs::-webkit-scrollbar {{ display:none; }}
  nav.tabs a {{ flex:0 0 auto; font-size:13px; font-weight:700; color:var(--ink); text-decoration:none; background:var(--bg);
    border-radius:999px; padding:8px 14px; white-space:nowrap; box-shadow:var(--raise-s); }}
  nav.tabs a:hover {{ color:var(--accent-ink); }}
  nav.tabs a:active {{ box-shadow:var(--inset); }}
  nav.tabs a em {{ font-style:normal; font-size:11px; font-weight:600; color:var(--muted); margin-left:6px; }}

  .searchbar.open {{ position:sticky; top:62px; z-index:9; background:#f8f7f4e6; padding:6px 0; backdrop-filter: blur(6px); }}
  .searchbar {{ display:flex; align-items:center; gap:8px; margin: 4px 0 14px; }}
  .sbox {{ display:flex; align-items:center; height:40px; width:140px; max-width:100%; overflow:hidden; background:var(--bg);
    border:2px solid var(--ink); border-radius:999px; cursor:pointer; transition: width .3s ease, box-shadow .2s; }}
  .sbox:hover {{ box-shadow:var(--raise-s); }}
  .sbox.open {{ width:min(560px,100%); cursor:text; box-shadow:var(--inset); }}
  .sbtn {{ flex:0 0 auto; display:flex; align-items:center; gap:6px; padding:0 8px 0 14px; border:0; background:none; color:var(--ink);
    font:inherit; font-size:13px; font-weight:700; cursor:inherit; white-space:nowrap; }}
  .sbtn svg {{ width:16px; height:16px; }}
  .sbox.open .sbtn span {{ display:none; }}
  .sinput {{ flex:1 1 auto; min-width:0; width:0; border:0; outline:0; background:none; font:inherit; font-size:14px; color:var(--ink); padding:0; display:none; }}
  .sinput::-webkit-search-cancel-button {{ -webkit-appearance:none; display:none; }}
  .sbox.open .sinput {{ display:block; width:auto; padding-right:6px; }}
  .scount {{ flex:0 0 auto; font-size:12px; color:var(--muted); white-space:nowrap; padding-right:4px; display:none; }}
  .sbox.open .scount {{ display:block; }}
  .snav, .sclose {{ flex:0 0 auto; display:none; border:0; background:none; color:var(--muted); font-size:15px; width:30px; height:30px; border-radius:50%; cursor:pointer; }}
  .sbox.open .snav, .sbox.open .sclose {{ display:block; }}
  .snav:hover, .sclose:hover {{ color:var(--accent-ink); }}
  .snomatch {{ color:#b45309; }}
  @keyframes flashhit {{ 0% {{ box-shadow:0 0 0 0 #2563eb00; }} 30% {{ box-shadow:0 0 0 6px #2563eb88; }} 100% {{ box-shadow:0 0 0 0 #2563eb00; }} }}
  .hit-flash {{ animation: flashhit 1.4s ease-out 1; }}
  mark.shl {{ background:#d3e3ff; color:inherit; padding:0 1px; border-radius:3px; }}
  article.card, li.arch, li.bid {{ scroll-margin-top: 140px; }}

  .jump {{ position:fixed; right:16px; bottom:24px; z-index:20; display:flex; flex-direction:column; overflow:hidden; width:46px;
    background:var(--bg); border-radius:22px; box-shadow:var(--raise-s); }}
  .jump button {{ width:100%; height:46px; border:0; background:none; color:var(--ink); font:inherit; font-size:15px; line-height:1; cursor:pointer; }}
  .jump button + button {{ border-top:1px solid var(--line); }}
  .jump button:hover {{ color:var(--accent-ink); }}
  .jump button:active {{ box-shadow:var(--inset); }}
  @media (max-width: 600px) {{ .jump {{ right:10px; bottom:16px; width:42px; }} .jump button {{ height:42px; }} }}

  /* 트렌드 카드 */
  .trend {{ display:grid; grid-template-columns: 1.2fr 1fr; gap:22px; background:var(--bg); border-radius:30px; padding:22px 24px;
    box-shadow:var(--raise); margin:6px 0 20px; }}
  .trend h2 {{ font-size:18px; margin:0 0 8px; display:flex; align-items:center; gap:10px; flex-wrap:wrap; }}
  .tag {{ font-size:11px; font-weight:700; color:var(--accent-ink); padding:3px 10px; border-radius:999px; box-shadow:var(--inset); }}
  .sumtext {{ margin:0 0 14px; font-size:14px; line-height:1.65; }}
  .stats {{ display:grid; grid-template-columns: repeat(3,1fr); gap:10px; }}
  .stat {{ border-radius:18px; padding:10px 12px; box-shadow:var(--inset); }}
  .stat small {{ display:block; font-size:11px; color:var(--muted); font-weight:600; }}
  .stat b {{ font-size:24px; line-height:1.2; }}
  .stat span {{ font-size:12px; font-weight:700; color:var(--accent-ink); margin-left:6px; }}
  .kwh {{ margin:0 0 8px; font-size:13px; font-weight:700; color:var(--muted); }}
  .kw {{ display:flex; align-items:center; gap:10px; margin:0 0 8px; font-size:13px; }}
  .kwn {{ flex:0 0 76px; font-weight:700; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
  .bar {{ flex:1; height:12px; border-radius:999px; box-shadow:var(--inset); overflow:hidden; }}
  .bar i {{ display:block; height:100%; border-radius:999px; background:linear-gradient(90deg,#60a5fa,var(--accent)); }}
  .kw b {{ flex:0 0 22px; text-align:right; }}
  .hot {{ grid-column:1 / -1; display:flex; flex-wrap:wrap; align-items:center; gap:8px; font-size:13px; }}
  .hot > b {{ color:var(--muted); margin-right:2px; }}
  .chip {{ color:var(--ink); text-decoration:none; font-size:12px; font-weight:600; padding:6px 12px; border-radius:999px; box-shadow:var(--raise-s); max-width:100%; }}
  .chip:hover {{ color:var(--accent-ink); }}
  @media (max-width: 760px) {{ .trend {{ grid-template-columns:1fr; padding:18px; }} header.hero {{ padding:18px; }} h1 {{ font-size:26px; }} .orb, .orb img {{ width:104px; height:104px; }} }}

  details.sec {{ scroll-margin-top: 70px; margin-top: 20px; background:var(--bg); border-radius:30px; padding:6px 20px 18px; box-shadow:var(--raise); }}
  .topic-title {{ list-style:none; cursor:pointer; display:flex; align-items:center; gap:12px; font-size:18px; font-weight:800; padding:14px 0 10px; margin-bottom:6px; }}
  .topic-title::-webkit-details-marker {{ display:none; }}
  .topic-title::after {{ content:"▾"; flex:0 0 auto; width:32px; height:32px; line-height:32px; text-align:center; border-radius:50%; color:var(--ink); font-size:14px; box-shadow:var(--raise-s); }}
  details.sec:not([open]) > .topic-title::after {{ content:"▸"; }}
  .topic-title span:first-child {{ flex:1; }}
  .cnt {{ font-size:12px; font-weight:600; color:var(--muted); white-space:nowrap; }}
  @media (max-width: 600px) {{ details.sec {{ padding:4px 14px 14px; border-radius:26px; }} .topic-title {{ flex-wrap:wrap; }} .topic-title span:first-child {{ flex:1 1 calc(100% - 50px); }} .cnt {{ order:3; flex:1 1 100%; white-space:normal; }} }}
  .sub-label {{ font-size:13px; color:var(--muted); font-weight:700; margin:12px 0 10px 2px; }}
  .sub-label.today {{ color:var(--ink); font-size:14px; display:flex; align-items:center; gap:8px; }}
  .sub-label.today::before {{ content:""; width:9px; height:9px; border-radius:50%; background:var(--accent); }}
  .sub-label small {{ font-weight:500; color:var(--muted); }}
  .empty {{ color:var(--muted); font-size:14px; margin:4px 2px 8px; }}

  .grid {{ display:grid; grid-template-columns:1fr; gap:var(--gap); }}
  @media (min-width: 760px) {{ .grid {{ grid-template-columns: 1fr 1fr; }} }}
  .card {{ background:var(--bg); border-radius:20px; padding:var(--pad); box-shadow:var(--raise-s); }}
  .card-meta {{ font-size:var(--fs-meta); color:var(--muted); margin-top:4px; }}
  .card-title {{ font-size:var(--fs-title); font-weight:700; margin:0; line-height:var(--lh-title); }}
  .card-title a {{ color:var(--ink); text-decoration:none; }}
  .card-title a:hover {{ text-decoration:underline; color:var(--accent-ink); }}
  .card-summary {{ font-size:var(--fs-body); line-height:var(--lh-body); color:#4a453a; margin:6px 0 0;
    display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden; }}

  .find-row {{ display:flex; align-items:center; gap:12px; margin-top:10px; }}
  .find-btn {{ font-size:12px; font-weight:700; color:var(--ink); text-decoration:none; background:var(--bg); border-radius:999px; padding:6px 14px; box-shadow:var(--raise-s); }}
  .find-btn:hover {{ color:var(--accent-ink); }}
  .find-alt {{ font-size:12px; color:var(--muted); text-decoration:underline; }}
  .badge {{ display:inline-block; font-size:11px; font-weight:700; background:#ece9e0; color:#5c5546; border-radius:999px; padding:1px 8px; margin-right:6px; }}
  .badge.new {{ background:var(--accent); color:#fff; }}
  .badge.new {{ color:#2a1200; }}

  ul.bids {{ list-style:none; margin:0 0 12px; padding:0; display:grid; gap:var(--gap); }}
  li.bid {{ display:flex; gap:10px; align-items:center; justify-content:space-between; background:var(--bg); border-radius:20px; padding:var(--pad); box-shadow:var(--raise-s); }}
  .bid-main {{ min-width:0; flex:1; }}
  .bid-title {{ font-size:var(--fs-title); font-weight:700; color:var(--ink); text-decoration:none; line-height:var(--lh-title); }}
  .bid-title:hover {{ text-decoration:underline; color:var(--accent-ink); }}
  .bid-meta {{ font-size:var(--fs-meta); color:var(--muted); margin-top:3px; }}
  .bid-ai {{ font-size:12px; margin-top:6px; padding:3px 10px; border-radius:12px; display:inline-block; box-shadow:var(--inset); color:#8c1d40; font-weight:600; }}
  .bid-ai.high {{ color:#a3122f; font-weight:800; }}
  .bid-side {{ display:flex; flex-direction:column; align-items:flex-end; gap:8px; flex:0 0 auto; }}
  .dd {{ font-size:12px; font-weight:800; color:#4a453a; }}
  .dd.urgent {{ color:#b91c1c; }}
  .dd.none {{ color:var(--muted); font-weight:500; }}
  .bid-btn {{ background:var(--dark); color:#fff !important; font-size:12px; font-weight:700; text-decoration:none; padding:6px 14px; border-radius:999px; white-space:nowrap; }}
  .bid-btn:hover {{ background:#000; }}
  @media (min-width: 760px) {{ ul.bids {{ grid-template-columns: 1fr 1fr; }} }}

  ul.archlist {{ list-style:none; margin:0; padding:4px 16px; border-radius:20px; box-shadow:var(--inset); }}
  li.arch {{ display:flex; gap:10px; justify-content:space-between; align-items:baseline; padding:8px 0; border-top:1px solid var(--line); }}
  li.arch:first-child {{ border-top:0; }}
  li.arch a {{ font-size:var(--fs-body); color:var(--ink); text-decoration:none; line-height:var(--lh-title); min-width:0; }}
  li.arch a:hover {{ text-decoration:underline; color:var(--accent-ink); }}
  li.arch a:first-child {{ flex:1 1 auto; }}
  li.arch a.arch-find {{ flex:0 0 auto; font-size:var(--fs-meta); font-weight:700; color:var(--ink); border-radius:999px; padding:2px 10px; background:var(--bg); box-shadow:var(--raise-s); white-space:nowrap; }}
  li.arch a.arch-find:hover {{ color:var(--accent-ink); text-decoration:none; }}
  details.dups {{ margin-top:8px; font-size:var(--fs-meta); color:var(--muted); }}
  details.dups summary {{ cursor:pointer; color:var(--accent-ink); font-weight:600; }}
  details.dups ul {{ margin:4px 0 0; padding-left:18px; }}
  details.dups a {{ color:var(--ink); text-decoration:none; }}
  details.dups a:hover {{ text-decoration:underline; }}
  .arch-meta {{ flex:0 0 auto; font-size:var(--fs-meta); color:var(--muted); white-space:nowrap; }}
  @media (max-width: 600px) {{ li.arch {{ flex-direction:column; gap:0; }} }}
  details.more > summary, .more-collapse {{ list-style:none; cursor:pointer; text-align:center; display:block; width:100%; background:var(--bg); border:0;
    border-radius:999px; padding:11px; margin:14px 0 6px; font-family:inherit; font-size:13px; font-weight:700; color:var(--ink); box-shadow:var(--inset); }}
  details.more > summary::-webkit-details-marker {{ display:none; }}
  details.more > summary:hover, .more-collapse:hover {{ color:var(--accent-ink); }}
  details.more[open] > summary {{ display:none; }}
  details.more[open] {{ margin-top:10px; }}

  /* v2 기사 영역 시인성 개선 */
  details.sec > .grid, details.sec > details.more .grid {{ }}
  .card {{ background:#ffffff; border:1px solid #e6e2d8; box-shadow:2px 3px 8px #d9d5ca80; }}
  .card:hover {{ border-color:#d2cdbd; box-shadow:3px 5px 12px #d9d5ca; }}
  .card-title {{ font-size:15px; font-weight:800; line-height:1.4; }}
  .card-title a {{ color:#1c1810; }}
  .card-meta {{ font-size:12px; color:#5a523f; font-weight:600; margin-top:5px; }}
  .card-summary {{ color:#3b3528; font-size:13px; line-height:1.6; margin-top:8px; padding-top:8px; border-top:1px dashed #d8cfb8; }}
  .sub-label.today {{ font-size:15px; }}
  li.bid {{ background:#ffffff; border:1px solid #e6e2d8; box-shadow:2px 3px 8px #d9d5ca80; }}
  ul.archlist {{ background:#fbfaf7; box-shadow:none; border:1px solid #e6e2d8; }}
  li.arch a {{ color:#1c1810; font-weight:600; }}
  .arch-meta {{ color:#5a523f; }}

  /* 테마 강조: 트렌드 카드 옅은 테두리·글로우, 검색창 테두리 */
  .trend {{ box-shadow: 0 0 0 2px rgba(37,99,235,.16), 0 0 26px rgba(37,99,235,.14), var(--raise); background:linear-gradient(135deg, rgba(37,99,235,.06), rgba(37,99,235,.0) 60%), var(--bg); }}
  .sbox {{ border-color:var(--accent); }}
  .sbox.open {{ box-shadow: 0 0 0 3px rgba(37,99,235,.2), var(--inset); }}

  /* ===== 글래스 톤 ===== */
  :root {{ --bg:rgba(255,255,255,.38); --sh-l:rgba(255,255,255,.9); --sh-d:rgba(60,80,130,.22); --ink:#1f2a3d; --muted:#56637a; --line:rgba(255,255,255,.7);
    --raise:0 12px 40px rgba(40,60,110,.16), inset 0 1px 0 rgba(255,255,255,.85);
    --raise-s:0 4px 14px rgba(40,60,110,.12), inset 0 1px 0 rgba(255,255,255,.8);
    --inset:inset 0 2px 6px rgba(40,60,110,.14), inset 0 -1px 0 rgba(255,255,255,.7); --dark:#26324a; }}
  html {{ background:#c9d3e6; }}
  body {{ background:
      radial-gradient(60% 45% at 8% 6%, #7fa8ff 0%, transparent 70%),
      radial-gradient(50% 40% at 92% 12%, #c7b6ff 0%, transparent 70%),
      radial-gradient(55% 45% at 80% 88%, #ffc9b8 0%, transparent 70%),
      radial-gradient(60% 50% at 12% 92%, #b5ddff 0%, transparent 70%),
      linear-gradient(160deg,#dfe6f3,#c4cfe3); background-attachment:fixed; }}
  header.hero, .trend, details.sec {{ background:var(--bg); border:1px solid rgba(255,255,255,.75);
    -webkit-backdrop-filter: blur(22px) saturate(1.4); backdrop-filter: blur(22px) saturate(1.4); }}
  .trend {{ background:linear-gradient(135deg, rgba(37,99,235,.10), rgba(255,255,255,.30) 65%); border-color:rgba(37,99,235,.28); }}
  nav.tabs {{ background:transparent; backdrop-filter:none; }}
  nav.tabs a {{ background:rgba(255,255,255,.55); border:1px solid rgba(255,255,255,.8); -webkit-backdrop-filter: blur(14px); backdrop-filter: blur(14px); }}
  .searchbar.open {{ background:transparent; backdrop-filter:none; }}
  .sbox {{ background:rgba(255,255,255,.6); -webkit-backdrop-filter: blur(14px); backdrop-filter: blur(14px); }}
  .orb {{ background:linear-gradient(160deg,#334360,#1c2538); border:1px solid rgba(255,255,255,.35); }}
  .card, li.bid {{ background:rgba(255,255,255,.62); border:1px solid rgba(255,255,255,.85); box-shadow:0 4px 16px rgba(40,60,110,.10), inset 0 1px 0 #fff; }}
  .card:hover {{ border-color:#fff; box-shadow:0 8px 24px rgba(40,60,110,.16), inset 0 1px 0 #fff; }}
  .card-title a, li.arch a, .bid-title {{ color:#16203a; }}
  .card-meta, .arch-meta {{ color:#4a566e; }}
  .card-summary {{ color:#2b3650; border-top:1px dashed rgba(60,80,130,.28); }}
  ul.archlist {{ background:rgba(255,255,255,.45); border:1px solid rgba(255,255,255,.8); box-shadow:none; }}
  li.arch {{ border-top:1px solid rgba(60,80,130,.14); }}
  .stat, .bar {{ background:rgba(255,255,255,.35); }}
  .chip, .find-btn, li.arch a.arch-find {{ background:rgba(255,255,255,.7); }}
  .jump {{ background:rgba(255,255,255,.65); border:1px solid rgba(255,255,255,.85); -webkit-backdrop-filter: blur(14px); backdrop-filter: blur(14px); }}
  details.more > summary, .more-collapse {{ background:rgba(255,255,255,.4); }}
  .topic-title::after {{ background:rgba(255,255,255,.7); }}
  .updated span {{ background:rgba(255,255,255,.45); }}

  html {{ background:#0b1226; }}
  html::before {{ content:""; position:fixed; top:0; left:0; width:100%; height:100vh; height:100lvh; z-index:-1; pointer-events:none;
    background:url("data:image/svg+xml;utf8,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 1600 1000%22 preserveAspectRatio=%22xMidYMid slice%22%3E%3Cdefs%3E%3ClinearGradient id=%22n%22 x1=%220%22 y1=%220%22 x2=%220%22 y2=%221%22%3E%3Cstop offset=%220%22 stop-color=%22%23070d1f%22/%3E%3Cstop offset=%22.55%22 stop-color=%22%2314224a%22/%3E%3Cstop offset=%221%22 stop-color=%22%2320356a%22/%3E%3C/linearGradient%3E%0A%3Cfilter id=%22bl%22%3E%3CfeGaussianBlur stdDeviation=%226%22/%3E%3C/filter%3E%3Cfilter id=%22bk%22%3E%3CfeGaussianBlur stdDeviation=%223%22/%3E%3C/filter%3E%3C/defs%3E%0A%3Crect width=%221600%22 height=%221000%22 fill=%22url(%23n)%22/%3E%3Cg filter=%22url(%23bk)%22%3E%3Ccircle cx=%221031%22 cy=%22456%22 r=%2214%22 fill=%22%23c7b6ff%22 opacity=%220.39%22/%3E%3Ccircle cx=%22718%22 cy=%22360%22 r=%2215%22 fill=%22%237fa8ff%22 opacity=%220.28%22/%3E%3Ccircle cx=%22845%22 cy=%22381%22 r=%226%22 fill=%22%237fa8ff%22 opacity=%220.22%22/%3E%3Ccircle cx=%221311%22 cy=%22489%22 r=%228%22 fill=%22%23ffffff%22 opacity=%220.29%22/%3E%3Ccircle cx=%22566%22 cy=%22302%22 r=%2211%22 fill=%22%23ffd9a8%22 opacity=%220.23%22/%3E%3Ccircle cx=%22398%22 cy=%22528%22 r=%2211%22 fill=%22%23c7b6ff%22 opacity=%220.40%22/%3E%3Ccircle cx=%22230%22 cy=%22400%22 r=%225%22 fill=%22%23ffd9a8%22 opacity=%220.27%22/%3E%3Ccircle cx=%22918%22 cy=%22452%22 r=%226%22 fill=%22%237fa8ff%22 opacity=%220.47%22/%3E%3Ccircle cx=%221444%22 cy=%22325%22 r=%226%22 fill=%22%23ffffff%22 opacity=%220.37%22/%3E%3Ccircle cx=%221015%22 cy=%22394%22 r=%227%22 fill=%22%23c7b6ff%22 opacity=%220.46%22/%3E%3Ccircle cx=%221502%22 cy=%22477%22 r=%228%22 fill=%22%23ffd9a8%22 opacity=%220.41%22/%3E%3Ccircle cx=%22814%22 cy=%22465%22 r=%228%22 fill=%22%23ffffff%22 opacity=%220.27%22/%3E%3Ccircle cx=%221127%22 cy=%22475%22 r=%2215%22 fill=%22%23ffffff%22 opacity=%220.33%22/%3E%3Ccircle cx=%221431%22 cy=%22510%22 r=%2216%22 fill=%22%23c7b6ff%22 opacity=%220.20%22/%3E%3Ccircle cx=%2212%22 cy=%22526%22 r=%229%22 fill=%22%23ffffff%22 opacity=%220.29%22/%3E%3Ccircle cx=%221236%22 cy=%22542%22 r=%2211%22 fill=%22%23c7b6ff%22 opacity=%220.26%22/%3E%3Ccircle cx=%22494%22 cy=%22489%22 r=%2211%22 fill=%22%23ffd9a8%22 opacity=%220.18%22/%3E%3Ccircle cx=%22304%22 cy=%22540%22 r=%2211%22 fill=%22%23ffd9a8%22 opacity=%220.35%22/%3E%3Ccircle cx=%221580%22 cy=%22393%22 r=%2213%22 fill=%22%23ffffff%22 opacity=%220.40%22/%3E%3Ccircle cx=%221475%22 cy=%22518%22 r=%228%22 fill=%22%23c7b6ff%22 opacity=%220.25%22/%3E%3Ccircle cx=%22412%22 cy=%22306%22 r=%226%22 fill=%22%23ffd9a8%22 opacity=%220.23%22/%3E%3Ccircle cx=%2232%22 cy=%22312%22 r=%229%22 fill=%22%23ffd9a8%22 opacity=%220.45%22/%3E%3Ccircle cx=%221037%22 cy=%22351%22 r=%2213%22 fill=%22%23c7b6ff%22 opacity=%220.36%22/%3E%3Ccircle cx=%22127%22 cy=%22510%22 r=%2215%22 fill=%22%23ffd9a8%22 opacity=%220.40%22/%3E%3Ccircle cx=%228%22 cy=%22370%22 r=%2212%22 fill=%22%237fa8ff%22 opacity=%220.37%22/%3E%3Ccircle cx=%221477%22 cy=%22355%22 r=%228%22 fill=%22%237fa8ff%22 opacity=%220.38%22/%3E%3Ccircle cx=%22649%22 cy=%22477%22 r=%228%22 fill=%22%237fa8ff%22 opacity=%220.45%22/%3E%3Ccircle cx=%221274%22 cy=%22323%22 r=%2211%22 fill=%22%23ffffff%22 opacity=%220.50%22/%3E%3Ccircle cx=%22639%22 cy=%22544%22 r=%2214%22 fill=%22%237fa8ff%22 opacity=%220.47%22/%3E%3Ccircle cx=%22903%22 cy=%22557%22 r=%225%22 fill=%22%23ffd9a8%22 opacity=%220.20%22/%3E%3Ccircle cx=%2230%22 cy=%22355%22 r=%2210%22 fill=%22%237fa8ff%22 opacity=%220.28%22/%3E%3Ccircle cx=%22579%22 cy=%22389%22 r=%2212%22 fill=%22%23c7b6ff%22 opacity=%220.38%22/%3E%3Ccircle cx=%22963%22 cy=%22386%22 r=%2213%22 fill=%22%23ffd9a8%22 opacity=%220.43%22/%3E%3Ccircle cx=%22764%22 cy=%22308%22 r=%2212%22 fill=%22%23ffffff%22 opacity=%220.35%22/%3E%3Ccircle cx=%22578%22 cy=%22438%22 r=%227%22 fill=%22%23ffd9a8%22 opacity=%220.15%22/%3E%3Ccircle cx=%22761%22 cy=%22470%22 r=%2213%22 fill=%22%23ffd9a8%22 opacity=%220.20%22/%3E%3Ccircle cx=%221006%22 cy=%22404%22 r=%2216%22 fill=%22%237fa8ff%22 opacity=%220.37%22/%3E%3Ccircle cx=%22196%22 cy=%22441%22 r=%226%22 fill=%22%23c7b6ff%22 opacity=%220.24%22/%3E%3Ccircle cx=%22970%22 cy=%22492%22 r=%2215%22 fill=%22%23c7b6ff%22 opacity=%220.33%22/%3E%3Ccircle cx=%22561%22 cy=%22485%22 r=%229%22 fill=%22%23ffffff%22 opacity=%220.22%22/%3E%3Ccircle cx=%221460%22 cy=%22534%22 r=%229%22 fill=%22%23c7b6ff%22 opacity=%220.26%22/%3E%3Ccircle cx=%221446%22 cy=%22328%22 r=%2213%22 fill=%22%237fa8ff%22 opacity=%220.43%22/%3E%3Ccircle cx=%221462%22 cy=%22475%22 r=%228%22 fill=%22%23c7b6ff%22 opacity=%220.35%22/%3E%3Ccircle cx=%22656%22 cy=%22539%22 r=%2215%22 fill=%22%23c7b6ff%22 opacity=%220.16%22/%3E%3Ccircle cx=%2233%22 cy=%22484%22 r=%227%22 fill=%22%23ffd9a8%22 opacity=%220.22%22/%3E%3Ccircle cx=%221215%22 cy=%22467%22 r=%228%22 fill=%22%23ffffff%22 opacity=%220.23%22/%3E%3Ccircle cx=%22911%22 cy=%22341%22 r=%2214%22 fill=%22%23ffd9a8%22 opacity=%220.48%22/%3E%3Ccircle cx=%22218%22 cy=%22378%22 r=%225%22 fill=%22%237fa8ff%22 opacity=%220.32%22/%3E%3Ccircle cx=%221426%22 cy=%22342%22 r=%2212%22 fill=%22%23ffffff%22 opacity=%220.22%22/%3E%3Ccircle cx=%2283%22 cy=%22503%22 r=%2214%22 fill=%22%23ffd9a8%22 opacity=%220.17%22/%3E%3Ccircle cx=%221238%22 cy=%22414%22 r=%229%22 fill=%22%23c7b6ff%22 opacity=%220.50%22/%3E%3Ccircle cx=%22476%22 cy=%22306%22 r=%225%22 fill=%22%237fa8ff%22 opacity=%220.20%22/%3E%3Ccircle cx=%22484%22 cy=%22431%22 r=%228%22 fill=%22%23c7b6ff%22 opacity=%220.31%22/%3E%3Ccircle cx=%22635%22 cy=%22408%22 r=%2212%22 fill=%22%23ffffff%22 opacity=%220.46%22/%3E%3Ccircle cx=%221567%22 cy=%22309%22 r=%227%22 fill=%22%237fa8ff%22 opacity=%220.16%22/%3E%3Ccircle cx=%22808%22 cy=%22360%22 r=%229%22 fill=%22%237fa8ff%22 opacity=%220.40%22/%3E%3Ccircle cx=%2277%22 cy=%22532%22 r=%225%22 fill=%22%237fa8ff%22 opacity=%220.19%22/%3E%3Ccircle cx=%22780%22 cy=%22335%22 r=%229%22 fill=%22%23c7b6ff%22 opacity=%220.23%22/%3E%3Ccircle cx=%22865%22 cy=%22465%22 r=%2211%22 fill=%22%237fa8ff%22 opacity=%220.34%22/%3E%3Ccircle cx=%221343%22 cy=%22549%22 r=%225%22 fill=%22%23c7b6ff%22 opacity=%220.45%22/%3E%3C/g%3E%3Cpolygon points=%22800,540 -100,1000 1700,1000%22 fill=%22%230a1330%22 opacity=%22.7%22/%3E%3Cg filter=%22url(%23bl)%22 stroke-linecap=%22round%22 fill=%22none%22%3E%3Cline x1=%22857%22 y1=%22545%22 x2=%221839%22 y2=%221000%22 stroke=%22%23fff3c4%22 stroke-width=%224.3%22 opacity=%220.38%22/%3E%3Cline x1=%22824%22 y1=%22545%22 x2=%221248%22 y2=%221000%22 stroke=%22%23fff3c4%22 stroke-width=%223.1%22 opacity=%220.47%22/%3E%3Cline x1=%22856%22 y1=%22545%22 x2=%221826%22 y2=%221000%22 stroke=%22%23fff3c4%22 stroke-width=%224.2%22 opacity=%220.37%22/%3E%3Cline x1=%22835%22 y1=%22545%22 x2=%221437%22 y2=%221000%22 stroke=%22%23fff3c4%22 stroke-width=%228.7%22 opacity=%220.47%22/%3E%3Cline x1=%22779%22 y1=%22545%22 x2=%22417%22 y2=%221000%22 stroke=%22%23ff6b6b%22 stroke-width=%223.2%22 opacity=%220.55%22/%3E%3Cline x1=%22774%22 y1=%22545%22 x2=%22321%22 y2=%221000%22 stroke=%22%23ff6b6b%22 stroke-width=%225.0%22 opacity=%220.53%22/%3E%3Cline x1=%22859%22 y1=%22545%22 x2=%221885%22 y2=%221000%22 stroke=%22%23fff3c4%22 stroke-width=%227.5%22 opacity=%220.47%22/%3E%3Cline x1=%22791%22 y1=%22545%22 x2=%22628%22 y2=%221000%22 stroke=%22%23ff6b6b%22 stroke-width=%226.2%22 opacity=%220.52%22/%3E%3Cline x1=%22758%22 y1=%22545%22 x2=%2233%22 y2=%221000%22 stroke=%22%23ff6b6b%22 stroke-width=%227.6%22 opacity=%220.75%22/%3E%3Cline x1=%22836%22 y1=%22545%22 x2=%221468%22 y2=%221000%22 stroke=%22%23fff3c4%22 stroke-width=%228.4%22 opacity=%220.64%22/%3E%3Cline x1=%22769%22 y1=%22545%22 x2=%22226%22 y2=%221000%22 stroke=%22%23ff6b6b%22 stroke-width=%226.0%22 opacity=%220.79%22/%3E%3Cline x1=%22823%22 y1=%22545%22 x2=%221226%22 y2=%221000%22 stroke=%22%23fff3c4%22 stroke-width=%227.4%22 opacity=%220.80%22/%3E%3Cline x1=%22839%22 y1=%22545%22 x2=%221516%22 y2=%221000%22 stroke=%22%23fff3c4%22 stroke-width=%227.0%22 opacity=%220.39%22/%3E%3Cline x1=%22814%22 y1=%22545%22 x2=%221066%22 y2=%221000%22 stroke=%22%23fff3c4%22 stroke-width=%223.2%22 opacity=%220.67%22/%3E%3C/g%3E%3Cg stroke=%22%239fb7ff%22 stroke-width=%223%22 opacity=%22.5%22 stroke-dasharray=%2240 50%22%3E%3Cline x1=%22800%22 y1=%22545%22 x2=%22800%22 y2=%221000%22/%3E%3C/g%3E%3C/svg%3E") center/cover no-repeat; transform:translateZ(0); }}
  body {{ background:transparent; }}
  :root {{ --bg:rgba(20,30,60,.45); --ink:#eaf0ff; --muted:#a9b6d3; --line:rgba(255,255,255,.14);
    --raise:0 12px 40px rgba(0,0,0,.35), inset 0 1px 0 rgba(255,255,255,.18); --raise-s:0 4px 14px rgba(0,0,0,.3), inset 0 1px 0 rgba(255,255,255,.14);
    --inset:inset 0 2px 6px rgba(0,0,0,.4), inset 0 -1px 0 rgba(255,255,255,.08); --accent:#6ea0ff; --accent-ink:#9dbdff; }}
  header.hero, .trend, details.sec {{ border:1px solid rgba(255,255,255,.16); }}
  .trend {{ background:linear-gradient(135deg, rgba(80,130,255,.22), rgba(20,30,60,.4) 65%); border-color:rgba(110,160,255,.4); }}
  nav.tabs a, .sbox, .jump {{ background:rgba(30,45,90,.55); border:1px solid rgba(255,255,255,.18); color:#eaf0ff; }}
  .sbox {{ border-color:#6ea0ff; }} .sbtn, .snav, .sclose {{ color:#eaf0ff; }} .jump button {{ color:#eaf0ff; }}
  .card, li.bid {{ background:rgba(255,255,255,.08); border:1px solid rgba(255,255,255,.16); box-shadow:0 4px 16px rgba(0,0,0,.25); }}
  .card-title a, li.arch a, .bid-title, h1 {{ color:#f4f7ff; }}
  .card-meta, .arch-meta, .lede, .cnt, .sub-label, .stat small, .kwh {{ color:#b3bfd9; }}
  .card-summary {{ color:#d3dcf0; border-top:1px dashed rgba(255,255,255,.2); }}
  .sumtext, .stat b, .kw, .hot > b, .topic-title, .sub-label.today {{ color:#eaf0ff; }}
  ul.archlist {{ background:rgba(255,255,255,.05); border:1px solid rgba(255,255,255,.14); }}
  li.arch {{ border-top:1px solid rgba(255,255,255,.12); }}
  .chip, .find-btn, li.arch a.arch-find {{ background:rgba(255,255,255,.12); color:#eaf0ff; }}
  .stat, .bar {{ background:rgba(0,0,0,.25); }} .updated span, .topic-title::after {{ background:rgba(255,255,255,.12); color:#eaf0ff; }}
  details.more > summary, .more-collapse {{ background:rgba(0,0,0,.25); color:#eaf0ff; }}
  .bid-ai {{ color:#ffb3c4; }} .bid-ai.high {{ color:#ff8fa8; }} .dd {{ color:#d3dcf0; }}
  .bid-btn {{ background:#6ea0ff; color:#0b1226 !important; }} .tag {{ color:#9dbdff; }} mark.shl {{ background:#35508f; color:#fff; }}
  .badge.new {{ background:#6ea0ff; color:#0b1226; }} details.dups summary, details.dups a {{ color:#9dbdff; }}
  nav.tabs {{ background:rgba(11,18,38,.72); -webkit-backdrop-filter:blur(12px); backdrop-filter:blur(12px); }}
  .searchbar.open {{ background:rgba(11,18,38,.72); -webkit-backdrop-filter:blur(12px); backdrop-filter:blur(12px); }}
  @media (prefers-reduced-motion: reduce) {{ html {{ scroll-behavior:auto; }} .sbox {{ transition:none; }} .hit-flash {{ animation:none; }} }}
</style>
</head>
<body>
<header class="hero">
  <div>
    <h1>Radar News</h1>
    <p class="lede">이미징 레이더, 자율주행, 로보택시, 물류 로봇과 정부과제 소식을 하루 세 번 전달합니다.</p>
    <div class="updated"><span>마지막 업데이트 {generated_at}</span></div>
  </div>
  <div class="orb"><img src="afi920-beam.gif" width="132" height="132" alt="AFI920 빔패턴 개념도"></div>
</header>
<nav class="tabs">{tabs}</nav>
<div class="searchbar" id="sbar">
  <div class="sbox" id="sbox" role="search">
    <button type="button" class="sbtn" id="sopen" aria-label="기사 검색">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg><span>기사 검색</span>
    </button>
    <input class="sinput" id="sinput" type="search" placeholder="제목·요약에서 검색 (Enter: 다음 결과)" autocomplete="off" aria-label="기사 검색어">
    <span class="scount" id="scount"></span>
    <button type="button" class="snav" id="sprev" aria-label="이전 결과">▲</button>
    <button type="button" class="snav" id="snext" aria-label="다음 결과">▼</button>
    <button type="button" class="sclose" id="sclose" aria-label="검색 닫기">✕</button>
  </div>
</div>
{trend_block}
{sections_html}
<div class="jump" aria-label="페이지 이동">
  <button type="button" id="jup" aria-label="맨 위로">▲</button>
  <button type="button" id="jdown" aria-label="맨 아래로">▼</button>
</div>
<script>
(function () {{
  function openFor(h) {{
    if (!h) return;
    try {{ var el = document.querySelector(h); if (el && el.tagName === 'DETAILS') el.open = true; }} catch (e) {{}}
  }}
  document.querySelectorAll('nav.tabs a, a.sum').forEach(function (a) {{
    a.addEventListener('click', function () {{ openFor(a.getAttribute('href')); }});
  }});
  window.addEventListener('hashchange', function () {{ openFor(location.hash); }});
  openFor(location.hash);
}})();

(function () {{
  var box = document.getElementById('sbox'), inp = document.getElementById('sinput'), cnt = document.getElementById('scount');
  var hits = [], cur = -1, timer = null;
  var GROUPS = {syn_json};
  var SEL = 'article.card, li.arch, li.bid';
  function rxFor(v, multi) {{
    var esc = v.replace(/[.*+?^${{}}()|[\\]\\\\]/g, '\\\\$&');
    return (multi && /^[a-z0-9]{{1,4}}$/.test(v)) ? new RegExp('(?<![a-z0-9])' + esc + '(?![a-z0-9])') : new RegExp(esc);
  }}
  function norm(t) {{ return (t || '').toLowerCase().replace(/\\s+/g, ' '); }}
  function variants(q) {{
    // 검색어가 동의어 묶음의 단어와 겹치면(같거나 포함) 그 묶음의 다른 표기도 함께 검색
    var out = [q];
    GROUPS.forEach(function (g) {{
      var low = g.map(norm);
      low.forEach(function (t, i) {{
        if (t === q || (q.length >= 2 && t.indexOf(q) === 0)) {{
          low.forEach(function (o) {{ if (out.indexOf(o) < 0) out.push(o); }});
        }} else if (t.length >= 2 && q.indexOf(t) >= 0 && q !== t) {{
          low.forEach(function (o) {{ var v = q.replace(t, o); if (out.indexOf(v) < 0) out.push(v); }});
        }}
      }});
    }});
    return out;
  }}
  function clearMarks() {{
    document.querySelectorAll('mark.shl').forEach(function (m) {{
      var p = m.parentNode; p.replaceChild(document.createTextNode(m.textContent), m); p.normalize();
    }});
  }}
  function markIn(el, rx) {{
    var w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT, null), nodes = [], n;
    while ((n = w.nextNode())) nodes.push(n);
    nodes.forEach(function (t) {{
      if (t.parentNode.closest('mark.shl, script, style')) return;
      var mm = rx.exec(t.nodeValue.toLowerCase());
      if (!mm) return;
      var i = mm.index, qlen = mm[0].length;
      var mk = document.createElement('mark'); mk.className = 'shl';
      var rest = t.splitText(i); rest.splitText(qlen); mk.appendChild(rest.cloneNode(true));
      rest.parentNode.replaceChild(mk, rest);
    }});
  }}
  function openAncestors(el) {{
    var d = el.closest('details');
    while (d) {{ d.open = true; d = d.parentElement && d.parentElement.closest('details'); }}
  }}
  function show(i) {{
    if (!hits.length) return;
    cur = (i + hits.length) % hits.length;
    var el = hits[cur];
    openAncestors(el);
    el.querySelectorAll('details.dups').forEach(function (d) {{ if (d.querySelector('mark.shl')) d.open = true; }});
    el.scrollIntoView({{ behavior: 'smooth', block: 'center' }});
    el.classList.remove('hit-flash'); void el.offsetWidth; el.classList.add('hit-flash');
    cnt.textContent = (cur + 1) + ' / ' + hits.length; cnt.classList.remove('snomatch');
  }}
  function run(jump) {{
    clearMarks();
    var q = norm(inp.value).trim(); hits = []; cur = -1;
    if (!q) {{ cnt.textContent = ''; return; }}
    var vars = variants(q);
    var rxs = vars.map(function (v) {{ return rxFor(v, vars.length > 1); }});
    document.querySelectorAll(SEL).forEach(function (el) {{
      var t = norm(el.textContent);
      if (rxs.some(function (r) {{ return r.test(t); }})) hits.push(el);
    }});
    if (!hits.length) {{ cnt.textContent = '결과 없음'; cnt.classList.add('snomatch'); return; }}
    hits.forEach(function (el) {{ rxs.forEach(function (r) {{ markIn(el, r); }}); }});
    if (jump) show(0); else cnt.textContent = hits.length + '건';
  }}
  function openBox() {{ box.classList.add('open'); document.getElementById('sbar').classList.add('open'); setTimeout(function () {{ inp.focus(); }}, 120); }}
  function closeBox() {{ box.classList.remove('open'); document.getElementById('sbar').classList.remove('open'); inp.value = ''; clearMarks(); hits = []; cnt.textContent = ''; }}
  document.getElementById('sopen').addEventListener('click', function () {{ if (!box.classList.contains('open')) openBox(); }});
  box.addEventListener('click', function () {{ if (!box.classList.contains('open')) openBox(); }});
  document.getElementById('sclose').addEventListener('click', function (e) {{ e.stopPropagation(); closeBox(); }});
  document.getElementById('snext').addEventListener('click', function () {{ show(cur + 1); }});
  document.getElementById('sprev').addEventListener('click', function () {{ show(cur - 1); }});
  inp.addEventListener('input', function () {{ clearTimeout(timer); timer = setTimeout(function () {{ run(true); }}, 350); }});
  inp.addEventListener('keydown', function (e) {{
    if (e.key === 'Enter') {{ e.preventDefault(); clearTimeout(timer); if (hits.length && cur >= 0) show(e.shiftKey ? cur - 1 : cur + 1); else run(true); }}
    else if (e.key === 'Escape') {{ closeBox(); }}
  }});
}})();

document.getElementById('jup').addEventListener('click', function () {{ window.scrollTo({{ top: 0, behavior: 'smooth' }}); }});
document.getElementById('jdown').addEventListener('click', function () {{
  window.scrollTo({{ top: document.documentElement.scrollHeight, behavior: 'smooth' }});
}});
</script>
</body>
</html>
"""
    DOCS_DIR.mkdir(exist_ok=True)
    for _src in (Path("assets/afi920-beam.gif"), Path("docs/afi920-beam.gif")):
        if _src.exists():
            if _src.resolve() != (DOCS_DIR / "afi920-beam.gif").resolve():
                (DOCS_DIR / "afi920-beam.gif").write_bytes(_src.read_bytes())
            break
    else:
        print("  [경고] afi920-beam.gif 없음: assets/afi920-beam.gif 또는 docs/afi920-beam.gif 로 추가하세요")
    (DOCS_DIR / "index.html").write_text(page, encoding="utf-8")


STORE_FILE = Path("data/articles_store.json")


def merge_store(all_results, ex_words, keep_days=30):
    """지난 실행에서 보여준 기사를 data/articles_store.json에 보관해, 구글뉴스 검색 결과에서 빠지거나
    AI 판정이 흔들려도 30일간은 목록에 남긴다. 공식 입찰(official)은 매번 새로 조회하므로 저장하지 않는다."""
    cutoff = (datetime.date.today() - datetime.timedelta(days=keep_days)).isoformat()
    try:
        store = json.loads(STORE_FILE.read_text(encoding="utf-8")) if STORE_FILE.exists() else {}
    except Exception:
        store = {}
    added = 0
    for key, arts in all_results.items():
        have = {a["url"] for a in arts}
        for a in store.get(key, []):
            if a.get("url") in have or (a.get("published") or "") < cutoff:
                continue
            if key == GOV_KEY and any(w in a.get("title", "") for w in ex_words):
                continue
            if is_irrelevant(a.get("title", "")):   # 제외 키워드가 새로 추가되면 보관해 둔 이전 기사에도 적용
                continue
            arts.append(a)
            added += 1
        if key != GOV_KEY:
            arts.sort(key=lambda a: a.get("published") or "", reverse=True)
    if added:
        print(f"  [보관기사] 이전 실행 기사 {added}건 복원")
    out = {k: [a for a in v if not a.get("official") and (a.get("published") or "") >= cutoff]
           for k, v in all_results.items()}
    try:
        STORE_FILE.parent.mkdir(parents=True, exist_ok=True)
        STORE_FILE.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        print(f"  [보관기사 경고] 저장 실패: {str(e)[:60]}")


def main():
    seen        = load_seen()
    new_seen    = dict(seen)
    today       = datetime.date.today().isoformat()
    cutoff_date = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()

    new_results = {}
    all_results = {}

    extra_q = GOV_EXTRA_QUERIES + [q for q in load_profile()["과제검색어"] if q not in GOV_EXTRA_QUERIES]
    gov_feeds = TOPICS[GOV_KEY]["feeds"]
    for q in extra_q:
        f = gnews(q, lang="ko", country="KR")
        if f not in gov_feeds:
            gov_feeds.append(f)

    for topic_key, info in TOPICS.items():
        print(f"\n=== {info['label']} ===")
        new_arts    = []
        all_arts    = []
        seen_urls   = set()
        seen_titles = []

        for feed_url in info["feeds"]:
            print(f"  피드: {feed_url[:90]}...")
            items = fetch_rss(feed_url)
            print(f"  → {len(items)}건 수신")
            time.sleep(1)

            for art in items:
                uid = make_id(art["url"])
                if art["url"] in seen_urls:
                    continue
                if not art["title"] or art["title"] == "[Removed]":
                    continue
                if is_irrelevant(art["title"]):
                    print(f"    [무관 기사 제거] {art['title'][:50]}")
                    continue
                if is_duplicate_title(art["title"], seen_titles):
                    print(f"    [중복제목 제거] {art['title'][:50]}")
                    continue
                if art["published"] and art["published"] < cutoff_date:
                    continue

                art["gov"] = bool(info.get("gov")) or is_gov(art)
                seen_urls.add(art["url"])
                seen_titles.append(normalize_title(art["title"]))
                all_arts.append(art)

                if uid not in seen:
                    new_seen[uid] = today
                    new_arts.append(art)

        all_arts.sort(key=lambda a: a["published"], reverse=True)
        new_arts.sort(key=lambda a: a["published"], reverse=True)

        new_results[topic_key] = new_arts[:MAX_NEW_ARTICLES]
        all_results[topic_key] = all_arts
        print(f"  → 신규 {len(new_results[topic_key])}건 / 전체 {len(all_arts)}건")

    # 다른 주제에서 과제·입찰 키워드가 잡힌 기사 + 나라장터 공식 공고를 정부과제 섹션에 합치기
    print(f"\n=== 정부과제 · 입찰 통합 ===")
    gov_all = list(all_results.get(GOV_KEY, []))
    gov_new = list(new_results.get(GOV_KEY, []))
    gov_urls = {a["url"] for a in gov_all}
    for key in TOPICS:
        if key == GOV_KEY:
            continue
        for a in all_results.get(key, []):
            if a.get("gov") and a["url"] not in gov_urls:
                gov_urls.add(a["url"])
                gov_all.append(a)
                if a in new_results.get(key, []):
                    gov_new.append(a)
    g2b = fetch_g2b()
    prof = load_profile()
    if ai_score_bids(g2b, prof):
        kept = []
        for a in g2b:
            sc = a.get("ai_score")
            if sc is None:                       # 판정 누락분은 키워드 방식으로 보완
                sc, why = keyword_score(a, prof["검색키워드"] or G2B_KEYWORDS)
                a["ai_score"], a["ai_reason"] = sc, why
            if sc >= AI_MIN_SCORE:
                kept.append(a)
            else:
                print(f"    [연계도 낮음 제외] {a['title'][:40]} ({sc}점, {a.get('ai_reason','')})")
        g2b = kept
    else:
        for a in g2b:
            a["ai_score"], a["ai_reason"] = keyword_score(a, prof["검색키워드"] or G2B_KEYWORDS)
        g2b = [a for a in g2b if a["ai_score"] >= AI_MIN_SCORE]
    for a in g2b:
        if a["url"] in gov_urls:
            continue
        gov_urls.add(a["url"])
        gov_all.append(a)
        uid = make_id(a["url"])
        if uid not in seen:
            new_seen[uid] = today
            gov_new.append(a)
    # 과제 관련 뉴스도 제목을 AI가 읽고 연계도·유형(공모중/선정·참여/…)을 붙여 관련 없는 기사는 제외
    # 프로필 [제외키워드]가 제목에 있는 과제 뉴스는 AI에 보내기 전에 제외
    ex_words = [w for w in prof["제외키워드"] if w]
    if ex_words:
        def _hit(a):
            return (not a.get("official")) and any(w in a["title"] for w in ex_words)
        for a in gov_all:
            if _hit(a):
                print(f"    [과제뉴스 제외어] {a['title'][:40]}")
        gov_all = [a for a in gov_all if not _hit(a)]
        gov_new = [a for a in gov_new if not _hit(a)]
    news_items = [a for a in gov_all if not a.get("official")]
    if news_items and ai_score_bids(news_items, prof, kind="news"):
        drop = {a["url"] for a in news_items
                if a.get("ai_score") is not None and a["ai_score"] < AI_MIN_SCORE}
        for a in news_items:
            if a["url"] in drop:
                print(f"    [과제뉴스 제외] {a['title'][:40]} ({a['ai_score']}점, {a.get('ai_reason','')})")
        gov_all = [a for a in gov_all if a["url"] not in drop]
        gov_new = [a for a in gov_new if a["url"] not in drop]
    enrich_gov_news(gov_all, os.environ.get(AI_KEY_ENV, "").strip())
    now_str = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M")
    gov_all = [a for a in gov_all if not is_expired(a, now_str)]   # 마감 지난 공고 제외
    gov_new = [a for a in gov_new if not is_expired(a, now_str)]
    gov_all.sort(key=gov_sort_key)
    gov_new.sort(key=gov_sort_key)
    all_results[GOV_KEY] = gov_all
    new_results[GOV_KEY] = gov_new[:MAX_NEW_ARTICLES * 2]
    print(f"  → 신규 {len(new_results[GOV_KEY])}건 / 전체 {len(gov_all)}건")

    merge_store(all_results, [w for w in prof["제외키워드"] if w])
    for k in list(all_results):
        new_u = {a["url"] for a in new_results.get(k, [])}
        grouped = group_same_story([a for a in all_results[k] if not a.get("official")])
        grouped_urls = {a["url"] for a in grouped}
        all_results[k] = [a for a in all_results[k] if a.get("official") or a["url"] in grouped_urls]
        new_results[k] = [a for a in all_results[k]
                          if a["url"] in new_u or any(d["url"] in new_u for d in a.get("dups", []))]
    gov_all = all_results[GOV_KEY]
    gov_all.sort(key=gov_sort_key)
    new_results[GOV_KEY].sort(key=gov_sort_key)
    KST = datetime.timezone(datetime.timedelta(hours=9))
    generated_at = datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")
    trend_text = None
    if SHOW_TREND:
        _now = datetime.datetime.now(KST).replace(tzinfo=None)
        _items, _days = trend_items(all_results, _now)
        trend_text = ai_trend_summary([a["title"] for _, a in _items], os.environ.get(AI_KEY_ENV, "").strip(),
                                      "오늘" if _days == 1 else "최근 3일")
        print(f"  [트렌드요약] {'AI 문장 사용' if trend_text else '규칙 기반 문장 사용'}")
    build_html(new_results, all_results, generated_at, trend_text)
    save_seen(new_seen)
    print("\n완료: docs/index.html 생성됨")


if __name__ == "__main__":
    main()
