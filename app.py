"""AirSense Pro server (Python 3.9+; standard library only). Local or Railway."""
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlsplit, parse_qs, urlencode
from urllib.request import urlopen, Request
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from concurrent.futures import ThreadPoolExecutor
import argparse, json, math, os, time, webbrowser, threading
from collections import deque, OrderedDict

ROOT = Path(__file__).resolve().parent
HOSTED = 'PORT' in os.environ                      # Railway etc. set PORT
HOST = os.environ.get('HOST', '0.0.0.0' if HOSTED else '127.0.0.1')
PORT = int(os.environ.get('PORT', 8501))
RATE_LIMIT = int(os.environ.get('RATE_LIMIT_PER_MIN', 60))   # /api requests per IP per minute
TTL = {'air': 600, 'weather': 600, 'search': 3600, 'reverse': 3600}
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://unpkg.com; "
       "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://unpkg.com; "
       "connect-src 'self' https://unpkg.com; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
ENDPOINTS = {'air': 'https://air-quality-api.open-meteo.com/v1/air-quality',
             'weather': 'https://api.open-meteo.com/v1/forecast',
             'reverse': 'https://photon.komoot.io/reverse',
             'search': 'https://geocoding-api.open-meteo.com/v1/search',
             'photon': 'https://photon.komoot.io/api/'}
AIR = 'us_aqi,european_aqi,pm2_5,pm10,carbon_monoxide,nitrogen_dioxide,sulphur_dioxide,ozone'
WEATHER = 'temperature_2m,relative_humidity_2m,apparent_temperature,wind_speed_10m,wind_direction_10m,pressure_msl,cloud_cover,precipitation'
DAILY = 'temperature_2m_min,temperature_2m_max,precipitation_sum,relative_humidity_2m_mean,wind_speed_10m_max'

def number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

def aggregate(data):
    stamp = data.get('current', {}).get('time')
    try:
        today = date.fromisoformat(stamp[:10])
    except (TypeError, ValueError):
        offset = data.get('utc_offset_seconds', 0)
        today = (datetime.now(timezone.utc) + timedelta(seconds=offset)).date()
    h = data.get('hourly', {}); groups = {}
    for t, v in zip(h.get('time', []), h.get('us_aqi', [])):
        if isinstance(t, str) and number(v): groups.setdefault(t[:10], {})[t] = v
    rows = []
    for i in range(15, 0, -1):
        day = (today - timedelta(days=i)).isoformat(); values = list(groups.get(day, {}).values())
        rows.append(dict(date=day, average=round(mean(values), 1) if values else None,
                         peak=max(values) if values else None, hours=len(values)))
    return rows

def upstream(kind, params):
    req = Request(ENDPOINTS[kind]+'?'+urlencode(params, doseq=True),
                  headers={'User-Agent':'AirSensePro/3.0 (local educational dashboard)', 'Accept':'application/json'})
    with urlopen(req, timeout=12) as res:
        data = json.load(res)
    if not isinstance(data, dict) or data.get('error'):
        raise RuntimeError('Provider returned an error')
    return data

_cache = OrderedDict(); _cache_lock = threading.Lock()
_hits = {}; _hits_lock = threading.Lock()
_upstream_slots = threading.BoundedSemaphore(16)   # cap concurrent calls to providers

def cached(kind, key, fn):
    now = time.monotonic(); k = (kind, key)
    with _cache_lock:
        hit = _cache.get(k)
        if hit and hit[0] > now:
            _cache.move_to_end(k); return hit[1]
    with _upstream_slots:
        data = fn()
    with _cache_lock:
        _cache[k] = (now + TTL[kind], data); _cache.move_to_end(k)
        while len(_cache) > 2000: _cache.popitem(last=False)
    return data

def allowed(ip):
    now = time.monotonic()
    with _hits_lock:
        q = _hits.setdefault(ip, deque())
        while q and q[0] < now - 60: q.popleft()
        if len(q) >= RATE_LIMIT: return False
        q.append(now)
        if len(_hits) > 5000:                       # drop idle clients
            for k in [k for k, v in _hits.items() if not v or v[-1] < now - 60]: _hits.pop(k, None)
    return True

def coordinates(p, a, b):
    lat, lon = float(p[a]), float(p[b])
    if not (-90 <= lat <= 90 and -180 <= lon <= 180): raise ValueError('Coordinates outside valid range')
    return lat, lon

def photon_result(f, layer=None):
    p = f.get('properties', {}); c = f.get('geometry', {}).get('coordinates', [])
    if len(c) < 2 or not all(number(v) for v in c[:2]): return None
    kind = layer or p.get('type') or p.get('osm_value') or ''
    name = p.get('name') or p.get('city') or p.get('state') or p.get('country')
    if not name: return None
    if kind == 'country' or (p.get('country') and name.casefold() == p['country'].casefold()): code = 'PCLI'
    elif kind == 'state' or (p.get('state') and name.casefold() == p['state'].casefold() and kind not in ('city','town','village')): code = 'ADM1'
    elif kind == 'county': code = 'ADM2'
    elif kind in ('city','town','village','locality','district','hamlet','municipality'): code = 'PPL'
    else: return None
    return dict(name=name, latitude=c[1], longitude=c[0], feature_code=code,
                admin1=(name if code=='ADM1' else p.get('state')) if code!='PCLI' else None,
                country=name if code=='PCLI' else p.get('country'), country_code=p.get('countrycode'),
                source='Photon / OpenStreetMap', properties=p)

def search(query):
    # GeoNames and Photon complement each other. Dedicated layers make regional
    # and national results available even if a place-name search ranks cities first.
    calls = [('search', {'name':query,'count':15,'language':'en','format':'json'},None),
             ('photon', {'q':query,'limit':8,'lang':'en','layer':['city','locality','county']},None),
             ('photon', {'q':query,'limit':5,'lang':'en','layer':'state'},'state'),
             ('photon', {'q':query,'limit':5,'lang':'en','layer':'country'},'country')]
    rows=[]; errors=[]; successes=0
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures=[pool.submit(upstream,k,p) for k,p,_ in calls]
        for (kind,_,layer), future in zip(calls,futures):
            try:
                data=future.result(); successes+=1
                if kind=='search': rows.extend(dict(r,source='Open-Meteo / GeoNames') for r in data.get('results',[]))
                else: rows.extend(r for f in data.get('features',[]) if (r:=photon_result(f,layer)))
            except Exception: errors.append('GeoNames' if kind=='search' else 'Photon '+(layer or 'places'))
    if not successes: raise RuntimeError('All geocoding services are unavailable')
    q=query.casefold().strip()
    def rank(r):
        name=str(r.get('name','')).casefold(); code=r.get('feature_code') or ''
        return (name!=q, not name.startswith(q), 0 if code.startswith('PCL') else 1 if code=='ADM1' else 2)
    rows.sort(key=rank); unique=[]; seen=set()
    for r in rows:
        if not number(r.get('latitude')) or not number(r.get('longitude')): continue
        code=r.get('feature_code') or ''; kind='country' if code.startswith('PCL') else 'state' if code=='ADM1' else 'place'
        key=(str(r.get('name','')).casefold(),str(r.get('country_code') or r.get('country') or '').upper(),kind,str(r.get('admin1') or '').casefold() if kind=='place' else '')
        if key in seen: continue
        seen.add(key); unique.append(r)
    return {'results':unique[:25], 'warnings':errors}

class Handler(BaseHTTPRequestHandler):
    timeout = 15
    def client_ip(self):
        xff = self.headers.get('X-Forwarded-For','')
        return xff.split(',')[-1].strip() if xff else self.client_address[0]
    def respond(self, body, content_type, status=200, extra=None):
        self.send_response(status); self.send_header('Content-Type', content_type)
        self.send_header('Content-Length',str(len(body))); self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer')
        self.send_header('X-Frame-Options','DENY'); self.send_header('Content-Security-Policy',CSP)
        if extra:
            for k,v in extra.items(): self.send_header(k,v)
        self.end_headers()
        try: self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError): pass
    def send(self,obj,status=200,extra=None):
        self.respond(json.dumps(obj,allow_nan=False,ensure_ascii=False).encode(), 'application/json; charset=utf-8',status,extra)
    def do_GET(self):
        u=urlsplit(self.path)
        if u.path in ('/','/index.html'):
            self.respond((ROOT/'static/index.html').read_bytes(),'text/html; charset=utf-8'); return
        if u.path == '/health':
            self.send({'status':'ok'}); return
        kind=u.path.removeprefix('/api/')
        if not u.path.startswith('/api/') or kind not in ('air','weather','search','reverse'):
            self.send({'error':'Not found'},404); return
        if not allowed(self.client_ip()):
            self.send({'error':'Too many requests. Please wait a minute.'},429,{'Retry-After':'60'}); return
        p={k:v[0] for k,v in parse_qs(u.query).items()}
        try:
            if kind=='search':
                query=p.get('name',p.get('q','')).strip()
                if not 2<=len(query)<=200: raise ValueError('Search must contain 2–200 characters')
            else: lat,lon=coordinates(p,'lat' if kind=='reverse' else 'latitude','lon' if kind=='reverse' else 'longitude')
        except (ValueError,KeyError) as e:
            self.send({'error':str(e)},400); return
        try:
            if kind=='search': data=cached('search',query.casefold(),lambda:search(query))
            elif kind=='reverse':
                args={'lat':lat,'lon':lon,'limit':5,'lang':'en','radius':25}
                if p.get('layer') in ('state','city','country'): args['layer']=p['layer']
                data=cached('reverse',tuple(sorted(args.items())),lambda:upstream(kind,args))
            elif kind=='air':
                def load_air():
                    d=upstream(kind,dict(latitude=lat,longitude=lon,timezone='auto',current=AIR,hourly='us_aqi',past_days=15,forecast_days=2))
                    d['history']=aggregate(d); return d
                data=cached('air',(lat,lon),load_air)
            else:
                data=cached('weather',(lat,lon),lambda:upstream(kind,dict(latitude=lat,longitude=lon,timezone='auto',current=WEATHER,daily=DAILY,past_days=15,forecast_days=1,cell_selection='nearest')))
            self.send(data)
        except Exception as e:
            print(f'{kind}: {type(e).__name__}: {e}',flush=True)
            self.send({'error':f'{kind.capitalize()} provider unavailable. Check internet access or try again.'},502)

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--no-browser',action='store_true'); args=parser.parse_args()
    try: server=ThreadingHTTPServer((HOST,PORT),Handler)
    except OSError as e: raise SystemExit(f'Cannot start on port {PORT}: {e}. Stop any other server using this port.')
    print(f'AirSense Pro listening on {HOST}:{PORT} (Ctrl+C to stop)',flush=True)
    if not args.no_browser and not HOSTED:
        timer=threading.Timer(.5,lambda:webbrowser.open(f'http://127.0.0.1:{PORT}')); timer.daemon=True; timer.start()
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
if __name__=='__main__': main()
