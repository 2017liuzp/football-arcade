import csv
import io
import json
import math
import re
import unicodedata
from datetime import datetime, timezone, timedelta
import requests

BJ_TZ = timezone(timedelta(hours=8))
WEEKDAY_CN = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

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

# 常用中文队名 -> ESPN 英文关键词（用于把竞彩场次精准绑定到 ESPN 基本面）
CN_TO_EN = {
    "阿森纳": "arsenal", "利物浦": "liverpool", "曼城": "manchester city",
    "曼联": "manchester united", "切尔西": "chelsea", "热刺": "tottenham",
    "纽卡斯尔": "newcastle", "纽卡": "newcastle", "维拉": "aston villa", "阿斯顿维拉": "aston villa",
    "布莱顿": "brighton", "西汉姆": "west ham", "富勒姆": "fulham", "布伦特": "brentford",
    "水晶宫": "crystal palace", "埃弗顿": "everton", "狼队": "wolves", "伯恩茅斯": "bournemouth",
    "诺丁汉": "nottingham", "莱斯特": "leicester", "南安普顿": "southampton", "伊普斯": "ipswich",
    "利兹联": "leeds", "伯恩利": "burnley", "桑德兰": "sunderland", "谢菲联": "sheffield united",
    "米堡": "middlesbrough", "西布朗": "west brom", "考文垂": "coventry", "诺维奇": "norwich",
    "沃特福德": "watford", "布里斯托": "bristol city", "斯旺西": "swansea", "米尔沃尔": "millwall",
    "普雷斯顿": "preston", "布莱克本": "blackburn", "斯托克城": "stoke", "赫尔城": "hull",
    "女王公园": "qpr", "德比郡": "derby", "牛津联": "oxford", "朴茨茅斯": "portsmouth",
    "皇马": "real madrid", "巴萨": "barcelona", "马竞": "atletico madrid", "毕尔巴鄂": "athletic",
    "皇家社会": "real sociedad", "比利亚雷": "villarreal", "贝蒂斯": "betis", "塞维利亚": "sevilla",
    "瓦伦西亚": "valencia", "赫罗纳": "girona", "塞尔塔": "celta", "奥萨苏纳": "osasuna",
    "马洛卡": "mallorca", "赫塔费": "getafe", "巴列卡诺": "rayo vallecano", "西班牙人": "espanyol",
    "阿拉维斯": "alaves", "拉斯帕尔": "las palmas", "莱加内斯": "leganes", "巴拉多利": "valladolid",
    "拜仁": "bayern", "多特": "dortmund", "勒沃库森": "leverkusen", "莱比锡": "leipzig", "莱红牛": "leipzig",
    "法兰克福": "frankfurt", "斯图加特": "stuttgart", "弗赖堡": "freiburg", "沃尔夫斯": "wolfsburg",
    "门兴": "monchengladbach", "美因茨": "mainz", "奥格斯堡": "augsburg", "霍芬海姆": "hoffenheim",
    "不来梅": "werder bremen", "柏林联合": "union berlin", "海登海姆": "heidenheim", "圣保利": "st. pauli",
    "国米": "inter", "国际米兰": "inter", "AC米兰": "ac milan", "尤文": "juventus", "那不勒斯": "napoli",
    "罗马": "roma", "博洛尼亚": "bologna", "拉齐奥": "lazio", "亚特兰大": "atalanta",
    "佛罗伦萨": "fiorentina", "都灵": "torino", "乌迪内斯": "udinese", "热那亚": "genoa",
    "卡利亚里": "cagliari", "帕尔马": "parma", "维罗纳": "verona", "莱切": "lecce",
    "恩波利": "empoli", "威尼斯": "venezia", "蒙扎": "monza", "科莫": "como",
    "巴黎": "paris", "巴黎圣曼": "paris", "马赛": "marseille", "摩纳哥": "monaco",
    "里尔": "lille", "里昂": "lyon", "尼斯": "nice", "朗斯": "lens", "雷恩": "rennes",
    "斯特拉斯": "strasbourg", "布雷斯特": "brest", "南特": "nantes", "兰斯": "reims",
    "图卢兹": "toulouse", "欧塞尔": "auxerre", "昂热": "angers", "勒阿弗尔": "le havre",
    "阿贾克斯": "ajax", "埃因霍温": "psv", "费耶诺德": "feyenoord", "阿尔克马": "alkmaar",
    "特温特": "twente", "本菲卡": "benfica", "波尔图": "porto", "葡萄牙体育": "sporting", "葡体": "sporting",
    "布拉加": "braga", "维京": "viking", "博德闪耀": "bodo", "凯尔特人": "celtic", "流浪者": "rangers",
    "布鲁日": "brugge", "加拉塔萨": "galatasaray", "费内巴切": "fenerbahce", "萨尔茨堡": "salzburg",
    "顿矿工": "shakhtar", "萨格勒布": "dinamo zagreb", "布拉格斯": "sparta praha", "贝尔格莱": "crvena zvezda",
}

GEO_CACHE: dict[str, tuple[float, float] | None] = {}


def norm_name(s: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9\s]", " ", s).strip()


def parse_iso_utc(dt_str: str) -> datetime | None:
    if not dt_str:
        return None
    try:
        return datetime.fromisoformat(dt_str.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


# ================= 1. 抓取 500 竞彩在售列表（区分今日/明日竞彩） =================
def fetch_jc_schedule() -> list[dict]:
    now_bj = datetime.now(BJ_TZ)
    biz_dt = now_bj - timedelta(hours=10)
    today_wk = WEEKDAY_CN[biz_dt.weekday()]
    tomorrow_wk = WEEKDAY_CN[(biz_dt.weekday() + 1) % 7]

    jc_list = []
    try:
        r = requests.get("https://trade.500.com/jczq/", headers=HEADERS, timeout=15)
        if r.status_code != 200:
            print(f"[竞彩] HTTP {r.status_code}")
            return []
        r.encoding = "gb18030"
        html = r.text
        for m in re.finditer(r'<tr[^>]*data-homesxname="([^"]+)"[^>]*>', html):
            tag = m.group(0)
            def attr(k):
                mm = re.search(rf'{k}="([^"]*)"', tag)
                return mm.group(1).strip() if mm else ""
            home, away = attr("data-homesxname"), attr("data-awaysxname")
            mnum = attr("data-matchnum") or attr("data-processname")
            lg = attr("data-simpleleague")
            if not home or not away or not mnum:
                continue
            jc_day = "today" if mnum.startswith(today_wk) else ("tomorrow" if mnum.startswith(tomorrow_wk) else "other")
            jc_list.append({
                "match_num": mnum, "league_cn": lg, "home_cn": home, "away_cn": away,
                "home_en": CN_TO_EN.get(home, ""), "away_en": CN_TO_EN.get(away, ""),
                "jc_day": jc_day,
            })
        print(f"[竞彩] 拉取在售 {len(jc_list)} 场（今日:{sum(x['jc_day']=='today' for x in jc_list)} / 明日:{sum(x['jc_day']=='tomorrow' for x in jc_list)}）")
    except Exception as e:
        print(f"[竞彩] 拉取异常: {type(e).__name__}")
    return jc_list


def match_jc_info(home_en: str, away_en: str, jc_list: list[dict]) -> dict | None:
    hn, an = norm_name(home_en), norm_name(away_en)
    for j in jc_list:
        jh, ja = j["home_en"], j["away_en"]
        if jh and ja and (jh in hn or hn in jh) and (ja in an or an in ja):
            return j
    return None


# ================= 2. ClubElo + ESPN 积分榜 =================
def fetch_clubelo_map() -> dict[str, float]:
    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    elo_map = {}
    for proto in ("https", "http"):
        try:
            r = requests.get(f"{proto}://api.clubelo.com/{today_str}", headers=HEADERS, timeout=6)
            if r.status_code == 200 and "Club,Country" in r.text:
                for row in csv.DictReader(io.StringIO(r.text)):
                    try:
                        elo_map[norm_name(row.get("Club", ""))] = round(float(row["Elo"]), 1)
                    except Exception:
                        pass
                print(f"[ClubElo] 已加载 {len(elo_map)} 支球队")
                return elo_map
        except Exception:
            pass
    print("[ClubElo] 暂不可达，自动启用泊松基本面模型")
    return elo_map


def lookup_elo(team_en: str, elo_map: dict[str, float]) -> float | None:
    if not elo_map:
        return None
    key = norm_name(team_en)
    if key in elo_map:
        return elo_map[key]
    for k, v in elo_map.items():
        if key in k or k in key:
            return v
    return None


def fetch_espn_standings(slug: str) -> dict[str, dict]:
    """拉取联赛积分榜：排名、积分、胜平负、场均进失球"""
    url = f"https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings"
    st_map = {}
    try:
        r = requests.get(url, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return st_map
        data = r.json()
        for child in data.get("children") or [data]:
            entries = (child.get("standings") or {}).get("entries") or []
            for ent in entries:
                tid = str((ent.get("team") or {}).get("id") or "")
                if not tid:
                    continue
                stats = {s.get("name"): s.get("value") for s in (ent.get("stats") or []) if s.get("name")}
                gp = max(1, int(stats.get("gamesPlayed") or 0))
                gf = float(stats.get("pointsFor") or 0)
                ga = float(stats.get("pointsAgainst") or 0)
                st_map[tid] = {
                    "rank": int(stats.get("rank") or 0),
                    "pts": int(stats.get("points") or 0),
                    "gp": int(stats.get("gamesPlayed") or 0),
                    "w": int(stats.get("wins") or 0),
                    "d": int(stats.get("ties") or 0),
                    "l": int(stats.get("losses") or 0),
                    "gf": int(gf), "ga": int(ga), "gd": int(gf - ga),
                    "avg_gf": round(gf / gp, 2),
                    "avg_ga": round(ga / gp, 2),
                    "ppg": round(float(stats.get("points") or 0) / gp, 2),
                }
    except Exception:
        pass
    return st_map


# ================= 3. 泊松 + Elo 双引擎基本面模型 =================
def poisson_pmf(k: int, lam: float) -> float:
    return (math.exp(-lam) * (lam ** k)) / math.factorial(k)


def calc_fundamental_model(home_elo, away_elo, h_st: dict | None, a_st: dict | None) -> dict:
    # 1) 优先用积分榜场均进失球跑泊松模型（含 1.12 主场进攻加成）
    if h_st and a_st and h_st["gp"] >= 2 and a_st["gp"] >= 2:
        lam_h = max(0.35, min(3.8, ((h_st["avg_gf"] + a_st["avg_ga"]) / 2.0) * 1.12))
        lam_a = max(0.30, min(3.5, ((a_st["avg_gf"] + h_st["avg_ga"]) / 2.0) * 0.90))
        p_h = p_d = p_a = 0.0
        for i in range(7):
            for j in range(7):
                p = poisson_pmf(i, lam_h) * poisson_pmf(j, lam_a)
                if i > j:
                    p_h += p
                elif i == j:
                    p_d += p
                else:
                    p_a += p
        tot = p_h + p_d + p_a
        ph, pd, pa = round(p_h / tot * 100), round(p_d / tot * 100), round(p_a / tot * 100)
        pd = 100 - ph - pa
        egd = round(lam_h - lam_a, 2)
        return {
            "engine": "POISSON", "egd": egd, "low": round(egd - 2.1, 2), "high": round(egd + 2.1, 2),
            "p_h": ph, "p_d": pd, "p_a": pa, "xg_h": round(lam_h, 2), "xg_a": round(lam_a, 2),
        }

    # 2) 退化到 Elo 模型
    if home_elo is not None and away_elo is not None:
        diff = (home_elo + 65.0) - away_elo
        exp_s = 1.0 / (1.0 + 10.0 ** (-diff / 400.0))
        p_draw = 0.28 * math.exp(-((diff / 350.0) ** 2))
        p_h, p_a = max(0.03, exp_s - 0.5 * p_draw), max(0.03, (1.0 - exp_s) - 0.5 * p_draw)
        tot = p_h + p_draw + p_a
        ph, pd, pa = round(p_h / tot * 100), round(p_draw / tot * 100), round(p_a / tot * 100)
        pd = 100 - ph - pa
        egd = round(diff / 230.0, 2)
        return {
            "engine": "ELO", "egd": egd, "low": round(egd - 2.15, 2), "high": round(egd + 2.15, 2),
            "p_h": ph, "p_d": pd, "p_a": pa, "xg_h": None, "xg_a": None,
        }

    return {"engine": "NONE", "egd": None, "low": None, "high": None, "p_h": None, "p_d": None, "p_a": None, "xg_h": None, "xg_a": None}


# ================= 4. 气象与 ESPN 赛程详情 =================
def fetch_stadium_weather(city: str, kickoff_utc: datetime) -> dict | None:
    if not city:
        return None
    if city not in GEO_CACHE:
        try:
            r = requests.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": city, "count": 1, "language": "en", "format": "json"}, timeout=6)
            res = r.json().get("results") if r.status_code == 200 else None
            GEO_CACHE[city] = (res[0]["latitude"], res[0]["longitude"]) if res else None
        except Exception:
            GEO_CACHE[city] = None
    coords = GEO_CACHE.get(city)
    if not coords:
        return None
    d_str, target_h = kickoff_utc.strftime("%Y-%m-%d"), kickoff_utc.strftime("%Y-%m-%dT%H:00")
    try:
        r = requests.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": coords[0], "longitude": coords[1],
            "hourly": "temperature_2m,precipitation_probability,wind_speed_10m",
            "wind_speed_unit": "ms", "timezone": "UTC", "start_date": d_str, "end_date": d_str,
        }, timeout=6)
        if r.status_code == 200:
            h = r.json().get("hourly") or {}
            times = h.get("time") or []
            if target_h in times:
                i = times.index(target_h)
                return {"temp": h["temperature_2m"][i], "rain": h["precipitation_probability"][i], "wind": h["wind_speed_10m"][i]}
    except Exception:
        pass
    return None


def fetch_espn_details(slug: str, event_id: str, kickoff_utc: datetime) -> dict:
    res = {"home_rest": None, "away_rest": None, "home_inj": [], "away_inj": []}
    try:
        r = requests.get(f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/summary", params={"event": event_id}, headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return res
        data = r.json()
        comps = ((data.get("header") or {}).get("competitions") or [{}])[0].get("competitors") or []
        side_map = {str((c.get("team") or {}).get("id")): c.get("homeAway") for c in comps}
        for grp in data.get("form") or []:
            side = side_map.get(str((grp.get("team") or {}).get("id")))
            if not side:
                continue
            past = [dt for ev in (grp.get("events") or []) if (dt := parse_iso_utc(ev.get("gameDate", ""))) and dt < kickoff_utc - timedelta(hours=6)]
            if past:
                res[f"{side}_rest"] = round((kickoff_utc - max(past)).total_seconds() / 86400.0, 1)
        for ig in data.get("injuries") or []:
            side = side_map.get(str((ig.get("team") or {}).get("id")))
            if not side:
                continue
            res[f"{side}_inj"] = [
                f"{(x.get('athlete') or {}).get('displayName', '')} [{x.get('status', '')}]".strip()
                for x in (ig.get("injuries") or []) if (x.get("athlete") or {}).get("displayName")
            ]
    except Exception:
        pass
    return res


def collect_matches(days_ahead: int = 4) -> list[dict]:
    jc_list = fetch_jc_schedule()
    elo_map = fetch_clubelo_map()
    now_utc = datetime.now(timezone.utc)
    date_list = [(now_utc + timedelta(days=i)).strftime("%Y%m%d") for i in range(days_ahead + 1)]

    matches, seen_ids = [], set()
    for slug, lg_cn in LEAGUES:
        standings = fetch_espn_standings(slug)
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard"
        events = []
        for d_str in date_list:
            try:
                r = requests.get(url, params={"dates": d_str}, headers=HEADERS, timeout=10)
                if r.status_code == 200:
                    events.extend(r.json().get("events") or [])
            except Exception:
                pass

        for ev in events:
            ev_id = str(ev.get("id") or "")
            if not ev_id or ev_id in seen_ids:
                continue
            seen_ids.add(ev_id)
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
            hc = next((c for c in competitors if c.get("homeAway") == "home"), None)
            ac = next((c for c in competitors if c.get("homeAway") == "away"), None)
            if not hc or not ac:
                continue

            ht, at = hc.get("team") or {}, ac.get("team") or {}
            h_en, a_en = ht.get("displayName", ""), at.get("displayName", "")
            h_id, a_id = str(ht.get("id") or ""), str(at.get("id") or "")
            h_form, a_form = hc.get("form", ""), ac.get("form", "")
            city = ((comp.get("venue") or {}).get("address") or {}).get("city", "")

            jc_info = match_jc_info(h_en, a_en, jc_list)
            h_st, a_st = standings.get(h_id), standings.get(a_id)
            h_elo, a_elo = lookup_elo(h_en, elo_map), lookup_elo(a_en, elo_map)
            model = calc_fundamental_model(h_elo, a_elo, h_st, a_st)

            # 仅对竞彩场次或前 40 场拉取深度伤停和天气（防止 120 场跑太慢超时）
            if jc_info or len(matches) < 40:
                details = fetch_espn_details(slug, ev_id, ko_utc)
                weather = fetch_stadium_weather(city, ko_utc)
            else:
                details = {"home_rest": None, "away_rest": None, "home_inj": [], "away_inj": []}
                weather = None

            notes = []
            if h_st and a_st:
                notes.append(f"积分榜主第{h_st['rank']}({h_st['pts']}分) vs 客第{a_st['rank']}({a_st['pts']}分)，场均进球 {h_st['avg_gf']} vs {a_st['avg_gf']}。")
            if model["xg_h"] is not None:
                notes.append(f"泊松基本面预期进球：主 {model['xg_h']} : 客 {model['xg_a']}。")
            if details["home_rest"] and details["away_rest"] and abs(details["home_rest"] - details["away_rest"]) >= 2.0:
                adv = "主队" if details["home_rest"] > details["away_rest"] else "客队"
                notes.append(f"{adv}多休 {abs(details['home_rest'] - details['away_rest']):.1f} 天，体能占优。")
            if weather and weather["wind"] >= 7.0:
                notes.append(f"开赛风速 {weather['wind']} m/s，高空球受扰。")

            matches.append({
                "id": ev_id, "league": lg_cn,
                "jc_day": jc_info["jc_day"] if jc_info else "none",
                "jc_num": jc_info["match_num"] if jc_info else "",
                "home": jc_info["home_cn"] if jc_info else h_en,
                "away": jc_info["away_cn"] if jc_info else a_en,
                "home_en": h_en, "away_en": a_en,
                "kickoff_bj": ko_utc.astimezone(BJ_TZ).strftime("%m-%d %H:%M"),
                "kickoff_ts": ko_utc.timestamp(),
                "city": city or "未知",
                "h_st": h_st, "a_st": a_st,
                "h_form": h_form, "a_form": a_form,
                "h_elo": h_elo, "a_elo": a_elo,
                "model": model, "details": details, "weather": weather,
                "note": " ".join(notes) or "暂无该赛事积分榜与深度伤停数据。",
            })

    matches.sort(key=lambda x: (0 if x["jc_day"] == "today" else (1 if x["jc_day"] == "tomorrow" else 2), x["kickoff_ts"]))
    print(f"[完成] 共采集 {len(matches)} 场（今日竞彩 {sum(x['jc_day']=='today' for x in matches)} / 明日竞彩 {sum(x['jc_day']=='tomorrow' for x in matches)}）")
    return matches


# ================= 5. 生成带左侧菜单的 Arcade CRT 终端 =================
def render_arcade_html(matches: list[dict], out_path: str = "index.html"):
    now_str = datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M")
    data_json = json.dumps(matches, ensure_ascii=False)

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>基本面终端 · ARCADE V2</title>
<style>
  :root {{ --bg:#05070a; --panel:#0b0f17; --side:#080b12; --green:#22c55e; --purple:#c026d3; --text:#e2e8f0; --muted:#64748b; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--text); font-family:"SFMono-Regular",Consolas,Menlo,monospace; display:flex; min-height:100vh; }}
  /* 左侧导航栏 */
  .sidebar {{ width:220px; background:var(--side); border-right:1px solid #3b0764; padding:14px 10px; position:fixed; top:0; bottom:0; left:0; overflow-y:auto; z-index:50; transition:transform .25s ease; }}
  .side-title {{ font-size:14px; font-weight:800; color:#e879f9; letter-spacing:1px; margin-bottom:12px; padding-bottom:8px; border-bottom:1px dashed #3b0764; }}
  .nav-sec {{ font-size:11px; color:#64748b; margin:12px 0 6px 6px; text-transform:uppercase; }}
  .nav-btn {{ width:100%; display:flex; justify-content:space-between; align-items:center; background:transparent; border:1px solid transparent; color:#cbd5e1; padding:8px 10px; border-radius:5px; cursor:pointer; font-family:inherit; font-size:12.5px; margin-bottom:4px; text-align:left; }}
  .nav-btn:hover {{ background:#111827; }}
  .nav-btn.active {{ background:rgba(192,38,211,.18); border-color:#d946ef; color:#f5d0fe; font-weight:700; }}
  .cnt {{ background:#1e293b; color:#94a3b8; font-size:11px; padding:1px 6px; border-radius:10px; }}
  .nav-btn.active .cnt {{ background:#a21caf; color:#fff; }}
  .overlay {{ display:none; position:fixed; inset:0; background:rgba(0,0,0,.65); z-index:40; }}
  /* 主内容区 */
  .main {{ flex:1; margin-left:220px; padding:14px; max-width:760px; }}
  .mobile-bar {{ display:none; position:sticky; top:0; z-index:30; background:#090d14; border-bottom:1px solid #581c87; padding:8px 10px; margin:-14px -14px 12px -14px; align-items:center; gap:8px; }}
  .menu-btn {{ background:#1e1b4b; border:1px solid #a855f7; color:#f0abfc; padding:5px 10px; border-radius:4px; font-size:12px; font-weight:700; cursor:pointer; }}
  .quick-tabs {{ display:flex; gap:6px; overflow-x:auto; flex:1; }}
  .q-tab {{ white-space:nowrap; background:#0f172a; border:1px solid #1e293b; color:#94a3b8; padding:5px 9px; border-radius:4px; font-size:11.5px; cursor:pointer; }}
  .q-tab.active {{ background:#581c87; border-color:#d946ef; color:#fff; font-weight:700; }}
  @media (max-width: 768px) {{
    .sidebar {{ transform:translateX(-100%); }}
    .sidebar.open {{ transform:translateX(0); }}
    .overlay.show {{ display:block; }}
    .main {{ margin-left:0; max-width:100%; }}
    .mobile-bar {{ display:flex; }}
  }}
  /* 卡片样式 */
  .hdr {{ border:1px solid var(--purple); box-shadow:0 0 12px rgba(192,38,211,.22); background:#0d0914; padding:10px 12px; margin-bottom:14px; border-radius:6px; }}
  .hdr-title {{ font-size:15px; font-weight:700; color:#e879f9; }}
  .hdr-sub {{ font-size:11px; color:#94a3b8; margin-top:4px; }}
  .card {{ border:1px solid #86198f; box-shadow:0 0 12px rgba(162,28,175,.15); background:var(--panel); border-radius:6px; padding:12px; margin-bottom:14px; }}
  .card-top {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:8px; gap:6px; }}
  .time-tag {{ color:#facc15; font-size:12px; font-weight:700; }}
  .jc-badge {{ background:#dc2626; color:#fff; font-size:11px; font-weight:700; padding:1px 6px; border-radius:3px; margin-right:6px; }}
  .signal-pill {{ background:rgba(192,38,211,.18); border:1px solid #d946ef; color:#f0abfc; font-size:11px; padding:1px 7px; border-radius:3px; }}
  .teams {{ display:flex; justify-content:space-between; align-items:center; font-size:15px; font-weight:700; margin-bottom:8px; gap:6px; }}
  .t-col {{ flex:1; }} .t-col.right {{ text-align:right; }}
  .t-sub {{ font-size:11px; color:#94a3b8; font-weight:400; margin-top:2px; }}
  .vs {{ color:var(--green); font-size:12px; }}
  .form-row {{ display:flex; justify-content:space-between; margin-bottom:10px; font-size:11px; }}
  .f-w {{ background:#15803d; color:#fff; padding:1px 4px; border-radius:2px; margin-right:2px; }}
  .f-d {{ background:#b45309; color:#fff; padding:1px 4px; border-radius:2px; margin-right:2px; }}
  .f-l {{ background:#b91c1c; color:#fff; padding:1px 4px; border-radius:2px; margin-right:2px; }}
  .egd-row {{ display:flex; align-items:baseline; gap:10px; margin-bottom:6px; }}
  .egd-val {{ font-size:26px; font-weight:800; }}
  .egd-lbl {{ font-size:11.5px; color:#4ade80; }}
  .bar-wrap {{ height:7px; background:#0f291e; border:1px solid #166534; border-radius:2px; overflow:hidden; margin-bottom:8px; }}
  .bar-fill {{ height:100%; background:linear-gradient(90deg,#15803d,#4ade80); }}
  .prob-grid {{ display:grid; grid-template-columns:repeat(3,1fr); gap:6px; margin-bottom:8px; }}
  .prob-box {{ border:1px solid #1e293b; background:#070b11; padding:6px 4px; text-align:center; border-radius:4px; }}
  .p-lbl {{ font-size:10px; color:#4ade80; }} .p-val {{ font-size:15px; font-weight:700; color:#86efac; }}
  .meta-grid {{ display:grid; grid-template-columns:repeat(2,1fr); gap:6px; margin-bottom:8px; font-size:11.5px; }}
  .meta-box {{ border:1px solid #1e293b; background:#070b11; padding:5px 8px; border-radius:4px; color:#cbd5e1; }}
  .g {{ color:#4ade80; font-weight:700; }} .y {{ color:#facc15; font-weight:700; }}
  .note {{ font-size:12px; color:#86efac; line-height:1.55; padding-top:6px; border-top:1px dashed #1e293b; }}
  .drawer {{ margin-top:6px; border-top:1px solid #1e293b; padding-top:6px; font-size:11.5px; color:#38bdf8; }}
  .drawer summary {{ cursor:pointer; font-weight:700; }}
  .drawer-body {{ margin-top:6px; color:#cbd5e1; line-height:1.55; background:#070b11; padding:7px; border-radius:4px; }}
</style>
</head>
<body>
  <div class="overlay" id="overlay" onclick="toggleMenu()"></div>
  <aside class="sidebar" id="sidebar">
    <div class="side-title">● ARCADE 筛选终端</div>
    <div class="nav-sec">竞彩专属</div>
    <div id="nav-jc"></div>
    <div class="nav-sec">按联赛查看</div>
    <div id="nav-lg"></div>
  </aside>

  <main class="main">
    <div class="mobile-bar">
      <button class="menu-btn" onclick="toggleMenu()">☰ 菜单</button>
      <div class="quick-tabs" id="quick-tabs"></div>
    </div>
    <div class="hdr">
      <div class="hdr-title" id="view-title">● 基本面终端 · ARCADE V2</div>
      <div class="hdr-sub">泊松 × 积分榜 × 近5场 × 伤停 × 气象 | 更新：{now_str} | 总库 {len(matches)} 场</div>
    </div>
    <div id="cards"></div>
  </main>

<script>
const MATCHES = {data_json};
let curFilter = MATCHES.some(m => m.jc_day === 'today') ? 'jc_today' : 'all';

function toggleMenu() {{
  document.getElementById('sidebar').classList.toggle('open');
  document.getElementById('overlay').classList.toggle('show');
}}

function fmtForm(str) {{
  if (!str) return '<span style="color:#475569;">暂无近5场</span>';
  return str.slice(-5).split('').map(c => {{
    if (c === 'W') return '<span class="f-w">胜</span>';
    if (c === 'D') return '<span class="f-d">平</span>';
    if (c === 'L') return '<span class="f-l">负</span>';
    return '';
  }}).join('');
}}

function renderNav() {{
  const cToday = MATCHES.filter(m => m.jc_day === 'today').length;
  const cTom = MATCHES.filter(m => m.jc_day === 'tomorrow').length;
  const jcItems = [
    ['jc_today', '🔥 今日竞彩', cToday],
    ['jc_tomorrow', '📅 明日竞彩', cTom],
    ['all', '🌐 全部赛事', MATCHES.length],
  ];
  document.getElementById('nav-jc').innerHTML = jcItems.map(([k, lbl, c]) =>
    `<button class="nav-btn ${{curFilter===k?'active':''}}" onclick="setFilter('${{k}}', true)"><span>${{lbl}}</span><span class="cnt">${{c}}</span></button>`
  ).join('');

  document.getElementById('quick-tabs').innerHTML = jcItems.map(([k, lbl, c]) =>
    `<button class="q-tab ${{curFilter===k?'active':''}}" onclick="setFilter('${{k}}', false)">${{lbl}} (${{c}})</button>`
  ).join('');

  const lgMap = {{}};
  MATCHES.forEach(m => {{ lgMap[m.league] = (lgMap[m.league] || 0) + 1; }});
  document.getElementById('nav-lg').innerHTML = Object.entries(lgMap).map(([lg, c]) =>
    `<button class="nav-btn ${{curFilter==='lg:'+lg?'active':''}}" onclick="setFilter('lg:${{lg}}', true)"><span>⚽ ${{lg}}</span><span class="cnt">${{c}}</span></button>`
  ).join('');
}}

function setFilter(f, closeMenu) {{
  curFilter = f;
  if (closeMenu && window.innerWidth <= 768) toggleMenu();
  renderNav();
  renderCards();
}}

function renderCards() {{
  let list = MATCHES;
  let title = '全部赛事';
  if (curFilter === 'jc_today') {{ list = MATCHES.filter(m => m.jc_day === 'today'); title = '🔥 今日竞彩基本面'; }}
  else if (curFilter === 'jc_tomorrow') {{ list = MATCHES.filter(m => m.jc_day === 'tomorrow'); title = '📅 明日竞彩基本面'; }}
  else if (curFilter.startsWith('lg:')) {{ const lg = curFilter.slice(3); list = MATCHES.filter(m => m.league === lg); title = '⚽ ' + lg + ' 基本面'; }}
  document.getElementById('view-title').innerText = `● ${{title}}（${{list.length}} 场）`;

  if (!list.length) {{
    document.getElementById('cards').innerHTML = '<div class="card" style="text-align:center;color:#64748b;">当前分类暂无匹配场次</div>';
    return;
  }}
  document.getElementById('cards').innerHTML = list.map(m => {{
    const md = m.model, dt = m.details, wt = m.weather, hs = m.h_st, as = m.a_st;
    const egdStr = md.egd !== null ? (md.egd >= 0 ? '+' : '') + md.egd.toFixed(2) : 'N/A';
    const egdColor = (md.egd || 0) >= 0 ? '#facc15' : '#f472b6';
    const barPct = md.egd === null ? 50 : Math.max(8, Math.min(92, Math.round(50 + md.egd * 20)));
    const jcBadge = m.jc_num ? `<span class="jc-badge">${{m.jc_num}}</span>` : '';
    const hRank = hs ? `第${{hs.rank}} · ${{hs.pts}}分 (${{hs.w}}胜${{hs.d}}平${{hs.l}}负)` : '暂无排名';
    const aRank = as ? `第${{as.rank}} · ${{as.pts}}分 (${{as.w}}胜${{as.d}}平${{as.l}}负)` : '暂无排名';
    const avgG = (hs && as) ? `<span class="g">${{hs.avg_gf}}</span>/<span class="y">${{hs.avg_ga}}</span> vs <span class="g">${{as.avg_gf}}</span>/<span class="y">${{as.avg_ga}}</span>` : '-';
    const rest = (dt.home_rest || dt.away_rest) ? `<span class="g">${{dt.home_rest||'-'}}d</span> / <span class="g">${{dt.away_rest||'-'}}d</span>` : '-';
    const wind = wt ? `<span class="g">${{wt.wind}} m/s</span> (${{wt.temp}}°C)` : '-';
    const hInj = dt.home_inj.length ? dt.home_inj.join('、') : '暂无记录';
    const aInj = dt.away_inj.length ? dt.away_inj.join('、') : '暂无记录';

    return `<div class="card">
      <div class="card-top">
        <div>${{jcBadge}}<span class="time-tag">${{m.kickoff_bj}}</span></div>
        <span class="signal-pill">${{md.engine}} · ${{m.league}}</span>
      </div>
      <div class="teams">
        <div class="t-col">${{m.home}}<div class="t-sub">${{hRank}}</div></div>
        <span class="vs">VS</span>
        <div class="t-col right">${{m.away}}<div class="t-sub">${{aRank}}</div></div>
      </div>
      <div class="form-row">
        <div>主近5: ${{fmtForm(m.h_form)}}</div>
        <div>客近5: ${{fmtForm(m.a_form)}}</div>
      </div>
      <div class="egd-row">
        <span class="egd-val" style="color:${{egdColor}};">${{egdStr}}</span>
        <span class="egd-lbl">E[GD] 预期净胜球 ${{md.xg_h!==null ? `(xG ${{md.xg_h}} : ${{md.xg_a}})` : ''}}</span>
      </div>
      <div class="bar-wrap"><div class="bar-fill" style="width:${{barPct}}%;"></div></div>
      <div class="prob-grid">
        <div class="prob-box"><div class="p-lbl">HOME 主胜</div><div class="p-val">${{md.p_h??'-'}}%</div></div>
        <div class="prob-box"><div class="p-lbl">DRAW 平局</div><div class="p-val">${{md.p_d??'-'}}%</div></div>
        <div class="prob-box"><div class="p-lbl">AWAY 客胜</div><div class="p-val">${{md.p_a??'-'}}%</div></div>
      </div>
      <div class="meta-grid">
        <div class="meta-box">场均进/失 ${{avgG}}</div>
        <div class="meta-box">休整 ${{rest}}</div>
        <div class="meta-box">伤停 <span class="y">${{dt.home_inj.length}}</span> / <span class="y">${{dt.away_inj.length}}</span></div>
        <div class="meta-box">气象 ${{wind}}</div>
      </div>
      <div class="note">${{m.note}}</div>
      <details class="drawer">
        <summary>▸ 展开伤停明细（${{m.city}}）</summary>
        <div class="drawer-body">
          <div><strong>[主队]</strong> ${{hInj}}</div>
          <div style="margin-top:4px;"><strong>[客队]</strong> ${{aInj}}</div>
        </div>
      </details>
    </div>`;
  }}).join('');
}}

renderNav();
renderCards();
</script>
</body>
</html>"""
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"[输出] 终端页面已生成: {out_path}")


if __name__ == "__main__":
    data = collect_matches(days_ahead=4)
    render_arcade_html(data, "index.html")
