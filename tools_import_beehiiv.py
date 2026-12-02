"""One-time import of editions exported from beehiiv (editor_html) into clean HTML."""
import json, re, sys, os
from html import escape as html_escape
from bs4 import BeautifulSoup, NavigableString

EXPORT, OUT = sys.argv[1], sys.argv[2]
meta = json.load(open(os.path.join(EXPORT, 'meta.json')))

TOPIC = [('MACRO', 'macro'), ('POLITIC', 'politics'), ('ENERGY', 'energy'),
         ('CURRENCY', 'currency-trade'), ('TRADE', 'currency-trade'),
         ('COMMODIT', 'commodities'), ('MINING', 'commodities')]

def local_img(slug, src):
    fn = src.split('?')[0].split('/')[-1]
    aid = src.split('/uploads/asset/file/')[1].split('/')[0][:8]
    return f"/images/{slug}/{aid}-{os.path.splitext(fn)[0]}.jpg"

def clean(node):
    for t in node.find_all(True):
        for a in list(t.attrs):
            if (a == 'href' and t.name == 'a') or (t.name == 'img' and a in ('src', 'alt', 'loading')) or (t.name in ('td', 'th') and a == 'data-label'):
                continue
            del t.attrs[a]
        if t.name == 'a':
            t['rel'] = 'noopener'
            if not t.get('href', '').startswith(('/', '#', 'https://www.madagascarbriefing.com', 'https://madagascarbriefing.com')):
                t['target'] = '_blank'
            else:
                t['href'] = re.sub(r'^https://(www\.)?madagascarbriefing\.com', '', t['href']) or '/'
    for s in node.find_all('span'):
        s.unwrap()
    for p in node.find_all('p'):
        if not p.get_text(strip=True) and not p.find('img'):
            p.decompose()

for m in meta:
    slug = m['slug']
    body = json.load(open(os.path.join(EXPORT, m['id'] + '.json')))['body']
    soup = BeautifulSoup(body, 'html.parser')
    out, topics, idx = [], [], 0
    for sec in soup.find_all('div', attrs={'data-type': 'section'}, recursive=False):
        bg = (sec.get('data-background-color') or '#ffffff').upper()
        # images
        for fig in sec.find_all('figure', attrs={'data-type': 'imageBlock'}):
            src = fig.get('data-src')
            cap = fig.find('figcaption')
            new = soup.new_tag('figure')
            if src:
                img = soup.new_tag('img', src=local_img(slug, src), alt=fig.get('data-alt') or '', loading='lazy')
                new.append(img)
            if cap and cap.get_text(strip=True):
                new.append(cap)
            fig.replace_with(new)
        # tables: header row + labels for phones
        for tb in sec.find_all('table'):
            rows = tb.find_all('tr')
            heads = [td.get_text(' ', strip=True) for td in rows[0].find_all(['td', 'th'])] if rows else []
            for r in rows[1:]:
                for i, td in enumerate(r.find_all(['td', 'th'])):
                    if i < len(heads):
                        td['data-label'] = heads[i]
            for cg in tb.find_all('colgroup'):
                cg.decompose()
        clean(sec)
        for tb in sec.find_all('table'):
            rows = tb.find_all('tr')
            if rows:
                thead = soup.new_tag('thead'); first = rows[0].extract()
                for td in first.find_all('td'):
                    td.name = 'th'
                thead.append(first); tb.insert(0, thead)
            tb['class'] = 'board'
            wrap = soup.new_tag('div', attrs={'class': 'table-wrap'}); tb.wrap(wrap)
        for td in sec.find_all(['td', 'th']):
            ps = td.find_all('p')
            if len(ps) == 1:
                ps[0].unwrap()
        inner = ''.join(str(c) for c in sec.contents).strip()
        if bg == '#023C2D':
            title = sec.get_text(' ', strip=True)
            anchor = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')
            out.append(f'<h2 class="band" id="{anchor}">{html_escape(title)}</h2>')
            for k, v in TOPIC:
                if k in title.upper() and v not in topics:
                    topics.append(v); break
        elif bg == '#F3F4F5':
            out.append(f'<div class="take">{inner}</div>')
        else:
            out.append(f'<div class="item">{inner}</div>')
    html = '\n'.join(out)
    html = html.replace('OUR TAKE :', 'Our take').replace('OUR TAKE:', 'Our take')
    open(os.path.join(OUT, 'editions', slug + '.html'), 'w').write(html + '\n')
    m['topics'] = topics
    m.pop('id'); m.pop('cover', None)
    print(slug, topics, len(html))

json.dump(meta, open(os.path.join(OUT, 'editions.json'), 'w'), indent=2, ensure_ascii=False)
