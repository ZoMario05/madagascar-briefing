"""Build the Madagascar Briefing website into ./public.

Content lives in ./content:
  site.json            site settings (tagline, links, beehiiv subscribe form)
  editions.json        list of weekly editions (newest first)
  editions/<slug>.html body of each edition
  stories.json         stories that run over several editions (links between topics)
  in-depth.json        list of In Depth pieces (newest first)
  in-depth/<slug>.html body of each piece
Static files in ./static are copied as they are.

Run:  python3 build.py
"""
import json, os, shutil, re, html, hashlib
from datetime import date, datetime, timezone
from email.utils import format_datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
C = os.path.join(ROOT, 'content')
OUT = os.path.join(ROOT, 'public')

site = json.load(open(os.path.join(C, 'site.json')))
editions = json.load(open(os.path.join(C, 'editions.json')))
pieces = json.load(open(os.path.join(C, 'in-depth.json')))
stories = json.load(open(os.path.join(C, 'stories.json')))
editions.sort(key=lambda e: e['date'], reverse=True)
pieces.sort(key=lambda p: p['date'], reverse=True)
URL = site['url']
esc = html.escape


def asset_version(name):
    """Short content hash, so a changed stylesheet is never served from an old cache."""
    return hashlib.md5(open(os.path.join(ROOT, 'static', name), 'rb').read()).hexdigest()[:8]


CSS_V = {n: asset_version(n) for n in ('style.css', 'chrome.css', 'subscribe.css')}


# Topic pages: crawlable addresses for the five topics (/topic/<slug>), with a short intro each.
TOPIC_SLUGS = {'macro': 'macro-policy', 'politics': 'politics-power', 'energy': 'energy',
               'currency-trade': 'currency-trade', 'commodities': 'commodities'}
TOPIC_INFO = {
    'macro': ("Madagascar's economy and economic policy",
              "Madagascar's economy and economic policy: the IMF programme, the budget, taxes, inflation and the central bank, explained every week."),
    'politics': ("Madagascar's politics and power",
                 "Politics and power in Madagascar: the transition, Parliament, the courts, the referendum and what they mean for the economy and investors."),
    'energy': ("Madagascar's energy and power supply",
               "Energy in Madagascar: JIRAMA, power cuts, fuel prices, power plants and the reforms that decide what electricity costs."),
    'currency-trade': ("Madagascar's ariary, markets and trade",
                       "The ariary, exchange rates, inflation and trade in Madagascar: where the currency is going and what it means for prices and business."),
    'commodities': ("Madagascar's commodities, mining and critical minerals",
                    "Madagascar's commodities and mining: vanilla, nickel, cobalt, graphite, ilmenite, rare earths and the projects behind the export numbers."),
}


def topic_url(k):
    return f'/topic/{TOPIC_SLUGS.get(k, k)}'


def image_size(src):
    """Width and height of a JPEG, PNG or WebP under static/, read from the file header (no extra packages).
    Returns None when the file is missing or of another kind."""
    p = os.path.join(ROOT, 'static', src.lstrip('/'))
    try:
        with open(p, 'rb') as f:
            head = f.read(32)
            if head[:8] == b'\x89PNG\r\n\x1a\n':
                return int.from_bytes(head[16:20], 'big'), int.from_bytes(head[20:24], 'big')
            if head[:4] == b'RIFF' and head[8:12] == b'WEBP':
                if head[12:16] == b'VP8X':
                    return 1 + int.from_bytes(head[24:27], 'little'), 1 + int.from_bytes(head[27:30], 'little')
                return None
            if head[:2] != b'\xff\xd8':
                return None
            f.seek(2)
            while True:
                b = f.read(1)
                while b and b != b'\xff':
                    b = f.read(1)
                while b == b'\xff':
                    b = f.read(1)
                if not b:
                    return None
                marker = b[0]
                if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                    continue
                length = int.from_bytes(f.read(2), 'big')
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    seg = f.read(5)
                    return int.from_bytes(seg[3:5], 'big'), int.from_bytes(seg[1:3], 'big')
                f.seek(length - 2, 1)
    except OSError:
        return None


def fill_alts(body, fallback):
    """Give every image with an empty alt text a description: the story headline it sits under,
    or the edition title. Screen readers and image search both read it.
    Also give each local image its width and height, so the page does not jump while photos load."""
    out, last = [], fallback
    for part in re.split(r'(<h3[^>]*>.*?</h3>|<img\b[^>]*>)', body, flags=re.S):
        if part.startswith('<h3'):
            t = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', '', part))).strip()
            if t and t.lower() != 'our take':
                last = t
        elif part.startswith('<img'):
            if re.search(r'alt=""', part):
                part = part.replace('alt=""', f'alt="{esc(last)}"', 1)
            src = re.search(r'src="(/[^"]+)"', part)
            if src and ' width=' not in part:
                size = image_size(src.group(1))
                if size:
                    part = re.sub(r'\s*/?>$', f' width="{size[0]}" height="{size[1]}" decoding="async">', part)
        out.append(part)
    return ''.join(out)


# Search words per topic: used in each page's structured data ("keywords" / "about"), never as hidden text.
BASE_KEYWORDS = ['Madagascar', 'Madagascar economy', 'Madagascar business', 'Madagascar policy']
TOPIC_KEYWORDS = {
    'macro': ['Madagascar IMF programme', 'Madagascar budget', 'Madagascar inflation', 'Madagascar central bank'],
    'politics': ['Madagascar politics', 'Madagascar political transition', 'Madagascar governance'],
    'energy': ['Madagascar energy', 'JIRAMA', 'Madagascar electricity', 'Madagascar fuel prices'],
    'currency-trade': ['ariary', 'Madagascar exchange rate', 'Madagascar trade', 'Madagascar market'],
    'commodities': ['Madagascar commodities', 'Madagascar mining', 'Madagascar critical minerals',
                    'Madagascar rare earths', 'Madagascar vanilla', 'Madagascar nickel'],
}
MADAGASCAR = {"@type": "Country", "name": "Madagascar", "sameAs": "https://en.wikipedia.org/wiki/Madagascar"}


def keywords_for(topics, text=None):
    """Base words plus the topic words. With the page text, a topic word is kept only if the page really talks
    about it (e.g. 'Madagascar rare earths' only where rare earths are mentioned)."""
    out = list(BASE_KEYWORDS)
    low = re.sub(r'<[^>]+>', ' ', text).lower() if text else None
    for t in topics:
        for k in TOPIC_KEYWORDS.get(t, []):
            core = k.lower().replace('madagascar', '').replace('programme', '').strip()
            if k not in out and (low is None or core in low):
                out.append(k)
    return out


def breadcrumb_ld(items):
    return {"@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [{"@type": "ListItem", "position": i + 1, "name": n, "item": URL + u}
                                for i, (n, u) in enumerate(items)]}


ORG_LD = {"@context": "https://schema.org", "@type": "Organization", "@id": f"{URL}/#organization",
          "name": site['name'], "url": URL + '/', "logo": f"{URL}/brand/icon-512.png",
          "email": site['email'], "description": site['tagline'],
          "sameAs": [site['linkedin'], site['youtube']], "areaServed": MADAGASCAR,
          "knowsLanguage": ["en", "fr", "mg"],
          "knowsAbout": ["Madagascar economy", "Madagascar economic policy", "Madagascar politics",
                         "Madagascar commodities", "Madagascar mining", "Madagascar critical minerals and rare earths",
                         "Madagascar energy", "the ariary and Madagascar's markets", "field research in Madagascar",
                         "market research in Madagascar"]}


def ld_script(obj):
    return f'<script type="application/ld+json">{json.dumps(obj, ensure_ascii=False)}</script>'


def nice_date(d):
    d = date.fromisoformat(d)
    return f"{d.day} {d.strftime('%B %Y')}"


def short_date(d):
    d = date.fromisoformat(d)
    return f"{d.day} {d.strftime('%b %Y')}"


def body_of(kind, slug):
    return open(os.path.join(C, kind, slug + '.html')).read()


def subscribe_widget(dark=True):
    """beehiiv embedded subscribe form (works on beehiiv's free plan).

    beehiiv's loader takes a few seconds (script, then config, then iframe). So the page
    draws a look-alike of the form straight away (.sub-ghost, same size and style), and
    swaps it for the real beehiiv form the moment that one has loaded. Nothing moves.
    """
    form = site.get('beehiiv_form_id')
    if form:
        return (f'<div class="subscribe-embed" data-state="loading">'
                f'<div class="sub-ghost" aria-hidden="true"><div class="box">'
                f'<input type="email" placeholder="Enter your email" tabindex="-1" readonly>'
                f'<span class="btn">Subscribe free</span></div></div>'
                f'<script async src="https://subscribe-forms.beehiiv.com/v3/loader.js" '
                f'data-beehiiv-form="{esc(form)}"></script>'
                f'<noscript><a class="btn btn-dark" href="mailto:{site["email"]}?subject=Subscribe">Subscribe by email</a></noscript></div>')
    return ('<div class="subscribe-fallback"><a class="btn btn-dark" href="/subscribe">Subscribe free</a></div>')


def subscribe_head():
    """Start beehiiv's downloads at the top of the page, and swap the look-alike form
    for the real one as soon as beehiiv reports it is drawn."""
    form = esc(site.get('beehiiv_form_id') or '')
    return f'''<link rel="preconnect" href="https://subscribe-forms.beehiiv.com">
<link rel="preload" as="script" href="https://subscribe-forms.beehiiv.com/v3/loader.js">
<link rel="preload" as="fetch" crossorigin="anonymous" href="https://subscribe-forms.beehiiv.com/api/v3/forms/{form}">
<script>
(function(){{
  function ready(box){{box.setAttribute('data-state','ready');}}
  function check(box){{
    var f=box.querySelector('iframe');
    if(!f) return;
    var w=f.parentNode;
    if(f.getAttribute('data-bhv-sized')||(w&&w.style.height!=='0px'&&w.style.height!=='0')) ready(box);
  }}
  /* beehiiv hides its form from visitors who already subscribed on this browser (a cookie it sets
     after a signup). Say so, and let them sign up another address. */
  var PUB='{site.get("beehiiv_publication_id","")}';
  function subscribed(box){{
    if(box.getAttribute('data-state')==='subscribed') return;
    box.setAttribute('data-state','subscribed');
    var g=box.querySelector('.sub-ghost'); if(!g) return;
    g.removeAttribute('aria-hidden');
    g.innerHTML='<div class="box done"><span class="tick" aria-hidden="true">✓</span><span class="msg">You\u2019re subscribed. Thanks for reading.</span><button type="button" class="again">Add another email</button></div>';
    g.querySelector('.again').addEventListener('click',function(){{
      document.cookie='bhv_'+PUB+'_subscribed=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/';
      location.reload();
    }});
  }}
  document.addEventListener('beehiiv:form-suppressed',function(e){{
    var box=e.target&&e.target.closest&&e.target.closest('.subscribe-embed'); if(box) subscribed(box);
  }});
  function watch(){{
    document.querySelectorAll('.subscribe-embed[data-state="loading"]').forEach(function(box){{
      var mo=new MutationObserver(function(){{check(box); if(box.getAttribute('data-state')==='ready') mo.disconnect();}});
      mo.observe(box,{{subtree:true,childList:true,attributes:true,attributeFilter:['style','data-bhv-sized']}});
      /* beehiiv never loaded (blocked or offline): turn the look-alike into a working link */
      setTimeout(function(){{
        var sc=box.querySelector('script[data-bhv-suppressed]'); if(sc){{ subscribed(box); return; }}
        if(box.getAttribute('data-state')!=='loading') return;
        box.setAttribute('data-state','fallback');
        var g=box.querySelector('.sub-ghost'); if(!g) return;
        g.removeAttribute('aria-hidden');
        g.innerHTML='<a class="btn btn-dark" href="mailto:{site["email"]}?subject=Subscribe">Subscribe by email</a>';
      }},12000);
    }});
  }}
  if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',watch); else watch();
}})();
</script>'''


NAV = [('/', 'Home', 'home'), ('/archive', 'Archive', 'archive'), ('/in-depth/', 'In Depth', 'in-depth'),
       ('/authors', 'Authors', 'authors'), ('/work-with-us', 'Work with us', 'work')]


def header_html(active=None):
    links = ''.join(f'<a href="{h}"' + (' aria-current="page"' if k == active else '') + f'>{l}</a>' for h, l, k in NAV)
    return f'''<header class="site-head">
  <div class="row1">
    <a class="wordmark" href="/">{esc(site['name'])}</a>
    <div class="right"><a class="head-sub" href="/subscribe">Subscribe</a></div>
  </div>
  <nav class="site-nav" aria-label="Main">{links}</nav>
</header>'''


def footer_html():
    return f'''<footer class="site-foot">
  <div class="in">
    <div class="f-brand">
      <p class="brand">{esc(site['name'])}</p>
      <p>{esc(site['tagline'])}</p>
    </div>
    <nav class="f-col" aria-label="Explore">
      <p class="f-h">Explore</p>
      <a href="/">Home</a><a href="/archive">Archive</a><a href="/in-depth/">In Depth</a><a href="/authors">Authors</a><a href="/subscribe">Subscribe</a>
    </nav>
    <nav class="f-col" aria-label="Connect">
      <p class="f-h">Connect</p>
      <a href="/work-with-us">Work with us</a>
      <a href="mailto:{site['email']}">Email us</a>
      <a href="{site['linkedin']}" rel="noopener" target="_blank">LinkedIn</a>
      <a href="{site['youtube']}" rel="noopener" target="_blank">YouTube</a>
      <a href="https://trosamg.org" target="_blank">Trosa: Madagascar's debt</a>
    </nav>
    <div class="f-search">
      <p class="f-h">Search</p>
      <form class="search" action="/search" method="get" role="search">
        <input type="search" name="q" placeholder="Search the editions" aria-label="Search the editions">
        <button type="submit">Search</button>
      </form>
    </div>
    <div class="f-base">
      <p>© {datetime.now().year} {esc(site['name'])}</p>
      <a href="mailto:{site['email']}">{site['email']}</a>
    </div>
  </div>
</footer>'''


def page(title, body, *, path, description=None, image=None, og_type='website', active=None, extra_head='',
         seo_title=None, noindex=False):
    description = description or site['tagline']
    image = image or '/brand/share.jpg'
    full_title = seo_title or (f"{title} | {site['name']}" if title != site['name'] else site['name'])
    # shares on LinkedIn, X and WhatsApp show the full search title, not a bare label like "Archive"
    share_title = re.sub(r'\s*\|\s*' + re.escape(site['name']) + r'$', '', full_title)
    canon = URL + (path if path != '/' else '/')
    if noindex:
        extra_head = '<meta name="robots" content="noindex, follow">\n' + extra_head

    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(full_title)}</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{canon}">
<meta property="og:site_name" content="{esc(site['name'])}">
<meta property="og:title" content="{esc(share_title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:type" content="{og_type}">
<meta property="og:url" content="{canon}">
<meta property="og:image" content="{URL}{image}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{esc(share_title)}">
<meta name="twitter:description" content="{esc(description)}">
<meta name="twitter:image" content="{URL}{image}">
<link rel="icon" type="image/png" sizes="32x32" href="/brand/icon-32.png">
<link rel="apple-touch-icon" href="/brand/icon-180.png">
<meta name="theme-color" content="#1E2B22">
<link rel="alternate" type="application/rss+xml" title="{esc(site['name'])}" href="/feed.xml">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=EB+Garamond:ital,wght@0,400;0,500;0,600;0,700;1,400&family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/style.css?v={CSS_V['style.css']}">
<link rel="stylesheet" href="/chrome.css?v={CSS_V['chrome.css']}">
<script>/* the site used to run on beehiiv; remove any background worker it left in returning visitors' browsers */
if('serviceWorker' in navigator){{navigator.serviceWorker.getRegistrations().then(function(rs){{rs.forEach(function(r){{r.unregister();}});}}).catch(function(){{}});}}</script>
{subscribe_head() if 'data-beehiiv-form=' in body else ''}
{extra_head}
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
{header_html(active)}
<div id="main">
{body}
</div>
{footer_html()}
</body>
</html>
'''


def write(rel, text):
    p = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, 'w').write(text)


def card(e):
    tp = ' '.join(e.get('topics', []))
    return (f'<a class="card" href="/p/{e["slug"]}" data-topics="{tp}">'
            f'<img src="/covers/{e["slug"]}.jpg" alt="{esc(e["title"])}" loading="lazy" width="1200" height="630">'
            f'<span class="t">{esc(e["title"])}</span><span class="d">{short_date(e["date"])}</span></a>')


def piece_photo(p):
    return p.get('photo') or f'/covers/{p.get("edition", "")}.jpg'


# ---------- stories: links between the same topic in different editions ----------
def plain(s):
    s = html.unescape(re.sub(r'<[^>]+>', '', s)).replace('\u2019', "'").replace('\u2018', "'")
    return re.sub(r'\s+', ' ', s).strip()


def anchor(s):
    return re.sub(r'[^a-z0-9]+', '-', plain(s).lower().replace("'", '')).strip('-')[:60].strip('-')


TOPIC_RE = r'<h3>(?!\s*(?:<strong>)?\s*our take)(.*?)</h3>|<li>(?=<p>\s*<strong>)(.*?)</li>'


def topics_in(body):
    """Every topic of an edition: its headline (or, in Other news, its bold opening), its anchor and its place."""
    out, seen = [], set()
    for m in re.finditer(TOPIC_RE, body, re.S | re.I):
        is_li = m.group(1) is None
        label = plain(m.group(1) if not is_li else re.search(r'<strong>(.*?)</strong>', m.group(2), re.S).group(1)).rstrip('. ')
        a = anchor(label) or 'topic'
        if a[0].isdigit():
            a = 'n-' + a
        while a in seen:
            a += '-2'
        seen.add(a)
        out.append({'label': label, 'anchor': a, 'li': is_li, 'start': m.start(), 'end': m.end()})
    return out


def link_stories():
    """Resolve content/stories.json: find each topic in its edition. Stops the build when one is not found,
    so a link on the site can never point to nothing."""
    found = {e['slug']: topics_in(body_of('editions', e['slug'])) for e in editions}
    by_topic = {}
    for s in stories:
        for it in s['items']:
            want, li = it['find'], it['find'].startswith('li:')
            key = plain(want[3:] if li else want).lower()
            hits = [t for t in found[it['edition']] if t['li'] == li and t['label'].lower().startswith(key)]
            if len(hits) != 1:
                raise SystemExit(f"stories.json: '{want}' matches {len(hits)} topics in {it['edition']}")
            it['topic'] = hits[0]
            by_topic.setdefault((it['edition'], hits[0]['anchor']), []).append(s)
    return found, by_topic


FOUND, BY_TOPIC = link_stories()
EDITION = {e['slug']: e for e in editions}


def story_box(slug, topic, limit):
    """'Follow this story': the same story in other editions, newest first."""
    groups = ''
    shown = set()
    threads = BY_TOPIC.get((slug, topic['anchor']), [])
    for s in threads:
        items = sorted(s['items'], key=lambda i: EDITION[i['edition']]['date'])
        here = next(i for i, it in enumerate(items) if it['edition'] == slug and it['topic']['anchor'] == topic['anchor'])
        near = [(abs(i - here), i, it) for i, it in enumerate(items)
                if it['edition'] != slug and (it['edition'], it['topic']['anchor']) not in shown]
        near = [(i, it) for _, i, it in sorted(near, key=lambda x: (x[0], -x[1]))[:limit]]
        if not near:
            continue
        rows = ''
        for i, it in sorted(near, key=lambda x: -x[0]):
            e = EDITION[it['edition']]
            shown.add((it['edition'], it['topic']['anchor']))
            rows += (f'<li><a href="/p/{e["slug"]}#{it["topic"]["anchor"]}">{esc(it["line"], quote=False)}</a>'
                     f'<span class="when">{short_date(e["date"])} · {esc(e["title"])}</span></li>')
        groups += f'<p class="story">{esc(s["name"], quote=False)}</p><ul>{rows}</ul>'
    return f'<aside class="follow" aria-label="Follow this story"><p class="f-label">Follow this story</p>{groups}</aside>' if groups else ''


def with_links(slug):
    """An edition's body with an anchor on every topic, the contents list linked to them,
    and a 'Follow this story' box after each topic that runs over several editions."""
    body = body_of('editions', slug)
    tops = FOUND[slug]
    out, pos = '', 0
    for n, t in enumerate(tops):
        out += body[pos:t['start']]
        piece = body[t['start']:t['end']]
        box = story_box(slug, t, 4)
        if t['li']:
            out += piece.replace('<li>', f'<li id="{t["anchor"]}">', 1)[:-5] + box + '</li>'
            pos = t['end']
            continue
        out += piece.replace('<h3>', f'<h3 id="{t["anchor"]}">', 1)
        # the topic ends where the next topic or the next section begins
        stop = min([x for x in (body.find('<h2 class="band"', t['end']),
                                body.rfind('<div class="item">', t['end'], tops[n + 1]['start']) if n + 1 < len(tops) else -1)
                    if x > -1] or [len(body)])
        out += body[t['end']:stop] + (box + '\n' if box else '')
        pos = stop
    out += body[pos:]
    # contents list: link each line to its topic
    m = re.search(r'id="in-this-edition".*?</ul>', out, re.S | re.I)
    if m:
        def line(p):
            text = plain(p.group(1)).lower()
            for t in tops:
                lab = t['label'].lower()
                if not t['li'] and (text == lab or text.rstrip('.') == lab.rstrip('.') or text.startswith(lab + ':')):
                    return f'<p><a href="#{t["anchor"]}">{p.group(1)}</a></p>'
            return p.group(0)
        out = out[:m.start()] + re.sub(r'<p>((?:(?!<a |</p>).)*)</p>', line, m.group(0), flags=re.S) + out[m.end():]
    return out


# ---------- home ----------
def home():
    latest, rest = editions[0], editions[1:]
    chips = '<button class="chip" type="button" data-topic="all" aria-pressed="true">All</button>' + ''.join(
        f'<button class="chip" type="button" data-topic="{k}" aria-pressed="false">{esc(v)}</button>'
        for k, v in site['topics'].items())
    indepth = ''
    if pieces:
        data = json.dumps([{'href': f'/in-depth/{p["slug"]}', 'title': p['title'], 'dek': p['dek'],
                            'topic': site['topics'].get(p['topic'], p['topic']), 'time': f'{p.get("minutes", 8)} min',
                            'photo': piece_photo(p)} for p in pieces[:6]])
        indepth = f'''
<section class="indepth-block" aria-labelledby="id-h">
  <div class="head">
    <div><p class="kicker">In Depth</p><h2 class="section-title" id="id-h">The story behind the week</h2></div>
    <div class="id-controls"><button class="pill" type="button" id="id-play">Pause</button><a class="readlink" href="/in-depth">All In Depth pieces →</a></div>
  </div>
  <div class="id-grid">
    <a class="id-main" id="id-main" href="#"><div class="over"><span class="id-topic" id="id-topic"></span><span class="t" id="id-title"></span><span class="d" id="id-dek"></span></div></a>
    <div class="id-side" id="id-side"></div>
  </div>
</section>
<script>
(function(){{
  var P={data}, i=0, playing=P.length>1, t;
  var main=document.getElementById('id-main'), side=document.getElementById('id-side'), btn=document.getElementById('id-play');
  if(P.length<2) btn.style.display='none';
  function show(){{
    var p=P[i]; main.href=p.href; main.style.backgroundImage='url('+p.photo+')';
    document.getElementById('id-topic').textContent=p.topic+' · '+p.time;
    document.getElementById('id-title').textContent=p.title;
    document.getElementById('id-dek').textContent=p.dek;
    side.innerHTML='';
    for(var k=1;k<=Math.min(3,P.length-1);k++){{
      (function(j){{
        var b=document.createElement('button'); b.type='button';
        b.innerHTML='<span class="tp"></span><span class="tt"></span>';
        b.firstChild.textContent=P[j].topic+' · '+P[j].time; b.lastChild.textContent=P[j].title;
        b.onclick=function(){{i=j;show();restart();}}; side.appendChild(b);
      }})((i+k)%P.length);
    }}
  }}
  function restart(){{clearInterval(t); if(playing) t=setInterval(function(){{i=(i+1)%P.length;show();}},6000);}}
  btn.onclick=function(){{playing=!playing; btn.textContent=playing?'Pause':'Play'; restart();}};
  show(); restart();
}})();
</script>'''
    body = f'''
<section class="band-hero">
  <div class="wrap">
    <div class="intro"><h1>{esc(site['name'])}</h1><p>{esc(site['tagline'])}</p>
      <p class="intro-more">We analyse the forces shaping Madagascar's economy: public finance, debt, the ariary, energy, commodities and policy. Through our weekly Briefing and local research, we explain what is changing, why it matters and what to watch next.</p></div>
    <div class="sub"><p class="sub-lead">Get the weekly Briefing by email.</p>{subscribe_widget()}</div>
  </div>
</section>
<main class="home wrap">
<section aria-labelledby="tw-h">
  <p class="kicker" id="tw-h">This week</p>
  <div class="featured">
    <a class="cover" href="/p/{latest['slug']}"><img src="/covers/{latest['slug']}.jpg" alt="{esc(latest['title'])}" width="1200" height="630"></a>
    <div>
      <p class="meta">{nice_date(latest['date'])}</p>
      <h2><a href="/p/{latest['slug']}">{esc(latest['title'])}</a></h2>
      <p class="dek">{esc(latest['subtitle'])}</p>
      <a class="readlink" href="/p/{latest['slug']}">Read this week's edition →</a>
    </div>
  </div>
</section>
{indepth}
<section aria-labelledby="pe-h">
  <div class="grid-head"><h2 class="section-title" id="pe-h">Past editions</h2><div class="chips" role="group" aria-label="Filter by topic">{chips}</div></div>
  <div class="cards" id="cards">{''.join(card(e) for e in rest)}</div>
  <p style="margin-top:28px"><a class="readlink" href="/archive">All editions →</a></p>
  <p class="post-topics topic-browse home-topics"><span>Browse by topic:</span>{''.join(f'<a href="{topic_url(k)}">{esc(v)}</a>' for k, v in site['topics'].items())}</p>
</section>
</main>
<script>
document.querySelectorAll('.chip').forEach(function(c){{c.addEventListener('click',function(){{
  var t=c.dataset.topic;
  document.querySelectorAll('.chip').forEach(function(x){{x.setAttribute('aria-pressed',x===c?'true':'false');}});
  document.querySelectorAll('#cards .card').forEach(function(k){{k.hidden=!(t==='all'||(' '+k.dataset.topics+' ').indexOf(' '+t+' ')>-1);}});
}});}});
</script>'''
    website_ld = {"@context": "https://schema.org", "@type": "WebSite", "@id": f"{URL}/#website",
                  "name": site['name'], "url": URL + '/', "inLanguage": "en",
                  "publisher": {"@id": f"{URL}/#organization"}}
    write('index.html', page(site['name'], body, path='/', active='home',
                             seo_title=f"{site['name']}: economic research and intelligence",
                             description=("Independent economic research and intelligence on Madagascar: public finance, debt, "
                                          "the ariary, energy and commodities. Weekly analysis and local research."),
                             extra_head=ld_script(ORG_LD) + '\n' + ld_script(website_ld)))


# ---------- edition pages ----------
def edition_pages():
    for i, e in enumerate(editions):
        newer = editions[i - 1] if i > 0 else None
        older = editions[i + 1] if i + 1 < len(editions) else None
        nav = '<nav class="post-nav" aria-label="More editions">'
        nav += (f'<a href="/p/{older["slug"]}">← Older<span class="t">{esc(older["title"])}</span></a>' if older else '<span></span>')
        nav += (f'<a class="next" href="/p/{newer["slug"]}">Newer →<span class="t">{esc(newer["title"])}</span></a>' if newer else '<span></span>')
        nav += '</nav>'
        author = e.get('author', 'ZO Mario')
        topics = e.get('topics', [])
        ld = json.dumps({"@context": "https://schema.org", "@type": "NewsArticle",
                         "headline": e.get('seo_title', e['title']), "alternativeHeadline": e['title'],
                         "description": e.get('seo_description', e['subtitle']), "datePublished": e['date'],
                         "dateModified": e.get('updated', e['date']), "inLanguage": "en",
                         "articleSection": [site['topics'][t] for t in topics if t in site['topics']],
                         "image": [f"{URL}/covers/{e['slug']}.jpg"],
                         "author": [{"@type": "Person", "name": author, "url": f"{URL}/authors"}],
                         "publisher": {"@type": "Organization", "@id": f"{URL}/#organization", "name": site['name'],
                                       "logo": {"@type": "ImageObject", "url": f"{URL}/brand/icon-512.png"}},
                         "isPartOf": {"@id": f"{URL}/#website"},
                         "keywords": keywords_for(topics, body_of('editions', e['slug'])), "about": MADAGASCAR, "spatialCoverage": MADAGASCAR,
                         "mainEntityOfPage": f"{URL}/p/{e['slug']}"}, ensure_ascii=False)
        tags = ''.join(f'<a href="{topic_url(t)}">{esc(site["topics"][t])}</a>' for t in topics if t in site['topics'])
        tags = f'<p class="post-topics">{tags}</p>' if tags else ''
        # related editions: most topics in common, then newest; skip the two already linked as older/newer
        linked = {x['slug'] for x in (newer, older) if x}
        related = sorted((x for x in editions if x['slug'] != e['slug'] and x['slug'] not in linked),
                         key=lambda x: (len(set(x.get('topics', [])) & set(topics)), x['date']), reverse=True)[:3]
        rel = (f'<section class="related" aria-labelledby="rel-h"><h2 id="rel-h">More on these topics</h2>'
               f'<div class="cards">{"".join(card(x) for x in related)}</div></section>') if related else ''
        body = f'''
<article class="post">
  <header class="post-head">
    <h1>{esc(e['title'])}</h1>
    <p class="dek">{esc(e['subtitle'])}</p>
    <p class="byline"><a href="/authors">{esc(author)}</a> · <time datetime="{e['date']}">{nice_date(e['date'])}</time></p>
    {tags}
  </header>
  <figure class="post-cover"><img src="/covers/{e['slug']}.jpg" alt="{esc(e['title'])}" width="1200" height="630"></figure>
  <div class="body">
{fill_alts(with_links(e['slug']), e['title'])}
  </div>
  <aside class="sub-box"><h2>Get it every week</h2><p>{esc(site['newsletter_tagline'])} By email.</p>{subscribe_widget()}</aside>
  {nav}
  {rel}
</article>'''
        write(f'p/{e["slug"]}.html', page(e['title'], body, path=f'/p/{e["slug"]}',
                                         description=e.get('seo_description', e['subtitle']),
                                         seo_title=e.get('seo_title'),
                                         image=f'/covers/{e["slug"]}.jpg', og_type='article', active='archive',
                                         extra_head=f'<script type="application/ld+json">{ld}</script>\n'
                                                    + ld_script(breadcrumb_ld([('Home', '/'), ('Archive', '/archive'),
                                                                               (e['title'], f'/p/{e["slug"]}')])) +
                                                    f'\n<meta property="article:published_time" content="{e["date"]}">'))


# ---------- in depth ----------
def indepth_pages():
    items = ''.join(
        f'<li><a href="/in-depth/{p["slug"]}"><img src="{piece_photo(p)}" alt="" loading="lazy">'
        f'<div><div class="d">{esc(site["topics"].get(p["topic"], p["topic"]))} · {short_date(p["date"])} · {p.get("minutes", 8)} min</div>'
        f'<div class="t">{esc(p["title"])}</div><div class="s">{esc(p["dek"])}</div></div></a></li>' for p in pieces)
    inner = f'<ul class="list">{items}</ul>' if pieces else (
        '<div class="empty"><p style="margin:0 0 8px"><strong>The first pieces are on their way.</strong></p>'
        '<p style="margin:0">In Depth takes one subject from the weekly edition and tells the whole story: '
        'what came before, what is happening now, and what could come next.</p></div>')
    body = f'''<main class="page wrap"><header class="page-head"><h1>In Depth</h1>
<p>The full story behind the week: one subject at a time, with the background, the facts and what could come next.</p></header>
{inner}</main>'''
    # GitHub Pages serves this folder at /in-depth/ (it redirects /in-depth there), so that is the canonical address.
    # Until the first piece is up the page is kept out of search results.
    write('in-depth/index.html', page('In Depth', body, path='/in-depth/', active='in-depth', noindex=not pieces,
                                      description=("In Depth: the full story behind Madagascar's economic and political news, "
                                                   "one subject at a time, with the background, the facts and what could come next.")))
    for p in pieces:
        ed = next((e for e in editions if e['slug'] == p.get('edition')), None)
        src = f' · From <a href="/p/{ed["slug"]}">{esc(ed["title"])}</a>' if ed else ''
        credit = f'<span class="credit">{esc(p["photo_credit"])}</span>' if p.get('photo_credit') else ''
        topic = esc(site['topics'].get(p['topic'], p['topic']))
        body = f'''
<header class="article-hero" style="background-image:url('{piece_photo(p)}')">{credit}
  <div class="over"><div class="in">
    <p class="kick">In Depth · {topic}</p>
    <h1>{esc(p['title'])}</h1>
    <p class="dek">{esc(p['dek'])}</p>
    <p class="by">{esc(p.get('author', 'ZO Mario'))} · {nice_date(p['date'])} · {p.get('minutes', 8)} min read{src}</p>
  </div></div>
</header>
<article class="article">
{fill_alts(body_of('in-depth', p['slug']), p['title'])}
<aside class="sub-box" style="font-family:var(--sans);font-size:16px"><h2>Every week, by email</h2><p>{esc(site['newsletter_tagline'])}</p>{subscribe_widget()}</aside>
</article>'''
        piece_ld = {"@context": "https://schema.org", "@type": "Article", "headline": p['title'],
                    "description": p['dek'], "datePublished": p['date'], "dateModified": p.get('updated', p['date']),
                    "inLanguage": "en", "image": [URL + piece_photo(p)] if piece_photo(p).startswith('/') else [piece_photo(p)],
                    "author": [{"@type": "Person", "name": p.get('author', 'ZO Mario'), "url": f"{URL}/authors"}],
                    "publisher": {"@id": f"{URL}/#organization"}, "about": MADAGASCAR,
                    "keywords": keywords_for(p.get('topics', []), body_of('in-depth', p['slug'])), "mainEntityOfPage": f"{URL}/in-depth/{p['slug']}"}
        write(f'in-depth/{p["slug"]}.html', page(p['title'], body, path=f'/in-depth/{p["slug"]}', description=p['dek'],
                                                 image=piece_photo(p), og_type='article', active='in-depth',
                                                 extra_head=ld_script(piece_ld) + '\n' + ld_script(breadcrumb_ld(
                                                     [('Home', '/'), ('In Depth', '/in-depth/'),
                                                      (p['title'], f'/in-depth/{p["slug"]}')]))))


# ---------- other pages ----------
def other_pages():
    def list_items(eds):
        return ''.join(
            f'<li><a href="/p/{e["slug"]}"><img src="/covers/{e["slug"]}.jpg" alt="{esc(e["title"])}" loading="lazy" width="1200" height="630">'
            f'<div><div class="d">{nice_date(e["date"])}</div><div class="t">{esc(e["title"])}</div>'
            f'<div class="s">{esc(e["subtitle"])}</div></div></a></li>' for e in eds)

    topic_links = ''.join(f'<a href="{topic_url(k)}">{esc(v)}</a>' for k, v in site['topics'].items())
    browse = f'<p class="post-topics topic-browse"><span>Browse by topic:</span>{topic_links}</p>'
    write('archive.html', page('Archive', f'''<main class="page wrap"><header class="page-head"><h1>Archive</h1>
<p>Every edition of {esc(site['name'])}, newest first.</p>{browse}</header><ul class="list">{list_items(editions)}</ul></main>''',
                               path='/archive', active='archive', seo_title=f"Archive: every edition | {site['name']}",
                               description=("Every edition of Madagascar Briefing, newest first: weekly analysis of Madagascar's "
                                            "economy, the IMF programme, the budget, the ariary, energy and politics.")))

    # one page per topic, so search engines can reach every edition by subject
    for k, label in site['topics'].items():
        heading, desc = TOPIC_INFO.get(k, (label, site['tagline']))
        eds = [e for e in editions if k in e.get('topics', [])]
        others = ''.join(f'<a href="{topic_url(o)}">{esc(v)}</a>' for o, v in site['topics'].items() if o != k)
        write(f'topic/{TOPIC_SLUGS.get(k, k)}.html', page(label, f'''<main class="page wrap"><header class="page-head">
<p class="kicker">Topic</p><h1>{esc(heading)}</h1><p>{esc(desc)}</p>
<p class="post-topics topic-browse"><span>Other topics:</span>{others}</p></header>
<ul class="list">{list_items(eds)}</ul></main>''', path=topic_url(k), active='archive', description=desc,
                                                       seo_title=f"{heading} | {site['name']}",
                                                       extra_head=ld_script({
                                                           "@context": "https://schema.org", "@type": "CollectionPage",
                                                           "name": heading, "description": desc, "url": URL + topic_url(k),
                                                           "inLanguage": "en", "about": MADAGASCAR,
                                                           "keywords": keywords_for([k]),
                                                           "isPartOf": {"@id": f"{URL}/#website"},
                                                           "mainEntity": {"@type": "ItemList", "itemListElement": [
                                                               {"@type": "ListItem", "position": i + 1,
                                                                "url": f"{URL}/p/{e['slug']}", "name": e['title']}
                                                               for i, e in enumerate(eds)]}}) + '\n' +
                                                           ld_script(breadcrumb_ld([('Home', '/'), ('Archive', '/archive'),
                                                                                    (label, topic_url(k))]))))

    authors = ''.join(
        f'<div class="author"><img src="{a["photo"]}" alt="{esc(a["name"])}, {esc(site["name"])}"><div><h2>{esc(a["name"])}</h2>'
        f'<p>{esc(a["bio"])}</p><a href="{a["linkedin"]}" rel="noopener" target="_blank">LinkedIn</a></div></div>'
        for a in site['authors'])
    people_ld = [{"@context": "https://schema.org", "@type": "Person", "name": a['name'], "description": a['bio'],
                  "image": URL + a['photo'], "url": f"{URL}/authors", "sameAs": [a['linkedin']],
                  "worksFor": {"@type": "Organization", "@id": f"{URL}/#organization", "name": site['name']}}
                 for a in site['authors']]
    write('authors.html', page('Authors', f'''<main class="page wrap"><header class="page-head"><h1>Who writes this</h1>
<p>The people behind the analysis.</p></header>{authors}</main>''', path='/authors', active='authors',
                               description=("Who writes Madagascar Briefing: independent analysts of Madagascar's economy, "
                                            "public policy and business environment."),
                               extra_head='\n'.join(ld_script(x) for x in people_ld)))

    subscribe_page()

    write('404.html', page('Page not found', '''<main class="page wrap"><header class="page-head"><h1>Page not found</h1>
<p>This page does not exist, or it has moved. Try the <a href="/archive">archive</a> or the <a href="/">home page</a>.</p></header></main>''',
                           path='/404', noindex=True, description='This page does not exist on Madagascar Briefing.'))
    # old beehiiv pages that no longer exist here
    for old, to, label in (('login', '/subscribe', 'Subscribe'), ('signup', '/subscribe', 'Subscribe'),
                           ('upgrade', '/subscribe', 'Subscribe'), ('publications', '/archive', 'Archive'),
                           ('s', '/subscribe', 'Subscribe')):  # short link for LinkedIn: madagascarbriefing.com/s
        write(f'{old}.html', page(label, f'<main class="page wrap"><p>Moved. <a href="{to}">Go to {label}</a>.</p></main>',
                                  path=to, extra_head=f'<meta http-equiv="refresh" content="0; url={to}">'))


def feeds():
    now = format_datetime(datetime.now(timezone.utc))
    items = []
    for e in editions:
        d = datetime.fromisoformat(e['date'] + 'T11:00:00+00:00')
        body = body_of('editions', e['slug']).replace('src="/', f'src="{URL}/').replace('href="/', f'href="{URL}/')
        items.append(f'''<item><title>{esc(e['title'])}</title><link>{URL}/p/{e['slug']}</link><guid>{URL}/p/{e['slug']}</guid>
<pubDate>{format_datetime(d)}</pubDate><description>{esc(e['subtitle'])}</description>
<content:encoded><![CDATA[{body}]]></content:encoded></item>''')
    for p in pieces:
        d = datetime.fromisoformat(p['date'] + 'T11:00:00+00:00')
        items.append(f'''<item><title>In Depth: {esc(p['title'])}</title><link>{URL}/in-depth/{p['slug']}</link><guid>{URL}/in-depth/{p['slug']}</guid>
<pubDate>{format_datetime(d)}</pubDate><description>{esc(p['dek'])}</description></item>''')
    write('feed.xml', f'''<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
<title>{esc(site['name'])}</title><link>{URL}/</link><description>{esc(site['newsletter_tagline'])}</description>
<language>en</language><lastBuildDate>{now}</lastBuildDate>
{''.join(items)}
</channel></rss>
''')
    # Sitemap: only pages meant for search results, each with the date it last changed.
    newest = editions[0]['date'] if editions else None
    urls = [('/', newest), ('/archive', newest)]
    if pieces:
        urls.append(('/in-depth/', pieces[0]['date']))
    # Authors changes only when site.json says so; Work with us shows the newest editions, so it changes with them.
    urls += [('/authors', site.get('authors_updated')), ('/work-with-us', newest), ('/subscribe', newest)]
    for k in site['topics']:
        eds = [e for e in editions if k in e.get('topics', [])]
        urls.append((topic_url(k), eds[0]['date'] if eds else None))
    urls += [(f'/p/{e["slug"]}', e.get('updated', e['date'])) for e in editions]
    urls += [(f'/in-depth/{p["slug"]}', p.get('updated', p['date'])) for p in pieces]
    write('sitemap.xml', '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' +
          ''.join(f'<url><loc>{URL}{u}</loc>' + (f'<lastmod>{d}</lastmod>' if d else '') + '</url>\n' for u, d in urls) +
          '</urlset>\n')
    write('robots.txt', f'User-agent: *\nAllow: /\nSitemap: {URL}/sitemap.xml\n')


def work_with_us():
    """The consulting page has its own design; give it the same header and footer as the rest of the site."""
    src = os.path.join(C, 'work-with-us.html')
    if not os.path.exists(src):
        return
    h = open(src).read()
    hs = h.index('<header class="nav">'); he = h.index('</header>', hs) + len('</header>')
    h = h[:hs] + header_html('work') + h[he:]
    fs = h.index('<footer>'); fe = h.index('</footer>', fs) + len('</footer>')
    old_footer = h[fs:fe]
    credits = re.search(r'<div class="credits">(.*?)</div>', old_footer, re.S)
    credit_html = (f'<div style="max-width:1160px;margin:0 auto;padding:18px 24px 0;font-size:12px;color:#7A837E">'
                   f'{credits.group(1)}</div>') if credits else ''
    h = h[:fs] + credit_html + footer_html() + h[fe:]
    # "Our latest analysis": always the three newest editions, with the first sentence of each subtitle
    def first_sentence(s):
        m = re.match(r'(.+?[.!?])(\s|$)', s)
        return m.group(1) if m else s
    latest = ''.join(f'\n      <a href="/p/{e["slug"]}"><div class="date">{short_date(e["date"])}</div>'
                     f'<h3>{esc(e["title"])}</h3><p>{esc(first_sentence(e["subtitle"]))}</p></a>' for e in editions[:3])
    h = re.sub(r'(<div class="posts">).*?(\n    </div>)', lambda m: m.group(1) + latest + m.group(2), h, count=1, flags=re.S)
    h = h.replace('</head>', '<link rel="stylesheet" href="/chrome.css?v=' + CSS_V['chrome.css'] + '">\n</head>', 1)
    h = h.replace('</head>', "<script>if('serviceWorker' in navigator){navigator.serviceWorker.getRegistrations().then(function(rs){rs.forEach(function(r){r.unregister();});}).catch(function(){});}</script>\n</head>", 1)
    service_ld = {"@context": "https://schema.org", "@type": "ProfessionalService", "@id": f"{URL}/work-with-us#service",
                  "name": f"{site['name']}: research and field intelligence in Madagascar",
                  "url": f"{URL}/work-with-us", "email": site['email'], "image": f"{URL}/brand/share.jpg",
                  "parentOrganization": {"@id": f"{URL}/#organization"}, "areaServed": MADAGASCAR,
                  "knowsLanguage": ["en", "fr", "mg"],
                  "description": ("Field research, market research and business intelligence in Madagascar: "
                                  "economic and market research, field research and data collection, development "
                                  "and institutional research, and international business intelligence."),
                  "hasOfferCatalog": {"@type": "OfferCatalog", "name": "Research services in Madagascar",
                                      "itemListElement": [{"@type": "Offer", "itemOffered": {"@type": "Service", "name": n,
                                                                                              "areaServed": MADAGASCAR}}
                                                          for n in ("Economic and market research in Madagascar",
                                                                    "Field research and data collection in Madagascar",
                                                                    "Development and institutional research in Madagascar",
                                                                    "International business intelligence on Madagascar")]}}
    h = h.replace('</head>', ld_script(service_ld) + '\n' + ld_script(breadcrumb_ld(
        [('Home', '/'), ('Work with us', '/work-with-us')])) + '\n</head>', 1)
    write('work-with-us.html', h)



def phone_mail(e):
    """The latest edition as it looks in the Mail app: the first sections only, each take cut to
    its first paragraph and its 'What to watch' line (see subscribe.css)."""
    body = body_of('editions', e['slug'])
    starts = [m.start() for m in re.finditer(r'<h2 class="band"', body)]
    if len(starts) > 4:
        body = body[:starts[4]]
    body = re.sub(r'\s(id)="[^"]*"', '', body)          # no duplicate ids on the page
    body = body.replace('loading="lazy" ', '')
    return body


def subscribe_page():
    e = editions[0]
    d = date.fromisoformat(e['date'])
    day = d.strftime('%A')
    signal = ('<svg viewBox="0 0 18 12"><rect x="0" y="8" width="3" height="4" rx="1"/><rect x="5" y="5.5" width="3" height="6.5" rx="1"/>'
              '<rect x="10" y="3" width="3" height="9" rx="1"/><rect x="15" y="0" width="3" height="12" rx="1"/></svg>')
    wifi = '<svg viewBox="0 0 16 12"><path d="M8 11.5l2.3-2.6a3.3 3.3 0 0 0-4.6 0zM3.4 6.6a6.6 6.6 0 0 1 9.2 0l1.5-1.6a8.8 8.8 0 0 0-12.2 0zM.4 3.4a11 11 0 0 1 15.2 0L16 3A11.6 11.6 0 0 0 0 3z"/></svg>'
    batt = ('<svg viewBox="0 0 27 12"><rect x=".5" y=".5" width="22" height="11" rx="3" fill="none" stroke="#000" opacity=".4"/>'
            '<rect x="2" y="2" width="16" height="8" rx="1.6"/><rect x="24" y="4" width="2" height="4" rx="1" opacity=".4"/></svg>')
    icon = '/brand/icon-180.png'
    body = f'''
<section class="sp-hero">
 <div class="in">
  <div class="sp-pitch">
   <h1><span class="l1">Madagascar's economy,</span> <span class="l2"><em>a weekly briefing</em>.</span></h1>
   <p class="sp-lede">The week's main stories on the economy, policy and markets, what they mean, and what to watch next. A newsletter for Madagascar's economy.</p>
   <div class="sp-form" id="join">{subscribe_widget()}</div>
   <div class="sp-inside">
    <div><b>The number of the week</b>One figure that explains the week.</div>
    <div><b>Our take</b>Our analysis of what each story really means.</div>
    <div><b>What to watch</b>What could come next, and what to keep an eye on.</div>
   </div>
  </div>
  <div class="sp-stage" aria-label="This week's edition in the Mail app">
   <div class="sp-holder"><div class="sp-phone">
    <i class="k act"></i><i class="k vu"></i><i class="k vd"></i><i class="k pw"></i><i class="ant a1"></i><i class="ant a2"></i><i class="ant a3"></i><i class="ant a4"></i>
    <div class="sp-bz"><div class="sp-screen">
     <div class="sp-island"></div>
     <div class="sp-status"><span>14:05</span><span style="display:flex;gap:5px;align-items:center">{signal}{wifi}{batt}</span></div>
     <div class="sp-mailbar"><span><svg width="12" height="20" viewBox="0 0 12 20" fill="none" stroke="#0A7AFF" stroke-width="2.4"><path d="M10 2L2 10l8 8"/></svg>&nbsp;Inbox</span><span class="arrows"><svg width="18" height="12" viewBox="0 0 18 12" fill="none" stroke="#0A7AFF" stroke-width="2"><path d="M2 10l7-7 7 7"/></svg><svg width="18" height="12" viewBox="0 0 18 12" fill="none" stroke="#0A7AFF" stroke-width="2"><path d="M2 2l7 7 7-7"/></svg></span></div>
     <div class="sp-notif" id="sp-notif" role="button" tabindex="0" aria-label="New edition notification"><img src="{icon}" alt=""><div class="tx"><b>{esc(site['name'])}</b>{esc(e['title'])}<br><span>{esc(e['subtitle'])}</span></div><time>now</time></div>
     <div class="sp-scroller" id="sp-scroller" tabindex="0" aria-label="This week's edition, scrollable">
      <div class="sp-mhead">
       <p class="subj">{esc(e['title'])}</p>
       <div class="sp-from"><img src="{icon}" alt=""><div class="who"><b>{esc(site['name'])}</b><span>To: you</span></div><time>{day}</time></div>
      </div>
      <div class="sp-mail">
       <p class="mast">{esc(site['name'])}</p>
       <p class="date">{day} {nice_date(e['date'])}</p>
       <h2 class="t">{esc(e['title'])}</h2>
       <p class="dek">{esc(e['subtitle'])}</p>
       <img class="cov" src="/covers/{e['slug']}.jpg" alt="" width="1200" height="630">
       {phone_mail(e)}
      </div>
      <div class="sp-end"><p>Get next week's edition.</p><span>Straight to your inbox.</span><button type="button" id="sp-end">Subscribe free</button></div>
     </div>
     <div class="sp-glare"></div>
     <div class="sp-homebar"></div>
    </div></div>
   </div></div>
   <p class="sp-cap">This week's edition, as it lands on your phone.</p>
  </div>
 </div>
</section>
<script>
{{
  const sc = document.getElementById('sp-scroller'), notif = document.getElementById('sp-notif'), join = document.getElementById('join');
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  let auto = false, idleT = null, last = 0, pos = 0;
  function startAuto(){{ auto = !reduce; last = 0; pos = sc.scrollTop; }}
  function hideNotif(){{ notif.classList.remove('on'); }}
  setTimeout(() => notif.classList.add('on'), 700);
  setTimeout(() => {{ hideNotif(); startAuto(); }}, 3600);
  notif.addEventListener('click', () => {{ hideNotif(); sc.scrollTo({{top:0, behavior:'smooth'}}); setTimeout(startAuto, 900); }});
  function step(t){{
    if (auto) {{
      if (last) {{
        pos += (t - last) * 0.028;
        if (pos >= sc.scrollHeight - sc.clientHeight - 1) {{
          auto = false;
          setTimeout(() => {{ sc.scrollTo({{top:0, behavior:'smooth'}}); setTimeout(startAuto, 1400); }}, 3200);
        }} else sc.scrollTop = pos;
      }}
      last = t;
    }}
    requestAnimationFrame(step);
  }}
  requestAnimationFrame(step);
  function hold(){{ auto = false; clearTimeout(idleT); idleT = setTimeout(startAuto, 4500); }}
  ['pointerenter','pointerdown','pointermove','wheel','touchstart','keydown'].forEach(ev => sc.addEventListener(ev, hold, {{passive:true}}));
  document.getElementById('sp-end').addEventListener('click', () => {{
    join.scrollIntoView({{behavior: reduce ? 'auto' : 'smooth', block:'center'}});
    setTimeout(() => {{ join.classList.remove('pulse'); void join.offsetWidth; join.classList.add('pulse'); }}, 450);
  }});
}}
</script>'''
    extra = f'<link rel="stylesheet" href="/subscribe.css?v={CSS_V["subscribe.css"]}">'
    write('subscribe.html', page('Subscribe', body, path='/subscribe', extra_head=extra,
                                 description="Madagascar's economy, a weekly briefing. The week's main stories on the economy, policy and markets, what they mean, and what to watch next."))

def search_page():
    def plain(s):
        s = re.sub(r'<[^>]+>', ' ', s)
        return re.sub(r'\s+', ' ', html.unescape(s)).strip()
    idx = [{'u': f'/p/{e["slug"]}', 't': e['title'], 's': e['subtitle'], 'd': nice_date(e['date']), 'k': 'Edition',
            'x': plain(body_of('editions', e['slug']))} for e in editions]
    idx += [{'u': f'/in-depth/{p["slug"]}', 't': p['title'], 's': p['dek'], 'd': nice_date(p['date']), 'k': 'In Depth',
             'x': plain(body_of('in-depth', p['slug']))} for p in pieces]
    write('search-index.json', json.dumps(idx, ensure_ascii=False))
    body = r'''<main class="page wrap"><header class="page-head"><h1>Search</h1>
<p>Search every edition and In Depth piece.</p></header>
<form class="search-big" action="/search" method="get" role="search"><input type="search" name="q" id="q" placeholder="For example: IMF, vanilla, Jirama, ariary" aria-label="Search"><button type="submit">Search</button></form>
<p id="search-count" aria-live="polite"></p>
<ul class="list" id="results"></ul></main>
<script>
(function(){
  var q=(new URLSearchParams(location.search).get('q')||'').trim(), box=document.getElementById('q');
  box.value=q; if(!q){box.focus();return;}
  function esc(s){return s.replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
  var words=q.toLowerCase().split(/\s+/).filter(Boolean);
  fetch('/search-index.json').then(function(r){return r.json();}).then(function(items){
    var hits=items.map(function(it){
      var hay=(it.t+' '+it.s+' '+it.x).toLowerCase(), score=0;
      for(var i=0;i<words.length;i++){var n=hay.split(words[i]).length-1; if(!n) return null; score+=n+(it.t.toLowerCase().indexOf(words[i])>-1?20:0);}
      var low=it.x.toLowerCase(), at=low.indexOf(words[0]), from=Math.max(0,at-90);
      var snip=(from>0?'… ':'')+it.x.slice(from,from+240)+' …';
      return {it:it,score:score,snip:snip};
    }).filter(Boolean).sort(function(a,b){return b.score-a.score;});
    document.getElementById('search-count').textContent=hits.length?(hits.length+(hits.length>1?' results':' result')+' for “'+q+'”'):'No results for “'+q+'”. Try another word.';
    var re=new RegExp('('+words.map(function(w){return w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');}).join('|')+')','gi');
    document.getElementById('results').innerHTML=hits.map(function(h){
      return '<li class="result"><a href="'+h.it.u+'" style="grid-template-columns:1fr"><div><div class="d">'+h.it.k+' · '+h.it.d+'</div><div class="t">'+esc(h.it.t)+'</div><div class="s">'+esc(h.snip).replace(re,'<mark>$1</mark>')+'</div></div></a></li>';
    }).join('');
  });
})();
</script>'''
    write('search.html', page('Search', body, path='/search', noindex=True,
                              description='Search every edition and In Depth piece of Madagascar Briefing.'))


if __name__ == '__main__':
    if os.path.exists(OUT):
        shutil.rmtree(OUT)
    shutil.copytree(os.path.join(ROOT, 'static'), OUT)
    home(); edition_pages(); indepth_pages(); other_pages(); feeds(); work_with_us(); search_page()
    write('CNAME', 'www.madagascarbriefing.com\n')
    write('.nojekyll', '')
    print(f'Built {len(editions)} editions and {len(pieces)} In Depth pieces into public/')
