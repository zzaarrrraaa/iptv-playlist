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
    with urllib.request.urlopen(url,timeout=90 if limit>24000000 else 15 if limit==24000000 else 9,context=context) as r:
        data=r.read(limit+1)
        if len(data)>limit: raise ValueError('oversize')
        if data.startswith(b'\x1f\x8b') and not url.endswith('.gz'):
            data=gzip.GzipFile(fileobj=io.BytesIO(data)).read(limit+1)
        return data
def load(k):
    return json.loads(get('https://iptv-org.github.io/api/'+k+'.json',60000000))
def audible(data):
    # Decode the default audio to mono PCM and require at least 250 ms of signal.
    import array
    result=subprocess.run(['ffmpeg','-nostdin','-v','error','-protocol_whitelist','pipe',
        '-threads','1','-i','pipe:0','-map','0:a:0','-t','10','-ac','1','-ar','8000',
        '-f','s16le','pipe:1'],input=data,capture_output=True,timeout=16)
    pcm=array.array('h',result.stdout)
    if len(pcm)<4000: return False
    return sum(sum(y*y for y in pcm[k:k+400])>400*104**2
               for k in range(0,len(pcm)-399,400))>=5

speech_lock=threading.Lock()
model=None
def russian_speech(samples):
    global model
    with speech_lock:
        if model is False: return False
        import numpy as np
        if model is None:
            try:
                from faster_whisper import WhisperModel
                model=WhisperModel('base',device='cpu',compute_type='int8',cpu_threads=2)
            except Exception as exc:
                model=False
                print('Language detection unavailable',type(exc).__name__)
                return False
        pcm=b''
        for sample in samples:
            pcm+=subprocess.run(['ffmpeg','-nostdin','-v','error','-protocol_whitelist','pipe','-threads','1',
                 '-i','pipe:0','-map','0:a:0','-t','14','-ac','1','-ar','16000','-f','s16le','pipe:1'],
                 input=sample,capture_output=True,timeout=18).stdout
        if len(pcm)<96000: return False
        _,info=model.transcribe(np.frombuffer(pcm,dtype='<i2').astype('float32')/32768.0)
        print('Language',info.language,round(info.language_probability,3))
        return info.language=='ru' and info.language_probability>=0.80

def check(u,depth=0,mode='single'):
    if depth>1: raise ValueError('вложенный или циклический мастер')
    m=get(u,1500000).decode('utf-8-sig').strip()
    if not m.startswith('#EXTM3U') or re.search('#EXT-X-(KEY|SESSION-KEY|ENDLIST)',m): raise ValueError('не открытый live HLS')
    variants=re.findall(r'#EXT-X-STREAM-INF:([^\n]+)\n([^\r\n]+)',m)
    if variants:
        errors=[]
        for a,b in sorted(variants,key=lambda v:int(re.search(r'RESOLUTION=\d+x(\d+)',v[0])[1]) if 'RESOLUTION=' in v[0] else 0,reverse=True)[:3]:
            try: return check(urljoin(u,b.strip()),depth+1,mode)
            except Exception as e: errors.append(str(e))
        raise ValueError(' / '.join(errors))
    parts=[urljoin(u,x.strip()) for x in m.splitlines() if x.strip() and not x.startswith('#')]
    if len(set(parts))<2: raise ValueError('мало сегментов')
    init=re.search('#EXT-X-MAP:URI="([^"]+)',m)
    header=get(urljoin(u,init[1])) if init else b''
    heights=[]
    has_sound=False
    samples=[]
    disputed=False
    # Prefer completed segments one step behind the live edge.
    for part in (parts[-3:-1] if len(parts)>=3 else parts[-2:]):
        data=get(part,24000000)
        # Parse untrusted segments in a separate process, with no network access.
        p=subprocess.run(['ffprobe','-v','error','-protocol_whitelist','pipe','-threads','1',
                          '-probesize','500000','-analyzeduration','1200000',
                          '-show_entries','stream=codec_type,height:stream_tags=language','-of','json','pipe:0'],
                         input=header+data,capture_output=True,timeout=10)
        streams=json.loads(p.stdout).get('streams',[])
        if not any(z.get('codec_type')=='audio' for z in streams): raise ValueError('нет аудио')
        height=max((z.get('height',0) for z in streams),default=0)
        if not height: raise ValueError('нет видео')
        audio=next(z for z in streams if z.get('codec_type')=='audio')
        language=audio.get('tags',{}).get('language','und').lower()
        if mode=='multi' and language not in ('ru','rus'): raise ValueError('нет подтверждённой русской дорожки')
        if language not in ('rus','ru','und',''):
            if mode!='ntv' and not (mode=='speech' and urlsplit(u).hostname=='cdn-dvr.ntv.ru'): raise ValueError('другая аудиодорожка')
            disputed=True
        if mode in ('ntv','speech'): samples.append(header+data)
        if audible(header+data): has_sound=True
        heights.append(height)
        if len(heights)==1: first=data[:16384]
        elif data[:16384]==first: raise ValueError('одинаковые сегменты')
    if not has_sound: raise ValueError('тишина или ошибка декодирования')
    if (disputed or mode=="speech") and not russian_speech(samples): raise ValueError('русская речь не подтверждена')
    return min(heights),u,parts[-1]
def probe(x):
    try:
        h,u,last=check(x['url'],mode=x['mode'])
        if not h and x['channel'] not in ['RadioRossii.ru','VestiFM.ru','Mayak.ru']: raise ValueError('нет видео')
        x.update(height=h,play=u,last=last,audible=True)
    except Exception as e: x['error']=str(e)
    print(x['channel'],x.get('height',str(x.get('error','skip')).split('https:')[0][:70]),flush=True)
    return x
EXTRA='tvspas.mediacdn.ru rt-doc.rttv.com rt-rtd.rttv.com rt-glb.rttv.com chanson-video.hostingradio.ru hls-shansontv.cdnvideo.ru hls.shansontv.cdnvideo.ru hls-tvsoyuz.cdnvideo.ru live-maidantv.cdnvideo.ru live-saha.cdnvideo.ru live-stranafm.cdnvideo.ru live.stranafm.cdnvideo.ru qazsporttv-stream.qazcdn.com'.split()
EXTRA.extend('''edge-tv-ll.facecast.io live-vgtrksmotrim.cdnvideo.ru cdn-evacoder-tv.facecast.io
live2-aisttv.cdnvideo.ru live.mediacdn.ru live.dc.beltelecom.by ngtrk.dc.beltelecom.by
edge59.dc.beltelecom.by live-bigasia.cdnvideo.ru bsttv.bonus-tv.ru russian-liveali.cgtn.com
cdn.1tvcrimea.ru dagestan.mediacdn.ru donmedia.bonus-tv.ru hls-eniseytv.cdnvideo.ru
balancer.facecast.io live.guberniatv.cdnvideo.ru live-tvhope.cdnvideo.ru tvhope.cdnvideo.ru
ingushetia.mediacdn.ru igi-hls.cdnvideo.ru cdn-01.bonus-tv.ru sevas.1tvcrimea.ru
live1.1tvcrimea.ru stream.tvbelgorod.ru hls.volgograd1vtv.cdnvideo.ru live-nikatv.cdnvideo.ru
live-vestinn.cdnvideo.ru live-ntm13.cdnvideo.ru osir.mediacdn.ru tv-streaming.bsh.ru
origin5.mediacdn.ru radm.mediacdn.ru online-video.rbc.ru hls.tva.cdnvideo.ru
simf.1tvcrimea.ru tv.mediacdn.ru svoetv.mediacdn.ru live-tdk42kz.cdnvideo.ru
krasnodar.mediacdn.ru live-tvkrasnodar.cdnvideo.ru live.tkr.cdnvideo.ru
live-tolknews.cdnvideo.ru rusbrics.mediacdn.ru tvc-hls.cdnvideo.ru air.tvk6.ru
wl.tvrain.tv live-ugratv.cdnvideo.ru yaroslavl.mediacdn.ru tvzvezda.bonus-tv.ru'''.split())
# Official broadcaster CDNs identified by feed and host.
dedicated={
    'Kino24.ru':'sirius.greenhosting.ru', 'KlukvaTV.ru':'klukva.mediacdn.ru',
    'TvoyeTVYumor.ru':'tvoetv.space', 'Nano.ru':'s1.tv-nano.com',
    'Ministerstvoidey.ru':'live-minidey.cdnvideo.ru',
    'Channel8Novosibirsk.ru':'live-8knsk.cdnvideo.ru',
    'CurrentTimeTV.cz':'rfe-ingest.akamaized.net',
    'Belgorod24.ru':'belnovosti.cdn.easyhoster.ru',
    'Eurasia.ru':'infochh.trkeurasia.ru', 'FREEDOM.ua':'freedom.cdn-01.cosmonova.net.ua',
    'LifeTV.ee':'lifetv.bitflip.ee', 'OSN.ru':'osnmedia.servicecdn.ru',
    'OTVPrim.ru':'jz2lo90hnpy.a.trbcdn.net', 'NTS.ru':'peqk71plnjy.a.trbcdn.net',
    'VmesteRF.ru':'qcpdqumitwf.a.trbcdn.net', 'TBNBaltia.ee':'dc.tbnbaltia.eu',
    'RUTVKids.ru':'rutvkids.ru','Vetta24.ru':'serv24.vintera.tv',
    'SochiLive.ru':'serv30.vintera.tv','Sochi24.ru':'serv30.vintera.tv',
    'Aris24.ru':'serv25.vintera.tv','Channel16.ru':'serv25.vintera.tv',
    'SONGTVRussia.ru':'songtv.hls.iptvdc.com','Channel4.ru':'tele2dvrnat01-02.cdnvideo.ru',
    'KongressTV.ru':'stitch.teletarget.ru','KulinarTV.ru':'api.alpaca.t62a.com',
    'TeleDom.ru':'iam-profi.ru',
}
# Public FAST delivery networks, local television and government broadcast hosts.
networks=set('amagi.tv wurl.tv wurl.com cablecast.tv telvue.com frequency.stream stingray.com streamhoster.com live-tv.cloud tustreaming.cl dps.live mdstrm.com hostlagarto.com goliveafrica.media wns.live wowza.com bozztv.com streamlock.net'.split())
networks.update('3catdirectes.cat iptv-playoutcenter.de infomaniak.com mncdn.com msvdn.net ercdn.net getstreamhosting.com essastream.com ejeserver.com emisoras.tv jmvstream.com kwikmotion.com castr.net opencaster.com persiana.live gestec-video.com streamhispanatv.net 5centscdn.com itworkscdn.net artidijitalmedya.com'.split())
def public_cdn(c,h,u,base):
    if base not in ('cloudfront.net','akamaized.net','cdnvideo.ru','b-cdn.net','edgenextcdn.net','vgcdn.net'): return False
    if re.search(r'/(?:nlpo|fast|FAST|pluto|samsungtvplus)/|amagi|rakuten|samsung|plex-|wurl|sofast|tubi|distrotv|fastchannel|redbull|zdf-hls|ard-hls|aljazeera|france24|dwstream|nhkworld|bloomberg|euronews',u,re.I): return True
    key=lambda v: re.sub('[^a-z0-9]','',v.lower())
    return any(len(key(k))>=4 and key(k) in key(u.split('://')[1]) for k in [c['name'],c['id'].split('.')[0]])
# Supplementary broadcaster links from Free-TV/IPTV, playlist.m3u8
extra_ru={'Spas.ru': ('Спас', 'https://spas.mediacdn.ru/cdn/spas/playlist.m3u8', 'https://i.imgur.com/A6Cqsom.jpeg'), 'RTDocumentary.ru': ('RT Д Русский', 'https://hls.rt.com/hls/rtdru.m3u8', 'https://i.imgur.com/v5fpEBo.png'), 'CGTNRussian.cn': ('CGTN Pусский', 'https://news.cgtn.com/resource/live/russian/cgtn-r.m3u8', 'https://i.imgur.com/fMsJYzl.png'), 'Arkhyz24.ru': ('Архыз 24', 'https://live.mediacdn.ru/sr1/arhis24/playlist_hdhigh.m3u8', 'https://i.imgur.com/mve0sSS.png'), 'Lugansk24.ua': ('Луганск 24', 'https://tv.gtrklnr.ru/hls/Lugansk24.m3u8', 'https://i.imgur.com/YnLFQnt.png'), 'Saratov24.ru': ('Саратов 24', 'https://saratov24.tv/online/playlist.php', 'https://i.imgur.com/Y5G3ET6.png'), 'Tolyatti24.ru': ('Тольятти 24', 'https://tvtogliatti24.ru/hls/live1080/index.m3u8', 'https://i.imgur.com/5jVKopE.png'), 'Yakutiya24.ru': ('Якутия 24', 'https://live-saha.cdnvideo.ru/saha2/yak24rtmp_live.smil/playlist.m3u8', 'https://i.imgur.com/2BAQklm.png'), 'NebesaTV7.ru': ('Небеса ТВ7', 'https://vod.tv7.fi/tv7-ru/tv7-ru.smil/playlist.m3u8', 'https://www.nebesatv7.com/wp-content/themes/tv7-theme/assets/img/logo_nebesa_short.png'), 'Sever.ru': ('Север', 'https://live.mediacdn.ru/sr1/sever/playlist.m3u8', 'https://i.imgur.com/sTOQLYl.png'), 'SmotrimMelodramy.ru': ('Смотрим: Мелодрамы', 'https://live-vgtrksmotrim.cdnvideo.ru/vgtrksmotrim/smotrim-live-02.smil/playlist.m3u8', 'https://cdn-st1.smotrim.ru/vh/pictures/r/456/967/6.png'), 'SmotrimTainy.ru': ('Смотрим: Тайны', 'https://live-vgtrksmotrim.cdnvideo.ru/vgtrksmotrim/smotrim-live-07.smil/playlist.m3u8', 'https://cdn-st3.smotrim.ru/vh/pictures/r/456/396/2.png'), 'U.ru': ('Ю', 'https://strm.yandex.ru/kal/utv/utv0.m3u8', 'https://upload.wikimedia.org/wikipedia/ru/a/ac/%D0%9B%D0%BE%D0%B3%D0%BE%D1%82%D0%B8%D0%BF_%D1%82%D0%B5%D0%BB%D0%B5%D0%BA%D0%B0%D0%BD%D0%B0%D0%BB%D0%B0_%C2%AB%D0%AE%C2%BB_%28%D1%81_3_%D1%81%D0%B5%D0%BD%D1%82%D1%8F%D0%B1%D1%80%D1%8F_2018_%D0%B3%D0%BE%D0%B4%D0%B0%29.png')}
# Reviewed URLs from Tivinor/tivinor, tivinor.m3u. Never ingest arbitrary signed links.
tivinor={

 "http://yellow.garant.tv/glazov24/stream.m3u8": [
  "Glazov.ru",
  "Жизнь Глазова"
 ],
 "https://dvhome.ru/hls/tv.m3u8": [
  "Asino.ru",
  "Асино-ТВ"
 ],
 "https://lifecam.sigma-ktv.ru/eshche/tracks-v1a1/mono.ts.m3u8": [
  "Eshche.ru",
  "Ещё (Новый Уренгой)"
 ],
 "https://lifecam.sigma-ktv.ru/ctv/tracks-v2a1/index.m3u8": [
  "SITVUrengoy.ru",
  "СИ ТВ (Новый Уренгой)"
 ],
 "https://zrnr369ssda.a.trbcdn.net/livemaster/rpwpuqsjap_tvstv/tracks-v1a1/mono.m3u8": [
  "Teleos1.ru",
  "ТЕЛЕОС 1"
 ],
 "https://stream.trafjam.ru/tvcom/studio/tracks-v1a1/rewind-43200.m3u8": [
  "Tivicom.ru",
  "Тивиком"
 ],
 "https://e10-ll.facecast.net/rtv/0.m3u8": [
  "Ramenskoe.ru",
  "Раменское ТВ"
 ],
 "https://yaroslavl.mediacdn.ru/cdn/pervyaroslavsk/tracks-v1a1/mono.m3u8": [
  "Yaroslavl1.ru",
  "Первый Ярославский"
 ],
 "https://live3.mediacdn.ru/sr1/tro/playlist_1.5M.m3u8": [
  "BelRos.ru",
  "БелРос"
 ],
 "https://5f05e059699ae.streamlock.net/WEB_TBN/ngrp:TBN.stream-adaptive/chunklist.m3u8": [
  "TBNRussia.ru",
  "ТБН Россия"
 ],
 "http://live-nntv2.cdnvideo.ru/nntv2/cfd99gu0ai_nntv_tv/playlist.m3u8": [
  "NNTV.ru",
  "ННТВ"
 ],
 "https://online.guberniya.tv/hls/gub_3500K/Guberniya_HD_3500K.m3u8": [
  "BryanskGub.ru",
  "Брянская губерния"
 ],
 "https://tw2ywfm7jbp.a.trbcdn.net/livemaster/7phjk_live-papd7z4v92.smil/playlist.m3u8": [
  "KolymaPlus.ru",
  "Колыма-Плюс"
 ]
,
 "https://cdn-dvr.ntv.ru/sledstvie/tracks-v1a1/rewind-240.ts.m3u8": [
  "Sledstvie.ru",
  "Следствие вели..."
 ],
 "https://cdn-dvr.ntv.ru/svoya_igra/tracks-v1a1/rewind-240.ts.m3u8": [
  "SvoyaIgra.ru",
  "Своя Игра"
 ],
 "https://cdn-dvr.ntv.ru/Super/tracks-v1a1/rewind-240.ts.m3u8": [
  "TySuper.ru",
  "Ты супер !"
 ],
 "https://cdn.ntv.ru/th_style/tracks-v1a1/playlist.m3u8": [
  "NTVStyle.ru",
  "НТВ Стиль"
 ],
 "https://cdn.ntv.ru/unknown_russia/tracks-v1a1/playlist.m3u8": [
  "UnknownRussia.ru",
  "Неизвестная Россия"
 ],
 "https://stream.smotrim.ru/hls/lentv24/playlist_5.m3u8": [
  "LenTV24.ru",
  "Лен ТВ 24"
 ],
 "http://live-3.otcnet.ru/dimgrad/index.m3u8": [
  "Tiv106.ru",
  "ДимГрад 24"
 ],
 "http://live-3.otcnet.ru/sportivny/index.m3u8": [
  "Tiv107.ru",
  "Спортивный"
 ],
 "http://stitch.teletarget.ru/vintera/sovietmovie/index.m3u8": [
  "Tiv108.ru",
  "Советское кино"
 ],
 "http://stitch.teletarget.ru/vintera/movieseason/index.m3u8": [
  "Tiv109.ru",
  "КиноСезон"
 ],
 "https://stitch.teletarget.ru/vintera/novellatv/index.m3u8": [
  "Tiv110.ru",
  "Novella TV"
 ],
 "https://stitch.teletarget.ru/peerstv/movieclassic/index.m3u8": [
  "Tiv111.ru",
  "Классика Кино"
 ],
 "https://sirius.movify.tv/MovifyKino_Mpeg4/video.m3u8": [
  "Tiv112.ru",
  "Movify Kino"
 ],
 "http://sochinskayatrk.ru/hdtv/hls/CTPK_400/playlist.m3u8": [
  "Tiv113.ru",
  "СТРК"
 ],
 "http://stitch.teletarget.ru/vintera/terra/index.m3u8": [
  "Tiv114.ru",
  "Terra Incognita"
 ],
 "https://venera.movify.tv/MamontRu/tracks-v1a1/mono.ts.m3u8": [
  "Tiv115.ru",
  "Мамонтенок ТВ"
 ],
 "https://venera.movify.tv/PingvinRu/tracks-v1a1/mono.ts.m3u8": [
  "Tiv116.ru",
  "Пингвин"
 ],
 "https://venera.movify.tv/Multimania_16_9/tracks-v1a1/mono.ts.m3u8": [
  "Tiv117.ru",
  "Мультимания"
 ],
 "https://bl.video.matchtv.ru/media/playlist/free_d46d0cf1712c0542ec7fd4f0808f600a_hd/17_89756005/1080/e6bef86de8a133cd7b27deb040758a00/4796141934.m3u8": [
  "Tiv118.ru",
  "Матч ТВ"
 ],
 "https://streaming.astrakhan.ru/astrakhanrusporthd/tracks-v3a1/mono.ts.m3u8": [
  "Tiv119.ru",
  "Астрахань.Ru Sport"
 ],
 "http://bl.video.matchtv.ru/media/playlist/free_d46d0cf1712c0542ec7fd4f0808f600a_hd/17_89756005/1080/e6bef86de8a133cd7b27deb040758a00/4796141934.m3u8": [
  "Tiv118.ru",
  "Матч ТВ"
 ],
 "http://streaming.astrakhan.ru/astrakhanrusporthd/playlist.m3u8": [
  "Tiv119.ru",
  "Астрахань.Ru Sport"
 ],
 "http://streaming.astrakhan.ru/astrakhanrusporthd/tracks-v1a1/mono.ts.m3u8": [
  "Tiv119.ru",
  "Астрахань.Ru Sport"
 ],
 "http://streaming.astrakhan.ru/astrakhanrulivehd/tracks-v3a1/mono.ts.m3u8": [
  "Tiv120.ru",
  "Астрахань.Ru TV"
 ],
 "http://flussonic.powernet.com.ru/volplus/tracks-v1a1/index.m3u8": [
  "Tiv121.ru",
  "Волжский Плюс"
 ],
 "https://st-stream.danpro.ru/KG_DantserTV/index.m3u8": [
  "Tiv122.ru",
  "Данцер ТВ (Когалым)"
 ],
 "https://st-stream.danpro.ru/LG_DantserTV/index.m3u8": [
  "Tiv123.ru",
  "Данцер ТВ (Лангепас)"
 ],
 "https://st-stream.danpro.ru/ST_DantserTV/index.m3u8": [
  "Tiv124.ru",
  "Данцер ТВ (Стрежевой)"
 ],
 "https://live-3.otcnet.ru/dimgrad/index.m3u8": [
  "Tiv106.ru",
  "ДимГрад 24"
 ],
 "http://live-krtv.cdnvideo.ru/krtv/krtv.sdp/playlist.m3u8": [
  "Tiv125.ru",
  "КРТВ (Красногорск)"
 ],
 "http://streaming.astrakhan.ru/telplushd/tracks-v1a1/mono.ts.m3u8": [
  "Tiv126.ru",
  "Культ Медиа ТВ (Астрахань)"
 ],
 "https://www.omsk-kprf.ru/hls/stream.m3u8": [
  "Tiv127.ru",
  "Обком ТВ (Омск)"
 ],
 "http://live.overtime26.ru/app/potok/playlist.m3u8": [
  "Tiv128.ru",
  "Овертайм ТВ"
 ],
 "http://online-video.rbc.ru/kuban/index.m3u8": [
  "Tiv129.ru",
  "РБК ТВ (Краснодар)"
 ],
 "http://online-video.rbc.ru/spb/3/chunklist.m3u8": [
  "Tiv130.ru",
  "РБК ТВ (Санкт-Петербург)"
 ],
 "http://online-video.rbc.ru/chr/index.m3u8": [
  "Tiv131.ru",
  "РБК ТВ (Черноземье)"
 ],
 "https://ctv7.ru/live/index.m3u8": [
  "Tiv132.ru",
  "ТВ7 (Абакан)"
 ],
 "http://tosnotv.ru/hlsshare/video.m3u8": [
  "Tiv133.ru",
  "Тосно ТВ"
 ],
 "http://stream.novouralsk-news.ru/echotv24/live.m3u8": [
  "Tiv134.ru",
  "Эхо ТВ 24 (Новоуральск)"
 ],
 "http://live-echotv.cdnvideo.ru/echotv/echotv.sdp/playlist.m3u8": [
  "Tiv135.ru",
  "Эхо ТВ"
 ],
 "https://tass-hls.servicecdn.ru/httpstreamer/tass-loop-main.stream_480p/playlist.m3u8": [
  "Tiv136.ru",
  "ТАСС"
 ],
 "https://streaming.astrakhan.ru/telplushd/tracks-v1a1/mono.m3u8": [
  "Tiv126.ru",
  "Культ Медиа ТВ (Астрахань)"
 ],
 "https://bst.bratsk.ru/hls/bst2/sd/stream.m3u8": [
  "Tiv137.ru",
  "БСТ Братск"
 ],
 "https://12channel.bonus-tv.ru/cdn/12channel/playlist_hdhigh.m3u8": [
  "Tiv138.ru",
  "12 канал Омск"
 ],
 "http://stream.novouralsk-news.ru/echotv24/echotv24-576p.m3u8": [
  "Tiv134.ru",
  "Эхо ТВ 24 (Новоуральск)"
 ],
 "https://tosnotv.ru/hlsshare/video.m3u8": [
  "Tiv133.ru",
  "Тосно ТВ"
 ],
 "https://streaming.astrakhan.ru/astrakhan24/tracks-v2a1/mono.m3u8": [
  "Tiv140.ru",
  "Астрахань 24"
 ],
 "https://live-mordovia24.cdnvideo.ru/mordovia24/streamtr/tracks-v1a1/mono.m3u8": [
  "Tiv141.ru",
  "Мордовия 24"
 ],
 "https://streaming.astrakhan.ru/astrakhanrusporthd/playlist.m3u8": [
  "Tiv119.ru",
  "Астрахань.Ru Sport"
 ],
 "https://online-video.rbc.ru/spb/rbctv_spb.m3u8": [
  "Tiv130.ru",
  "РБК ТВ (Санкт-Петербург)"
 ],
 "https://streaming.astrakhan.ru/astrakhan24/playlist.m3u8": [
  "Tiv140.ru",
  "Астрахань 24"
 ],
 "http://12channel.bonus-tv.ru/cdn/12channel/playlist_hdhigh.m3u8": [
  "Tiv138.ru",
  "12 канал Омск"
 ],
 "http://bst.bratsk.ru/hls/bst2/index.m3u8": [
  "Tiv137.ru",
  "БСТ Братск"
 ],
 "https://vd.obltv.ru/watch/air_hd.m3u8": [
  "Tiv143.ru",
  "ОТВ Екатеринбург"
 ],
 "https://live-mordovia24.cdnvideo.ru/mordovia24/streamtr/playlist.m3u8": [
  "Tiv141.ru",
  "Мордовия 24"
 ],
 "http://live-3.otcnet.ru/wfcrus/index.m3u8": [
  "Tiv144.ru",
  "Первый вегетарианский"
 ]
}
# Russian-language catalog feeds on specific broadcaster delivery hosts.
additional_hosts={
    'HorosheeKino.ru':'live-rian.cdnvideo.ru','VitrinaTV.ru':'live-11cinema.cdnvideo.ru',
    'Yuvelirochka.ru':'live-uvelirochka.cdnvideo.ru','Leomax24.ru':'tvshops.bonus-tv.ru',
    'Soyuzny.ru':'souzny.mediacdn.ru','Surgut24.ru':'sitv.ru',
    'HuzurTV.ru':'hls-mycdn08724960135.cdnvideo.ru','FONTV.ru':'fontvlive.mediacdn.ru',
    'TNVPlanet.ru':'planeta.mediacdn.ru','TNVTatarstan.ru':'user91229.clients-cdnnow.ru',
    'ETVPlus.ee':'sb.err.ee','JibekJoly.kz':'stream.qazcdn.net',
    'SilkWayCinema.kz':'stream.qazcdn.net','RTBalkan.ru':'rt-srb.rttv.com',
    'STV.by':'ctv.dc.beltelecom.by','RadioMir.by':'stream1.dc.beltelecom.by',
    'ShoppingLive.ru':'nonmirya7cc.a.trbcdn.net','Magnat.ru':'s1.tv-nano.com',
    'AbazaTV.ru':'public.apsny.camera','MMATVcom.ru':'streams2.sofast.tv',
    'TvoeTV.ru':'tvoetv.space','TVManaRusskiy.pt':'w1.manasat.com',
}
# City Eden's named Catcast tenant and the separately hosted family feed.
def city_eden(i,c,u):
    # Public embedded players on cityeden.info, pages 0-64, 0-132 and 0-133.
    public={'CityEdenTV.ru':'34246','CityEdenKinoAsia.ru':'34393','CityEdenBirmaPlay.ru':'34364'}
    return (i in public and c.get('website')=='https://www.cityeden.info/'
            and u=='https://cityeden.catcast.tv/content/'+public[i]+'/index.m3u8')

TARGET=5000

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None

def public_page(url):
    import socket,ipaddress
    host=urlsplit(url).hostname
    if not all(ipaddress.ip_address(x[4][0]).is_global for x in socket.getaddrinfo(host,443)):
        return ''
    with urllib.request.build_opener(NoRedirect).open(url,timeout=5) as r:
        return r.read(1500000).decode('utf8','ignore').replace('\\/','/')

def find_live(site,read=public_page):
    host=urlsplit(site).hostname
    page=read(site)
    for step in range(2):
        urls=set()
        if re.search(r'прямой эфир|смотреть онлайн|live broadcast',page,re.I):
            for u in re.findall(r"""https://[a-zA-Z0-9.-]+/[\w./-]+\.m3u8(?=["'\s<])""",page):
                h=urlsplit(u).hostname
                if not (h==host or h.endswith('.'+host.removeprefix('www.'))): continue
                if re.search(r'cam|preview|trailer|vod|archive|token|\.mp4|[a-f0-9]{24}',u,re.I): continue
                if re.search(r'live|stream|/hls/|/efir/',u,re.I): urls.add(u)
        if urls: return next(iter(urls)) if len(urls)==1 else None
        if step: break
        links=re.findall(r"""href=["']([^"']+)["']""",page,re.I)
        live=next((urljoin(site,p) for p in links if re.fullmatch(
            r'https://'+re.escape(host)+r'/(?:live|online|efir|pryamoy-efir|tv-online)/?',urljoin(site,p))),None)
        if not live or live==site: break
        page=read(live)

def discover(pool,channels,langs):
    old=Path('playlist.m3u').read_text(encoding='utf8') if Path('playlist.m3u').exists() else ''
    known={x['channel'] for x in pool.values()}
    russian={i for i,f in langs}
    hosts=collections.Counter(urlsplit(c['website']).hostname for c in channels.values() if c.get('website'))
    sites=[]
    for i in sorted((russian-known)-{None}):
        c=channels.get(i)
        if not c or i in names or not i.endswith('.ru') or i.startswith(('CityEden','ANTENNA','IPTVPLAY')): continue
        site=c.get('website') or ''
        if not re.fullmatch(r'https://[a-zA-Z0-9.-]+\.ru(?:/[\w./-]*)?',site): continue
        if hosts[urlsplit(site).hostname]!=1: continue
        sites.append((i,site))
    # Revisit published sources each run. Rotate the rest in small groups.
    previous=set(re.findall(r'tvg-id="([^"]+)"',old))
    keep=[p for p in sites if p[0] in previous]
    remaining=[p for p in sites if p[0] not in previous]
    if remaining and old.count('#EXTINF:')<TARGET:
        start=(int(os.getenv('GITHUB_RUN_NUMBER','0'))*8)%len(remaining)
        keep+=(remaining[start:]+remaining[:start])[:8]
    def lookup(pair):
        i,site=pair
        try: return i,site,find_live(site)
        except Exception as error:
            print(i,type(error).__name__)
            return i,site,None
    with cf.ThreadPoolExecutor(4) as ex:
        for i,site,u in ex.map(lookup,keep):
            if not u or u in pool: continue
            c=channels[i]
            pool[u]=dict(channel=i,url=u,mode='speech',name=c['name'],rus=True,
                         cats=c['categories'],country='RU',source=site)
    print('Проверено сайтов вещателей',len(keep))

def candidates(load,search=False):
    channels={c['id']:c for c in load('channels') if not c['closed'] and not c['is_nsfw']}
    langs={(f['channel'],f['id']):f['languages'] for f in load('feeds') if 'rus' in f['languages']}
    pool={}
    for s in load('streams'):
        i=s['channel']
        if (i,s['feed']) not in langs or i not in channels or s['referrer'] or s['user_agent']: continue
        c=channels[i]
        u=s['url']
        h=urlsplit(u).hostname or ''
        w=(urlsplit(c['website'] or '').hostname or '').removeprefix('www.')
        base='.'.join(h.split('.')[-2:])
        if not (u.startswith('https://') or u.startswith('http://')) or '?' in u or not u.endswith('.m3u8'): continue
        if re.search(r'/vgtrk/(?!0/).*/russia|antenna-tv|thatsoretro|toonamiaftermath|botflix|denvs|30a-tv|patefona|tvpro-online|a21network|rutvkids|moymir|ntv-spb|plus\d|dubl\d|/ntv[1-9]|/vgtrk/[1-9]',u):continue
        own=w and '.' in w and (h==w or h.endswith('.'+w))
        if i.startswith('CityEden') and not city_eden(i,c,u): continue
        if not (city_eden(i,c,u) or additional_hosts.get(i)==h or dedicated.get(i)==h or own or public_cdn(c,h,u,base) or base in networks or h in EXTRA or h in 'live-gtrk.smotrim.ru stream.smotrim.ru live.smotrim.ru cdn.ntv.ru hls.mirtv.cdnvideo.ru bridgemedia-hls.cdnvideo.ru'.split()):continue
        mode='multi' if len(langs[i,s['feed']])>1 else ('ntv' if h=='cdn-dvr.ntv.ru' else 'single')
        if city_eden(i,c,u) or additional_hosts.get(i)==h: mode='speech'
        pool[u]=dict(channel=i,url=u,mode=mode,name=c['name'],alt=c['alt_names'],cats=c['categories'],site=c['website'],rus=True,feed=s['feed'],country=c['country'],quality=s.get('quality') or '',source='site' if own else base)
    for i,(name,url,_) in extra_ru.items():
        pool.setdefault(url,dict(channel=i,url=url,mode='single',name=name,rus=True,cats=[],country=i.split('.')[-1].upper(),source='Free-TV/IPTV'))
    # Direct HLS published on the broadcasters' public live pages.
    for i,name,site,url in [
        ('Channel8International.ru','8 канал International','http://8tv.ru/europe/','http://live-11cinema.cdnvideo.net/11cinemanet/11cinemanet/playlist.m3u8'),
        ('KaleidoscopeTV.ru','Калейдоскоп ТВ','http://www.kaleidoskoptv.tv/online/','https://serv25.vintera.tv/kaleidoscop/kaleidoscop_sd/playlist.m3u8'),
        ('NSK49.ru','49 канал Новосибирск','https://nsk49.ru/','https://nsk49.iptv2022.com/index.m3u8'),
        ('NashaTema.ru','Наша Тема','https://nashatema.tv/online/','http://live-1.otcnet.ru:80/nashatema1/index.m3u8'),
        ('Kvarc.ru','ТВ Кварц','https://tvpodolsk.ru/index.php','https://video.quartztelecom.ru:18080/hls/9536913/c8de8fe65f169bd00a80/playlist.m3u8')
    ]:
        pool[url]=dict(channel=i,url=url,mode='speech',name=name,rus=True,
                       cats=channels.get(i,{}).get('categories',[]),country='RU',source=site)
    for url,(i,name) in tivinor.items():
        cat=next((k for k,ids in {
            'movies':[108,109,110,111,112], 'sports':[107,118,119,128],
            'kids':[115,116,117], 'news':[129,130,131,136],
            'education':[114,144], 'entertainment':['SvoyaIgra','TySuper'],
            'documentary':['UnknownRussia','Sledstvie']
        }.items() if any(i==f"{'Tiv' if isinstance(j,int) else ''}{j}.ru" for j in ids)),None)
        pool.setdefault(url,dict(channel=i,url=url,mode='speech',name=name,rus=True,
            cats=[cat] if cat else [],country='RU',source='Tivinor'))
    if search: discover(pool,channels,langs)
    return list(pool.values())
EPG='https://epg.one/edem.xml.gz'
mapping="""Kino24 - Кино 24
KlukvaTV - Клюква ТВ
TvoyeTVYumor - Твоё ТВ Юмор
Nano - Нано ТВ
Ministerstvoidey - Министерство идей
Channel8Novosibirsk - 8 канал Новосибирск
Belgorod24 - Белгород 24
VmesteRF - Вместе РФ
OTVPrim - ОТВ Приморье
RUTVKids - RU.TV Детский
Sochi24 - Сочи 24
Vetta24 - Ветта 24
Channel4 - Четвёртый канал
KongressTV - Конгресс ТВ
KulinarTV - Кулинар ТВ
TeleDom - ТелеДом
360 2265 360°
360News 4458 360 Новости
RBKTV 743 РБК
AISTTV 5816 Аист
Afontovo 7879 Афонтово
Arkhyz24 2157 Архыз 24
BigAsia 2417 Большая Азия
BST 2464 БСТ
Crimea24 2474 Крым 24
Dagestan 7710 РГВК Дагестан
Don24 - Дон 24
Enisey 5819 Енисей
Groznyj 2169 Грозный
GuberniaSamara - Губерния Самара
HopeChannelRussia 1732 Надежда
Ingushetia - Ингушетия
Izvestia 2271 Известия
KrikTV 2032 Крик ТВ
NikaTV - Ника ТВ
OsetiyaIryston 5808 Осетия Ирыстон
ProBusiness 2753 Про Бизнес
Prodvizhenie 2297 Продвижение
RadostMoya 2287 Радость моя
RTDocumentary 2295 RT Д
RZDTV - РЖД ТВ
Solnce 7669 Солнце
SvoyoTV 11704 Своё ТВ
TelekanalKrasnodar - Краснодар
Tolk - Толк
TVBRICSRussian - ТВ БРИКС
TVCentr 649 ТВ Центр
TVK 5821 ТВК Красноярск
UgraTV 4640 Югра
YaPervyy 88051 ЯПервый
ZvezdaPlus 4661 Звезда Плюс
Russia1 711 Россия 1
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
SmotrimChestnyyDetektiv - Смотрим Честный детектив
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
Gorodskoytelekanal 6752 Городской телеканал
RTRPlaneta - РТР Планета"""
names={k+'.ru':(v,n) for k,v,n in (line.split(' ',2) for line in mapping.splitlines())}
names.update({'CGTNRussian.cn':('2268','CGTN Русский'),'EuronewsRussian.fr':('2266','Euronews Русский'),
              'Belarus5.by':('2541','Беларусь 5'),'TVRain.nl':('2399','Дождь')})
for key,title in zip(
    'AutoGid BirmaPlay ClassicMusic KinoAction KinoArt KinoAsia KinoDetektiv KinoDok KinoDrama KinoFantastika KinoKlassika KinoKomediya KinoMistika KinoSemya MedZdrav Play ReceptyGurmana SirtakiTV TeleNovella TV'.split(),
    'АвтоГид|Бирма Play|Классическая музыка|КиноЭкшен|КиноАрт|КиноАзия|КиноДетектив|КиноДок|КиноДрама|КиноФантастика|КиноКлассика|КиноКомедия|КиноМистика|КиноСемья|МедЗдрав|Play|Рецепты гурмана|Сиртаки ТВ|ТелеНовелла|ТВ'.split('|')):
    names.setdefault('CityEden'+key+'.ru',('-', 'Сити Эдем '+title))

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
    for i,(_,_,image) in extra_ru.items():
        if i in d:d[i].append(image)
    for i,(v,n) in names.items():
        if v!='-' and i in d: d[i].insert(0,f'https://epg.one/img/{v}.png')
    with cf.ThreadPoolExecutor(8) as ex: return dict(ex.map(logo,d.items()))
def guide():
    import io
    for attempt in range(3):
        try:
            src=io.BytesIO(get(EPG,95000000))
            break
        except OSError:
            if attempt==2: raise
            time.sleep(3)
    now=datetime.now(timezone.utc)
    active=set()
    ids={v for v,n in names.values()}
    with gzip.GzipFile(fileobj=src) as f:
        for _,e in ET.iterparse(f):
            if e.tag=='title': continue
            if e.tag=='programme':
                v=e.get('channel')
                if v in ids and v not in active:
                    try:
                        a,b=[datetime.strptime(e.get(k),'%Y%m%d%H%M%S %z') for k in ('start','stop')]
                        title=(e.findtext('title') or '').strip()
                        if a<=now<b and title and not re.search('нет данных|нет информации|программа отсутствует|профилактика|no (data|information)',title,re.I):
                            active.add(v)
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
                h,_,last=check(x['play'],mode=x['mode'])
                if h==x['height'] and last!=x['last']:
                    x['confirmed']=True
                    return
                x['repeat_error']='повторная загрузка не удалась'
            except Exception as e: x['repeat_error']=str(e)
    with cf.ThreadPoolExecutor(10) as ex: list(ex.map(repeat,by.values()))
    return rows
groups='Федеральные|Региональные|Кино и сериалы|Спорт|Мультфильмы|Детские|Новости|Музыкальные|Развлекательные|Познавательные|Документальные|Путешествия|Международные|Радио|4K UHD'.split('|')
def cinema_group(x):
    k=x['channel'].split('.')[0]
    if k=='CityEdenKinoDok': return 'Документальные'
    if k=='CityEdenKinoKlassika': return 'Кино • Классика'
    if k=='CityEdenKinoDetektiv': return 'Детективы и криминал'
    if k=='TvoyeTVYumor': return 'Юмор'
    if k in ('Smotrim100Gorkogo','Smotrim100Klassika'): return 'Кино • Классика'
    if k=='SmotrimTainy': return 'Тайны и расследования'
    if k in ('SmotrimMelodramy','Smotrim100Lyubov'): return 'Кино • Мелодрамы'
    if k in ('5minuttishiny','Balabol','Shef','Pes','Nevskiy','Perviyotdel','SmotrimChestnyyDetektiv'): return 'Детективы и криминал'
    if k in ('Smotrim100Prazdnik','Smotrim100Detskoe'): return 'Семейный эфир'
    if k in ('NTVSeries','NTVHit','Skorayapomoshch','Smotrim100Serial','Smotrim100Muzhskoe') or set(x['cats']) & {'movies','series'}: return 'Кино и сериалы'
    return ''

def group(x):
    k=x['channel'].split('.')[0]
    if x['height']>=2160: return 14
    if k in ('KlukvaTV','KulinarTV'): return 8
    if k in ('CurrentTimeTV','FREEDOM','OSN'): return 6
    if k in ('RUTVKids',): return 5
    if k in ('TVCentr','360'): return 0
    if k in ('RBKTV','Izvestia','360News','CGTNRussian','EuronewsRussian','TVRain'): return 6
    if k in ('Solnce','RadostMoya'): return 5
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
        x.update(epg=v if has else None,logo=pic,display=n,group=cinema_group(x) or groups[group(x)])
        address=x['url']
        label=(x['country'],re.sub(r'\W+','',n.casefold()))
        if (v if has else i) in seen_ids or address in addresses or label in titles:
            del x['display']
            continue
        seen_ids.add(v if has else i)
        addresses.add(address)
        titles.add(label)
        x['published_url']=address
        line=f'#EXTINF:-1 tvg-language="Russian" tvg-id="{v if has else i}" tvg-name="{n}" tvg-logo="{pic}" group-title="{x["group"]}",{n}\n{address}\n'
        entries.append((not bool(cinema_group(x)),x['group'],n,line,bool(has and pic)))
    entries.sort()
    header=f'#EXTM3U url-tvg="{EPG}" x-tvg-url="{EPG}"\n'
    strict=[e for e in entries if e[-1]]
    films=[e for e in entries if not e[0]]
    if len(films)<3 or len(entries)<40:
        raise RuntimeError('Массовый сбой проверки, сохранена предыдущая версия')
    stamp=datetime.now(timezone.utc).isoformat()
    changes=[stamp]
    file,items='playlist.m3u',entries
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
    stats=dict(utc=stamp,urls=len(rows),channels=len({x['channel'] for x in rows}),first_pass=len({x['channel'] for x in rows if 'play' in x}),confirmed=len(entries),thematic=len(films),with_guide_and_logo=len(strict))
    print(stats)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'],'a') as summary:
            print(f"Проверено адресов {len(rows)}. Каналов в плейлисте {len(entries)} из {TARGET}.",file=summary)
    Path('report.json').write_text(json.dumps(dict(stats=stats,tests=rows),ensure_ascii=False,indent=2),encoding='utf8')

def batch(index,total):
    streams=candidates(load,search=index==0)
    ntv={x['channel'] for x in streams if x['mode'] in ('ntv','speech')}
    pool=[x for x in streams if (0 if x['channel'] in ntv else int(hashlib.sha256(x['channel'].encode()).hexdigest(),16)%total)==index]
    random.shuffle(pool)
    limits=collections.defaultdict(lambda:threading.Semaphore(2))
    previous=set(Path('playlist.m3u').read_text(encoding='utf8').splitlines()) if Path('playlist.m3u').exists() else set()
    def one(x):
        with limits[urlsplit(x['url']).hostname]:
            probe(x)
            if (cinema_group(x) or x['url'] in previous) and 'play' not in x:
                time.sleep(3)
                x.pop('error',None)
                probe(x)
            return x
    with cf.ThreadPoolExecutor(16) as ex:
        rows=list(ex.map(one,pool))
    icons=logos({x['channel'] for x in rows if 'play' in x})
    time.sleep(14)
    confirm(rows)
    # Retry only previously published feeds with no successful alternative.
    ok={x['channel'] for x in rows if x.get('confirmed')}
    retry=[x for x in rows if x['url'] in previous and x['channel'] not in ok and 'play' in x]
    if retry:
        time.sleep(18)
        confirm(retry)
        for x in retry:
            if x.get('confirmed'): x.pop('repeat_error',None)
    print('Проверено',len(rows),'подтверждено',sum(bool(x.get('confirmed')) for x in rows))
    Path(f'part-{index}.json').write_text(json.dumps([rows,icons]))

def publish(total):
    rows=[]
    icons={}
    for i in range(total):
        part,images=json.loads(Path(f'part-{i}.json').read_text())
        rows.extend(part)
        icons.update(images)
    try:
        active=guide()
    except (OSError,ValueError,ET.ParseError) as err:
        print('XMLTV недоступна',type(err).__name__)
        active=set()
    render(rows,icons,active)

if __name__=='__main__':
    if len(sys.argv)==1:
        batch(0,1)
        publish(1)
    elif sys.argv[1]=='scan':
        batch(int(sys.argv[2]),int(sys.argv[3]))
    else:
        publish(int(sys.argv[2]))
