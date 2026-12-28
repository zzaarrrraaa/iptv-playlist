import concurrent.futures as cf, json, re, gzip, os, shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urljoin,urlsplit
from datetime import datetime,timezone
os.chdir(Path(__file__).resolve().parent)
import io,ssl,urllib.request,subprocess,hashlib,threading,collections,random,sys,time
context=ssl.create_default_context()
def get(url,limit=16000000):
    if urlsplit(url).scheme not in ('http','https'): raise ValueError('unsupported protocol')
    with urllib.request.urlopen(url,timeout=90 if limit>16000000 else 9,context=context) as r:
        data=r.read(limit+1)
        if len(data)>limit: raise ValueError('oversize')
        if data.startswith(b'\x1f\x8b') and not url.endswith('.gz'):
            data=gzip.GzipFile(fileobj=io.BytesIO(data)).read(limit+1)
        return data
def load(k):
    return json.loads(get('https://iptv-org.github.io/api/'+k+'.json',60000000))
def sample(url,limit=196608):
    if urlsplit(url).scheme not in ('http','https'): raise ValueError('unsupported protocol')
    req=urllib.request.Request(url,headers={'Range':f'bytes=0-{limit-1}'})
    with urllib.request.urlopen(req,timeout=10,context=context) as stream:
        return stream.read(limit)
def check(u,depth=0):
    if depth>1: raise ValueError('вложенный или циклический мастер')
    m=get(u,1500000).decode('utf-8-sig').strip()
    if not m.startswith('#EXTM3U') or re.search('#EXT-X-(KEY|SESSION-KEY|ENDLIST)',m): raise ValueError('не открытый live HLS')
    variants=re.findall(r'#EXT-X-STREAM-INF:([^\n]+)\n([^\r\n]+)',m)
    if variants:
        errors=[]
        for a,b in sorted(variants,key=lambda v:int(re.search(r'RESOLUTION=\d+x(\d+)',v[0])[1]) if 'RESOLUTION=' in v[0] else 0,reverse=True)[:3]:
            try: return check(urljoin(u,b.strip()),depth+1)
            except Exception as e: errors.append(str(e))
        raise ValueError(' / '.join(errors))
    parts=[urljoin(u,x.strip()) for x in m.splitlines() if x.strip() and not x.startswith('#')]
    if len(set(parts))<2: raise ValueError('мало сегментов')
    init=re.search('#EXT-X-MAP:URI="([^"]+)',m)
    header=get(urljoin(u,init[1])) if init else b''
    heights=[]
    for part in parts[-2:]:
        data=get(part) if header else sample(part,524288)
        # Parse untrusted segments in a separate process, with no network access.
        p=subprocess.run(['ffprobe','-v','error','-protocol_whitelist','pipe','-threads','1',
                          '-probesize','500000','-analyzeduration','1200000',
                          '-show_entries','stream=codec_type,height','-of','json','pipe:0'],
                         input=header+data,capture_output=True,timeout=10)
        streams=json.loads(p.stdout).get('streams',[])
        if not any(z.get('codec_type')=='audio' for z in streams): raise ValueError('нет аудио')
        height=max((z.get('height',0) for z in streams),default=0)
        if not height: raise ValueError('нет видео')
        heights.append(height)
        if len(heights)==1: first=data[:16384]
        elif data[:16384]==first: raise ValueError('одинаковые сегменты')
    return min(heights),u
def probe(x):
    try:
        h,u=check(x['url'])
        if not h and x['channel'] not in ['RadioRossii.ru','VestiFM.ru','Mayak.ru']: raise ValueError('нет видео')
        x.update(height=h,play=u)
    except Exception as e: x['error']=str(e)
    print(x['channel'],x.get('height','skip'),flush=True)
    return x
EXTRA='tvspas.mediacdn.ru rt-doc.rttv.com rt-rtd.rttv.com rt-glb.rttv.com chanson-video.hostingradio.ru hls-shansontv.cdnvideo.ru hls.shansontv.cdnvideo.ru hls-tvsoyuz.cdnvideo.ru live-maidantv.cdnvideo.ru live-saha.cdnvideo.ru live-stranafm.cdnvideo.ru live.stranafm.cdnvideo.ru qazsporttv-stream.qazcdn.com'.split()
# Public FAST delivery networks, local television and government broadcast hosts.
networks=set('amagi.tv wurl.tv wurl.com cablecast.tv telvue.com frequency.stream stingray.com streamhoster.com live-tv.cloud tustreaming.cl dps.live mdstrm.com hostlagarto.com goliveafrica.media wns.live wowza.com bozztv.com streamlock.net'.split())
networks.update('3catdirectes.cat iptv-playoutcenter.de infomaniak.com mncdn.com msvdn.net ercdn.net getstreamhosting.com essastream.com ejeserver.com emisoras.tv jmvstream.com kwikmotion.com castr.net opencaster.com persiana.live gestec-video.com streamhispanatv.net 5centscdn.com itworkscdn.net artidijitalmedya.com'.split())
def public_cdn(c,h,u,base):
    if base not in ('cloudfront.net','akamaized.net','cdnvideo.ru','b-cdn.net','edgenextcdn.net','vgcdn.net'): return False
    if re.search(r'/(?:nlpo|fast|FAST|pluto|samsungtvplus)/|amagi|rakuten|samsung|plex-|wurl|sofast|tubi|distrotv|fastchannel|redbull|zdf-hls|ard-hls|aljazeera|france24|dwstream|nhkworld|bloomberg|euronews',u,re.I): return True
    key=lambda v: re.sub('[^a-z0-9]','',v.lower())
    return any(len(key(k))>=4 and key(k) in key(u.split('://')[1]) for k in [c['name'],c['id'].split('.')[0]])
def candidates(load):
    channels={c['id']:c for c in load('channels') if not c['closed'] and not c['is_nsfw']}
    langs={f['channel'] for f in load('feeds') if 'rus' in f['languages']}
    pool={}
    for s in load('streams'):
        i=s['channel']
        if i not in channels or s['referrer'] or s['user_agent']: continue
        c=channels[i]
        u=s['url']
        h=urlsplit(u).hostname or ''
        w=(urlsplit(c['website'] or '').hostname or '').removeprefix('www.')
        base='.'.join(h.split('.')[-2:])
        if not (u.startswith('https://') or (u.startswith('http://') and i in ('Mir24.ru','MirBelogorya.ru','Tooku.ru','CTNLiveStream2.us'))) or '?' in u or not u.endswith('.m3u8'): continue
        if re.search(r'/vgtrk/(?!0/).*/russia|antenna-tv|thatsoretro|toonamiaftermath|botflix|denvs|30a-tv|patefona|tvpro-online|a21network|rutvkids|moymir|ntv-spb|plus\d|dubl\d|/ntv[1-9]|/vgtrk/[1-9]',u):continue
        own=w and '.' in w and (h==w or h.endswith('.'+w))
        if not (own or public_cdn(c,h,u,base) or base in networks or h in EXTRA or h in 'live-gtrk.smotrim.ru stream.smotrim.ru live.smotrim.ru cdn.ntv.ru hls.mirtv.cdnvideo.ru bridgemedia-hls.cdnvideo.ru'.split()):continue
        pool[u]=dict(channel=i,url=u,name=c['name'],alt=c['alt_names'],cats=c['categories'],site=c['website'],rus=i in langs,country=c['country'],quality=s.get('quality') or '',source='site' if own else base)
    return list(pool.values())
EPG='https://epg.one/edem.xml.gz'
mapping="""Russia1 711 Россия 1
Russia24 1683 Россия 24
RussiaK 187 Россия К
NTV 162 НТВ
NTVHit 2041 НТВ Хит
NTVLaw 1753 НТВ Право
NTVSeries 1754 НТВ Сериал
NTVStyle 1755 НТВ Стиль
Carousel 740 Карусель
Zvezda 405 Звезда
MoskvaDoveriye 2308 Москва Доверие
Moskva24 334 Москва 24
Mir24 2078 Мир 24
PerviyKrymskiy 2472 Первый Крымский
SanktPeterburg 690 Санкт-Петербург
SolovyovLive 13 Соловьев Life
Vostok24 7705 Восток 24
Samara24 7694 Самара 24
Sibir24 9079 Сибирь 24
5minuttishiny 9182 НТВ Пять минут тишины
Shef 9185 НТВ Шеф
Balabol 93277 НТВ Балабол
UnknownRussia 9015 НТВ Неизвестная Россия
Mir 726 Мир
Arktika24 - Арктика 24
Kavkaz24 - Кавказ 24
Ural24 - Урал 24
Zapad24 - Запад 24
Bashkortostan24 - Башкортостан 24
NizhniyNovgorod24 - Нижний Новгород 24
Volgograd24 - Волгоград 24
RadioRossii - Радио России
VestiFM - Вести ФМ
GovoritMoskva - Говорит Москва
Radio1 - Радио 1
UniverTV - Универ ТВ
MirBelogorya 5830 Мир Белогорья
86 6791 Сургут 86
S1 6792 Сургут 1
Soyuz 2448 Союз
Spas 2141 Спас
ShansonTV 2278 Шансон ТВ
MuzSoyuz 2413 МузСоюз
StranaFM 5369 Страна FM
NVKSakha 7699 НВК Саха
Maidan - Майдан
Smotrim100Detskoe - Смотрим 100% Детское
Smotrim100Fakty - Смотрим 100% Факты
Smotrim100Gorkogo - Смотрим 100% Горького
Smotrim100k1 - Сто к одному
Smotrim100Klassika - Смотрим 100% Классика
Smotrim100Lyubov - Смотрим 100% Любовь
Smotrim100Muzhskoe - Смотрим 100% Мужское
Smotrim100Prazdnik - Смотрим 100% Праздник
Smotrim100Serial - Смотрим 100% Сериал
Smotrim100Talkshow - Смотрим 100% Ток-шоу
3ABNRussia - Три Ангела
Pes - НТВ Пёс
Perviyotdel - НТВ Первый отдел
Nevskiy - НТВ Невский
Skorayapomoshch - НТВ Скорая помощь
SamaraGIS - Самара ГИС
Istoki - Истоки
Gorodskoytelekanal - Городской телеканал
RTRPlaneta - РТР Планета"""
names={k+'.ru':(v,n) for k,v,n in (line.split(' ',2) for line in mapping.splitlines())}
names['QazSport.kz']=('7509','Qazsport')
def logo(item):
    i,urls=item
    for u in urls:
        try:
            if get(u,3000000).startswith((b'\x89PNG',b'\xff\xd8',b'GIF',b'RIFF')): return i,u
        except Exception: pass
    return i,''
def logos(ids):
    d={i:[] for i in ids}
    for l in load('logos'):
        if l['channel'] in d and l['in_use']: d[l['channel']].append(l['url'])
    for i,(v,n) in names.items():
        if v!='-' and i in d: d[i].insert(0,f'https://epg.one/img/{v}.png')
    with cf.ThreadPoolExecutor(8) as ex: return dict(ex.map(logo,d.items()))
def guide():
    import io
    src=io.BytesIO(get(EPG,95000000))
    now=datetime.now(timezone.utc)
    active=set()
    ids={v for v,n in names.values()}
    with gzip.GzipFile(fileobj=src) as f:
        for _,e in ET.iterparse(f):
            if e.tag=='programme':
                v=e.get('channel')
                if v in ids and v not in active:
                    try:
                        a,b=[datetime.strptime(e.get(k),'%Y%m%d%H%M%S %z') for k in ('start','stop')]
                        if a<=now<b: active.add(v)
                    except (ValueError,TypeError): pass
            e.clear()
    if not active: raise ValueError('Нет текущей программы XMLTV')
    return active
def recheck(u):
    try:
        playlist=get(u,1500000).decode('utf-8-sig').strip()
        if not playlist.startswith('#EXTM3U') or re.search('#EXT-X-(KEY|SESSION-KEY|ENDLIST)',playlist): return False
        parts=[x.strip() for x in playlist.splitlines() if x.strip() and not x.startswith('#')]
        if len(set(parts))<2: return False
        part=urljoin(u,parts[-1])
        if urlsplit(part).scheme not in ('https','http'):return False
        chunk=sample(part,32768)
        return len(chunk)>=4096 and not chunk.lstrip().startswith((b'<',b'{',b'#'))
    except Exception: return False

def confirm(rows):
    by={}
    for x in rows:
        if 'play' in x: by.setdefault(x['channel'],[]).append(x)
    def repeat(options):
        for x in sorted(options,key=lambda y:(y['height'],y['play'].startswith('https:')),reverse=True):
            try:
                if recheck(x['play']):
                    x['confirmed']=True
                    return
                x['repeat_error']='повторная загрузка не удалась'
            except Exception as e: x['repeat_error']=str(e)
    with cf.ThreadPoolExecutor(10) as ex: list(ex.map(repeat,by.values()))
    return rows
groups='Федеральные|Региональные|Кино и сериалы|Спорт|Мультфильмы|Детские|Новости|Музыкальные|Развлекательные|Познавательные|Документальные|Путешествия|Международные|Радио|4K UHD'.split('|')
def group(x):
    k=x['channel'].split('.')[0]
    if x['height']>=2160: return 14
    if k in ('StranaFM','Maidan','MuzSoyuz','ShansonTV'): return 7
    if k in ('Spas','Soyuz'): return 9
    if k=='RTDocumentary': return 10
    if k=='QazSport': return 3
    if k in ('Tooku','PBSKids'): return 5
    if k in ('BloombergTV','NTDTV','NTDTVChina','FoxWeather','WeatherNation'): return 6
    if k=='3ABNRussia': return 9
    if k in ('RadioRossii','VestiFM','GovoritMoskva','Radio1','Radio3'): return 13
    if k in ('NTV','Russia1','RussiaK','Mir','Zvezda'): return 0
    if k in ('NTVSeries','NTVHit','5minuttishiny','Balabol','Shef','Pes','Nevskiy','Skorayapomoshch','Perviyotdel','Smotrim100Serial','Smotrim100Lyubov','Smotrim100Gorkogo','Smotrim100Klassika'): return 2
    if k in ('Carousel','Smotrim100Detskoe','Balastan'): return 5
    if k in ('Russia24','Mir24','Moskva24','SolovyovLive','France24','24Horas'): return 6
    if k in ('UniverTV','Smotrim100Fakty'): return 9
    if k.startswith(('Smotrim','NTV')): return 8
    for cat in x['cats']:
        idx=dict(movies=2,series=2,sports=3,animation=4,kids=5,news=6,music=7,entertainment=8,education=9,documentary=10,travel=11).get(cat)
        if idx: return idx
    return 1 if x['channel'].endswith('.ru') else 12
def render(rows,icons,active):
    entries=[]
    seen=set()
    seen_ids=set()
    addresses=set()
    titles=set()
    for x in sorted(rows,key=lambda a:(not a['rus'],-a.get('height',0),a['channel'])):
        i=x['channel']
        if not x.get('confirmed') or x['play'] in seen: continue
        seen.add(x['play'])
        v,n=names.get(i,('-',x['name']))
        n=n.replace('"','’').strip()
        pic=icons.get(i,'')
        has=v in active
        x.update(epg=v if has else None,logo=pic,display=n,group=groups[group(x)])
        address=x['url']
        label=(x['country'],re.sub(r'\W+','',n.casefold()))
        if (v if has else i) in seen_ids or address in addresses or label in titles:
            del x['display']
            continue
        seen_ids.add(v if has else i)
        addresses.add(address)
        titles.add(label)
        x['published_url']=address
        line=f'#EXTINF:-1 tvg-id="{v if has else i}" tvg-name="{n}" tvg-logo="{pic}" group-title="{x["group"]}",{n}\n{address}\n'
        entries.append((not x['rus'],group(x),n,line,bool(has and pic)))
    entries.sort()
    header=f'#EXTM3U url-tvg="{EPG}" x-tvg-url="{EPG}"\n'
    secure=[e for e in entries if e[3].splitlines()[-1].startswith('https://')]
    if Path('playlist.m3u').exists():
        old_size=Path('playlist.m3u').read_text().count('#EXTINF:')
        if len(secure)<old_size*0.75 or (old_size>=1001 and len(secure)<1001):
            raise RuntimeError('Массовый сбой проверки, сохранена предыдущая версия')
    if not secure: raise RuntimeError('Нет HTTPS-потоков')
    strict=[e for e in entries if e[-1]]
    if not strict: raise RuntimeError('Пустой основной список, предыдущая версия сохранена')
    stamp=datetime.now(timezone.utc).isoformat()
    changes=[stamp]
    for file,items in [('guide.m3u',strict),('playlist.m3u',secure),('extended.m3u',entries)]:
        path=Path(file)
        old=path.read_text() if path.exists() else ''
        new=header+''.join(e[3] for e in items)
        def channels(s): return dict(re.findall('tvg-name="([^"]+)"[^\\n]*\\n([^\\n]+)',s))
        a,b=channels(old),channels(new)
        changes.append(f'{file} ({len(items)})')
        changes.extend(mark+n for mark,ns in [('+ ',b.keys()-a.keys()),('- ',a.keys()-b.keys()),('~ ',{n for n in a.keys()&b.keys() if a[n]!=b[n]})] for n in sorted(ns))
        if old and old!=new: shutil.copyfile(path,file+'.bak')
        tmp=Path(file+'.tmp')
        tmp.write_text(new,encoding='utf8')
        tmp.replace(path)
    with open('changes.log','a',encoding='utf8') as f: print(*changes,sep='\n',file=f)
    stats=dict(utc=stamp,urls=len(rows),channels=len({x['channel'] for x in rows}),first_pass=len({x['channel'] for x in rows if 'play' in x}),confirmed=len(entries),with_guide_and_logo=len(strict))
    print(stats)
    Path('report.json').write_text(json.dumps(dict(stats=stats,tests=rows),ensure_ascii=False,indent=2),encoding='utf8')

def batch(index,total):
    pool=[x for x in candidates(load) if int(hashlib.sha256(x['channel'].encode()).hexdigest(),16)%total==index]
    random.shuffle(pool)
    limits=collections.defaultdict(lambda:threading.Semaphore(2))
    def one(x):
        with limits[urlsplit(x['url']).hostname]:
            return probe(x)
    with cf.ThreadPoolExecutor(16) as ex:
        rows=list(ex.map(one,pool))
    icons=logos({x['channel'] for x in rows if 'play' in x})
    confirm(rows)
    print('Проверено',len(rows),'подтверждено',sum(bool(x.get('confirmed')) for x in rows))
    Path(f'part-{index}.json').write_text(json.dumps([rows,icons]))

def publish(total):
    rows=[]
    icons={}
    for i in range(total):
        part,images=json.loads(Path(f'part-{i}.json').read_text())
        rows.extend(part)
        icons.update(images)
    render(rows,icons,guide())

if __name__=='__main__':
    if len(sys.argv)==1:
        batch(0,1)
        publish(1)
    elif sys.argv[1]=='scan':
        batch(int(sys.argv[2]),int(sys.argv[3]))
    else:
        publish(int(sys.argv[2]))
