import csv
import io
import math
import re
import unicodedata
from datetime import datetime, timezone, timedelta
import requests

BJ_TZ = timezone(timedelta(hours=8))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}

# 默认抓取五大联赛，可按需增减（如 eng.2, ned.1, por.1, uefa.champions）
LEAGUES = [
    ("uefa.champions", "欧冠"),
    ("uefa.europa", "欧联"),
    ("uefa.europa.conf", "欧协联"),
    ("eng.1", "英超"),
    ("esp.1", "西甲"),
    ("ger.1", "德甲"),
    ("ita.1", "意甲"),
    ("fra.1", "法甲"),
    ("eng.2", "英冠"),
]

# ClubElo 与 ESPN 常见队名差异映射（自动模糊匹配兜底）
ELO_ALIAS = {
    "manchester united": "man united",
    "manchester city": "man city",
    "tottenham hotspur": "tottenham",
    "wolverhampton wanderers": "wolves",
    "nottingham forest": "forest",
    "brighton & hove albion": "brighton",
    "west ham united": "west ham",
    "newcastle united": "newcastle",
    "afc bournemouth": "bournemouth",
    "atletico madrid": "atletico",
    "athletic club": "bilbao",
    "real betis": "betis",
    "celta vigo": "celta",
    "deportivo alaves": "alaves",
    "bayern munich": "bayern",
    "borussia dortmund": "dortmund",
    "bayer leverkusen": "leverkusen",
    "rb leipzig": "leipzig",
    "borussia monchengladbach": "gladbach",
    "eintracht frankfurt": "frankfurt",
    "internazionale": "inter",
    "ac milan": "milan",
    "as roma": "roma",
    "hellas verona": "verona",
    "paris saint-germain": "paris sg",
    "olympique marseille": "marseille",
    "olympique lyonnais": "lyon",
    "stade rennais": "rennes",
    "stade brestois": "brest",
    "as monaco": "monaco",
}

GEO_CACHE: dict[str, tuple[float, float] | None] = {}


def norm_name(s: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9\s]", " ", s).strip()


# ================= 1. ClubElo 实时评分 =================
def fetch_clubelo_map() -> dict[str, float]:
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    elo_map = {}
    for proto in ("https", "http"):
        url = f"{proto}://api.clubelo.com/{today_str}"
        try:
            r = requests.get(url, headers=HEADERS, timeout=8)
            if r.status_code == 200 and "Club,Country" in r.text:
                reader = csv.DictReader(io.StringIO(r.text))
                for row in reader:
                    club = norm_name(row.get("Club", ""))
                    try:
                        elo_map[club] = round(float(row["Elo"]), 1)
                    except (ValueError, KeyError):
                        pass
                print(f"[ClubElo] ({proto}) 已加载 {len(elo_map)} 支球队最新评分")
                return elo_map
        except Exception as e:
            print(f"[ClubElo] ({proto}) 拉取失败: {type(e).__name__}")
    return elo_map


def lookup_elo(team_en: str, elo_map: dict[str, float]) -> float | None:
    key = norm_name(team_en)
    key = ELO_ALIAS.get(key, key)
    if key in elo_map:
        return elo_map[key]
    tokens = [t for t in key.split() if t not in ("fc", "cf", "sc", "ac", "as", "rc", "ud", "cd", "sd", "sv", "vfb", "vfl", "tsg", "fsv")]
    for k, v in elo_map.items():
        if key in k or k in key:
            return v
    if tokens:
        main_tok = max(tokens, key=len)
        if len(main_tok) >= 4:
            for k, v in elo_map.items():
                if main_tok in k:
                    return v
    return None


def calc_elo_model(home_elo: float | None, away_elo: float | None, home_adv: float = 65.0) -> dict:
    """纯基本面 Elo 概率与预期净胜球模型"""
    if home_elo is None or away_elo is None:
        return {"egd": None, "low": None, "high": None, "p_h": None, "p_d": None, "p_a": None, "diff": None}
    diff = (home_elo + home_adv) - away_elo
    exp_score = 1.0 / (1.0 + 10.0 ** (-diff / 400.0))
    p_draw = 0.28 * math.exp(-((diff / 350.0) ** 2))
    p_home = max(0.03, exp_score - 0.5 * p_draw)
    p_away = max(0.03, (1.0 - exp_score) - 0.5 * p_draw)
    total = p_home + p_draw + p_away
    p_h, p_d, p_a = round(p_home / total * 100), round(p_draw / total * 100), round(p_away / total * 100)
    p_d = 100 - p_h - p_a

    egd = round(diff / 230.0, 2)
    return {
        "diff": round(home_elo - away_elo, 1),
        "egd": egd,
        "low": round(egd - 2.15, 2),
        "high": round(egd + 2.15, 2),
        "p_h": p_h,
        "p_d": p_d,
        "p_a": p_a,
    }


# ================= 2. Open-Meteo 球场天气与风速 =================
def fetch_stadium_weather(city: str, kickoff_utc: datetime) -> dict | None:
    if not city:
        return None
    if city not in GEO_CACHE:
        try:
            r = requests.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": city, "count": 1, "language": "en", "format": "json"},
                timeout=10,
            )
            results = r.json().get("results") if r.status_code == 200 else None
            GEO_CACHE[city] = (results[0]["latitude"], results[0]["longitude"]) if results else None
        except Exception:
            GEO_CACHE[city] = None

    coords = GEO_CACHE.get(city)
    if not coords:
        return None
    lat, lon = coords
    date_str = kickoff_utc.strftime("%Y-%m-%d")
    target_hour = kickoff_utc.strftime("%Y-%m-%dT%H:00")
    try:
        r = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "hourly": "temperature_2m,precipitation_probability,wind_speed_10m",
                "wind_speed_unit": "ms",
                "timezone": "UTC",
                "start_date": date_str,
                "end_date": date_str,
            },
            timeout=10,
        )
        if r.status_code != 200:
            return None
        hourly = r.json().get("hourly") or {}
        times = hourly.get("time") or []
        if target_hour in times:
            idx = times.index(target_hour)
            return {
                "temp": hourly["temperature_2m"][idx],
                "rain_prob": hourly["precipitation_probability"][idx],
                "wind_ms": hourly["wind_speed_10m"][idx],
            }
    except Exception:
        pass
    return None


# ================= 3. ESPN 赛程、伤停与休息天数 =================
def parse_iso_utc(dt_str: str) -> datetime | None:
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def fetch_espn_match_details(slug: str, event_id: str, kickoff_utc: datetime) -> dict:
    """从 ESPN summary 接口提取：伤停名单 + 上一场完赛时间（算休息天数）"""
    url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/summary"
    res = {"home_rest": None, "away_rest": None, "home_inj": [], "away_inj": []}
    try:
        r = requests.get(url, params={"event": event_id}, headers=HEADERS, timeout=15)
        if r.status_code != 200:
            return res
        data = r.json()

        header_comps = ((data.get("header") or {}).get("competitions") or [{}])[0].get("competitors") or []
        team_side_map = {str((c.get("team") or {}).get("id")): c.get("homeAway") for c in header_comps}

        for grp in data.get("form") or []:
            tid = str((grp.get("team") or {}).get("id"))
            side = team_side_map.get(tid)
            if not side:
                continue
            past_dates = []
            for ev in grp.get("events") or []:
                dt = parse_iso_utc(ev.get("gameDate", ""))
                if dt and dt < kickoff_utc - timedelta(hours=6):
                    past_dates.append(dt)
            if past_dates:
                last_dt = max(past_dates)
                rest_days = round((kickoff_utc - last_dt).total_seconds() / 86400.0, 1)
                res[f"{side}_rest"] = rest_days

        for inj_grp in data.get("injuries") or []:
            tid = str((inj_grp.get("team") or {}).get("id"))
            side = team_side_map.get(tid)
            if not side:
                continue
            items = []
            for inj in inj_grp.get("injuries") or []:
                ath = inj.get("athlete") or {}
                name = ath.get("displayName") or ath.get("shortName") or ""
                pos = (ath.get("position") or {}).get("abbreviation", "")
                status = inj.get("status") or ""
                if name:
                    tag = f"{name}({pos})" if pos else name
                    items.append(f"{tag} [{status}]" if status else tag)
            res[f"{side}_inj"] = items
    except Exception as e:
        print(f"[ESPN Summary] {slug}/{event_id} 异常: {e}")
    return res


def collect_matches(days_ahead: int = 5) -> list[dict]:
    elo_map = fetch_clubelo_map()
    now_utc = datetime.now(timezone.utc)
    date_list = [(now_utc + timedelta(days=i)).strftime("%Y%m%d") for i in range(days_ahead + 1)]

    matches, seen_ids = [], set()
    for slug, lg_cn in LEAGUES:
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard"
        events = []
        for d_str in date_list:
            try:
                r = requests.get(url, params={"dates": d_str}, headers=HEADERS, timeout=12)
                if r.status_code == 200:
                    events.extend(r.json().get("events") or [])
                else:
                    print(f"[ESPN] {lg_cn} {d_str} HTTP {r.status_code}")
            except Exception as e:
                print(f"[ESPN] {lg_cn} {d_str} 异常: {type(e).__name__}")
        print(f"[ESPN] {lg_cn} 原始场次: {len(events)}")

        for ev in events:
            ev_id = str(ev.get("id") or "")
            if not ev_id or ev_id in seen_ids:
                continue
            seen_ids.add(ev_id)

        for ev in events:
            comps = ev.get("competitions") or []
            if not comps:
                continue
            comp = comps[0]
            if ((comp.get("status") or {}).get("type") or {}).get("completed"):
                continue
            ko_utc = parse_iso_utc(ev.get("date", ""))
            if not ko_utc or ko_utc <= now_utc:
                continue

            competitors = comp.get("competitors") or []
            home_c = next((c for c in competitors if c.get("homeAway") == "home"), None)
            away_c = next((c for c in competitors if c.get("homeAway") == "away"), None)
            if not home_c or not away_c:
                continue

            home_name = (home_c.get("team") or {}).get("displayName", "")
            away_name = (away_c.get("team") or {}).get("displayName", "")
            venue = comp.get("venue") or {}
            city = (venue.get("address") or {}).get("city", "")

            home_elo = lookup_elo(home_name, elo_map)
            away_elo = lookup_elo(away_name, elo_map)
            model = calc_elo_model(home_elo, away_elo)
            details = fetch_espn_match_details(slug, str(ev.get("id")), ko_utc)
            weather = fetch_stadium_weather(city, ko_utc)

            notes = []
            if model["diff"] is not None:
                if abs(model["diff"]) < 35:
                    notes.append("两队 Elo 实力接近，主场加成是核心胜负手。")
                elif model["diff"] > 0:
                    notes.append(f"主队 Elo 领先 +{model['diff']:.0f}，纸面战力占优。")
                else:
                    notes.append(f"客队 Elo 反超 {abs(model['diff']):.0f}，客场具备强控场力。")
            if details["home_rest"] and details["away_rest"]:
                r_diff = details["home_rest"] - details["away_rest"]
                if abs(r_diff) >= 2.0:
                    adv = "主队" if r_diff > 0 else "客队"
                    notes.append(f"{adv}多休 {abs(r_diff):.1f} 天，体能储备更充沛。")
            if weather and weather["wind_ms"] >= 7.0:
                notes.append(f"开赛风速达 {weather['wind_ms']} m/s，高空球与定位球受扰明显。")

            matches.append({
                "league": lg_cn,
                "home": home_name,
                "away": away_name,
                "kickoff_bj": ko_utc.astimezone(BJ_TZ).strftime("%m-%d %H:%M"),
                "kickoff_ts": ko_utc.timestamp(),
                "city": city or "未知城市",
                "home_elo": home_elo,
                "away_elo": away_elo,
                "model": model,
                "details": details,
                "weather": weather,
                "summary_note": " ".join(notes) or "基本面数据已同步，展开下方模块查看明细。",
            })

    matches.sort(key=lambda x: x["kickoff_ts"])
    print(f"[完成] 共采集未来 {days_ahead} 天未开赛场次 {len(matches)} 场")
    return matches


# ================= 4. 生成手机端 Arcade CRT 终端网页 =================
def render_arcade_html(matches: list[dict], out_path: str = "index.html"):
    now_str = datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M")
    cards_html = []

    for m in matches:
        md, dt, wt = m["model"], m["details"], m["weather"]
        egd_str = f"{md['egd']:+.2f}" if md["egd"] is not None else "N/A"
        egd_color = "#facc15" if (md["egd"] or 0) >= 0 else "#f472b6"
        bar_pct = 50 if md["egd"] is None else max(8, min(92, int(50 + md["egd"] * 20)))

        h_rest = f"{dt['home_rest']}d" if dt["home_rest"] is not None else "-"
        a_rest = f"{dt['away_rest']}d" if dt["away_rest"] is not None else "-"
        wind_str = f"{wt['wind_ms']} m/s" if wt else "-"
        temp_rain = f"{wt['temp']}°C / 雨{wt['rain_prob']}%" if wt else "暂无气象"

        h_elo_s = f"{m['home_elo']:.0f}" if m["home_elo"] else "-"
        a_elo_s = f"{m['away_elo']:.0f}" if m["away_elo"] else "-"
        h_inj_cnt, a_inj_cnt = len(dt["home_inj"]), len(dt["away_inj"])

        h_inj_list = "、".join(dt["home_inj"]) if dt["home_inj"] else "暂无官方伤停记录"
        a_inj_list = "、".join(dt["away_inj"]) if dt["away_inj"] else "暂无官方伤停记录"

        cards_html.append(f"""
        <div class="card">
          <div class="card-top">
            <span class="time-tag">{m['kickoff_bj']}</span>
            <span class="signal-pill">FUNDAMENTAL · {m['league']}</span>
          </div>
          <div class="teams">
            <span class="team-name">{m['home']}</span>
            <span class="vs">VS</span>
            <span class="team-name right">{m['away']}</span>
          </div>
          <div class="egd-row">
            <span class="egd-val" style="color:{egd_color};">{egd_str}</span>
            <span class="egd-lbl">E[GD] 预期净胜球</span>
          </div>
          <div class="bar-wrap">
            <div class="bar-fill" style="width:{bar_pct}%;"></div>
          </div>
          <div class="interval-row">
            <span>{md['low'] if md['low'] is not None else '-'}</span>
            <span class="interval-mid">80% INTERVAL</span>
            <span>{f"+{md['high']}" if (md['high'] or 0) > 0 else (md['high'] if md['high'] is not None else '-')}</span>
          </div>
          <div class="prob-grid">
            <div class="prob-box"><div class="p-lbl">HOME</div><div class="p-val">{md['p_h'] if md['p_h'] is not None else '-'}%</div></div>
            <div class="prob-box"><div class="p-lbl">DRAW</div><div class="p-val">{md['p_d'] if md['p_d'] is not None else '-'}%</div></div>
            <div class="prob-box"><div class="p-lbl">AWAY</div><div class="p-val">{md['p_a'] if md['p_a'] is not None else '-'}%</div></div>
          </div>
          <div class="meta-grid">
            <div class="meta-box">ELO <span class="g">{h_elo_s}</span> / <span class="g">{a_elo_s}</span></div>
            <div class="meta-box">休整 <span class="g">{h_rest}</span> / <span class="g">{a_rest}</span></div>
            <div class="meta-box">伤停 <span class="y">{h_inj_cnt}</span> / <span class="y">{a_inj_cnt}</span></div>
            <div class="meta-box">风速 <span class="g">{wind_str}</span></div>
          </div>
          <div class="note">{m['summary_note']}</div>
          <details class="drawer">
            <summary>▸ 伤停与气象明细（{m['city']} · {temp_rain}）</summary>
            <div class="drawer-body">
              <div><strong>[主队伤停]</strong> {h_inj_list}</div>
              <div style="margin-top:6px;"><strong>[客队伤停]</strong> {a_inj_list}</div>
            </div>
          </details>
        </div>""")

    empty_block = "<div class='card' style='text-align:center;color:#64748b;'>未来 72 小时暂无五大联赛未开赛场次</div>"
    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>基本面终端 · ARCADE</title>
<style>
  :root {{ --bg:#05070a; --panel:#0b0f17; --green:#22c55e; --purple:#c026d3; --text:#e2e8f0; --muted:#64748b; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; padding:12px; background:var(--bg); color:var(--text); font-family:"SFMono-Regular",Consolas,"Liberation Mono",Menlo,monospace; }}
  .wrap {{ max-width:480px; margin:0 auto; }}
  .hdr {{ border:1px solid var(--purple); box-shadow:0 0 12px rgba(192,38,211,.25); background:#0d0914; padding:10px 12px; margin-bottom:14px; border-radius:6px; }}
  .hdr-title {{ font-size:15px; font-weight:700; color:#e879f9; letter-spacing:1px; }}
  .hdr-sub {{ font-size:11px; color:#94a3b8; margin-top:4px; }}
  .card {{ border:1px solid #a21caf; box-shadow:0 0 14px rgba(162,28,175,.2); background:var(--panel); border-radius:6px; padding:12px; margin-bottom:14px; }}
  .card-top {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; }}
  .time-tag {{ color:#facc15; font-size:12px; font-weight:700; }}
  .signal-pill {{ background:rgba(192,38,211,.2); border:1px solid #d946ef; color:#f0abfc; font-size:11px; padding:2px 8px; border-radius:3px; }}
  .teams {{ display:flex; justify-content:space-between; align-items:center; font-size:15px; font-weight:700; margin-bottom:10px; gap:6px; }}
  .team-name {{ flex:1; }}
  .team-name.right {{ text-align:right; }}
  .vs {{ color:var(--green); font-size:12px; }}
  .egd-row {{ display:flex; align-items:baseline; gap:10px; margin-bottom:8px; }}
  .egd-val {{ font-size:30px; font-weight:800; letter-spacing:1px; text-shadow:0 0 8px rgba(250,204,21,.4); }}
  .egd-lbl {{ font-size:12px; color:#4ade80; }}
  .bar-wrap {{ height:8px; background:#0f291e; border:1px solid #166534; border-radius:2px; overflow:hidden; margin-bottom:6px; }}
  .bar-fill {{ height:100%; background:linear-gradient(90deg,#15803d,#4ade80); }}
  .interval-row {{ display:flex; justify-content:space-between; font-size:11px; color:#4ade80; margin-bottom:10px; }}
  .interval-mid {{ color:#94a3b8; }}
  .prob-grid {{ display:grid; grid-template-columns:repeat(3,1fr); gap:6px; margin-bottom:10px; }}
  .prob-box {{ border:1px solid #1e293b; background:#070b11; padding:8px 4px; text-align:center; border-radius:4px; }}
  .p-lbl {{ font-size:10px; color:#4ade80; margin-bottom:3px; }}
  .p-val {{ font-size:16px; font-weight:700; color:#86efac; }}
  .meta-grid {{ display:grid; grid-template-columns:repeat(2,1fr); gap:6px; margin-bottom:10px; font-size:12px; }}
  .meta-box {{ border:1px solid #1e293b; background:#070b11; padding:6px 8px; border-radius:4px; color:#cbd5e1; }}
  .g {{ color:#4ade80; font-weight:700; }}
  .y {{ color:#facc15; font-weight:700; }}
  .note {{ font-size:12.5px; color:#86efac; line-height:1.6; padding:6px 2px; border-top:1px dashed #1e293b; }}
  .drawer {{ margin-top:8px; border-top:1px solid #1e293b; padding-top:8px; font-size:12px; color:#38bdf8; }}
  .drawer summary {{ cursor:pointer; list-style:none; font-weight:700; }}
  .drawer-body {{ margin-top:8px; color:#cbd5e1; line-height:1.6; font-size:11.5px; background:#070b11; padding:8px; border-radius:4px; }}
</style>
</head>
<body>
  <div class="wrap">
    <div class="hdr">
      <div class="hdr-title">● 基本面终端 · ARCADE</div>
      <div class="hdr-sub">纯基本面（Elo · 伤停 · 休整 · 气象） | 更新：{now_str} | 共 {len(matches)} 场</div>
    </div>
    {''.join(cards_html) if cards_html else empty_block}
  </div>
</body>
</html>"""

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"[输出] 手机端终端页面已生成: {out_path}")


if __name__ == "__main__":
    data = collect_matches(days_ahead=5)
    render_arcade_html(data, "index.html")
