"""Offline checks for the combined playlist."""
import json,re
from pathlib import Path
from urllib.parse import urlsplit
root=Path(__file__).resolve().parent
r=json.loads((root/'report.json').read_text(encoding='utf8'))
by_url={x['published_url']:x for x in r['tests'] if 'published_url' in x}
lines=(root/'playlist.m3u').read_text(encoding='utf8').splitlines()
assert lines[0].startswith('#EXTM3U url-tvg="https://')
assert len(lines)==1+2*r['stats']['confirmed']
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
    assert url not in urls and attrs['tvg-id'] not in ids
    ids.add(attrs['tvg-id'])
    urls.add(url)
print('playlist.m3u',len(urls))
