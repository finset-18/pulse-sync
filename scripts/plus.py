#!/usr/bin/env python3
"""
Sources supplémentaires du robot de veille (lues au passage étendu, environ une fois par heure).

Tout s'ajoute à l'existant : ces lignes suivent le même chemin que les agrégateurs (agregateurs.py), une offre
n'est donc fermée qu'après 8 jours sans réapparaître et une source en panne ne ferme rien.

- trackr : programmes finance UK et US (api.the-trackr.com)
- efc : eFinancialCareers
- wttj_search : recherche Welcome to the Jungle
- talnet : plateformes Oleeo / tal.net (Morgan Stanley, BlackRock)
- janestreet : Jane Street
- simplify : liste publique SimplifyJobs sur GitHub
- arbeitnow : API publique
- jobijoba, meteojob : pages de résultats publiques, ouvertes aux robots par leur robots.txt (relais de HelloWork, qui les refuse)

Lancé seul (python scripts/plus.py), le script affiche ce que chaque source renvoie et n'écrit rien.
"""
import datetime as dt, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from commun import S, clean, is_intern, iso, country_of, load

WORKERS = int(os.environ.get('PLUS_WORKERS', '8'))
BUDGET = int(os.environ.get('PLUS_BUDGET_S', '420'))  # temps maximum d'une source, en secondes
T = 20
INTERN = 'Internship'
TRACKR_API = 'https://api.the-trackr.com/programmes'
# (région, secteur, saison, type)
TRACKR = [(r, 'Finance', s, t) for s in ('2027', '2028') for r, t in (
    ('UK', 'summer-internships'), ('UK', 'off-cycle-internships'), ('UK', 'spring-weeks'), ('UK', 'industrial-placements'),
    ('US', 'summer-internships'), ('US', 'off-cycle-internships'), ('US', 'spring-weeks'))]
CITY = re.compile(r"\b(paris|london|londres|frankfurt|francfort|munich|luxembourg|zurich|zürich|geneva|gen[èe]ve|brussels|bruxelles|amsterdam|dublin|madrid|milan|"
                  r"new york|hong kong|singapore|singapour|dubai|edinburgh|manchester|birmingham|glasgow|leeds|bristol|stockholm|copenhagen|oslo|helsinki|vienna|lisbon|rome|warsaw|"
                  r"chicago|houston|boston|san francisco|los angeles|toronto|tokyo|sydney)\b", re.I)
EFC = 'https://job-search-api.efinancialcareers.com/v1/efc/jobs/search'
EFC_C = ('FR', 'GB', 'LU', 'CH', 'BE', 'DE', 'NL', 'IE', 'ES', 'IT', 'US', 'HK', 'SG', 'AE')
# Des expressions précises d'abord : « intern » seul ramène 31 000 résultats au Royaume-Uni, dont une majorité de postes confirmés.
EFC_Q = ('internship', 'summer internship', 'off-cycle internship', 'summer analyst', 'intern', 'graduate')
EFC_Q_PAYS = {'FR': ('stage', 'stagiaire', 'alternance'), 'LU': ('stage', 'stagiaire'), 'BE': ('stage', 'stagiaire'), 'CH': ('stage', 'praktikum'), 'DE': ('praktikum', 'praktikant'),
              'GB': ('industrial placement', 'spring insight'), 'IE': ('industrial placement',), 'NL': ('stage',), 'IT': ('stage', 'tirocinio'), 'ES': ('prácticas', 'becario')}
# eFinancialCareers publie aussi des postes hors métiers de la finance chez ses clients
EFC_NO = re.compile(r"communication|marketing|\bhr\b|human resources|ressources humaines|recruit|talent|legal|juridique|software|developer|d[ée]veloppeur|\bit\b|cyber|design|event|[ée]v[ée]nementiel|"
                    r"engineer|ing[ée]nieur|devops|cloud|product (?:manager|owner)|\bux\b|procurement|achats|supply chain|logisti|facilities|office manager", re.I)
EFC_PAGES = int(os.environ.get('EFC_PAGES', '5'))  # maximum par recherche ; la lecture s'arrête avant, dès qu'une page ne contient plus aucun stage
EFC_LOT = 100
ALGOLIA = ('https://csekhvms53-dsn.algolia.net/1/indexes/wttj_jobs_production_fr/query'
           '?x-algolia-application-id=CSEKHVMS53&x-algolia-api-key=4bd8f6215d0cc52b26430765769e65a0')
WTTJ_H = {'Referer': 'https://www.welcometothejungle.com/', 'Origin': 'https://www.welcometothejungle.com'}
WTTJ_Q = ('finance', 'M&A', 'fusions acquisitions', 'private equity', 'capital investissement', 'venture capital', 'banque', "banque d'affaires",
          'investissement', 'asset management', 'gestion de portefeuille', 'gestion de patrimoine', 'marchés financiers', 'trading', 'corporate finance',
          'transaction services', 'analyste financier', 'audit financier', 'trésorerie', 'crédit', 'risques', 'dette', 'financement', 'immobilier investissement')
TAL = (('morganstanley', 1, 'Morgan Stanley'), ('morganstanley', 2, 'Morgan Stanley'), ('blackrock', 1, 'BlackRock'))
JS_CITY = {'NYC': 'New York, United States', 'LDN': 'London, United Kingdom', 'HKG': 'Hong Kong', 'SGP': 'Singapore', 'ATX': 'Austin, United States',
           'CHI': 'Chicago, United States', 'AMS': 'Amsterdam, Netherlands'}
SEASON_MONTH = {'winter': '01', 'spring': '01', 'summer': '06', 'fall': '09'}  # début habituel des stages américains par saison
SIMPLIFY = 'https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/.github/scripts/listings.json'


def row(src, company, title, url, location='', posted=None, ext=None, desc='', commit=INTERN, trust=False, logo='', csite='', start=None):
    posted = iso(posted)  # même format partout, avec l'heure et le fuseau
    return {'title': clean(title or ''), 'company': clean(company or ''), 'csite': csite if str(csite).startswith('http') else '', 'url': url, 'location': clean(location or '')[:120], 'posted': posted,
            'ext': src + ':' + str(ext or url), 'desc': clean(desc or '')[:8000], 'commit': commit, 'src': src, 'trust': trust,
            'logo': logo if str(logo).startswith('https://') else '', 'start': start}


def trackr_location(p):
    out = []
    for loc in p.get('locations') or []:
        a = [x.strip() for x in str(loc).split('|') if x.strip()]
        if a:
            country = {'US': 'United States', 'UK': 'United Kingdom', 'GB': 'United Kingdom'}.get(a[0], a[0])
            out.append(a[-1] + ', ' + country if len(a) > 1 else country)
    if out:
        return ' / '.join(out[:3])
    m = CITY.search(p.get('name') or '')
    if m:
        return m.group(1)
    return {'UK': 'United Kingdom', 'US': 'United States'}.get(p.get('region'), '')


def trackr_open(p, today):
    if re.search(r'clos|expired|not.?open|upcoming', str(p.get('status') or ''), re.I):
        return False
    c = str(p.get('closingDate') or '')[:10]
    return not (re.match(r'20\d\d-\d\d-\d\d', c) and c < today)


def s_trackr():
    out, today = [], dt.date.today().isoformat()
    for region, industry, season, kind in TRACKR:
        r = S.get(TRACKR_API, params={'region': region, 'industry': industry, 'season': season, 'type': kind}, timeout=45)
        r.raise_for_status()
        for p in r.json().get('programmes') or []:
            u = p.get('url') or ''
            if not u.startswith('http') or not trackr_open(p, today):
                continue
            co = p.get('company')
            name = (co.get('name') if isinstance(co, dict) else co) or str(p.get('companyId') or '').replace('-', ' ').title()
            info = co if isinstance(co, dict) else {}
            out.append(row('trackr', name, p.get('name'), u, trackr_location(p), iso(p.get('openingDate')), p.get('id'), trust=True,
                           logo=info.get('logo') or info.get('logoUrl') or info.get('imageUrl') or '', csite=info.get('website') or info.get('url') or ''))
    return out


def efc_page(country, q, page):
    """(annonces de stage gardées, nombre d'annonces rendues par le site) pour une page de résultats."""
    r = S.get(EFC, params={'q': q, 'countryCode2': country, 'page': page, 'pageSize': EFC_LOT, 'language': 'en'}, timeout=T)
    r.raise_for_status()
    data = r.json().get('data') or []
    res = []
    for j in data:
        u, t = j.get('detailsPageUrl') or '', j.get('title') or ''
        text = t + ' ' + (j.get('summary') or '')[:300]
        if not u or EFC_NO.search(t) or not (is_intern(t) or re.search(r'contract type:? *internship|\bstage de\b|\bstagiaire\b', text, re.I)):
            continue
        res.append(row('efc', j.get('companyName') or j.get('clientBrandName'), t, 'https://www.efinancialcareers.com' + u,
                       (j.get('jobLocation') or {}).get('displayName'), iso(j.get('postedDate')), j.get('id'), j.get('description') or j.get('summary'), trust=True,
                       logo=j.get('companyLogoUrl') or j.get('jobAdvertLogoUrl') or ''))
    return res, len(data)


def efc_recherche(a, t0):
    """Une recherche, page après page, tant que les pages contiennent des stages. Rend (annonces, erreur)."""
    out = []
    for page in range(1, EFC_PAGES + 1):
        if time.time() - t0 > BUDGET: break
        try: got, n = efc_page(a[0], a[1], page)
        except Exception as e: return out, str(e)[:80]
        out += got
        if n < EFC_LOT or not got: break
    return out, None


def s_efc():
    tasks = [(c, q) for c in EFC_C for q in EFC_Q + EFC_Q_PAYS.get(c, ())]
    out, errs, t0 = {}, [], time.time()
    with ThreadPoolExecutor(WORKERS) as ex:
        for got, err in ex.map(lambda a: efc_recherche(a, t0), tasks):
            if err: errs.append(err)
            for x in got: out.setdefault(x['url'], x)
    if errs and not out: raise RuntimeError(errs[0])  # refus général : la source compte comme en panne, pas comme vide
    return list(out.values())


def _safe(f, a, t0):
    if time.time() - t0 > BUDGET:
        return []
    try:
        return f(a)
    except Exception:
        return []


def wttj_one(q):
    res = []
    for page in range(0, 5):
        r = S.post(ALGOLIA, json={'query': q, 'hitsPerPage': 200, 'page': page, 'facetFilters': [['contract_type:internship', 'contract_type:apprenticeship', 'contract_type:vie']]},
                   headers=WTTJ_H, timeout=T)
        r.raise_for_status()
        js = r.json()
        for h in js.get('hits') or []:
            org = h.get('organization') or {}
            if not org.get('slug') or not h.get('slug'):
                continue
            off = (h.get('offices') or [{}])[0] or {}
            ct = h.get('contract_type') or ''
            logo = org.get('logo') or {}
            logo = (logo.get('url') if isinstance(logo, dict) else logo) or ''
            months = h.get('contract_duration_maximum') or h.get('contract_duration_minimum')
            text = ' '.join(str(x) for x in (h.get('summary'), h.get('key_missions'), h.get('profile')) if x) + (f' Durée {months} mois.' if months else '')
            start = str(h.get('start_date') or h.get('starts_at') or '')[:7]
            res.append(row('wttj_search', org.get('name'), h.get('name'), f"https://www.welcometothejungle.com/fr/companies/{org['slug']}/jobs/{h['slug']}",
                           ', '.join(x for x in (off.get('city'), off.get('country')) if x), iso(h.get('published_at')), h.get('slug'), text,
                           'Alternance' if ct == 'apprenticeship' else 'VIE' if ct == 'vie' else INTERN, logo=logo,
                           csite=org.get('website') or org.get('website_url') or '', start=start if re.match(r'20\d\d-\d\d$', start) else None))
        if page + 1 >= (js.get('nbPages') or 0):
            break
    return res


WTTJ_ATTRS = ['name', 'slug', 'contract_type', 'published_at', 'organization.name', 'organization.slug', 'organization.website', 'organization.logo',
              'offices', 'contract_duration_minimum', 'contract_duration_maximum']
WTTJ_FF = [['contract_type:internship', 'contract_type:apprenticeship', 'contract_type:vie']]
WTTJ_TEXT_MAX = int(os.environ.get('WTTJ_TEXT_MAX', '4000'))  # annonces dont le texte complet est demandé par passage


def _algolia(body):
    r = S.post(ALGOLIA, json=dict(body, attributesToHighlight=[]), headers=WTTJ_H, timeout=T + 20)
    r.raise_for_status()
    return r.json()


def wttj_sweep(t0, lo=0, hi=None, depth=0, out=None):
    """Tous les stages, alternances et VIE de Welcome to the Jungle. Une recherche ne rend que 1 000 annonces : la période de
    publication est coupée en deux tant qu'une tranche en contient davantage (une dizaine de milliers d'annonces = une quarantaine de requêtes légères)."""
    out = {} if out is None else out
    hi = hi or int(time.time()) + 86400
    if time.time() - t0 > BUDGET: raise RuntimeError('budget de temps dépassé')
    nf = [f'published_at_timestamp>={lo}', f'published_at_timestamp<{hi}']
    n = _algolia({'query': '', 'hitsPerPage': 0, 'facetFilters': WTTJ_FF, 'numericFilters': nf}).get('nbHits') or 0
    if n > 1000 and hi - lo > 3600 and depth < 16:
        mid = (lo + hi) // 2
        wttj_sweep(t0, lo, mid, depth + 1, out); wttj_sweep(t0, mid, hi, depth + 1, out)
    elif n:
        js = _algolia({'query': '', 'hitsPerPage': 1000, 'page': 0, 'facetFilters': WTTJ_FF, 'numericFilters': nf, 'attributesToRetrieve': WTTJ_ATTRS})
        for h in js.get('hits') or []:
            if h.get('objectID'): out[h['objectID']] = h
    return out


def _wttj_row(h, text=''):
    org = h.get('organization') or {}
    off = (h.get('offices') or [{}])[0] or {}
    ct = h.get('contract_type') or ''
    logo = org.get('logo') or {}
    logo = (logo.get('url') if isinstance(logo, dict) else logo) or ''
    months = h.get('contract_duration_maximum') or h.get('contract_duration_minimum')
    return row('wttj_search', org.get('name'), h.get('name'), f"https://www.welcometothejungle.com/fr/companies/{org['slug']}/jobs/{h['slug']}",
               ', '.join(x for x in (off.get('city'), off.get('country')) if x), iso(h.get('published_at')), h.get('slug'),
               text[:3000] + (f' Durée {months} mois.' if months else ''),  # 3 000 caractères : assez pour le début, la durée et le contrat, et lent.json reste léger
               'Alternance' if ct == 'apprenticeship' else 'VIE' if ct == 'vie' else INTERN, logo=logo, csite=org.get('website') or org.get('website_url') or '')


def _flat(v):
    if isinstance(v, list): return ' '.join(_flat(x) for x in v)
    if isinstance(v, dict): return ' '.join(_flat(x) for x in v.values())
    return str(v or '')


def s_wttj():
    """Balayage complet (toutes les annonces de stage du site, pas seulement celles que 24 mots-clés ramènent) ; l'ancienne
    recherche par mots-clés reste le repli si le balayage échoue. Seules les annonces qui peuvent être gardées (structure de la
    liste ou intitulé financier) reçoivent leur texte complet, demandé par lots de 150."""
    t0 = time.time()
    try:
        hits = wttj_sweep(t0)
        if len(hits) < 500: raise RuntimeError(f'balayage trop court ({len(hits)} annonces)')
    except Exception as e:
        print('wttj : balayage complet en échec (' + str(e)[:80] + '), recherche par mots-clés', flush=True)
        out = []
        with ThreadPoolExecutor(4) as ex:
            for got in ex.map(lambda q: _safe(wttj_one, q, t0), WTTJ_Q):
                out += got
        return out
    from commun import FIN_TITLE
    from sources import name_index, match_name
    idx = name_index(load('structures.json') or [])
    keep = [h for h in hits.values() if (h.get('organization') or {}).get('slug') and h.get('slug') and h.get('name')
            and (FIN_TITLE.search(h['name'] + ' ' + str((h.get('organization') or {}).get('name') or '')) or match_name((h.get('organization') or {}).get('name'), idx))]
    keep.sort(key=lambda h: str(h.get('published_at') or ''), reverse=True)
    texts = {}
    ids = [h['objectID'] for h in keep[:WTTJ_TEXT_MAX]]
    for i in range(0, len(ids), 150):
        if time.time() - t0 > BUDGET: break
        try:
            js = _algolia({'query': '', 'hitsPerPage': 1000, 'filters': ' OR '.join(f'objectID:"{x}"' for x in ids[i:i + 150]),
                           'attributesToRetrieve': ['summary', 'key_missions', 'profile']})
            for d in js.get('hits') or []:
                texts[d.get('objectID')] = clean(' '.join(_flat(d.get(k)) for k in ('summary', 'key_missions', 'profile')))
        except Exception:
            break
    print(f'wttj : {len(hits)} annonces de stage sur le site, {len(keep)} retenues avant rattachement, {len(texts)} textes lus', flush=True)
    return [_wttj_row(h, texts.get(h['objectID'], '')) for h in keep]


TAL_A = re.compile(r'<a\b[^>]*href="([^"]*/opp/(\d+)[^"]*)"[^>]*>(.*?)</a>(.*?)(?=</tr>|<a\b[^>]*/opp/|$)', re.I | re.S)
TAL_NEXT = re.compile(r'href="([^"]*[?&](?:amp;)?start=(\d+)[^"]*)"', re.I)


def tal_parse(html, base):
    """(offres [(id, titre, lieu, url)], adresses des pages suivantes {start: url})"""
    res, seen = [], set()
    for m in TAL_A.finditer(html):
        href, oid, title, tail = m.groups()
        title = clean(re.sub(r'<[^>]+>', ' ', title))
        if not title or oid in seen:
            continue
        seen.add(oid)
        cells = [clean(re.sub(r'<[^>]+>', ' ', c)) for c in re.findall(r'<td\b[^>]*>(.*?)</td>', tail, re.I | re.S)]
        loc = next((c for c in cells if c), '')
        if not cells:  # affichage en tuiles (Rothschild & Co) : pas de colonnes, la date limite est dans un bloc « Application Deadline: 30 Nov 2026 »
            m2 = re.search(r'(?:deadline|closing date|date limite)[^0-9<]{0,40}(\d{1,2}\s+[A-Za-z]{3,9}\.?\s+20\d{2})', re.sub(r'<[^>]+>', ' ', tail), re.I)
            loc = clean(m2.group(1)) if m2 else ''
        res.append((oid, title, loc, href.replace('&amp;', '&')))
    pages = {int(s): h.replace('&amp;', '&') for h, s in TAL_NEXT.findall(html)}
    return res, pages


TAL_MONTHS = {m: i + 1 for i, m in enumerate(('jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'))}


def tal_date(s):
    """« 29 Nov 2026 » -> « 2026-11-29 » ; '' si ce n'est pas une date."""
    m = re.match(r'\s*(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?\s+(20\d{2})\s*$', s or '')
    if not m or m.group(2).lower() not in TAL_MONTHS or not 1 <= int(m.group(1)) <= 31:
        return ''
    return f'{m.group(3)}-{TAL_MONTHS[m.group(2).lower()]:02d}-{int(m.group(1)):02d}'


TAL_SKIP = re.compile(r"^\s*(?:events?\b|experienced|lateral|professionals?\b|alumni)", re.I)  # tableaux d'événements ou de postes confirmés
TAL_STUDENT = re.compile(r"student|campus|graduate|early|intern|[ée]tudiant|stage|school|universit", re.I)


def tal_board(client, board, company, trust=True):
    """Un tableau d'offres tal.net. Le titre de la page dit ce qu'il contient : « Events » et « Experienced Hires » sont sautés,
    et sur un tableau étudiant (« Students and Graduates », « Campus Opportunities ») chaque ligne est un stage ou un programme
    junior, même si son intitulé ne contient pas le mot (« Analyst, Industrials – Paris (January 2027) »)."""
    from urllib.parse import urljoin
    url, out, done, commit = f'https://{client}.tal.net/candidate/jobboard/vacancy/{board}/adv/', [], set(), ''
    for page in range(40):
        r = S.get(url, timeout=T)
        r.raise_for_status()
        if page == 0:
            m = re.search(r'<title[^>]*>(.*?)</title>', r.text, re.I | re.S)
            head = clean(re.sub(r'<[^>]+>', ' ', m.group(1))) if m else ''
            if TAL_SKIP.search(head):
                return []
            if TAL_STUDENT.search(head.split(' - ')[0]):
                commit = INTERN
            if not trust and ' - ' in head:
                # compte récolté : le nom vient d'un lien croisé et peut être celui d'une filiale (rothschildandco.tal.net rangé
                # sous « Redburn », lazard-careers sous « Lazard Asset Management ») ; le titre de la page donne la maison
                own = clean(re.sub(r"\b(?:careers?|campus|recruitment|recruiting|jobs)\b", ' ', head.rsplit(' - ', 1)[1], flags=re.I))
                if len(own) >= 3 and not re.search(r'candidate|system|tal\.net|oleeo', own, re.I):
                    company = own
        got, pages = tal_parse(r.text, r.url)
        for oid, title, loc, href in got:
            if oid not in done:
                done.add(oid)
                dl = tal_date(loc)  # colonne « Application Deadline » (Evercore…) : une date limite, pas un lieu
                if dl or re.match(r'\d', loc):
                    m = CITY.search(title)
                    loc = m.group(1).title() if m else ''
                x = row('talnet', company, title, urljoin(r.url, href).split('?')[0], loc, None, client + ':' + oid, commit=commit, trust=trust)
                if dl:
                    x['deadline'] = dl
                out.append(x)
        nxt = sorted(s for s in pages if s > (len(done) - len(got)))
        if not got or not nxt:
            break
        url = urljoin(r.url, pages[nxt[0]])
    return out


def s_talnet():
    """Comptes tal.net connus, plus ceux récoltés chaque semaine par comptes.py. Un compte protégé renvoie 0 offre.
    Comptes récoltés : tableaux 1 à 5 (le tableau étudiant n'a pas toujours le numéro 1 ou 2), arrêt au premier numéro inexistant."""
    out = []
    for client, board, company in TAL:
        try:
            out += tal_board(client, board, company, True)
        except Exception:
            pass
    for client, name in ((load('comptes.json') or {}).get('tal') or {}).items():
        if any(b[0] == client for b in TAL):
            continue
        for n in (1, 2, 3, 4, 5):
            try:
                out += tal_board(client, n, name, False)  # intitulé financier exigé, sauf maison de finance de la liste
            except Exception:
                if n > 2:
                    break
    return out


def s_janestreet():
    out = []
    for j in S.get('https://www.janestreet.com/jobs/main.json', timeout=T).json():
        if 'intern' not in str(j.get('availability') or '').lower():
            continue
        out.append(row('janestreet', 'Jane Street', str(j.get('position')) + ' Intern', f"https://www.janestreet.com/join-jane-street/position/{j.get('id')}/",
                       JS_CITY.get(j.get('city'), j.get('city')), None, j.get('id'), j.get('overview'), trust=True))
    return out


def s_simplify():
    out = []
    for j in S.get(SIMPLIFY, timeout=60).json():
        if not j.get('active') or not j.get('is_visible', True) or not str(j.get('url') or '').startswith('http'):
            continue
        locs = [str(x) for x in j.get('locations') or []]
        loc = next((x for x in locs if country_of(x)), locs[0] if locs else '')
        x = row('simplify', j.get('company_name'), j.get('title'), j['url'], loc, iso(j.get('date_posted')), j.get('id'),
                trust=str(j.get('category')) in ('Quant', 'Quantitative Finance'), csite=j.get('company_url') or '')
        # saison donnée par la plateforme (« Summer 2027 », « Fall 2026 ») : mois de début habituel de la saison, marqué « saison »
        for t in j.get('terms') or []:
            m = re.match(r'(Winter|Spring|Summer|Fall)\s+(20\d\d)$', str(t).strip(), re.I)
            if m:
                x['start'] = m.group(2) + '-' + SEASON_MONTH[m.group(1).lower()]; x['start_src'] = 'saison'
                break
        out.append(x)
    return out


def s_arbeitnow():
    out = []
    for page in range(1, 7):
        r = S.get('https://www.arbeitnow.com/api/job-board-api', params={'page': page}, timeout=T)
        r.raise_for_status()
        lst = r.json().get('data') or []
        for j in lst:
            t = j.get('title') or ''
            if is_intern(t) or re.search('intern', ' '.join(j.get('job_types') or []), re.I):
                out.append(row('arbeitnow', j.get('company_name'), t, j.get('url'), j.get('location'), iso(j.get('created_at')), j.get('slug'), j.get('description')))
        if not lst:
            break
    return out


# ---------------------------------------------------------------- Jobijoba et Meteojob
# Une requête à la fois par site, avec une pause, arrêt au premier refus (403, 429). Les recherches tournent : un tiers à chaque passage.
CARTES_PAUSE_S = float(os.environ.get('CARTES_PAUSE_S', '1.2'))
CARTES_TOURS = 3
CARTES_Q = ('private equity', 'capital investissement', 'venture capital', 'fusions acquisitions', 'corporate finance', 'transaction services', 'audit',
            'auditeur financier', 'commissariat aux comptes', 'due diligence', 'analyste financier', 'analyste investissement', 'investissement',
            'asset management', 'gestion de patrimoine', 'finance de marché', 'banque', 'financement', 'risques', 'trésorerie', 'finance')
CARTES_VILLES = ('', 'Paris', 'Lyon', 'Lille', 'Bordeaux', 'Nantes', 'Marseille', 'Toulouse')
MOIS_FR = {m: i + 1 for i, m in enumerate(('janvier', 'février', 'mars', 'avril', 'mai', 'juin', 'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre'))}
STAGE_C = re.compile(r'\bstage\b|\balternance\b|apprentissage|\bvie\b', re.I)


def _jour_fr(s, today=None):
    """« 24 décembre » ou « Il y a 4 jours » -> date ISO, sinon None."""
    today, s = today or dt.date.today(), (s or '').strip().lower()
    m = re.match(r'(\d{1,2})(?:er)?\s+([a-zéû]+)$', s)
    if m and m.group(2) in MOIS_FR:
        try: d = dt.date(today.year, MOIS_FR[m.group(2)], int(m.group(1)))
        except ValueError: return None
        return (d if d <= today else d.replace(year=today.year - 1)).isoformat()
    if s == 'hier': return (today - dt.timedelta(days=1)).isoformat()
    m = re.match(r'il y a (\d+) (minute|heure|jour|mois)', s)
    if m: return (today - dt.timedelta(days=int(m.group(1)) * {'jour': 1, 'mois': 30}.get(m.group(2), 0))).isoformat()
    return None


SANS_NOM = 'Société non précisée'
CARTE_FAUX_NOM = re.compile(r"^(?:stages?|none|null|n/?a|entreprise|soci[ée]t[ée]|confidentiel(?:le)?|direct emploi|institution financi[èe]re)?$", re.I)
CARTE_ECARTE = re.compile(r"talents handicap", re.I)  # forum de recrutement : recopie sous son nom des sujets de stage d'autres employeurs


def carte_propre(title, company):
    """(intitulé, société) nettoyés, ou None pour une annonce à écarter. Les sites relais ajoutent « Stage : » devant l'intitulé,
    le salaire et « Sans Expérience » derrière, et mettent parfois « Stage » ou « none » à la place de la société."""
    t = re.sub(r'^\s*stages?\s*:\s*', '', title or '', flags=re.I)
    t = re.sub(r'\s+-\s+€\s?[\d.,]+.*$', '', t)
    t = re.sub(r'\s*-\s*sans exp[ée]rience\s*$', '', t, flags=re.I)
    t = re.sub(r'(\s-)(?:\s*-)+\s', r'\1 ', t).strip(' -.')
    c = clean(company or '')
    if not t or EFC_NO.search(t) or CARTE_ECARTE.search(c): return None
    if not is_intern(t): t = 'Stage - ' + t
    return t, SANS_NOM if CARTE_FAUX_NOM.match(c) else c


def _type_c(s):
    return 'VIE' if re.search(r'\bvie\b', s, re.I) else 'Alternance' if re.search('alternance|apprenti', s, re.I) else INTERN


def jobijoba_parse(h, today=None):
    import html as _h, json
    out = []
    for b in re.split(r'<div class="offer" data-id=', h)[1:]:
        u = re.search(r'href="(https://www\.jobijoba\.com/fr/annonce/\d+/([0-9a-f]{32}))"', b)
        p = re.search(r'data-product="([^"]*)"', b)
        if not u or not p: continue
        try: d = json.loads(_h.unescape(p.group(1)))['ecommerce']['click']['products'][0]
        except (ValueError, KeyError, IndexError, TypeError): continue
        # l'icône dit ce que contient chaque case : lieu, contrat, entreprise
        f = {k: clean(_h.unescape(re.sub(r'<[^>]+>', ' ', v))) for k, v in re.findall(r'class="icon-(map-marker|register|apartment)"></span>\s*</span>\s*<span>(.*?)</span>', b, re.S)}
        if not STAGE_C.search(f.get('register', '')) or 'wttj' in str(d.get('dimension24')): continue  # Welcome to the Jungle est déjà lu en entier
        day = re.search(r'publication_date">\s*([^<]+?)\s*<', b)
        p = carte_propre(d.get('name'), d.get('brand') or f.get('apartment'))
        if not p: continue
        x = row('jobijoba', p[1], p[0], u.group(1), (f['map-marker'] + ', France') if f.get('map-marker') else 'France',
                _jour_fr(_h.unescape(day.group(1)), today) if day else None, u.group(2), commit=_type_c(f['register']))
        x['detail'] = ('page', u.group(1))
        out.append(x)
    return out


def meteojob_parse(h, today=None):
    import html as _h
    out = []
    for b in re.findall(r'<article\b.*?</article>', h, re.S):
        a = re.search(r'<a\b[^>]*href="/jobs/(\d{6,})"[^>]*>(.*?)</a>.*?</h2>\s*(?:<!--.*?-->\s*)*<p\b[^>]*>(.*?)</p>', b, re.S)
        if not a: continue
        txt = lambda s: clean(_h.unescape(re.sub(r'<[^>]+>', ' ', re.sub(r'<!--.*?-->', '', s))))
        tags = [txt(t) for t in re.split(r'(?=<span\b[^>]*class="cc-badge)', b[a.end():])[1:]]
        ct = next((t for t in tags if STAGE_C.search(t[:40])), '')
        if not ct: continue
        loc = next((re.match(r'.*?\(\d\w{1,2}\)', t) for t in tags if re.match(r'.{2,60}?\(\d\w{1,2}\)', t)), None)
        day = re.search(r'(Il y a \d+ \w+|Hier)', txt(b[a.end():]))
        url = 'https://www.meteojob.com/jobs/' + a.group(1)
        p = carte_propre(txt(a.group(2)), txt(a.group(3)))
        if not p: continue
        x = row('meteojob', p[1], p[0], url, (loc.group(0) + ', France') if loc else 'France', _jour_fr(day.group(1), today) if day else None, a.group(1), commit=_type_c(ct[:40]))
        x['detail'] = ('page', url)
        out.append(x)
    return out


def _cartes(name, urls, parse):
    from urllib.parse import urlparse
    out, seen, bad, t0 = [], set(), 0, time.time()
    mine = [u for i, u in enumerate(urls) if i % CARTES_TOURS == int(t0 // 1800) % CARTES_TOURS]
    for u in mine:
        if time.time() - t0 > BUDGET: break
        try:
            r = S.get(u, timeout=T)
            if r.status_code in (401, 403, 429): raise PermissionError(f'refus HTTP {r.status_code}')
            r.raise_for_status()
            r.encoding = 'utf-8'
            for x in parse(r.text):
                if x['url'] not in seen: seen.add(x['url']); out.append(x)
        except PermissionError as e:
            if not out: raise RuntimeError(str(e))
            print(f'agr+ : {name} arrêté après {len(out)} annonces ({e})', flush=True); break
        except Exception:
            bad += 1
            if bad >= 5: break
        time.sleep(CARTES_PAUSE_S)
    if bad and not out: raise RuntimeError(f'{bad} pages en échec')
    return out


def s_jobijoba():
    from urllib.parse import quote
    return _cartes('jobijoba', ['https://www.jobijoba.com/fr/emploi/' + quote('Stage ' + q) + ('/' + v if v else '') for v in CARTES_VILLES for q in CARTES_Q], jobijoba_parse)


def s_meteojob():
    from urllib.parse import quote
    return _cartes('meteojob', [f'https://www.meteojob.com/jobs?what={quote("stage " + q)}' + (f'&page={p}' if p > 1 else '') for p in (1, 2, 3) for q in CARTES_Q], meteojob_parse)


SOURCES = {'jobijoba': s_jobijoba, 'meteojob': s_meteojob, 'trackr': s_trackr, 'efc': s_efc, 'wttj': s_wttj, 'talnet': s_talnet, 'janestreet': s_janestreet,
           'simplify': s_simplify, 'arbeitnow': s_arbeitnow}


def plus_rows(log=print):
    """Toutes les annonces des sources supplémentaires. Une source en panne est signalée et ignorée."""
    rows, stats = [], {}

    def run(item):
        name, f = item
        try:
            return name, f(), None
        except Exception as e:
            return name, [], str(e)[:80]
    with ThreadPoolExecutor(len(SOURCES)) as ex:
        for name, got, err in ex.map(run, SOURCES.items()):
            stats[name] = err or len(got)
            rows += [x for x in got if x['title'] and x['company'] and x['url']]
    log('agr+ : ' + ', '.join(f'{k} {v}' for k, v in stats.items()))
    return rows


if __name__ == '__main__':
    from collections import Counter
    from commun import keep_offer
    from sources import HL_TITLE
    rows = plus_rows()
    seen = {x['url'] for x in rows}
    print('annonces uniques', len(seen), flush=True)
    for src, n in Counter(x['src'] for x in rows).most_common():
        lst = [x for x in rows if x['src'] == src]
        ok = [x for x in lst if keep_offer(x) and (x['trust'] or HL_TITLE.search(x['title']))]
        print(f'{src} : {n} lues, {len(ok)} gardées, {sum(1 for x in ok if country_of(x["location"]) == "France")} en France, {sum(1 for x in ok if not country_of(x["location"]))} sans pays', flush=True)
        for x in ok[:3]:
            print('   ', x['company'][:30], '|', x['title'][:70], '|', x['location'][:40], flush=True)
