import datetime as dt, json, re, html, os, time
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlencode, urlparse, parse_qs
from urllib.request import Request, urlopen
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET
from pathlib import Path
from threading import Lock
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import unquote
ROOT=Path(__file__).resolve().parent
KST=dt.timezone(dt.timedelta(hours=9)); cache={}; lock=Lock()
def news(day,limit,category=""):
    key=(day,limit,category)
    with lock:
        if key in cache and time.time()-cache[key][0]<(3600 if cache[key][1]["items"] else 120):return cache[key][1]
    start=dt.date.fromisoformat(day); end=start+dt.timedelta(days=1)
    params={'hl':'ko','gl':'KR','ceid':'KR:ko'}
    query_terms={"경제":["경제 OR 금융 OR 산업 OR 수출","물가 OR 고용 OR 금리 OR 기업"],"시사·사회":["사회 OR 정치 OR 교육 OR 정책","교통 OR 복지 OR 노동 OR 보건 OR 지역","학교 OR 공공 OR 환경 OR 생활"]}.get(category,["대한민국"])
    date_query=f' after:{start-dt.timedelta(days=1)} before:{end+dt.timedelta(days=1)}'
    urls=['https://news.google.com/rss/search?'+urlencode({**params,'q':q+date_query}) for q in query_terms]
    if category in ('경제','시사·사회'):
        topic='BUSINESS' if category=='경제' else 'NATION'
        urls.append('https://news.google.com/rss/headlines/section/topic/'+topic+'?'+urlencode(params))
        if category=='시사·사회':
            urls.extend('https://news.google.com/rss/search?'+urlencode({**params,'q':term+date_query}) for term in ['복지','교통','사회 뉴스','교육'])
        # Public RSS listing as additional source. Show only headline, attribution and link.
        urls.append('https://www.mbn.co.kr/rss/'+('economy/' if category=='경제' else 'society/'))
    items=[]; seen=set(); failures=0; fetched=0
    def fetch_feed(url):
        with urlopen(Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=5) as r:
            return ET.fromstring(r.read(3000000))
    with ThreadPoolExecutor(max_workers=6) as executor:
        futures=[executor.submit(fetch_feed,url) for url in urls]
        for url,future in zip(urls,futures):
            try: root=future.result();fetched+=1
            except Exception as exc:
                failures+=1;print('RSS fetch failed:',type(exc).__name__,flush=True);continue
            for item in root.findall('./channel/item'):
                try:
                    date=parsedate_to_datetime(item.findtext('pubDate'))
                    if date.tzinfo is None:date=date.replace(tzinfo=KST)
                    if date.astimezone(KST).date()!=start:continue
                except (ValueError,TypeError,AttributeError):continue
                title=item.findtext('title','').strip();source=item.findtext('source') or ('MBN' if 'mbn.co.kr' in url else '언론사 미상');title=title.removesuffix(' - '+source)
                link=item.findtext('link','')
                if not title or title in seen or not link.startswith(('https://','http://')):continue
                seen.add(title)
                items.append({'title':title,'source':source,'date':day,'url':link,'category':category,'image':''})
                if len(items)>=limit:break
            if len(items)>=limit:break
    if not fetched:raise OSError('All RSS sources unavailable')
    result={'items':items,'method':'Google News RSS; alternate queries and topic fallback; exact KST publication date; search ordering, not measured popularity','failed_sources':failures}
    with lock:cache[key]=(time.time(),result)
    return result

REGIONS=json.loads((ROOT/'regions.json').read_text(encoding='utf-8'))
PROVINCES={'서울':'서울특별시','부산':'부산광역시','대구':'대구광역시','인천':'인천광역시','광주':'광주광역시','대전':'대전광역시','울산':'울산광역시','세종':'세종특별자치시','경기':'경기도','강원':'강원특별자치도','충북':'충청북도','충남':'충청남도','전북':'전북특별자치도','전남':'전라남도','경북':'경상북도','경남':'경상남도','제주':'제주특별자치도'}
POINTS={tuple(k.split('/',1)):tuple(v) for k,v in json.loads((ROOT/'coordinates.json').read_text(encoding='utf-8')).items()}
coord_lock=Lock(); coord_loaded=False; coord_attempt=0; weather_cache={}
def getjson(url,timeout=10,maxbytes=20000000):
    with urlopen(Request(url,headers={'User-Agent':'PassingYou/10 (school website prototype)'}),timeout=timeout) as r:return json.loads(r.read(maxbytes))
def load_coords():
    global coord_loaded,coord_attempt
    if coord_loaded or time.time()-coord_attempt<60:return
    coord_attempt=time.time()
    path=ROOT/'region-coordinates-cache.json'
    data=json.loads(path.read_text(encoding='utf-8')) if path.exists() else getjson('https://raw.githubusercontent.com/swuhalee/korea-regions-with-coords/main/korea-regions-with-coords.json',10)
    def points(node):
        if isinstance(node.get('lat'),(int,float)) and isinstance(node.get('lng'),(int,float)):return [(node['lat'],node['lng'])]
        return [p for child in node.get('children',[]) for p in points(child)]
    for province in data.get('sido',[]):
        alias=next((k for k,v in PROVINCES.items() if province.get('name')==v or province.get('name','').startswith(k)),None)
        if not alias:continue
        for city in REGIONS[alias]:
            nodes=[n for n in province.get('children',[]) if n.get('name')==city or n.get('name','').startswith(city+' ')]
            if alias=='세종' and city=='세종시' and not nodes:nodes=[province]
            pts=[p for n in nodes for p in points(n)]
            if pts:POINTS.setdefault((alias,city),(sum(x[0] for x in pts)/len(pts),sum(x[1] for x in pts)/len(pts)))
    coord_loaded=True
    if not path.exists():path.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
def resolve_point(province,city):
    key=(province,city)
    with coord_lock:
        if key in POINTS:return POINTS[key]
        try:load_coords()
        except Exception as exc:print('Coordinate dataset unavailable:',type(exc).__name__,flush=True)
        if key in POINTS:return POINTS[key]
        for name in (city,city[:-1] if city.endswith(('시','군','구')) else city):
            try:
                j=getjson('https://geocoding-api.open-meteo.com/v1/search?'+urlencode({'name':name,'count':100,'language':'ko','countryCode':'KR'}),7)
                for a in j.get('results',[]):
                    if a.get('name') not in (city,name):continue
                    admin=a.get('admin1','')
                    if admin.startswith(province) or admin==PROVINCES[province] or admin.startswith({'충남':'충청남','충북':'충청북','경남':'경상남','경북':'경상북','전남':'전라남','전북':'전라북'}.get(province,province)):
                        POINTS[key]=(a['latitude'],a['longitude']);return POINTS[key]
            except Exception:continue
        raise OSError('Region coordinates unavailable')
def forecast(province,city):
    if city not in REGIONS.get(province,[]):raise ValueError('Unknown region')
    key=(province,city)
    old=weather_cache.get(key)
    if old and time.time()-old[0]<300:return old[1]
    lat,lon=resolve_point(province,city)
    data=getjson('https://api.open-meteo.com/v1/forecast?'+urlencode({'latitude':lat,'longitude':lon,'current':'temperature_2m,weather_code,is_day','daily':'temperature_2m_max,temperature_2m_min,precipitation_probability_max','timezone':'Asia/Seoul','forecast_days':1}),10)
    if not data.get('current') or not data.get('daily'):raise OSError('Missing weather data')
    weather_cache[key]=(time.time(),data);return data

def historical_weather(province,city,day,hour):
    if city not in REGIONS.get(province,[]):raise ValueError('Unknown region')
    d=dt.date.fromisoformat(day)
    if d<dt.date(2020,1,1) or d>=dt.datetime.now(KST).date() or not 0<=hour<=23:raise ValueError('Invalid historical date/hour')
    key=('archive',province,city,day,hour)
    old=weather_cache.get(key)
    if old and time.time()-old[0]<86400:return old[1]
    lat,lon=resolve_point(province,city)
    params={'latitude':lat,'longitude':lon,'start_date':day,'end_date':day,'hourly':'temperature_2m,weather_code,is_day','daily':'temperature_2m_max,temperature_2m_min','timezone':'Asia/Seoul'}
    data=getjson('https://archive-api.open-meteo.com/v1/archive?'+urlencode(params),12)
    h=data['hourly'];i=h['time'].index(f'{day}T{hour:02d}:00')
    current={k:h[k][i] for k in ('temperature_2m','weather_code','is_day')}
    if any(x is None for x in current.values()):raise OSError('Historical weather unavailable')
    result={'current':current,'daily':data['daily'],'historical':True}
    weather_cache[key]=(time.time(),result);return result

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*a,**kw):super().__init__(*a,directory=str(ROOT),**kw)
    def do_GET(self):
        u=urlparse(self.path)
        if u.path=='/api/weather':
            try:
                q=parse_qs(u.query);result=historical_weather(q['province'][0],q['city'][0],q['date'][0],int(q.get('hour',['12'])[0])) if 'date' in q else forecast(q['province'][0],q['city'][0]);status=200
            except (KeyError,ValueError):result={'error':'Invalid region'};status=400
            except Exception as exc:print('Weather failed:',type(exc).__name__,flush=True);result={'error':'Weather unavailable'};status=502
            b=json.dumps(result,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b);return
        if u.path!='/api/news':
            path=unquote(u.path)
            if path in ('/','/index.html','/greetings.js','/music.js','/retro.js','/health') or (path.startswith('/assets/') and '..' not in path and Path(path).suffix.lower() in ('.jpg','.png','.webp','.svg')):
                if path=='/health':
                    self.send_response(200);self.end_headers();self.wfile.write(b'OK');return
                return super().do_GET()
            self.send_error(404);return
        try:
            q=parse_qs(u.query); day=q['date'][0]; dt.date.fromisoformat(day); limit=min(5,max(1,int(q.get('limit',['3'])[0]))); category=q.get('category',[''])[0]; result=news(day,limit,category); status=200
        except (ValueError,KeyError):result={'error':'Invalid request'};status=400
        except Exception:result={'error':'News source unavailable'};status=502
        b=json.dumps(result,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
if __name__=='__main__':
    port=int(os.environ.get('PORT','8000'));host=os.environ.get('HOST','127.0.0.1');print(f'http://{host}:{port}',flush=True);ThreadingHTTPServer((host,port),Handler).serve_forever()
