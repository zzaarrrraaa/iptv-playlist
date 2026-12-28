import concurrent.futures as cf, subprocess as sp, json, re, gzip, os, shutil
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urljoin,urlsplit
from datetime import datetime,timezone
os.chdir(Path(__file__).resolve().parent)
def get(url,limit=16000000):
    p=sp.run(['curl','-fsSL','--compressed','--proto','=http,https','--max-time','20','--max-filesize',str(limit),url],capture_output=True)
    if p.returncode: raise ValueError(p.stderr.decode(errors='replace')[:130].strip())
    return p.stdout
def load(k):
    return json.loads(get('https://iptv-org.github.io/api/'+k+'.json',60000000))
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
        data=get(part)
        info=json.loads(sp.run(['ffprobe','-v','error','-protocol_whitelist','pipe','-show_entries','stream=codec_type,height','-of','json','pipe:0'],input=header+data,capture_output=True,timeout=8).stdout)
        streams=info.get('streams',[])
        if not any(s.get('codec_type')=='audio' for s in streams): raise ValueError('нет аудио')
        heights.append(max(s.get('height',0) for s in streams))
    return min(heights),u
def probe(x):
    try:
        h,u=check(x['url'])
        if not h and x['channel'] not in ['RadioRossii.ru','VestiFM.ru','Mayak.ru']: raise ValueError('нет видео')
        x.update(height=h,play=u)
    except Exception as e: x['error']=str(e)
    print(x['channel'],x.get('height',x.get('error')),flush=True)
    return x
EXTRA='tvspas.mediacdn.ru rt-doc.rttv.com rt-rtd.rttv.com rt-glb.rttv.com chanson-video.hostingradio.ru hls-shansontv.cdnvideo.ru hls.shansontv.cdnvideo.ru hls-tvsoyuz.cdnvideo.ru live-maidantv.cdnvideo.ru live-saha.cdnvideo.ru live-stranafm.cdnvideo.ru live.stranafm.cdnvideo.ru qazsporttv-stream.qazcdn.com'.split()
def scan():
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
        if not (h in EXTRA or i in langs or i.endswith('.ru') or c['country'] in ['DE','FR','GB','IT','ES','US','JP','KZ','BY']): continue
        if not (h in EXTRA or w and '.' in w and (h==w or h.endswith('.'+w)) or h in 'live-gtrk.smotrim.ru stream.smotrim.ru live.smotrim.ru cdn.ntv.ru hls.mirtv.cdnvideo.ru bridgemedia-hls.cdnvideo.ru'.split()): continue
        if '.m3u8' not in u or re.search(r'plus\d|dubl\d|/ntv[1-9]|/vgtrk/[1-9]|token=|expires=',u): continue
        if re.search(r'/vgtrk/(?!0/).*/russia|antenna-tv|thatsoretro|toonamiaftermath|botflix|denvs|30a-tv|patefona|tvpro-online|a21network|rutvkids|moymir|ntv-spb',u): continue
        if not (h in EXTRA or i in langs or i.endswith('.ru') or re.search(r'\b(france24|pbs|pbskids|rtve|br|ndr|cbsnews|foxweather|weathernationtv|tv2000|bloomberg|ntdtv|nrwision|cablecast|oksh|ok54|ct-n)\.',h)): continue
        pool[u]=dict(channel=i,url=u,name=c['name'],alt=c['alt_names'],cats=c['categories'],site=c['website'],rus=i in langs)
    with cf.ThreadPoolExecutor(18) as executor:
        return list(executor.map(probe,pool.values()))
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
names['QazSport.kz']=('7509','Qazsport')
def logos(ids):
    d={i:[] for i in ids}
    for l in load('logos'):
        if l['channel'] in d and l['in_use']: d[l['channel']].append(l['url'])
    for i,(v,n) in names.items():
        if v!='-' and i in d: d[i].insert(0,f'https://epg.one/img/{v}.png')
    with cf.ThreadPoolExecutor(10) as ex: return dict(ex.map(logo,d.items()))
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
def confirm(rows):
    by={}
    for x in rows:
        if 'play' in x: by.setdefault(x['channel'],[]).append(x)
    def repeat(options):
        for x in sorted(options,key=lambda y:(y['height'],y['play'].startswith('https:')),reverse=True):
            try:
                h,u=check(x['play'])
                if h==x['height']:
                    x['confirmed']=True
                    return
                x['repeat_error']='смена разрешения'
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
    for x in rows:
        i=x['channel']
        if not x.get('confirmed') or x['play'] in seen: continue
        seen.add(x['play'])
        v,n=names.get(i,('-',x['name']))
        n=n.replace('"','’').strip()
        pic=icons.get(i,'')
        has=v in active
        x.update(epg=v if has else None,logo=pic,display=n,group=groups[group(x)])
        address=x['url'] if '?' in x['play'] or re.search(r'cdnvideo.ru/|track_105_|_w[0-9]{5,}|playlist_hdhigh_',x['play']) else x['play']
        x['published_url']=address
        line=f'#EXTINF:-1 tvg-id="{v if has else i}" tvg-name="{n}" tvg-logo="{pic}" group-title="{x["group"]}",{n}\n{address}\n'
        entries.append((group(x),not x['rus'],n,line,bool(has and pic)))
    entries.sort()
    header=f'#EXTM3U url-tvg="{EPG}" x-tvg-url="{EPG}"\n'
    secure=[e for e in entries if e[3].splitlines()[-1].startswith('https://')]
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
if __name__=='__main__':
    rows=scan()
    icons=logos({x['channel'] for x in rows if 'play' in x})
    active=guide()
    render(confirm(rows),icons,active)
