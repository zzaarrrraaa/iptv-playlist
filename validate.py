"""Offline checks for the two generated playlists."""
import json,re
from pathlib import Path
from urllib.parse import urlsplit
root=Path(__file__).resolve().parent
r=json.loads((root/'report.json').read_text(encoding='utf8'))
by_url={x['published_url']:x for x in r['tests'] if 'published_url' in x}
sets=[]
for file,key in [('guide.m3u','with_guide_and_logo'),('extended.m3u','confirmed')]:
    lines=(root/file).read_text(encoding='utf8').splitlines()
    assert lines[0].startswith('#EXTM3U url-tvg="https://')
    assert len(lines)==1+2*r['stats'][key]
    urls=set()
    ids=set()
    for meta,url in zip(lines[1::2],lines[2::2]):
        x=by_url[url]
        attrs=dict(re.findall('([a-z-]+)="([^"]*)"',meta))
        assert x['rus'] and x['audible'] and attrs['tvg-language']=='Russian'
        assert x['confirmed'] and urlsplit(url).scheme in ('http','https')
        assert attrs['tvg-name']==x['display']==meta.split('",',1)[1]
        assert attrs['group-title']==x['group']
        assert attrs['tvg-logo']==x['logo']
        assert attrs['tvg-id']==(x['epg'] or x['channel'])
        if file=='guide.m3u': assert x['epg'] and x['logo']
        assert url not in urls and attrs['tvg-id'] not in ids
        ids.add(attrs['tvg-id'])
        urls.add(url)
    sets.append(urls)
    print(file,len(urls))
assert sets[0]<=sets[1]
mobile=(root/'playlist.m3u').read_text(encoding='utf8').splitlines()
films=(root/'cinema.m3u').read_text(encoding='utf8').splitlines()
full=(root/'extended.m3u').read_text(encoding='utf8').splitlines()
from update import cinema_group
expected=[full[0]]
movie_lines=[full[0]]
for i in range(2,len(full),2):
    url=full[i]
    film=cinema_group(by_url[url])
    if film: movie_lines.extend(full[i-1:i+1])
    if url.startswith('https://') and (film or url in sets[0]):
        expected.extend(full[i-1:i+1])
assert films==movie_lines and len(films)>1
assert mobile==expected and len(mobile)>1
print('cinema.m3u',len(films)//2)
print('playlist.m3u',len(mobile)//2)
