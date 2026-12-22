"""Refresh the portfolio's numbers and video list, then rebuild index.html.

YouTube: view counts, subscriber counts and new uploads are read from each
channel's public pages. Instagram view counts need a signed-in session, so
they come from data/site.json and are updated by hand.

Run from the repository root:  python scripts/update.py
"""
import io, json, os, re, sys, urllib.request
from datetime import datetime, timezone
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'data')
LIB = os.path.join(ROOT, 'media', 'lib')
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36',
      'Accept-Language': 'en-US,en;q=0.9', 'Cookie': 'SOCS=CAI; CONSENT=YES+1'}
MONTHS = 'January February March April May June July August September October November December'.split()


def get(url, binary=False):
    req = urllib.request.Request(url, headers=UA)
    data = urllib.request.urlopen(req, timeout=40).read()
    return data if binary else data.decode('utf8', 'ignore')


def num(s):
    m = re.search(r'([\d.,]+)\s*([KMB]?)', s or '')
    if not m:
        return 0
    return int(float(m.group(1).replace(',', '')) * {'': 1, 'K': 1e3, 'M': 1e6, 'B': 1e9}[m.group(2)])


VIEWS = re.compile(r'([\d][\d.,]*)\s*(K|M|B|thousand|million|billion)?\s+views?\b', re.I)
SCALE = {'': 1, 'k': 1e3, 'thousand': 1e3, 'm': 1e6, 'million': 1e6, 'b': 1e9, 'billion': 1e9}


def strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            yield from strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from strings(v)


def views_in(o):
    """Largest 'N views' figure anywhere in one video entry, so a moved field is still found."""
    best = 0
    for s in strings(o):
        for m in VIEWS.finditer(s):
            n = float(m.group(1).replace(',', '')) * SCALE[(m.group(2) or '').lower()]
            best = max(best, int(n))
    return best


def walk(o, acc, tab):
    if isinstance(o, list):
        for x in o:
            walk(x, acc, tab)
        return
    if not isinstance(o, dict):
        return
    if 'shortsLockupViewModel' in o:
        s = o['shortsLockupViewModel']
        vid = (((s.get('onTap') or {}).get('innertubeCommand') or {}).get('reelWatchEndpoint') or {}).get('videoId')
        if vid:
            om = s.get('overlayMetadata', {})
            acc.append(dict(id=vid, t=om.get('primaryText', {}).get('content', ''), v=views_in(s), k='short'))
        return
    if 'videoRenderer' in o:
        v = o['videoRenderer']; t = v.get('title', {}); vc = v.get('viewCountText', {})
        views = vc.get('simpleText') or ''.join(r.get('text', '') for r in vc.get('runs', []))
        acc.append(dict(id=v.get('videoId'), t=(t.get('runs') or [{}])[0].get('text') or t.get('simpleText', ''),
                        v=num(views) or views_in(v), k='live' if tab == 'streams' else 'video'))
        return
    if 'lockupViewModel' in o and o['lockupViewModel'].get('contentId'):
        l = o['lockupViewModel']; md = l.get('metadata', {}).get('lockupMetadataViewModel', {})
        rows = md.get('metadata', {}).get('contentMetadataViewModel', {}).get('metadataRows', [])
        parts = ' '.join(p.get('text', {}).get('content', '') for r in rows for p in r.get('metadataParts', []))
        vm = re.search(r'([\d.,]+[KMB]?)\s*views', parts)
        acc.append(dict(id=l['contentId'], t=md.get('title', {}).get('content', ''),
                        v=views_in(l), k='live' if tab == 'streams' else 'video'))
        return
    for k in o:
        walk(o[k], acc, tab)


def subscribers(handle, tries=4):
    """YouTube leaves the subscriber count out of some responses, so ask a few times."""
    for _ in range(tries):
        html = get(f'https://www.youtube.com/@{handle}')
        m = re.search(r'([\d.,]+[KMB]?)\s*subscribers', html)
        if m:
            return num(m.group(1))
    return 0


def scrape(handle):
    """Return (items, subscribers) for one channel. Raises if YouTube gave no data."""
    items, subs = [], None
    for tab in ('videos', 'shorts', 'streams'):
        html = get(f'https://www.youtube.com/@{handle}/{tab}')
        m = re.search(r'var ytInitialData = (\{.*?\});</script>', html, re.S)
        if not m:
            if tab == 'videos':
                raise RuntimeError(f'no ytInitialData for {handle}/{tab}')
            continue  # a channel without a Shorts or Live tab
        d = json.loads(m.group(1))
        if tab == 'videos':
            try:
                rows = d['header']['pageHeaderRenderer']['content']['pageHeaderViewModel']['metadata']['contentMetadataViewModel']['metadataRows']
                meta = ' '.join(p.get('text', {}).get('content', '') for r in rows for p in r.get('metadataParts', []))
                sm = re.search(r'([\d.,]+[KMB]?)\s*subscribers', meta)
                subs = num(sm.group(1)) if sm else 0
            except (KeyError, TypeError):
                pass
        acc = []
        for tb in d['contents']['twoColumnBrowseResultsRenderer']['tabs']:
            tr = tb.get('tabRenderer')
            if tr and tr.get('selected') and tr['endpoint']['commandMetadata']['webCommandMetadata']['url'].endswith('/' + tab):
                walk(tr.get('content'), acc, tab)
        items += acc
    seen, out = set(), []
    for it in items:
        if it['id'] and it['id'] not in seen:
            seen.add(it['id']); it['t'] = re.sub(r'\s*#\w+', '', it['t']).strip(); out.append(it)
    return out, subs


def crop_save(img, path, w, h):
    img = img.convert('RGB'); iw, ih = img.size; r = w / h
    if iw / ih > r:
        nw = int(ih * r); img = img.crop(((iw - nw) // 2, 0, (iw - nw) // 2 + nw, ih))
    else:
        nh = int(iw / r); img = img.crop((0, (ih - nh) // 2, iw, (ih - nh) // 2 + nh))
    img.resize((w, h), Image.LANCZOS).save(path, 'WEBP', quality=68, method=6)


def thumb(it):
    path = os.path.join(LIB, it['id'] + '.webp')
    if os.path.exists(path):
        return False
    tall = it['k'] == 'short'
    for name in (['oar2', 'hq720', 'hqdefault'] if tall else ['hq720', 'maxresdefault', 'hqdefault']):
        try:
            img = Image.open(io.BytesIO(get(f"https://i.ytimg.com/vi/{it['id']}/{name}.jpg", binary=True)))
            crop_save(img, path, *((270, 480) if tall else (480, 270)))
            return True
        except Exception:
            continue
    print('no thumbnail for', it['id'], file=sys.stderr)
    return False


def ig_thumb(it):
    """Cover for an Instagram post; the public media endpoint needs no sign-in."""
    path = os.path.join(LIB, 'ig-' + it['id'] + '.webp')
    if os.path.exists(path):
        return False
    try:
        img = Image.open(io.BytesIO(get(f"https://www.instagram.com/p/{it['id']}/media/?size=l", binary=True)))
        crop_save(img, path, *((270, 480) if it['c'] != 'sorti' else (360, 450)))
        return True
    except Exception as e:
        print('no Instagram cover for', it['id'], '-', e, file=sys.stderr)
        return False


def fmt_short(n):
    if n >= 1e6:
        return f'{n / 1e6:.2f}'.rstrip('0').rstrip('.') + 'M'
    return f'{round(n / 1e3)}K' if n >= 1e3 else str(n)


def main():
    site = json.load(open(os.path.join(DATA, 'site.json'), encoding='utf8'))
    cache = json.load(open(os.path.join(DATA, 'youtube.json'), encoding='utf8'))
    failed = []
    for c in site['ch']:
        if not c.get('yt'):
            continue
        try:
            items, subs = scrape(c['yt'])
            if not items:
                raise RuntimeError('empty channel list')
            old = {i['id']: i['v'] for i in cache['items'].get(c['key'], [])}
            if sum(old.values()) > 0 and not any(i['v'] for i in items):
                raise RuntimeError('every view count read as 0; YouTube changed its page again')
            for i in items:
                if not i['v'] and old.get(i['id']):
                    i['v'] = old[i['id']]  # a single missing count keeps yesterday's number
            cache['items'][c['key']] = items
            subs = subs or subscribers(c['yt'])
            if subs:  # still missing: keep the last known count
                cache['subs'][c['key']] = subs
        except Exception as e:
            failed.append(c['key']); print('kept old data for', c['key'], '-', e, file=sys.stderr)
    if len(failed) == sum(1 for c in site['ch'] if c.get('yt')):
        sys.exit('YouTube returned nothing for every channel; leaving the site unchanged.')

    new_thumbs = sum(thumb(it) for k in cache['items'] for it in cache['items'][k])
    new_thumbs += sum(ig_thumb(it) for it in site['ig'])

    items = []
    for key in site['order']:
        items += [dict(c=key, s='ig', **{f: i[f] for f in ('id', 't', 'v', 'k')}) for i in site['ig'] if i['c'] == key]
        items += [dict(c=key, s='yt', **i) for i in cache['items'].get(key, [])]

    for c in site['ch']:
        facts = []
        if c.get('ig_followers'):
            facts.append([f"{c['ig_followers']:,}", 'Instagram followers'])
        subs = cache['subs'].get(c['key'])
        if subs and subs >= 50:
            facts.append([f'{subs:,}', 'subscribers'])
        lives = sum(1 for i in items if i['c'] == c['key'] and i['k'] == 'live')
        if lives:
            facts.append([str(lives), 'live streams'])
        c['facts'] = facts

    views = sum(i['v'] for i in items); top = max(i['v'] for i in items)
    today = datetime.now(timezone.utc)
    yt_date = f'{today.day} {MONTHS[today.month - 1]} {today.year}'
    igd = datetime.strptime(site['ig_counted'], '%Y-%m-%d')
    ig_date = f'{igd.day} {MONTHS[igd.month - 1]} {igd.year}'
    asof = (f'Public view counts. YouTube updates every day, last on {yt_date}. Instagram last counted on {ig_date}.'
            if yt_date != ig_date else f'Public view counts from YouTube and Instagram, counted on {yt_date}.')

    data = dict(ch=[{k: v for k, v in c.items() if k not in ('yt', 'ig_followers')} for c in site['ch']],
                items=items, ten=site['ten'], prints=site['prints'])
    page = open(os.path.join(ROOT, 'scripts', 'template.html'), encoding='utf8').read()
    page = page.replace('/*DATA*/', json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/'))
    for k, v in {'__NCH__': str(len(site['ch'])), '__NITEMS__': str(len(items)),
                 '__VIEWS__': f'{int(views / 1e5) / 10:.1f}M+', '__TOP__': fmt_short(top),
                 '__NPRINT__': str(len(site['prints'])), '__ASOF__': asof}.items():
        page = page.replace(k, v)
    open(os.path.join(ROOT, 'index.html'), 'w', encoding='utf8').write(page)
    json.dump(cache, open(os.path.join(DATA, 'youtube.json'), 'w', encoding='utf8'), ensure_ascii=False, indent=1)
    print(f'{len(items)} items, {views:,} views, top {top:,}, {new_thumbs} new thumbnails, kept old data for: {failed or "none"}')


if __name__ == '__main__':
    main()
