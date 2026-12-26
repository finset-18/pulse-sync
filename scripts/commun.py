#!/usr/bin/env python3
"""
briques communes du robot de veille (veille.py) et de la découverte (decouverte.py).

- filtres « stage » et enrichissement (contrat, domaine, durée, début, date limite, pays)
- plateformes de recrutement : détection + lecture directe (Workday, Greenhouse, Lever,
  SmartRecruiters, Ashby, Recruitee, Personio, Workable, Pinpoint, BambooHR, Breezy,
  Eightfold, Oracle Recruiting, Welcome to the Jungle)
- extraction générique : offres trouvées dans n'importe quelle réponse JSON d'un site
  (API cachée), dans une page HTML (liens d'offres, JSON-LD) ou dans un texte « Nous rejoindre »
"""
import json, re, os, html, copy, tempfile, datetime as dt
from urllib.parse import urljoin, urlparse, urlencode, parse_qsl, urlunparse, quote
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get('DATA_DIR') or os.path.join(ROOT, 'data')
NOW = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
NOW_ISO = NOW.isoformat().replace('+00:00', 'Z')
UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'
S = requests.Session()
S.headers.update({'User-Agent': UA, 'Accept-Language': 'fr-FR,fr;q=0.9,en;q=0.8'})
from urllib3.util.retry import Retry
# nouvel essai automatique quand une plateforme répond « trop de requêtes » ou plante un instant :
# sans ça, une lecture coupée en route faisait croire que des offres avaient disparu
_retry = Retry(total=3, connect=2, read=2, status=3, backoff_factor=1.5, status_forcelist=(429, 500, 502, 503, 504),
               allowed_methods=None, respect_retry_after_header=False, raise_on_status=False)
_ad = requests.adapters.HTTPAdapter(pool_connections=64, pool_maxsize=64, max_retries=_retry)
S.mount('https://', _ad); S.mount('http://', _ad)
TIMEOUT = 15


def load(name, default=None):
    try:
        with open(os.path.join(DATA, name), encoding='utf-8') as f: return json.load(f)
    except Exception:
        return default


def save(name, obj, pretty=False):
    """Écriture atomique : un passage coupé en route ne laisse jamais un fichier tronqué."""
    path = os.path.join(DATA, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # fichier temporaire à côté de data/ (même disque) : un reste de passage coupé n'entre jamais dans un « git add »
    fd, tmp = tempfile.mkstemp(prefix='.save-', dir=os.path.dirname(os.path.abspath(DATA)))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            if pretty: json.dump(obj, f, ensure_ascii=False, indent=1)
            else: json.dump(obj, f, ensure_ascii=False, separators=(',', ':'))
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp): os.remove(tmp)


def host_of(u):
    try: return urlparse(u or '').netloc.lower().split(':')[0].replace('www.', '')
    except Exception: return ''


def site_of(c):
    """Domaine principal de la structure (le site, pas la plateforme de recrutement)."""
    return c.get('site') or ('https://' + host_of(c.get('url')) + '/' if c.get('url') else '')


# sites qui ne donnent jamais le logo de l'entreprise (agrégateurs, plateformes de recrutement, réseaux)
NOLOGO_HOST = re.compile(r"(?:^|\.)(?:indeed|glassdoor|google|linkedin|welcometothejungle|welcomekit|jobteaser|francetravail|pole-emploi|apec|efinancialcareers|"
                         r"myworkdayjobs|myworkdaysite|workday|greenhouse|lever|smartrecruiters|ashbyhq|workable|recruitee|personio|teamtailor|icims|jobvite|avature|taleo|"
                         r"successfactors|sapsf|talent-soft|talentsoft|digitalrecruiters|csod|cornerstoneondemand|flatchr|jobaffinity|taleez|join|softgarden|pinpointhq|bamboohr|"
                         r"breezy|eightfold|oraclecloud|phenompeople|radancy|ultipro|ukg|bullhorn|beetween|werecruit|kenjo|factorialhr|zohorecruit|manatal|rippling|dover|homerun|"
                         r"jobylon|varbi|emply|hr-manager|simplify|themuse|arbeitnow|jobijoba|meteojob|hellowork|trackr|wikipedia|wikidata|facebook|twitter|x|instagram|youtube|github)\.", re.I)


def official_site(c):
    """Site officiel de l'entreprise (pour son logo) : jamais une plateforme de recrutement ni un agrégateur ;
    « careers.x.com » devient « x.com »."""
    for u in (c.get('site'), ('https://' + c['domain'] + '/') if c.get('domain') else '', c.get('url')):
        h = host_of(u)
        if not h or '.' not in h or NOLOGO_HOST.search(h + '.'): continue
        h = re.sub(r'^(?:careers?|jobs?|carrieres?|carriere|recrutement|talents?|join|emplois?|apply|work|hiring)\.', '', h)
        return 'https://' + h + '/'
    return ''


# ---------------------------------------------------------------- filtres
# « 2028 Summer Financial Analyst », « Investment Banking Summer Financial Analyst » (Houlihan Lokey) : le métier s'intercale entre « summer » et « analyst »
SUMMER_ROLE = r"summer (?:[\w&-]+ ){0,3}?(?:analyst|associate|intern|internship)"
INTERN = re.compile(r"(\bintern\b|\binterns\b|internship|\bintership\b|\bstage\b|\bstages\b|stagiaire|off[\s-]?cycle|summer (?:programme|program)|" + SUMMER_ROLE + r"|"
                    r"est[áa]gio|estagi[áa]ri[oa]|\bbeca\b|\bco-op\b(?=\s*(?:$|[-–—|,:()]|20\d\d|fall\b|winter\b|spring\b|summer\b|term\b))|"
                    r"praktik|werkstudent|\btrainee\b|apprenti|alternan|volontariat international|graduate|spring (?:week|insight)|"
                    r"insight (?:week|programme|program)|industrial placement|placement year|stagiair|afstudeerstage|meeloopstage|tirocinio|pr[aá]cticas|becario|working student|"
                    r"placement analyst|placement (?:student|programme|program|scheme)|\b(?:6|9|12|13)[- ]month placement|year[- ]long placement|co-?op (?:analyst|associate|intern|student|program(?:me)?|position)|\(co-?op\)|student worker|student job|job [ée]tudiant|c[ée]sure|gap[- ]year|fin d['’]\s*[ée]tudes|\bpfe\b|contrat de professionnalisation|contrat pro\b)", re.I)
INTERN_COMMIT = re.compile(r"intern|stage|stagiaire|apprenti|alternan|trainee|praktik|werkstudent|working student|\bvie\b|graduate", re.I)
EXCLUDE = re.compile(r"(senior|director|directeur|head of|vice president|\bvp\b|managing|manager(?! intern)|principal\b|partner\b|lead\b|chief|expert confirm)", re.I)
# mot de stage explicite : « manager », « lead » ou « partner » dans l'intitulé nomment alors le métier (Stage Wealth Manager, Summer Analyst Lead Advisory Team)
EXPLICIT_STAGE = re.compile(r"\bintern\b|\binterns\b|internship|\bintership\b|\bstages?\b|stagiaire|stagiair|off[\s-]?cycle|" + SUMMER_ROLE + r"|est[áa]gio|estagi[áa]ri[oa]|praktik|werkstudent|"
                            r"working student|\btrainee\b|apprenti|alternan|volontariat international|tirocinio|pr[aá]cticas|becario|placement analyst|co-?op (?:analyst|associate|intern|student)|\(co-?op\)|student worker", re.I)
# vrais seniors : refusés même avec un mot de stage
REAL_SENIOR = re.compile(r"senior|\bsr\b|director|directeur|directrice|head of|vice president|\bvp\b|managing|chief|principal\b|expert confirm", re.I)
SENIOR_OK = re.compile(r"assistant(?:e)?s?(?:\(e\))?\s+(?:(?:du|de la|de|au|à la|to the|to|of)\s+)?(?:managing |direction|directeur|directrice|director)\S*|principal invest\w*", re.I)
# encadrants d'un programme : « Internship Programme Manager », « Lead, Early Careers »
STAFF_ROLE = re.compile(r"(?:intern(?:ship)?s?|early careers?|campus|graduate|alternance)\s+(?:programmes?\s+|programs?\s+|recruit\w*\s+)?(?:manager|lead|coordinator|director)\b|"
                        r"\b(?:manager|lead|coordinator)\b\s*(?:[,–-]\s*|\s(?:of|for|des?)\s+)(?:the\s+)?(?:intern(?:ship)?s?\b|stagiaires\b|stages\b|alternan|early careers|campus)", re.I)

DOMAINS = [
    ('M&A / Corporate Finance', r"m&a|mergers|fusions|acquisitions|corporate finance|financial advisory|advisory|investment banking|banque d.affaires|\bibd\b|\becm\b|\bdcm\b|leveraged|lev ?fin|restructuring|capital markets origination"),
    ('Private Equity', r"private equity|capital[- ]investissement|\blbo\b|buy[- ]?out|growth equity|investissement non cot|fund investment|co-?invest"),
    ('Venture Capital', r"venture|\bvc\b|capital[- ]risque|seed|early[- ]stage"),
    ('Dette privée / Crédit', r"private debt|dette priv|private credit|direct lending|credit analyst|analyste cr[ée]dit|mezzanine|structured finance|financements structur|leveraged loan"),
    ('Infrastructure', r"infrastructure|infra\b|energy transition|renewable|project finance|financement de projet"),
    ('Real Estate', r"real estate|immobilier|property|reit|asset management immobilier"),
    ('Asset Management', r"asset management|gestion d.actifs|portfolio manag|fund manag|gestion de portefeuille|multi[- ]asset|fixed income|equity fund|investment specialist|\bam\b|ucits"),
    ('Wealth / Banque privée', r"wealth|banque priv|private bank|gestion de patrimoine|family office|cgp\b|ing[ée]nierie patrimoniale"),
    ('Marchés / Sales & Trading', r"sales|trading|trader|markets|march[ée]s|structur(ing|eur)|derivatives|d[ée]riv[ée]s|fx\b|rates|commodit|global markets"),
    ('Quant', r"quant|quantitative|data scien|machine learning|algorithm|developer|d[ée]veloppeur|software|engineer|ing[ée]nieur"),
    ('Equity Research', r"research|recherche actions|equity analyst|analyste financier|sell[- ]side"),
    ('Risque / Conformité', r"risk|risque|compliance|conformit|kyc|aml|lcb|contr[ôo]le permanent|inspection|audit interne|regulat"),
    ('Audit / Transaction Services', r"transaction services|due diligence|valuation|[ée]valuation|audit|expertise comptable|financial due|\bts\b|deal advisory|forensic"),
    ('Corporate Banking / Financement', r"corporate banking|coverage|financement|lending|credit|cr[ée]dit|trade finance|cash management|transaction banking"),
    ("Finance d'entreprise / Trésorerie", r"tr[ée]sorerie|treasury|contr[ôo]le de gestion|controlling|fp&a|comptab|accounting|financial analyst|analyste financier|corporate development|investor relations|relations investisseurs|consolidation|direction financi"),
    ('Conseil / Stratégie', r"consult|conseil|strat[ée]gie|strategy"),
]
DOMAINS = [(n, re.compile(p, re.I)) for n, p in DOMAINS]
FAM_DOMAIN = {'bb': 'M&A / Corporate Finance', 'eb': 'M&A / Corporate Finance', 'bfr': 'M&A / Corporate Finance', 'ts': 'Audit / Transaction Services',
              'pelarge': 'Private Equity', 'pemid': 'Private Equity', 'pesmall': 'Private Equity', 'debt': 'Dette privée / Crédit', 'vc': 'Venture Capital',
              'fo': 'Private Equity', 'am': 'Asset Management', 'trading': 'Marchés / Sales & Trading', 'wealth': 'Wealth / Banque privée',
              're': 'Real Estate', 'corp': "Finance d'entreprise / Trésorerie", 'consulting': 'Conseil / Stratégie', 'fintech': "Finance d'entreprise / Trésorerie",
              'rating': 'Risque / Conformité', 'fb': 'Corporate Banking / Financement'}
MONTHS = {'janvier': 1, 'january': 1, 'jan': 1, 'janv': 1, 'février': 2, 'fevrier': 2, 'february': 2, 'feb': 2, 'févr': 2, 'fevr': 2, 'mars': 3, 'march': 3, 'mar': 3,
          'avril': 4, 'april': 4, 'apr': 4, 'avr': 4, 'mai': 5, 'may': 5, 'juin': 6, 'june': 6, 'jun': 6, 'juillet': 7, 'july': 7, 'jul': 7, 'juil': 7,
          'août': 8, 'aout': 8, 'august': 8, 'aug': 8, 'septembre': 9, 'september': 9, 'sept': 9, 'sep': 9, 'octobre': 10, 'october': 10, 'oct': 10,
          'novembre': 11, 'november': 11, 'nov': 11, 'décembre': 12, 'decembre': 12, 'december': 12, 'dec': 12, 'déc': 12,
          # allemand, néerlandais, italien, espagnol (offres d'Allemagne, des Pays-Bas, de Suisse, d'Italie, d'Espagne)
          'januar': 1, 'jänner': 1, 'januari': 1, 'gennaio': 1, 'enero': 1, 'februar': 2, 'februari': 2, 'febbraio': 2, 'febrero': 2,
          'märz': 3, 'maerz': 3, 'maart': 3, 'marzo': 3, 'aprile': 4, 'abril': 4, 'mei': 5, 'maggio': 5, 'mayo': 5,
          'juni': 6, 'giugno': 6, 'junio': 6, 'juli': 7, 'luglio': 7, 'julio': 7, 'augustus': 8, 'agosto': 8,
          'settembre': 9, 'septiembre': 9, 'oktober': 10, 'ottobre': 10, 'octubre': 10, 'noviembre': 11, 'dezember': 12, 'dicembre': 12, 'diciembre': 12}
MONTH_RE = '|'.join(sorted(MONTHS, key=len, reverse=True))
NUMW = {'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9, 'ten': 10, 'twelve': 12,
        'un': 1, 'deux': 2, 'trois': 3, 'quatre': 4, 'cinq': 5, 'sept': 7, 'huit': 8, 'neuf': 9, 'dix': 10, 'douze': 12}
# limites de mots partout : « Venice », « Regent » ou « Agent » ne sont ni Nice ni Gand. L'ordre compte : le premier pays trouvé gagne.
# le site lit ces libellés tels quels (liste de filtres construite à partir des données), sans liste fermée.
COUNTRIES = [('France', r"france|(?-i:FR)|paris(?!,? (?:tx|texas|tn|tennessee)\b)|lyon|lille|marseille|bordeaux|nantes|toulouse|rennes|strasbourg|nice|grenoble|aix|aix-en-provence|la d[ée]fense|neuilly|levallois|boulogne|courbevoie|puteaux|nanterre|issy|issy-les-moulineaux|clichy"),
             ('Royaume-Uni', r"united kingdom|uk|(?-i:GB)|london(?!,? (?:on|ont|ontario)\b)|londres|manchester(?!,? (?:nh|new hampshire)\b)|edinburgh|[ée]dimbourg|birmingham(?!,? (?:al|alabama)\b)|leeds|glasgow|bristol|england|scotland|[ée]cosse"),
             ('Luxembourg', r"luxembourg"), ('Suisse', r"switzerland|suisse|zurich|z[üu]rich|geneva|gen[èe]ve|lausanne|basel|b[âa]le|lugano|zug|zoug"),
             ('Belgique', r"belgium|belgique|brussels|bruxelles|antwerp|anvers|gent|gand|li[èe]ge"), ('Allemagne', r"germany|deutschland|allemagne|(?<=, )(?<!wilmington, )(?-i:DE)|^(?-i:DE)$|frankfurt|francfort|munich|m[üu]nchen|berlin|hamburg|hambourg|d[üu]sseldorf|cologne|k[öo]ln|stuttgart"),
             ('Pays-Bas', r"netherlands|pays-bas|amsterdam|rotterdam|utrecht|the hague|la haye"), ('Espagne', r"spain|espagne|madrid|barcelona|barcelone"),
             ('Italie', r"italy|italie|milan|milano|rome|roma|turin|torino|venice|venise|venezia"),
             ('Canada', r"canada|london,? (?:on|ont|ontario)|toronto|montr[ée]al|vancouver|calgary|ottawa"),
             ('États-Unis', r"united states|[ée]tats-unis|usa|u\.s\.a?\.?|(?-i:US)|new york|nyc|ny|boston|chicago|san francisco|houston|los angeles|seattle|miami|atlanta|dallas|austin|"
                            r"manchester,? (?:nh|new hampshire)|birmingham,? (?:al|alabama)|paris,? (?:tx|texas|tn|tennessee)|wilmington|philadelphia|charlotte|denver|greenwich|stamford|palo alto|menlo park|washington|california|texas|connecticut|massachusetts|new jersey|jersey city|illinois|florida"),
             ('Portugal', r"portugal|lisbon|lisbonne|lisboa|porto"), ('Suède', r"sweden|su[èe]de|sverige|stockholm|gothenburg|g[öo]teborg"),
             ('Pologne', r"poland|pologne|polska|warsaw|varsovie|warszawa|krak[oó]w|cracovie"), ('Autriche', r"austria|autriche|[öo]sterreich|vienna|wien"),
             ('Norvège', r"norway|norv[èe]ge|norge|oslo"), ('Danemark', r"denmark|danemark|danmark|copenhagen|copenhague|k[øo]benhavn"),
             ('Finlande', r"finland|finlande|suomi|helsinki"), ('Japon', r"japan|japon|tokyo|osaka"), ('Chine', r"china|chine|beijing|p[ée]kin|shanghai|shenzhen|guangzhou"),
             ('Inde', r"india|inde|mumbai|bangalore|bengaluru|new delhi|delhi|gurgaon|hyderabad"), ('Australie', r"australia|australie|sydney|melbourne"),
             ('Qatar', r"qatar|doha"), ('Arabie saoudite', r"saudi arabia|saudi|arabie saoudite|riyadh|riyad|jeddah|djeddah"), ('Maroc', r"morocco|maroc|casablanca|rabat"),
             ('Hongrie', r"hungary|hongrie|budapest"), ('Grèce', r"greece|gr[èe]ce|athens|ath[èe]nes"), ('Tchéquie', r"czech republic|czechia|tch[ée]quie|r[ée]publique tch[èe]que|prague|praha"),
             ('Monaco', r"monaco"), ('Irlande', r"ireland|irlande|dublin"), ('Hong Kong', r"hong kong"), ('Singapour', r"singapore|singapour"),
             ('Émirats arabes unis', r"united arab emirates|[ée]mirats|uae|dubai|duba[ïi]|abu dhabi|abou dabi")]
COUNTRIES = [(n, re.compile(r'(?<!\w)(?:' + p + r')(?!\w)', re.I)) for n, p in COUNTRIES]


def clean(s):
    s = html.unescape(re.sub(r'<[^>]+>', ' ', str(s or '')))
    return re.sub(r'\s+', ' ', s).strip()


GENERIC = {'internship', 'internships', 'intern', 'interns', 'stage', 'stages', 'graduate', 'graduates', 'programme', 'programmes', 'program', 'programs',
           'student', 'students', 'trainee', 'trainees', 'scheme', 'schemes', 'opportunities', 'our', 'nos', 'early', 'careers', 'career', 'summer', 'spring',
           'insight', 'week', 'weeks', '&', 'and', 'et', 'les', 'offres', 'de', 'des', 'for', 'roles', 'jobs', 'alternance', 'alternances', 'vie', 'off-cycle', 'the', 'and/or'}
NAVLIKE = re.compile(r"^(search|find|explore|discover|view|see|browse|learn|apply now|our |nos |d[ée]couvr|rejoign|voir|toutes? les|all |more |en savoir|read)", re.I)
FIN_TITLE = re.compile(r"financ|m&a|merger|fusion|acquisition|treasury|tr[ée]sor|contr[ôo]le de gestion|controll|audit|comptab|account|fp&a|invest|corporate dev|strat[ée]g|strategy|business analyst|risk|risque|tax|fiscal|credit|cr[ée]dit|pricing|valuation|[ée]valuation|economi|[ée]conom|banking|bank|capital|consolidation|reporting financ|private equity|venture|asset|wealth|patrimoin|fund|fonds|trading|market|march[ée]s|actuar|quant|deal|transaction|"
                       r"equity|fixed income|restructur|\bdebt\b|dette|\blbo\b|leverag|securiti[sz]|titrisation|derivativ|d[ée]riv[ée]s|structured|structur[ée]s|syndicat|hedge|portfolio|portefeuille|commodit|\bfx\b", re.I)


VIE_RE = re.compile(r"\bV\.?\s?I\.?\s?E\b")   # en majuscules seulement (« vie privée » n'est pas un VIE)
# « stage » au sens d'étape d'investissement, ou « graduate » au sens de diplômé : pas des stages
NOT_INTERN = re.compile(r"\b(?:early|late|later|growth|seed|multi|all|every|any|different|various|across|venture|investment|development|clinical|final|next|first|second)[- ](?:stages?)\b|"
                        r"\bstages? of\b|graduate[sd]? (?:of|from|de|du)\b|\bgraduated\b|undergraduate degree|graduate degree", re.I)


def senior_title(t):
    return bool(REAL_SENIOR.search(SENIOR_OK.sub(' ', t or '')))


def is_intern(title):
    t = NOT_INTERN.sub(' ', title or '')
    if not (INTERN.search(t) or VIE_RE.search(t)) or NAVLIKE.search(t.strip()): return False
    rest = re.sub(INTERN, '', t)
    if EXCLUDE.search(rest) and (not EXPLICIT_STAGE.search(t) or senior_title(rest) or STAFF_ROLE.search(t)): return False
    words = [w.lower() for w in re.findall(r"[\w&/'-]+", t)]
    if len(words) <= 4 and all(w in GENERIC or w.isdigit() for w in words): return False
    return True


# ---------------------------------------------------------------- textes qui ne sont pas des offres
# titres de page (« Carrières | X », « Nos offres de stage »), bios (« X a rejoint… après un stage chez… »),
# bandeaux cookies / mentions légales, articles et témoignages (« Rencontre avec notre stagiaire »)
PAGE_HEAD = re.compile(r"^(?:carri[èe]res?|careers?|nous rejoindre|rejoignez[- ]nous|join us|join our team|work with us|travailler (?:chez|avec)|recrutement|"
                       r"offres? d.emploi|job offers?|jobs?|opportunit(?:[ée]s|ies)|early careers?|students?(?: (?:and|&) graduates?)?|"
                       r"[ée]tudiants?(?: (?:et|&) jeunes dipl[ôo]m[ée]s)?|jeunes dipl[ôo]m[ée]s|nos offres(?: de stages?| d.emploi)?|nos stages|our (?:offers|internships|programmes?|programs?)|"
                       r"stages? (?:et|&) alternances?|internships? (?:and|&) graduate (?:programmes?|programs?))\b", re.I)
JUNK = re.compile(r"cookie|consentement|\bconsent\b|privacy|confidentialit[ée]|mentions l[ée]gales|legal notice|politique de|\bgdpr\b|\brgpd\b|terms of use|conditions g[ée]n[ée]rales|"
                  r"newsletter|lire la suite|read more|en savoir plus|cliquez|click here|sign up|s.inscrire|log ?in\b|connexion|"
                  r"\bblog\b|\bnews\b|actualit[ée]s?|\barticle|podcast|webinar|webinaire|\binterview\b|portrait|t[ée]moignage|retour d.exp[ée]rience|rencontre avec|"
                  r"meet (?:our|the)\b|day in the life|une journ[ée]e (?:avec|dans|chez)|how to\b|comment (?:r[ée]ussir|d[ée]crocher|pr[ée]parer|trouver)|\d+ (?:conseils|tips|astuces)|"
                  r"\bannounces?\b|\braises?\b|\bl[èe]ve \d|closes (?:its|a|an|the)|communiqu[ée] de presse|press release|"
                  r"\b(?:a|has|est|was|is) (?:rejoint|joined)\b|\bjoined\b|before joining|avant de rejoindre|previously|pr[ée]c[ée]demment|holds an?\b|titulaire d|"
                  r"is a graduate|graduated from|dipl[ôo]m[ée]e? (?:de|d.|du)\b|began (?:his|her) career|a d[ée]but[ée] (?:sa|son)|"
                  r"\b(?:he|she|his|her)\b|\b(?:il|elle) (?:a|est)\b|a effectu[ée] (?:un|son|plusieurs)|completed (?:an?|his|her) internship|after (?:an?|his|her) internship", re.I)
OFFER_ROLE = re.compile(r"analy|associate|assistant|stagiaire|intern\b|trainee|summer|off[- ]?cycle|m&a|private equity|investissement|investment|financ|audit|transaction|venture|"
                        r"fusions|acquisitions|banking|dette|debt|cr[ée]dit|credit|valuation|asset|gestion|trading|market|conseil|advisory|consult|fund|fonds|equity|"
                        r"immobilier|real estate|infrastructure|strat[ée]g|strategy|risk|risque|compliance|contr[ôo]l|tr[ée]sor|treasury|comptab|account|quant|research|recherche", re.I)


def not_offer(title):
    """Le texte est-il autre chose qu'une offre (titre de page, bio, bandeau cookies, article) ?"""
    t = clean(title)
    if not t: return True
    if JUNK.search(t): return True
    words = t.split()
    if len(words) > 18 or (len(t) > 80 and t.endswith(('.', '!', '?'))): return True  # une phrase, pas un intitulé
    if PAGE_HEAD.search(t):
        # « Early Careers Internship Program AI Security », « Early Career Intern - Product » : une offre, pas le titre de la page Early Careers
        if re.match(r"\s*early careers?\s+(?:internships?|interns?)\b", t, re.I) and len(re.findall(r"[^\W\d_]{3,}", re.sub(r"(?i)\b(?:early|careers?|internships?|interns?|programmes?|programs?|20\d\d)\b", ' ', t))) >= 2: return False
        rest = PAGE_HEAD.sub(' ', t, count=1)
        rest = re.sub(r"\b(?:stages?|internships?|intern|graduates?|programmes?|programs?|alternances?|summer|spring|20\d\d|chez|at|de|des|du|la|le|les|nos|our|and|et|&)\b", ' ', rest, flags=re.I)
        if not OFFER_ROLE.search(rest): return True
    return False


# ---------------------------------------------------------------- offres hors finance
# règles reprises de l'affichage (TK_NONFIN / TK_FINWORD dans fincv_tpl.html), appliquées à la source
NONFIN = re.compile(r"marketing|communication|\brh\b|human resources|ressources humaines|talent acquisition|recrut|recruit|\bit\b|\bsi\b|developer|d[ée]veloppeur|"
                    r"engineer|ing[ée]nieur|software|logiciel|cyber|devops|cloud|\bdesign|achats|procurement|purchas|supply chain|logisti|\blegal\b|juridique|juriste|avocat|"
                    r"facilities|hospitality|h[ôo]tel|sales representative|\bvente|commercial(?! banking)|product (?:manager|owner)|\bux\b|\bui\b|graphi|\bseo\b|\bbrand|"
                    r"[ée]v[ée]nementiel|\bevents?\b|\bpeople\b|payroll|\bpaie\b|office manager|assistant(?:e)? (?:de direction|administrati|commercial|rh)|"
                    r"data (?:engineer|scien)|r[ée]seaux?\b|t[ée]l[ée]com|[ée]lectroni|m[ée]cani|embarqu|chimi|biolog|laboratoire|\bproduction\b|maintenance|qualit[ée]\b|\bhse\b|"
                    r"industrialisation|usine|chantier|\btravaux|\bbtp\b|g[ée]nie civil|architecte|\btest(?:eur|ing)?\b|support (?:it|informatique|technique)|helpdesk|\br&d\b|"
                    r"pr[ée]-?th[èe]se|\bth[èe]se\b|cifre|doctora|thermo|quantique|quantum|spatial|a[ée]rospatial", re.I)
FINWORD = re.compile(r"financ|invest|m\s?&\s?a\b|merger|fusion|acquisition|private equity|venture|\blbo\b|quant(?!ique|um|ifi)|trading|trader|credit|cr[ée]dit|audit|"
                     r"\brisk|risque|compliance|conformit|treasury|tr[ée]sor|banking|banque|\bbank|valuation|[ée]valuation financ|\bequity|\bfunds?\b|\bfonds\b|wealth|patrimoin|"
                     r"\basset|portefeuille|portfolio|actuar|comptab|accounting|contr[ôo]le de gestion|controll|fp&a|fiscal|\btax\b|\bdeals?\b|transaction|structur(?:ing|ed|eur)|"
                     r"produits structur|stress[- ]test|corporate dev|capital[- ](?:investissement|risque|markets)|march[ée]s financiers|\bmarkets\b", re.I)
# intitulés finance « forts » : gardés même dans un grand groupe (« Software Engineer – Investment Team » mis à part, très rare)
CORE_FIN = re.compile(r"m\s?&\s?a\b|merger|fusions?[- ](?:et )?acquisitions?|private equity|capital[- ](?:investissement|risque|d[ée]veloppement)|venture|\bcvc\b|"
                      r"corporate finance|finance d.entreprise|corporate development|corp\.? ?dev\b|d[ée]veloppement corporate|\binvestment(?:s)?\b|investissements?\b|investisseurs?|"
                      r"\blbo\b|fundrais|lev[ée]e de fonds|valuation|due diligence|banque d.affaires|investment bank|business angel|prise de participations?", re.I)
# grands groupes : postes techniques / R&D / industriels jamais finance, sauf intitulé finance fort
GROUP_HORS = re.compile(r"d[ée]velopp(?!ement corporate)|ing[ée]nieur|engineer|software|logiciel|cyber|devops|cloud|\bsap\b|\berp\b|\bit\b|informatique|data (?:engineer|scien)|"
                        r"r[ée]seaux?\b|t[ée]l[ée]com|[ée]lectroni|embarqu|m[ée]cani|thermo|quantifi|quantique|quantum|pr[ée]-?th[èe]se|\bth[èe]se|doctora|\bphd\b|\br&d\b|spatial|"
                        r"chimi|biolog|laboratoire|mat[ée]riaux|\bproduction\b|maintenance|qualit[ée]\b|\bhse\b|\btest(?:eur|ing)?\b|consultant(?:e)? (?:fonctionnel|technique|sap|erp|it|data|cyber|digital|cloud)", re.I)
ANALYST = re.compile(r"\banaly(?:st|ste)s?\b", re.I)
NOT_FIN_ANALYST = re.compile(r"(?:business|data|\bit|\bsoc|test|functional|fonctionnel|syst[eè]mes?|cyber|security|s[ée]curit[ée]|\bsap|\bbi|marketing|supply|crm|digital|web|product|ops|m[ée]tier)\s*-?\s*analy", re.I)


def hors_finance(title):
    """Métier hors finance (marketing, RH, IT, ingénierie…) sans aucun mot finance dans l'intitulé."""
    t = re.sub(r"business develop\w*", ' ', title or '', flags=re.I)
    return bool(NONFIN.search(t)) and not FINWORD.search(t)


# réseau bancaire de détail (agences, guichets) : pas un métier de la finance visé, même avec le mot « banque »
RETAIL_NET = re.compile(r"conseill\w*(?:\(e\))?\s+(?:en\s+|de\s+)?(?:client[èe]le|bancaire|accueil|particuliers?|commercial)|"
                        r"charg[ée]\w*(?:\(e\))?\s+(?:de\s+|d['’]\s*)(?:client[èe]le|accueil)(?!\s+(?:institution|private|banque priv|grands|corporate|entreprises))|"
                        r"agences? bancaires?|\ben agence\b|r[ée]seau (?:d['’]agences|bancaire)|banque de d[ée]tail|retail bank|bank teller|\bteller\b|\bguichet|"
                        r"branch (?:banker|manager|advisor|adviser|intern)|personal banker|personal banking|customer advisor", re.I)
RETAIL_CENTRAL = re.compile(r"risk|risque|audit|strat[ée]g|strategy|compliance|conformit|quant|m\s?&\s?a|inspection", re.I)


def reseau_detail(title):
    t = title or ''
    return bool(RETAIL_NET.search(t)) and not RETAIL_CENTRAL.search(t)


def finance_strict(title, hl_title=None):
    """Grand groupe dont seule la branche finance / CVC nous intéresse (Sopra Steria, CS Group, Air Liquide, Swisscom, CNP…) :
    intitulé finance exigé, postes techniques / R&D écartés sauf intitulé finance fort."""
    t = title or ''
    if CORE_FIN.search(t): return True
    if GROUP_HORS.search(t) or hors_finance(t): return False
    if hl_title is not None and hl_title.search(t): return True
    if FINWORD.search(t): return True
    return bool(ANALYST.search(t) and not NOT_FIN_ANALYST.search(t))


def keep_offer(x, cands=False):
    """Une offre brute est-elle un stage (titre explicite, type de contrat donné par la plateforme, ou fiche qui le dit) ?
    cands : un candidat pas encore vérifié est gardé (passage lent : il voyage jusqu'à veille.py, qui lit la fiche)."""
    t = clean(x.get('title'))
    if not t or not x.get('url'): return False
    if not_offer(t): return False
    if is_intern(t): return True
    com = x.get('commit') or ''
    # type de contrat « stage » donné par la plateforme : seuls les vrais seniors sont écartés
    if com and INTERN_COMMIT.search(com):
        if senior_title(t) or STAFF_ROLE.search(t) or NAVLIKE.search(t) or TITLE_CDI.search(t): return False
        # filtre de recherche d'un agrégateur (LinkedIn, Indeed…) ou filtre Workday : ce n'est pas le contrat écrit sur l'offre.
        # Sans mot de stage dans l'intitulé, la fiche doit le confirmer (mesuré le 21/11/2026 : des CDI « Temps plein » sortaient du filtre « stage » de LinkedIn)
        if x.get('weak') or x.get('src') in WEAK_SRC: return weak_ok(x)
        return True
    # intitulé finance sans le mot « stage » (« Analyste M&A – Juillet 2027 ») : c'est la fiche qui tranche
    if com and NOT_STAGE_COMMIT.search(com): return False
    return cand_ok(x, cands)


# ---------------------------------------------------------------- type « stage » donné par un filtre, pas par l'offre
# Un agrégateur range une annonce dans « stage » d'après son propre classement, et sa recherche filtrée renvoie aussi des annonces
# qui n'y sont pas. Un filtre Workday (« Stagiaire régulier » chez RBC = conseiller en formation, en CDI) peut tromper de la même façon.
# Quand l'intitulé ne dit pas « stage », l'offre n'est affichée qu'une fois sa fiche lue et le stage confirmé par le texte
# (champ « Type d'emploi : Stage », « stage de 6 mois », « convention de stage »…) : jamais sur la seule foi du filtre.
# Indeed, Google, HelloWork : classement fait par l'agrégateur. France Travail (contrat déclaré par l'employeur) et LinkedIn lu par JobSpy
# (« Employment type » pris sur la fiche même) ne sont pas dans la liste ; la recherche LinkedIn de linkedin.py marque ses lignes « weak »
# (elle ne connaît que le filtre de recherche, qui renvoie aussi des « Temps plein »).
# intitulé qui annonce lui-même un CDI (« Manager en Transaction Services - CDI - HF ») sans mot de stage : jamais un stage, quoi que dise le filtre
TITLE_CDI = re.compile(r"\bcdi\b|\bpermanent\b|dur[ée]e\s+ind[ée]termin[ée]e|\bunbefristet\b|\bfestanstellung\b", re.I)
WEAK_SRC = ('indeed', 'glassdoor', 'google', 'hellowork', 'jobijoba', 'meteojob')
VERIF_VIA = WEAK_SRC + ('linkedin', 'workday')  # offres déjà enregistrées à revérifier une fois quand leur intitulé ne dit pas « stage »
PAS_STAGE = set()   # adresses dont la description complète, reçue de l'agrégateur, ne parle pas d'un stage


def weak_ok(x):
    """Annonce rangée dans « stage » par un filtre, intitulé sans mot de stage. Description déjà là : elle tranche.
    Sinon l'annonce est gardée avec « verif » : veille.py lit sa fiche avant de l'afficher."""
    desc = x.get('desc') or ''
    if len(desc) >= 400:
        k = stage_in_text(desc)
        if k:
            x['commit'] = k
            return True
        if len(desc) >= 1500:  # description complète, aucun signe de stage
            PAS_STAGE.add(x.get('url'))
            return False
    x['verif'] = 1
    return True


# ---------------------------------------------------------------- stages dont l'intitulé ne dit pas « stage »
# Beaucoup de boutiques et de fonds écrivent « Analyste M&A – Juillet 2027 (6 mois) » : le mot « stage » n'est que dans la fiche.
# Un intitulé finance junior sans mot de stage est un « candidat » : gardé seulement si sa description dit clairement que c'est un stage
# (champ « Type de contrat : Stage », « convention de stage », « 6-month internship »…). Chaque fiche n'est lue qu'une fois :
# le verdict est gardé dans data/candidats.json (écrit par veille.py seul).
NOT_STAGE_COMMIT = re.compile(r"\bcdi\b|\bcdd\b|permanent|regular|fixed[- ]?term|temporary|freelance|contractor|festanstellung|unbefristet|befristet", re.I)
CAND_NO = re.compile(r"\bcdi\b|\bcdd\b|permanent|full[- ]?time|temps plein|freelance|\bassociates?\b|\bavp\b|exp[ée]riment|experienced|confirm[ée]|"
                     r"\b\d+\s*\+?\s*(?:ans|years?|yrs)\b|mid[- ]level|\bm/w/d\b.*\bsenior", re.I)
JUNIORISH = re.compile(r"\banaly(?:st|ste)s?\b|\bassistant(?:e)?s?\b|\bjunior\b|\bjr\.?\b|charg[ée]e?s?(?:\(e\))?\s+d['’]\s*(?:affaires|[ée]tudes|investissement|analyse)|"
                       r"\b\d{1,2}\s*-?\s*(?:mois|months?)\b|\b(?:six|trois|quatre|cinq)\s+mois\b|"
                       r"\b(?:janv\w*|f[ée]v\w*|mars|avril|mai|juin|juil\w*|ao[uû]t|sept\w*|oct\w*|nov\w*|d[ée]c\w*|jan\w*|feb\w*|march|apr\w*|may|june?|july?|aug\w*|sep\w*|dec\w*)\.?\s+20\d\d\b|"
                       r"\b(?:h1|h2|s1|s2|spring|autumn|fall|winter|printemps|automne|hiver)\s+20\d\d\b", re.I)


def cand_title(title):
    """Intitulé finance junior sans mot de stage : à vérifier dans la fiche."""
    t = clean(title)
    if not t or is_intern(t) or not_offer(t) or NAVLIKE.search(t) or senior_title(t) or STAFF_ROLE.search(t): return False
    if EXCLUDE.search(t) or CAND_NO.search(t) or hors_finance(t) or reseau_detail(t): return False
    if not (CORE_FIN.search(t) or FINWORD.search(t) or (ANALYST.search(t) and not NOT_FIN_ANALYST.search(t))): return False
    return bool(JUNIORISH.search(t))


# champ de contrat écrit dans la fiche (« Type de contrat : Stage », « Employment type: Internship ») ; le premier trouvé décide.
# « contrat » ou « contract » seuls ne comptent qu'avec deux-points (« possibilité de contrat CDI à l'issue » n'est pas le contrat proposé).
_VAL = (r"(?:de\s+|d['’]\s*)?(stages?|stagiaire|internship|intern\b|trainee(?:ship)?|praktikum|werkstudent|working\s+student|apprentissage|alternance|"
        r"volontariat|cdi\b|cdd\b|permanent|regular|fixed[- ]term|temporary|freelance|festanstellung|unbefristet|befristet|indefinido)")
CONTRACT_FIELD = re.compile(r"(?:type\s+de\s+contrat|type\s+d['’]\s*emploi|nature\s+du\s+contrat|type\s+de\s+poste|contract\s+type|type\s+of\s+(?:contract|employment)|"
                            r"employment\s+type|job\s+type|position\s+type|worker\s+(?:sub-?)?type|vertragsart|anstellungsart|tipo\s+de\s+contrato)\s*[:\-–|]?\s*" + _VAL +
                            r"|\b(?:contrat|contract)\s*:\s*" + _VAL, re.I)
# expérience passée ou demandée (« une première expérience en stage », « issu d'un stage de 6 mois », « previous internship ») : jamais lue comme le contrat proposé
_STG = r"(?:stages?|internships?|stagiaires?|summer\s+analyst|praktik\w*)"
# suite d'une liste d'expériences : « une première expérience en stage, en alternance ou en VIE/CDD/CDI »
_LIST = (r"(?:\s*(?:,|/|\bou\b|\bet\b|\bor\b|\band\b)\s*(?:(?:en|in|d['’]|de)\s*)?(?:une?\s+)?"
         r"(?:alternance|apprentissage|v\.?\s?i\.?\s?e\b|cdd|cdi|ann[ée]e\s+de\s+c[ée]sure|c[ée]sure|premier\s+emploi|internships?|stages?|apprenticeships?|placements?))*")
# « une première expérience (stage de fin d'études, année de césure ou premier emploi) » : la parenthèse détaille l'expérience demandée
PAST_PAREN = re.compile(r"(?:exp[ée]riences?|experiences?)\s*\([^)]{0,160}\)", re.I)
PAST_STAGE = re.compile(r"(?:exp[ée]riences?|first\s+experience|r[ée]alis[ée]e?s?|effectu[ée]e?s?|accompli\w*|valid[ée]e?s?|fait|issue?s?|suite\s+[àa]|apr[eè]s|"
                        r"au\s+moins|minimum|dont|y\s+compris|acquise?s?|obtenue?s?|already|completed|done|had|undertaken|gained|acquired|following|including|such\s+as|"
                        r"previous|prior|past|former|relevant|significant|at\s+least|one\s+or\s+more|multiple|several|plusieurs|premi[eè]re?s?|minimum)"
                        r"(?:\s+[\w’'()/-]+){0,4}?\s+\(?" + _STG + r"\b(?:\s+(?:significatifs?|r[ée]ussis?|similaires?|pr[ée]c[ée]dents?|experience))?" + _LIST + r"|"
                        r"\b" + _STG + r"\s+(?:significatifs?|r[ée]ussis?|similaires?|pr[ée]c[ée]dents?|experience|exp[ée]riences?)\b|"
                        r"lors\s+de\s+(?:vos|tes|ses|votre|ton)\s+stages?|au\s+cours\s+de\s+(?:vos|tes|votre|ton)\s+(?:stages?|[ée]tudes)|internships?\s*\(s\)|stage\(s\)|"
                        r"anciens?\s+stagiaires|ex-stagiaires|former\s+interns|our\s+interns\b|nos\s+stagiaires\b|(?:accueill\w*|encadr\w*|form\w*|manag\w*|superv\w*)\s+(?:aussi\s+|[ée]galement\s+)?des\s+stagiaires\b|"
                        r"(?:d[ée]couvr\w*|consult\w*|voir|explore|discover|view|see|browse)\s+(?:nos|toutes\s+nos|les|our|all)\s+(?:\w+\s+){0,2}(?:stages?|internships?|offres\s+de\s+stage)", re.I)
POS_STAGE = re.compile(
    r"conventions?\s+de\s+stage|"
    r"\bstage\s+(?:de\s+|d['’]\s*une\s+dur[ée]e\s+de\s+|d['’]\s*)?(?:\d{1,2}|six|trois|quatre|cinq|douze)\s*(?:[àa-]\s*\d{1,2}\s*)?mois|"
    r"\b(?:\d{1,2}|six|trois|quatre|cinq)\s*mois\s+de\s+stage|"
    r"\bstage\s+(?:de\s+)?(?:fin\s+d['’]\s*[ée]tudes|c[ée]sure|pr[ée][- ]embauche|longue\s+dur[ée]e|off[- ]?cycle|d['’]\s*[ée]t[ée])|"
    r"\bstage\s+(?:[àa]\s+pourvoir|bas[ée]|situ[ée]|localis[ée]|d[ée]butant|commen[çc]ant|d[ée]marrant|[àa]\s+partir|d[èe]s\s+(?:que|le|janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[uû]t|septembre|octobre|novembre|d[ée]cembre))|"
    r"(?:dur[ée]e|date\s+de\s+d[ée]but|d[ée]but|p[ée]riode|gratification|indemnit[ée])\s+du\s+stage|"
    r"\b(?:ce|votre|ton|le|du|en)\s+stage\s+(?:d[ée]butera|commencera|d[ée]marrera|aura\s+lieu|se\s+d[ée]roulera|vous\s+permettra|te\s+permettra|s['’]adresse|est\s+(?:[àa]\s+pourvoir|bas[ée]|d['’]\s*une|de\s+\d|ouvert|propos[ée]))|"
    r"\bce\s+stage\s+(?:est|vous|te|s['’]adresse|permet|offre|a\s+pour|consiste|d[ée]bute|commence|porte|se\s+d[ée]roule|sera|aura|n[ée]cessite|requiert|repr[ée]sente|constitue)|"
    r"(?:seconde|deuxi[èe]me|premi[èe]re|1[èe]re|2[èe]me|2nde)\s+partie\s+de\s+(?:c[ée]sure|ann[ée]e\s+de\s+c[ée]sure)|\bc[ée]sure\s+ou\s+(?:de\s+|en\s+)?(?:stage\s+de\s+)?fin\s+d['’]\s*[ée]tudes|"
    r"fin\s+d['’]\s*[ée]tudes\s+ou\s+(?:de\s+|en\s+)?c[ée]sure|(?:recherch\w*|recrut\w*)\s+(?:des|deux|trois|plusieurs)\s+(?:\w+\s+){0,1}?stagiaires\b|"
    r"(?:recherch\w*|recrut\w*|rejoindre|accueill\w*|int[ée]grer)\s+(?:un|une|un\(e\)|un\.e|un·e|un-e|un/e|son|sa|notre)\s+(?:\w+\s+){0,2}?(?:futur\w*\s+)?stagiaire\b|"
    r"\b(?:seeking|looking\s+for|hiring|recruiting|searching\s+for|to\s+hire)\s+an?\s+(?:\w+\s+){0,3}?intern\b|\binternship\s+(?:agreement|contract)\b|\bintern\s+(?:position|role|contract)\b|"
    r"(?:en\s+tant\s+que|comme|poste\s+de|position\s+de|statut\s+de|offre\s+de)\s+stagiaire|\bstagiaire\s+(?:analyste|au\s+sein|m&a|dans\s+l['’]\s*[ée]quipe)|"
    r"dans\s+le\s+cadre\s+d['’]\s*(?:un|une|votre|ton)\s+(?:stage|c[ée]sure|ann[ée]e\s+de\s+c[ée]sure)|\bann[ée]e\s+de\s+c[ée]sure|\b(?:en|pour\s+une?|id[ée]al\w*\s+pour\s+une?)\s+c[ée]sure|gap[- ]year|"
    r"\b(?:\d{1,2}|six|three|four|five|nine|twelve)[- ]?months?[- ](?:long\s+|duration\s+)?(?:internship|placement|off[- ]cycle|intern\b)|"
    r"\binternship\s+(?:program(?:me)?\s+(?:is|will|starts|runs|lasts)|position|opportunity\s+(?:is|will|in|within|at)|role|period|duration|will|is\s+(?:a|an|for|based|open|available|\d)|starts|starting|start\s+date|lasts|of\s+\d|based|offers|runs)|"
    r"\b(?:this|the)\s+(?:\w+\s+){0,2}?internship\s+(?:is|will|offers|provides|starts|program|programme|position|role|opportunity|runs|lasts)|"
    r"\bas\s+an?\s+(?:\w+\s+){0,2}?intern\b|\b(?:the|an?)\s+(?:\w+\s+){0,1}?intern\s+will\b|\binterns?\s+will\s+(?:be|work|join|gain|support|assist|have)\b|"
    r"\boff[- ]cycle\s+(?:internship|intern|analyst|program(?:me)?|position)|\bsummer\s+(?:internship|intern\b|analyst|program(?:me)?\b)|\b" + SUMMER_ROLE.replace(' ', r'\s+') + r"\b|"
    r"\best[áa]gio\b|\bestagi[áa]ri[oa]\b|\bco-op\s+(?:position|term|student|program(?:me)?|placement|role|opportunity)|"
    r"\b(?:pflicht)?praktikum\b|\bpraktikant|\bwerkstudent|\bworking\s+student|\btirocinio\b|\btirocinante|(?<!mejores )(?<!buenas )(?<!las )\bpr[aá]cticas\b(?!\s+(?:de\s+(?:mercado|la\s+industria|desarrollo|seguridad)|[áa]giles|recomendadas|comerciales))|\bbecari[oa]\b|\bstagiair\b|\bafstudeerstage|"
    r"\bindustrial\s+placement|\bplacement\s+year|\byear\s+in\s+industry|\b(?:spring|insight)\s+week|"
    r"contrat\s+(?:d['’]\s*apprentissage|de\s+professionnalisation)|\b(?:poste|offre|contrat)\s+en\s+alternance|rythme\s+(?:d['’]\s*)?alternance|volontariat\s+international", re.I)
NEG_TEXT = re.compile(r"(?:this|the)\s+(?:\w+\s+){0,2}?(?:is\s+)?(?:not|no)\s+(?:an?\s+)?internship|(?:ce|le)\s+(?:poste|contrat)\s+n['’]\s*est\s+pas\s+un\s+stage", re.I)


def _kind(v):
    v = (v or '').lower()
    if re.search(r'cdi|cdd|permanent|regular|fixed|temporary|freelance|festanstellung|befristet|indefinido', v): return None
    if re.search(r'apprenti|alternance|werkstudent|working', v): return 'Alternance'
    if re.search(r'v\.?\s?i\.?\s?e|volontariat', v): return 'VIE'
    return 'Stage'


def stage_in_text(text):
    """La description dit-elle clairement que le poste est un stage ? Renvoie le type ('Stage', 'Alternance', 'VIE') ou None."""
    t = clean(text)[:15000]
    if not t: return None
    m = CONTRACT_FIELD.search(t)
    if m:  # « Type de contrat : CDI » ou « Contract type: Internship » : la fiche le dit en toutes lettres
        # « Job Type: Stagiaire régulier (Trainee) » (RBC) : un conseiller en formation embauché en CDI, pas un stage
        if re.search(r'^\W{0,3}(?:r[ée]guli[eè]re?|regular|permanent)\b', t[m.end():m.end() + 20], re.I): return None
        return _kind(m.group(1) or m.group(2))
    t2 = PAST_STAGE.sub(' ', PAST_PAREN.sub(' ', t))
    if NEG_TEXT.search(t2): return None
    m = POS_STAGE.search(t2)
    if not m: return 'VIE' if VIE_RE.search(t2) else None
    w = m.group(0).lower()
    if re.search(r'apprenti|alternance|professionnalisation|werkstudent|working student', w): return 'Alternance'
    if 'volontariat' in w: return 'VIE'
    return 'Stage'


CAND_FILE = 'candidats.json'
CAND_TEXT_MAX = 4000
CAND_RETRY_DAYS = 7      # fiche illisible : nouvel essai après ce délai
CAND_FORGET_DAYS = 45    # adresse plus vue depuis ce délai : oubliée
CAND_BOOT_DAYS = 2       # offres vérifiées dans les 2 jours qui suivent la mise en route : déjà en ligne, pas « nouvelles »
_CAND = {}
CAND_PENDING = {}        # adresse -> (clé de lecture de la fiche, structure)


def cand_db():
    if not _CAND:
        d = load(CAND_FILE) or {}
        _CAND['since'] = d.get('since') or NOW.strftime('%Y-%m-%d')
        _CAND['v'] = d.get('v') if isinstance(d.get('v'), dict) else {}
        _CAND['dirty'] = not d
    return _CAND


def cand_ok(x, keep_unknown=False):
    """Candidat gardé ? Description déjà là : décidé tout de suite. Sinon verdict en cache, ou fiche mise en file de lecture.
    keep_unknown (passage lent) : un candidat pas encore vérifié voyage jusqu'à veille.py, qui lit la fiche."""
    t = clean(x.get('title'))
    if not x.get('url') or not cand_title(t): return False
    desc = x.get('desc') or ''
    if len(desc) >= 400:
        k = stage_in_text(desc)
        if k:
            x['commit'] = k; x['cand'] = 1
            return True
        if len(desc) >= 1500 or not x.get('detail'): return False  # fiche complète déjà reçue : ce n'est pas un stage
    db = cand_db(); key = x['url']; today = NOW.strftime('%Y-%m-%d')
    e = db['v'].get(key)
    if e:
        if e.get('l') != today: e['l'] = today; db['dirty'] = True
        if e.get('r') == 's':
            x['commit'] = e.get('k') or 'Stage'; x['cand'] = 1
            if e.get('t') and len(e['t']) > len(desc): x['desc'] = e['t']
            if (e.get('f') or '') <= _boot_end(): x['cand_boot'] = 1
            return True
        if e.get('r') == 'n': return False
        if e.get('r') == 'x' and (e.get('c') or '') > (NOW - dt.timedelta(days=CAND_RETRY_DAYS)).strftime('%Y-%m-%d'): return False
    CAND_PENDING.setdefault(key, (list(x['detail']) if x.get('detail') else ['page', key], x.get('_cid') or ''))
    return keep_unknown


def _boot_end():
    d = dt.date.fromisoformat(cand_db()['since']) + dt.timedelta(days=CAND_BOOT_DAYS)
    return d.isoformat()


def cand_check(key):
    """Lit la fiche d'un candidat et garde le verdict ('s' stage, 'n' pas un stage, 'x' illisible). Renvoie le verdict."""
    db = cand_db(); today = NOW.strftime('%Y-%m-%d')
    dk, _cid = CAND_PENDING.get(key) or (['page', key], '')
    e = db['v'].get(key) or {'f': today}
    try:
        txt = detail_text(dk[0], dk[1])[0]
        k = stage_in_text(txt)
        e.update(r='s' if k else 'n', c=today, l=today)
        if k: e['k'] = k; e['t'] = clean(txt)[:CAND_TEXT_MAX]
        else: e.pop('t', None); e.pop('k', None)
    except Exception:
        e.update(r='x', c=today, l=today)
    db['v'][key] = e; db['dirty'] = True
    CAND_PENDING.pop(key, None)
    return e['r']


def cand_save():
    db = cand_db()
    limit = (NOW - dt.timedelta(days=CAND_FORGET_DAYS)).strftime('%Y-%m-%d')
    old = [k for k, e in db['v'].items() if (e.get('l') or '') < limit]
    for k in old: db['v'].pop(k, None)
    if db.get('dirty') or old:
        save(CAND_FILE, {'since': db['since'], 'v': db['v']})
        db['dirty'] = False


def contract_of(t):
    t = (t or '').lower()
    if re.search(r'alternan|apprenti|work[- ]study|werkstudent|working student|student worker|professionnalisation|contrat pro\b', t): return 'Alternance'
    if re.search(r'\bv\.?\s?i\.?\s?e\b|volontariat international', t): return 'VIE'
    if re.search(r'summer', t): return 'Summer'
    if re.search(r'off[\s-]?cycle', t): return 'Off-cycle'
    if re.search(r'spring|insight', t): return 'Spring / Insight'
    if re.search(r'graduate', t) and not re.search(r'intern|stage', t): return 'Graduate'
    return 'Stage'


def domain_of(title, desc, fam):
    for n, rx in DOMAINS:
        if rx.search(title or ''): return n
    head = (desc or '')[:1500]
    for n, rx in DOMAINS:
        if rx.search(head): return n
    return FAM_DOMAIN.get(fam, 'Autre')


WEEKS_SKIP = re.compile(r"^\s*(?:of\s+)?(?:paid\s+)?(?:leave|vacation|holiday|annual|notice|cong[ée]s|de cong|de vacances|pr[ée]avis)", re.I)
# « 6 mois d'expérience », « dans les 6 mois », « tous les 3 mois » : pas une durée de stage
DUR_AFTER_SKIP = re.compile(r"^['’]?s?\s*(?:minimum\s+|au moins\s+|at least\s+)?(?:d['’]\s*exp[ée]rience|de pratique|of (?:relevant |professional |work )?experience|experience|exp[ée]rience|apr[èe]s|after|ago|plus tard|later|d['’]anciennet[ée])", re.I)
DUR_BEFORE_SKIP = re.compile(r"(?:dans les|within|every|tous les|toutes les|chaque|il y a|depuis|since|last|derniers?|past|prochains|next|tou?tes? les|d[ée]lai de|pendant les|during the first)\s*$", re.I)
# « dont au moins 6 mois en vente », « période d'essai de 4 mois », « notice period of 3 months » : expérience demandée ou clause d'un CDI
EXP_BEFORE = re.compile(r"(?:dont(?: au moins| minimum)?|including(?: at least)?|of which(?: at least)?|p[ée]riode d['’]\s*essai(?: de| d['’]une dur[ée]e de)?|"
                        r"(?:probation(?:ary)?|trial|notice) period(?: of)?|pr[ée]avis(?: de)?)\s*$", re.I)
EXP_AFTER = re.compile(r"^['’]?s?\s*(?:minimum\s+|au moins\s+|at least\s+)?(?:d['’]\s*exp[ée]rience|de pratique|of (?:relevant |professional |work )?experience|experience|exp[ée]rience|d['’]anciennet[ée])", re.I)
# « expérience d'au moins 6 mois », « previous experiences (12 months) » : le nombre de mois suit directement le mot « expérience ».
# Le lien doit être direct : « gain experience during a 10-week internship » ou « experience, apply for our 18-month Graduate Programme »
# donnent bien la durée du poste (mesuré sur les offres ouvertes le 21/11/2026 avec le workflow « regles »).
EXP_LINK = re.compile(r"(?:exp[ée]riences?|experiences?|anciennet[ée]|seniority)\b[\s(:\-–]*"
                      r"(?:(?:professionnelle|significative|r[ée]ussie|pr[ée]alable|requise|minimale?|minimum|relevant|prior|previous|professional|required|work)\s+){0,2}"
                      r"(?:(?:de|d['’]|of|en|in)\s*)?(?:(?:au moins|au minimum|minimum|at least|a minimum of|min\.?)\s*(?:de\s+|of\s+)?)?$", re.I)


def exp_context(t, pos):
    """Le nombre de mois placé à « pos » décrit-il une expérience demandée plutôt que la durée du poste ?"""
    return bool(EXP_LINK.search(t[max(0, pos - 70):pos]))
# fenêtre de candidature / date limite : jamais lue comme début ou durée
WINDOW_CTX = re.compile(r"(?:candidat|application|apply|postul|bewerb|sollicit|solicitud|plazo|recrutement|recruitment|deadline|date limite|entretiens?|interviews?|cl[ôo]tur|closing|publi[ée]|posted|valable|jusqu)", re.I)
END_GAP = re.compile(r"\b(?:fin|end|ending|until|till|bis|tot|fino|hasta|jusqu\w*|to|au|aux|à|deadline|limite|avant|before|by|cl[ôo]tur\w*|close[sd]?|closing|expir\w*|valable|candidat\w*|applications?|apply|postul\w*)\b", re.I)
ASAP_RE = re.compile(r"\b(?:asap|a\.s\.a\.p|as soon as possible|d[èe]s que possible|imm[ée]diatement|immediate(?:ly)?|d[èe]s maintenant|au plus t[ôo]t|d[èe]s à pr[ée]sent|ab sofort|per direct|zo snel mogelijk|quanto prima|al pi[uù] presto|lo antes posible|cuanto antes)\b", re.I)
START_KW = re.compile(r"(?:date de d[ée]but|d[ée]but(?: du stage| de stage| de mission)?|start(?:ing)?(?: date)?|starts|commen\w+|[àa] partir d(?:[eu]|['’])|[àa] compter d(?:[eu]|['’])|rentr[ée]e (?:de |d['’]\s*)(?=(?:" + MONTH_RE + r")\b)|d[èe]s le mois d(?:e |['’]\s*)|\bfrom (?=(?:(?:the )?(?:early|mid|late|beginning of|start of)[\s-]+)?(?:" + MONTH_RE + r")\b)|disponibilit[ée]|à pou(?:r)?voir|p[ée]riode souhait[ée]e|prise de poste|prises? de fonctions?|entr[ée]e en fonctions?|date d['’]\s*entr[ée]e|arriv[ée]e(?: souhait[ée]e| pr[ée]vue)?|available from|joining date|beginn|eintrittsdatum|eintritt|startdatum|ingangsdatum|data di inizio|inizio|fecha de inicio|fecha de incorporaci[óo]n|incorporaci[óo]n|a partir del?|d[ée]marrage|intake|int[ée]gration|beginning|starting from|d[èe]s (?=(?:" + MONTH_RE + r")\b)|\bab (?=(?:" + MONTH_RE + r")\b)|\bab (?=(?:dem )?\d{1,2}\.)|\bdesde (?=(?:el )?(?:mes de )?(?:" + MONTH_RE + r")\b)|\bper (?=(?:" + MONTH_RE + r")\b))", re.I)


def _num(s):
    return int(s) if s.isdigit() else NUMW.get(s)


def _months_between(y1, m1, y2, m2, d1=None, d2=None):
    if d1 and d2:
        try:
            n = round(((dt.date(y2, m2, d2) - dt.date(y1, m1, d1)).days + 1) / 30.44)
        except Exception:
            return None
    else:
        n = (y2 - y1) * 12 + (m2 - m1) + 1
    return n if 1 <= n <= 24 else None


DMY = r"(\d{1,2})[/.-](\d{1,2})[/.-](20\d{2})"
DMONY = r"(\d{1,2})(?:er|st|nd|rd|th)?\s+(" + MONTH_RE + r")\.?\s+(20\d{2})"
MONY = r"(" + MONTH_RE + r")\.?\s*(20\d{2})?"
RANGE_SEP = r"\s*(?:-|–|—|à|au|a|to|till|until|through|thru|bis|tot en met|tot|t/m|hasta|al|jusqu['’]?(?:au|à|en)?|/)\s*(?:(?:early|mid|late|début|mi|fin)[\s-]+)?"


GRAD_CTX = re.compile(r"graduat|dipl[oô]m[ée]?s?\b|obtention du|class of|promo(?:tion)?\s+20|full[- ]?time (?:employment|role|position|offer|hire)|return offer|cdi\b|embauche|e? ?nroll?ed|inscrit", re.I)  # dates de diplôme, d'études ou d'embauche après le stage, pas le stage


def period_of(text):
    """Période de stage écrite en clair (« du 05/01/2027 au 30/06/2027 », « janvier à juin 2027 », « Sept 2027 – Feb 2028 »).
    Renvoie (début 'AAAA-MM', durée en mois) ou (None, None). Ignore les fenêtres de candidature."""
    t = (text or '').lower()
    for m in re.finditer(r"(?:du\s+|from\s+|de\s+)?" + DMY + RANGE_SEP + DMY, t):
        if WINDOW_CTX.search(t[max(0, m.start() - 45):m.start()]) or GRAD_CTX.search(t[max(0, m.start() - 60):m.start()]): continue
        d1, m1, y1, d2, m2, y2 = (int(x) for x in m.groups())
        if 1 <= m1 <= 12 and 1 <= m2 <= 12:
            n = _months_between(y1, m1, y2, m2, d1, d2)
            if n: return f"{y1}-{m1:02d}", n
    for m in re.finditer(r"(?:du\s+|from\s+|de\s+)?" + DMONY + RANGE_SEP + DMONY, t):
        if WINDOW_CTX.search(t[max(0, m.start() - 45):m.start()]) or GRAD_CTX.search(t[max(0, m.start() - 60):m.start()]): continue
        d1, mo1, y1, d2, mo2, y2 = m.groups()
        n = _months_between(int(y1), MONTHS[mo1], int(y2), MONTHS[mo2], int(d1), int(d2))
        if n: return f"{y1}-{MONTHS[mo1]:02d}", n
    for m in re.finditer(r"(?:du\s+|from\s+|de\s+)?\b(\d{1,2})(?:er|st|nd|rd|th)?\s+(" + MONTH_RE + r")\.?" + RANGE_SEP + r"(\d{1,2})(?:er|st|nd|rd|th)?\s+(" + MONTH_RE + r")\.?,?\s+(20\d{2})\b", t):
        if WINDOW_CTX.search(t[max(0, m.start() - 45):m.start()]) or GRAD_CTX.search(t[max(0, m.start() - 60):m.start()]): continue
        d1, mo1, d2, mo2, y2 = m.groups()
        a, b, y2 = MONTHS[mo1], MONTHS[mo2], int(y2)
        y1 = y2 if a <= b else y2 - 1
        n = _months_between(y1, a, y2, b, int(d1), int(d2))
        if n: return f"{y1}-{a:02d}", n
    for m in re.finditer(r"\b(?:de\s+|d['’]\s*|from\s+|du mois de\s+|von\s+|van\s+|de\s+|(?:early|mid|late|début|mi)[\s-]+)?" + MONY + RANGE_SEP + r"(?:fin\s+|end of\s+)?" + r"(" + MONTH_RE + r")\.?\s*(20\d{2})\b", t):
        if WINDOW_CTX.search(t[max(0, m.start() - 45):m.start()]) or GRAD_CTX.search(t[max(0, m.start() - 60):m.start()]): continue
        mo1, y1, mo2, y2 = m.groups()
        a, b, y2 = MONTHS[mo1], MONTHS[mo2], int(y2)
        y1 = int(y1) if y1 else (y2 if a <= b else y2 - 1)
        n = _months_between(y1, a, y2, b)
        if n: return f"{y1}-{a:02d}", n
    # format américain : « June 7, 2027 – August 13, 2027 », « January 4 to April 30, 2027 », « Monday, June 7th through Friday, August 13th 2027 »
    for m in re.finditer(r"\b(" + MONTH_RE + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(20\d{2}))?" + RANGE_SEP + r"(?:[a-z]+day,?\s+)?(" + MONTH_RE + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s*(20\d{2})\b", t):
        if WINDOW_CTX.search(t[max(0, m.start() - 45):m.start()]) or GRAD_CTX.search(t[max(0, m.start() - 60):m.start()]): continue
        mo1, d1, y1, mo2, d2, y2 = m.groups()
        a, b, y2 = MONTHS[mo1], MONTHS[mo2], int(y2)
        y1 = int(y1) if y1 else (y2 if a <= b else y2 - 1)
        n = _months_between(y1, a, y2, b, int(d1), int(d2))
        if n: return f"{y1}-{a:02d}", n
    return None, None


def months_of(text):
    """Durée du stage en mois, seulement si elle est écrite (jamais devinée)."""
    t = (text or '').lower()
    t = re.sub(r'\((\d{1,2})\)', r'\1', t)  # « six (6) mois »
    t = t.replace(' ', ' ')
    W = r'\b(\d{1,2}|' + '|'.join(NUMW) + r')'
    ok = lambda m: (not DUR_AFTER_SKIP.search(t[m.end():m.end() + 30]) and not DUR_BEFORE_SKIP.search(t[max(0, m.start() - 25):m.start()])
                    and not EXP_BEFORE.search(t[max(0, m.start() - 45):m.start()]) and not exp_context(t, m.start()))
    # « 4 à 6 mois », « 4-6 months », « entre 4 et 6 mois », « 4 or 6 months » : la durée la plus longue
    for m in re.finditer(r'(?:entre\s+|between\s+)?' + W + r'\s*(?:-|–|à|a|to|/|et|and|ou|or)\s*' + W + r'\s*(?:mois|months?|monaten?|maanden|mesi|meses)\b', t):
        a, b = _num(m.group(1)), _num(m.group(2))
        if a and b and 1 <= a < b <= 24 and ok(m): return b
    for m in re.finditer(W + r'\s*[- ]?(?:mois|months?|month|mo|monaten?|monatig\w*|maanden|mesi|meses)\b', t):
        n = _num(m.group(1))
        if n and 1 <= n <= 24 and ok(m): return n
    m = re.search(r"\b(?:un|one|1)\s+semestre\b|\bsemester[- ]long\b|\bone semester\b", t)
    if m: return 6
    for m in re.finditer(r"\b(?:un|one|1|a)[\s-](?:an|year)\b(?:\s+(?:internship|placement|stage|de stage|contract|programme|program))?", t):
        if ok(m) and re.search(r"intern|placement|stage|stagiaire|c[ée]sure|gap year|contrat|contract|dur[ée]e|duration|programme|program", t[max(0, m.start() - 40):m.end() + 40]):
            return 12
    m = re.search(r"\b(?:dur[ée]e|duration|dauer|duur|durata|duraci[óo]n)\s*\((?:en|in|in den)?\s*(?:mois|months?|monaten|maanden|mesi|meses)\)\s*:?\s*(\d{1,2})\b", t)
    if m and 1 <= int(m.group(1)) <= 24: return int(m.group(1))
    # durée en semaines (summer, spring week…) : 10 semaines ≈ 2 mois
    for m in re.finditer(r'\b(\d{1,2}|' + '|'.join(NUMW) + r')[\s-](?:weeks?|semaines?|wochen|weken|settimane|semanas)\b', t):
        n = int(m.group(1)) if m.group(1).isdigit() else NUMW[m.group(1)]
        if re.search(r'process|processus|recrut|recruit|hiring|r[ée]ponse|response|d[ée]lai|notice|pr[ée]avis|feedback', t[max(0, m.start() - 45):m.start()]): continue  # délai de recrutement, pas la durée
        if 3 <= n <= 30 and not WEEKS_SKIP.search(t[m.end():m.end() + 25]) and ok(m): return max(1, round(n / 4.33))
    # période écrite en clair : durée calculée
    _, n = period_of(t)
    return n


def exp_months(text):
    """Nombres de mois que le texte cite comme expérience demandée, période d'essai ou préavis : jamais la durée d'un stage."""
    t = (text or '').lower().replace('\u00a0', ' ')
    t = re.sub(r'\((\d{1,2})\)', r'\1', t)
    out = set()
    for m in re.finditer(r'\b(\d{1,2}|' + '|'.join(NUMW) + r')\s*[- ]?(?:mois|months?|month|monaten?)\b', t):
        n = _num(m.group(1))
        if n and (EXP_AFTER.search(t[m.end():m.end() + 30]) or EXP_BEFORE.search(t[max(0, m.start() - 45):m.start()]) or exp_context(t, m.start())):
            out.add(n)
    return out


def cesure_of(text):
    """Le texte parle-t-il d'un stage de césure (année de césure, gap year) ? Ne donne pas de durée."""
    return bool(re.search(r"c[ée]sure|gap[- ]year|ann[ée]e de c[ée]sure|year[- ]out", text or '', re.I))


def ymd(y, mo, d=1):
    try: return dt.date(int(y), int(mo), int(d)).isoformat()
    except Exception: return None


def find_date(t):
    m = re.search(r'(\d{1,2})[/.-](\d{1,2})[/.-](20\d{2})', t)
    if m: return ymd(m.group(3), m.group(2), m.group(1))
    m = re.search(r'(20\d{2})-(\d{2})-(\d{2})', t)
    if m: return ymd(m.group(1), m.group(2), m.group(3))
    m = re.search(r'(\d{1,2})(?:er|st|nd|rd|th)?\s+(' + MONTH_RE + r')\.?\s+(20\d{2})', t)
    if m: return ymd(m.group(3), MONTHS[m.group(2)], m.group(1))
    m = re.search(r'(' + MONTH_RE + r')\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})', t)
    if m: return ymd(m.group(3), MONTHS[m.group(1)], m.group(2))
    return None


def _year_for(mo):
    """Mois sans année après « à partir de » : la prochaine occurrence de ce mois."""
    return NOW.year if mo >= NOW.month else NOW.year + 1


QUALIF = re.compile(r"^\s*(?:(?:la |le |the )?(?:fin|end of|d[ée]but|mi|mid|early|late|beginning of|start of|courant|mois d(?:e |['’]))[\s-]*(?:de |d['’]\s*|of )?)+", re.I)
ALT_NEXT = re.compile(r"^[^.;\n]{0,25}?\b(?:(?:ou|or|oder|voire)\b(?:(?!\b(?:fin|end|ends|ending|until|till|jusqu\w*|bis)\b)[^.;\n]){0,30}?|(?:et|and|und|puis)\s+(?:en\s+|in\s+|im\s+)?)\b(" + MONTH_RE + r")\.?\s*(20\d{2})\b", re.I)
NEAR = 250  # une date de repli se lit près de la date passée qu'elle remplace, pas à l'autre bout de la page
# fin de la fenêtre lue après un mot de début : saut de ligne, point-virgule ou point de fin de phrase. Le point d'une date
# (« 01.03.2027 », « 1. April 2027 ») ou celui qui précède une année n'en est pas un.
FULLTIME_AFTER = re.compile(r"\bintern(?:ship)?\b[^.;\n]{0,25}\b(?:" + MONTH_RE + r")\.?\s*20\d{2}[^.;\n]{0,25}$")
DATE_CUT = re.compile(r"[\n;]|\.(?!\s*20\d{2})(?!(?<=\d\.)\s?(?:\d{1,2}\.\s?20\d{2}|(?:" + MONTH_RE + r")\b))")


def _start_of(text, loose=True, future=False):
    t = (text or '').lower().replace(' ', ' ')
    # 1. période écrite en clair (« juillet à décembre 2027 », « du 05/01/2027 au 30/06/2027 ») : le début, pas la fin
    s, _ = period_of(t)
    if s: return s
    # 2. mot-clé de début suivi d'une date ; rien entre les deux qui parle de fin ou de date limite
    cur = NOW.strftime('%Y-%m')
    past = []  # position de la première date passée rencontrée

    def late(r, pos):  # date déjà passée : on continue à chercher, mais seulement tout près (« septembre 2026 ou janvier 2027 »)
        if not future: return False
        if r < cur:
            if not past: past.append(pos)
            return True
        return bool(past) and abs(pos - past[0]) > NEAR

    def alt(end):  # autre date proposée juste après une date passée
        a = ALT_NEXT.search(t[end:end + 90])
        if a:
            r2 = f"{a.group(2)}-{MONTHS[a.group(1)]:02d}"
            if r2 >= cur: return r2
        q = re.match(r"\s*(?:ou|or|oder|/)\s*q([1-4])\s*(20\d{2})\b", t[end:end + 30])
        if q:
            r2 = f"{q.group(2)}-{(int(q.group(1)) - 1) * 3 + 1:02d}"
            if r2 >= cur: return r2
        return None
    for k in START_KW.finditer(t):
        win = t[k.end():k.end() + 45]
        cut = DATE_CUT.search(win)
        if cut: win = win[:cut.start()]
        frm = k.group(0).startswith('from')
        if frm and (WINDOW_CTX.search(t[max(0, k.start() - 40):k.start()]) or GRAD_CTX.search(t[max(0, k.start() - 60):k.start()])): continue
        if re.search(r'\bposting\s*$', t[max(0, k.start() - 12):k.start()]): continue  # « Posting Start Date » : mise en ligne de l'annonce
        pats = ((r'(' + MONTH_RE + r')\.?\s*(20\d{2})\b', lambda m: (int(m.group(2)), MONTHS[m.group(1)])),
                (r'(20\d{2})-(\d{2})(?:-\d{2})?\b', lambda m: (int(m.group(1)), int(m.group(2)))),
                (r'\b(\d{1,2})[/.](\d{1,2})[/.](20\d{2})\b', lambda m: (int(m.group(3)), int(m.group(2)))),
                (r'\b(\d{1,2})/(20\d{2})\b', lambda m: (int(m.group(2)), int(m.group(1)))),
                (r'\b(' + MONTH_RE + r')\b(?!\.?\s*\d)', lambda m: (_year_for(MONTHS[m.group(1)]), MONTHS[m.group(1)])),
                # à l'américaine : « January 15, 2027 », « June 1st, 2027 » ; puis le mois et le jour sans année (« January 1st »)
                (r'\b(' + MONTH_RE + r')\.?\s+\d{1,2}(?:st|nd|rd|th)?[.,]?\s+(20\d{2})\b', lambda m: (int(m.group(2)), MONTHS[m.group(1)])),
                (r'\b(' + MONTH_RE + r')\s+\d{1,2}(?:st|nd|rd|th)\b(?![.,]?\s*20\d{2})', lambda m: (_year_for(MONTHS[m.group(1)]), MONTHS[m.group(1)])),
                # trimestre avec son année (« start date: Q1 2027 ») : premier mois du trimestre
                (r'\bq([1-4])\s*(20\d{2})\b', lambda m: (int(m.group(2)), (int(m.group(1)) - 1) * 3 + 1)))
        best = None
        for i, (p, f) in enumerate(pats):
            if frm and i in (4, 6): continue  # « from May », « from May 1st » sans année : trop ambigu
            m = re.search(p, win)
            if m and (best is None or m.start() < best[0].start()): best = (m, f)
        if not best: continue
        m, f = best
        gap = QUALIF.sub('', win[:m.start()])  # « à partir de fin janvier », « from mid-January » : la date reste un début
        if END_GAP.search(gap) or len(gap) > 30: continue
        # « able to intern in June 2027, and start full time in July 2028 » : la seconde date est l'embauche après le stage.
        # « Availability to start full-time in January 2027 », sans stage daté juste avant, reste un début.
        if re.search(r'full[- ]?time', gap) and FULLTIME_AFTER.search(t[max(0, k.start() - 90):k.start()]): continue
        y, mo = f(m)
        if 1 <= mo <= 12:
            r = f"{y}-{mo:02d}"
            if not late(r, k.start()): return r
            if r >= cur: continue
            r2 = alt(k.end() + m.end())
            if r2: return r2
    # 2b. date suivie du mot de début (« for a September 2027 start », « janvier 2027 intake »)
    for m in re.finditer(r'\b(' + MONTH_RE + r')\.?\s*(20\d{2})\s*(?:start(?:ing)?|start date|intake|entry|cohort)\b', t):
        if WINDOW_CTX.search(t[max(0, m.start() - 40):m.start()]) or GRAD_CTX.search(t[max(0, m.start() - 60):m.start()]): continue
        r = f"{m.group(2)}-{MONTHS[m.group(1)]:02d}"
        if not late(r, m.start()): return r
    # 2c. date juste après le nom du stage (« Stage de 6 mois – janvier 2027 », « Internship (June 2027) »), sans mot de fin ou de candidature entre les deux
    for m in re.finditer(r"\b(?:stage|stagiaire|internship|intern|placement|off[- ]?cycle|alternance|apprentissage|apprenticeship|v\.?i\.?e)\b([^.\n;]{0,40}?)\b(" + MONTH_RE + r")\.?\s*(20\d{2})\b", t):
        gap = m.group(1)
        if END_GAP.search(QUALIF.sub('', gap)) and END_GAP.search(gap) or WINDOW_CTX.search(gap) or WINDOW_CTX.search(t[max(0, m.start() - 40):m.start()]): continue
        r = f"{m.group(3)}-{MONTHS[m.group(2)]:02d}"
        if not late(r, m.start()): return r
        if r >= cur: continue
        r2 = alt(m.end())
        if r2: return r2
    if not loose: return None
    # 3. titre : « Stage M&A – janvier 2027 » (mais pas « Clôture 15 janvier 2027 »)
    for m in re.finditer(r'\b(' + MONTH_RE + r')\.?\s+(20\d{2})', t):
        if re.search(r'(?:cl[ôo]tur\w*|deadline|limite|avant|before|until|jusqu\w*|apply by|\bfin|\bend|expir\w*)\W*(?:le\s+|du\s+|on\s+|au\s+)?(?:\d{1,2}(?:er|st|nd|rd|th)?\s*)?$', t[max(0, m.start() - 30):m.start()]): continue
        r = f"{m.group(2)}-{MONTHS[m.group(1)]:02d}"
        if not late(r, m.start()): return r
    return None


def start_of(text, loose=True):
    r = _start_of(text, loose, future=True) or semester_start(text) or (quarter_start(text) if loose else None)  # trimestre : seulement dans le titre
    return r if r and r >= NOW.strftime('%Y-%m') else None


FR_MONTH = r"janvier|janv|f[ée]vrier|f[ée]vr|avril|avr|juin|juillet|juil|ao[uû]t|septembre|octobre|novembre|d[ée]cembre|déc"
BARE_OK = {'janvier', 'février', 'fevrier', 'avril', 'juin', 'juillet', 'août', 'aout', 'septembre', 'octobre', 'novembre', 'décembre', 'decembre',
           'january', 'february', 'april', 'june', 'july', 'august', 'september', 'october', 'november', 'december', 'januar', 'februar'}  # ni « May », « March », « Mars », « Mayo » (noms propres)
YY = lambda: {NOW.year % 100 + i for i in range(3)}


def title_extra(title):
    """Formes courtes propres aux titres : « Janv. 27 », « Dec 26/Jan 27 », « Jan '27 », mois seul entre séparateurs (« Stage - Janvier - Juriste »)."""
    t = (title or '').lower().replace(' ', ' ')
    cur = NOW.strftime('%Y-%m')
    if WINDOW_CTX.search(t): return None
    cands = []
    for m in re.finditer(r"\b(" + MONTH_RE + r")\.?\s*['’]?(\d{2})\s*/\s*(" + MONTH_RE + r")\.?\s*['’]?(\d{2})\b(?![\d/.:])", t):  # « Dec 26/Jan 27 »
        cands += [(m.group(1), m.group(2)), (m.group(3), m.group(4))]
    for m in re.finditer(r"\b(" + MONTH_RE + r")\.?\s*['’](\d{2})\b(?![\d/.:])", t): cands.append((m.group(1), m.group(2)))  # « Jan '27 »
    for m in re.finditer(r"(?<![\d/])\b(" + FR_MONTH + r")\.?\s+(\d{2})\b(?![\d/.:h])", t): cands.append((m.group(1), m.group(2)))  # « Janv. 27 » (en français le jour précède le mois)
    for mo, yy in cands:
        if int(yy) in YY() and mo in MONTHS:
            r = f"20{yy}-{MONTHS[mo]:02d}"
            if r >= cur: return r
    ys = set(re.findall(r'\b(20\d{2})\b', t))
    if len(ys) == 1:  # « 2027 - March Start », « 2027 (January - June Start) », « January and July Intake » : mois de rentrée, avec la seule année du titre
        y = next(iter(ys))
        for m in re.finditer(r"\b(" + MONTH_RE + r")\b(?:\s*(?:-|–|/|and|et|or|ou|&)\s*(?:" + MONTH_RE + r")\b)?\s*(?:start|starts|starters?|intake|entry|cohort)\b", t):
            r = f"{y}-{MONTHS[m.group(1)]:02d}"
            if r >= cur: return r
    for m in re.finditer(r"(?:^|[-–—|(/,:]\s*)(" + MONTH_RE + r")\.?\s*(?=[-–—|)/,]|$)", t):  # mois seul, isolé par des séparateurs
        mo = m.group(1)
        if mo not in BARE_OK or len(ys) > 1: continue
        y = int(next(iter(ys))) if ys else _year_for(MONTHS[mo])
        r = f"{y}-{MONTHS[mo]:02d}"
        if r >= cur: return r
    return None


def title_range(title):
    """« 2027 … Off Cycle Internship, July - September » : période du titre sans année, avec la seule année écrite dans le titre."""
    t = (title or '').lower()
    ys = set(re.findall(r'\b(20\d{2})\b', t))
    if len(ys) != 1: return None, None
    y = int(ys.pop())
    m = re.search(r'\b(' + MONTH_RE + r')\.?' + RANGE_SEP + r'(' + MONTH_RE + r')\b', t)
    if not m or WINDOW_CTX.search(t[max(0, m.start() - 40):m.start()]): return None, None
    a, b = MONTHS[m.group(1)], MONTHS[m.group(2)]
    y2 = y if b >= a else y + 1
    n = _months_between(y, a, y2, b)
    s = f"{y}-{a:02d}"
    return (s if s >= NOW.strftime('%Y-%m') else None), n


def months_with_title(title, text):
    return months_of(title) or title_range(title)[1] or months_of(text)


def start_with_title(title, text):
    """Début écrit dans le titre, sinon dans le texte. Quand le texte écrit un mois avec une année déjà passée
    (« débutera en mars-avril 2026 ») alors que le titre annonce une seule année à venir (« Stage 2027 »), c'est le mois du texte avec l'année du titre."""
    r = start_of(title) or title_range(title)[0] or title_extra(title) or start_of(text, loose=False)
    if r: return r
    raw = _start_of(text or '', loose=False)
    ys = set(re.findall(r'\b(20\d{2})\b', title or ''))
    if raw and len(ys) == 1:
        y = ys.pop(); fixed = f"{y}-{raw[5:7]}"
        if raw[:4] < y and fixed >= NOW.strftime('%Y-%m'): return fixed
    return None


# « Q2 2027 », « 2027 … (Q2 - Q4) » : premier mois du trimestre de début, seulement si l'année est écrite à côté ou dans le titre
QUARTER = re.compile(r"\bq([1-4])\b(?:\s*(?:-|–|to|à)\s*q[1-4]\b)?", re.I)


def quarter_start(text):
    t = text or ''
    for m in QUARTER.finditer(t):
        near = re.search(r'\b(20\d{2})\b', t[max(0, m.start() - 20):m.end() + 12])
        ys = set(re.findall(r'\b(20\d{2})\b', t))
        y = near.group(1) if near else (ys.pop() if len(ys) == 1 else None)
        if y and not WINDOW_CTX.search(t[max(0, m.start() - 40):m.start()]):
            return f"{y}-{(int(m.group(1)) - 1) * 3 + 1:02d}"
    return None


# « 1er semestre 2027 », « S2 2027 », « H1 2027 », « second half of 2027 » : début du semestre (année écrite obligatoire)
SEM1 = re.compile(r"\b(?:s1|h1|1(?:er|st)\s+semest(?:re|er)|premier\s+semestre|first\s+(?:semester|half)|spring\s+semester)\s*(?:de\s+|of\s+|du\s+|[/-]\s*)?(20\d{2})\b", re.I)
SEM2 = re.compile(r"\b(?:s2|h2|2(?:nd|e|ème|eme)\s+semest(?:re|er)|second\s+(?:semestre|semester|half)|fall\s+semester|autumn\s+semester)\s*(?:de\s+|of\s+|du\s+|[/-]\s*)?(20\d{2})\b", re.I)


SEASON_W = {'summer': '06', 'été': '06', 'ete': '06', 'sommer': '06', 'zomer': '06', 'fall': '09', 'autumn': '09', 'automne': '09', 'herbst': '09', 'najaar': '09',
            'winter': '01', 'hiver': '01', 'spring': '01', 'printemps': '01', 'frühjahr': '01', 'voorjaar': '01'}
SEASON_RE = re.compile(r"\b(summer|été|ete|sommer|zomer|fall|autumn|automne|herbst|najaar|winter|hiver|spring|printemps|frühjahr|voorjaar)\s+(20\d{2})\b", re.I)
SEASON_CTX = re.compile(r"intern|stage|stagiaire|placement|program|praktik|analyst|associate|off[- ]?cycle|cohort|class of interns|research", re.I)
SEASON_SKIP = re.compile(r"graduat|diplôm|dipl[oô]m|class of|promo|semester|semestre|\bterm\b|recruiting season|hiring", re.I)


SEASON_YA = re.compile(r"\b(summer|été|sommer|zomer|fall|autumn|automne|herbst|winter|hiver|spring|printemps|frühjahr|voorjaar)\b[^.|()\n]{0,40}?\b(20\d{2})\b", re.I)
SEASON_YB = re.compile(r"\b(20\d{2})\b[^.|()\n]{0,40}?\b(summer|été|sommer|zomer|fall|autumn|automne|herbst|winter|hiver|spring|printemps|frühjahr|voorjaar)\b", re.I)


def season_of(text, title=''):
    """Saison écrite avec son année, dans le contexte du stage. Le titre passe d'abord (« 2028 Private Equity Summer Analyst »).
    Renvoie (mois de début habituel 'AAAA-MM', libellé tel qu'écrit)."""
    if title:
        r = season_of(title)
        if r[0]: return r
        m = SEASON_YB.search(title)
        if m and not SEASON_SKIP.search(title[:m.start()]): return f"{m.group(1)}-{SEASON_W[m.group(2).lower()]}", m.group(0)
        m = SEASON_YA.search(title)  # « Summer Internship Program 2027 »
        if m and not SEASON_SKIP.search(title[:m.start()]): return f"{m.group(2)}-{SEASON_W[m.group(1).lower()]}", m.group(0)
    t = text or ''
    first = None
    for m in SEASON_RE.finditer(t):
        around = t[max(0, m.start() - 70):m.end() + 45]
        if SEASON_SKIP.search(t[max(0, m.start() - 35):m.start()]) or not (SEASON_CTX.search(around) or first): continue  # une liste de saisons garde le contexte de la première
        if WINDOW_CTX.search(t[max(0, m.start() - 35):m.start()]): continue
        r = (f"{m.group(2)}-{SEASON_W[m.group(1).lower()]}", m.group(0))
        if r[0] >= NOW.strftime('%Y-%m'): return r
        first = first or r
    return first or (None, None)


def semester_start(text):
    t = text or ''
    m1, m2 = SEM1.search(t), SEM2.search(t)
    if m1 and (not m2 or m1.start() < m2.start()): return m1.group(1) + '-01'
    if m2: return m2.group(1) + '-07'
    return None


# Programmes à dates fixes quand l'offre ne les écrit pas : un summer commence en juin et dure environ 10 semaines.
# Valeurs marquées « estimées » (champ *_src = 'programme'), jamais confondues avec une date écrite dans l'offre.
SUMMER_T = re.compile(r"\bsummer\b|stage\s+d['’]\s*[ée]t[ée]\b|\bestival|\bsommerpraktikum|\bverano\b", re.I)


def programme_dates(title, contract):
    t = title or ''
    if contract == 'Summer' or SUMMER_T.search(t):
        m = re.search(r'\b(20\d{2})\b', t)
        y = int(m.group(1)) if m else (NOW.year + 1 if NOW.month >= 7 else NOW.year)
        s = f'{y}-06'
        return (s if s >= NOW.strftime('%Y-%m') else None), 2
    return None, None


# Passages de l'offre qui parlent de dates ou de durée : gardés avec l'offre pour relire les règles à chaque passage sans recharger la fiche
DATE_HINT = re.compile(START_KW.pattern + r"|dur[ée]e|duration|length of|p[ée]riode|period|\b\d{1,2}\s*[- ]?(?:mois|months?|weeks?|semaines?|monaten?|monatig\w*|maanden|mesi|meses|wochen|weken)\b|semest|\b[hs][12]\s*20\d{2}|\bq[1-4]\b|"
                       r"\b(?:" + MONTH_RE + r")\b\.?\s*20\d{2}|\d{1,2}[/.]\d{1,2}[/.]20\d{2}|summer|off.?cycle|[ée]t[ée] 20\d{2}|\bsix\b|\btrois\b|\bthree\b", re.I)


def date_ctx(text, n=900):
    t = clean(text)
    out, last = [], 0
    for m in DATE_HINT.finditer(t):
        a, b = max(last, m.start() - 60), min(len(t), m.end() + 90)
        if b <= a: continue
        if out and a == last: out[-1] += t[a:b]  # passages qui se touchent : un seul morceau
        else: out.append(t[a:b])
        last = b
        if sum(len(x) for x in out) >= n: break
    return ' … '.join(out)[:n]


def start_asap(text):
    """« Début : dès que possible », « Start date: ASAP » (dans le titre, ou près d'un mot de début dans le texte)."""
    t = (text or '').lower()
    for k in START_KW.finditer(t):
        if ASAP_RE.search(t[k.end():k.end() + 30]): return True
    if re.search(r"(?:stage|internship|intern|stagiaire|poste)\b[^.\n]{0,40}\b(?:asap|d[èe]s que possible)\b", t): return True
    return bool(re.search(r"\b(?:per direct|zo snel mogelijk|ab sofort|zum n[äa]chstm[öo]glichen zeitpunkt)\b[^.\n]{0,30}\b(?:stage|stagiair\w*|praktikum|praktikant\w*|werkstudent\w*|internship)", t))


DL_STOP = re.compile(r"rolling|au fil de l.eau|non pr[ée]cis|not (?:specified|stated|applicable)|\bn/?a\b|\bnone\b|\baucune?\b|\bsans\b|d[ée]but|start|commenc|\bsending\b|\bstage du\b|\bdu \d", re.I)


def deadline_of(text):
    t = (text or '').lower()
    for m in re.finditer(r"date limite|deadline|closing date|apply (?:by|before)|candidatures? (?:jusqu|avant)|applications? (?:close|closing|must be received|will close)|cl[ôo]ture des candidatures|postuler avant|valable jusqu", t):
        win = t[m.end():m.end() + 70]
        stop = DL_STOP.search(win)  # « rolling », « non précisée », « début » : la date qui suit n'est pas une date limite
        d = find_date(win[:stop.start()] if stop else win)
        if d and d >= NOW.date().isoformat(): return d
    return None


# lieu du poste écrit dans la fiche (« Lieu : Lyon », « Location: London », « Poste basé à Paris ») ; jamais la ville du siège
LOC_KW = re.compile(r"(?:lieu(?: du (?:poste|stage)| de travail)?|localisation|location|ville|based in|bas[ée]e?s? (?:à|a|en|au|in)|located in|workplace|site)\s*[:：\-–]?\s*", re.I)


def location_of(text):
    t = (text or '')[:6000]
    for k in LOC_KW.finditer(t):
        win = t[k.end():k.end() + 60]
        best = None
        for n, rx in COUNTRIES:
            m = rx.search(win)
            if m and (best is None or m.start() < best.start()): best = m
        if best is not None and best.start() <= 12:
            w = best.group(0)
            return ' '.join(p[:1].upper() + p[1:] for p in w.split(' '))
    return ''


def country_of(loc):
    for n, rx in COUNTRIES:
        if rx.search(loc or ''): return n
    return ''


SEASON_END = {'summer': 9, 'sommer': 9, "[ée]t[ée]": 9, 'spring': 7, 'printemps': 7}
# année qui n'est pas un millésime de programme : référence d'offre, texte de loi, rapport, norme
YEAR_NOT = re.compile(r"(?:r[ée]f(?:[ée]rence)?\.?|req\.?|n°|job id|rapport|annuel(?:le)?|bilan|exercice|comptes|budget|loi|finances|plf|plfss|esg|csrd|iso|ifrs(?: \d+)?|ias(?: \d+)?|"
                      r"b[âa]le|basel|solvency(?: ii)?|norme|vision|objectif|plan)\s*[:#-]?\s*$", re.I)
# mots qui font d'une année le millésime d'un programme, juste avant ou juste après elle
YEAR_WORD = r"summer|sommer|spring|autumn|fall|winter|[ée]t[ée]|printemps|automne|hiver|intern(?:ship)?s?|stages?|stagiaires?|analysts?|analystes?|associates?|programmes?|programs?|graduates?|off[- ]?cycle|" \
            r"intake|cohort|alternance|apprentissage|rentr[ée]e|promo(?:tion)?|class of|fin d['’]?[ée]tudes|c[ée]sure|start(?:ing)?|d[ée]but|week|" + MONTH_RE
YEAR_BEFORE = re.compile(r"(?:^|\b)(?:" + YEAR_WORD + r")\.?\s*[:(–-]?\s*$", re.I)
YEAR_AFTER = re.compile(r"^\s*[:)–-]?\s*(?:" + YEAR_WORD + r")\b", re.I)
YEAR_RE = re.compile(r"(?<![\w-])(20[12]\d)(?:\s*[/-]\s*(20[12]\d|\d{2})(?![\d]))?(?![\w]|[.-]\d)")
SOUTH = re.compile(r"australi|new zealand|nouvelle[- ]z[ée]lande|sydney|melbourne|south africa|afrique du sud|brazil|br[ée]sil", re.I)


def past_title(title, now=None):
    """Le titre vise-t-il une période finie ? Seule une année en forme de millésime compte (« 2024 Blackstone… », « Class of 2025 »,
    « Stage 2025/2026 ») ; une référence, une loi ou un rapport (« Réf 2024-12 », « Rapport annuel 2025 ») ne compte pas."""
    now = now or NOW
    t = (title or '').strip()
    years, ranged = [], False
    for m in YEAR_RE.finditer(t):
        before, after = t[:m.start()], t[m.end():]
        if YEAR_NOT.search(before[-30:]): continue
        edge = not before.strip(' -–|:([') or not after.strip(' -–|:).]')  # en tête ou en fin de titre
        if not (edge or YEAR_BEFORE.search(before[-25:]) or YEAR_AFTER.search(after[:25])): continue
        y = int(m.group(1))
        if m.group(2):
            y2 = int(m.group(2)); y2 = y2 if y2 > 2000 else 2000 + y2
            if y2 < y or y2 > y + 2: continue  # « 2024-0012 » ou « 2024-99 » : pas une année universitaire
            y = y2; ranged = True
        years.append(y)
    if not years: return False
    y = max(years)
    if y < now.year: return True
    if y > now.year: return False
    if ranged: return now.month >= 9  # année universitaire finie à l'été
    low = t.lower()
    if not SOUTH.search(t):
        for w, mo in SEASON_END.items():
            if re.search(r'\b' + w + r'\b', low) and now.month >= mo: return True
    s = _start_of(t)
    return bool(s and s < now.strftime('%Y-%m'))


def posted_from_text(s):
    s = (s or '').lower()
    if 'today' in s or "aujourd" in s: return NOW_ISO
    if 'yesterday' in s or 'hier' in s: return (NOW - dt.timedelta(days=1)).isoformat().replace('+00:00', 'Z')
    m = re.search(r'(\d+)\+?\s*(day|jour)', s)
    if m: return (NOW - dt.timedelta(days=int(m.group(1)))).isoformat().replace('+00:00', 'Z')
    return None


def iso(v):
    if v in (None, ''): return None
    try:
        if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
            v = float(v); v = v / 1000 if v > 1e11 else v
            if v < 9e8: return None
            return dt.datetime.fromtimestamp(v, dt.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')
        s = str(v).strip().replace(' ', 'T')
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', s): s += 'T00:00:00'
        d = dt.datetime.fromisoformat(s.replace('Z', '+00:00'))
        if d.tzinfo is None: d = d.replace(tzinfo=dt.timezone.utc)
        if d > NOW + dt.timedelta(days=2): return None  # une date de publication ne peut pas être dans le futur
        return d.astimezone(dt.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')
    except Exception:
        return None


def fix_enc(r):
    ct = r.headers.get('content-type', '').lower()
    if 'charset' not in ct and (r.encoding or '').lower() in ('iso-8859-1', 'latin-1', ''):
        m = re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', r.content[:4000], re.I)
        r.encoding = m.group(1).decode() if m else 'utf-8'
    return r


def get(url, **kw):
    kw.setdefault('timeout', TIMEOUT)
    r = S.get(url, **kw); r.raise_for_status(); return fix_enc(r)


def post(url, js, **kw):
    kw.setdefault('timeout', TIMEOUT)
    r = S.post(url, json=js, **kw); r.raise_for_status(); return r


# ---------------------------------------------------------------- plateformes
ATS_RE = {
    'workday': re.compile(r'https?://([\w-]+)\.(wd\d+)\.(myworkdayjobs|myworkdaysite)\.com/((?:[a-z]{2}-[A-Z]{2}/)?(?:recruiting/[\w-]+/)?[\w-]+)', re.I),
    'workdaysite': re.compile(r'https?://(wd\d+)\.myworkdaysite\.com/(?:[a-z]{2}-[A-Z]{2}/)?recruiting/([\w-]+)/([\w-]+)', re.I),
    'greenhouse': re.compile(r'(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board(?:/js)?\?for=)?([\w-]+)', re.I),
    'lever': re.compile(r'jobs\.(eu\.)?lever\.co/([\w.-]+)', re.I),
    'smartrecruiters': re.compile(r'(?:careers|jobs)\.smartrecruiters\.com/([\w-]+)', re.I),
    'ashby': re.compile(r'jobs\.ashbyhq\.com/([\w.%-]+)', re.I),
    'recruitee': re.compile(r'([\w-]+)\.recruitee\.com', re.I),
    'personio': re.compile(r'([\w-]+)\.jobs\.personio\.(?:de|com)', re.I),
    'workable': re.compile(r'apply\.workable\.com/([\w-]+)', re.I),
    'pinpoint': re.compile(r'([\w-]+)\.pinpointhq\.com', re.I),
    'bamboohr': re.compile(r'([\w-]+)\.bamboohr\.com', re.I),
    'breezy': re.compile(r'([\w-]+)\.breezy\.hr', re.I),
    'eightfold': re.compile(r'([\w-]+)\.eightfold\.ai', re.I),
    'oracle': re.compile(r'https?://([\w-]+\.fa(?:\.[\w-]+)?\.oraclecloud\.com)/hcmUI/CandidateExperience/[a-z]{2}(?:-[A-Z]{2})?/sites/([\w-]+)', re.I),
    'oracleapi': re.compile(r'https?://([\w-]+\.fa(?:\.[\w-]+)?\.oraclecloud\.com)/hcmRestApi/resources/[\w.-]+/recruitingCEJobRequisitions[^"\'\s<>]*?siteNumber=([\w-]+)', re.I),
    'wttj': re.compile(r'welcometothejungle\.com/(?:fr|en|es|cs|sk)/companies/([\w-]+)', re.I),
    'teamtailor': re.compile(r'(?<![\w-])([\w-]+)\.teamtailor\.com', re.I),
}
# plateformes reconnues mais lues comme des pages (liste d'offres en HTML ou via l'API captée par la découverte)
ATS_HOSTS = re.compile(r'(teamtailor\.com|icims\.com|jobvite\.com|avature\.net|taleo\.net|successfactors\.(?:com|eu)|sapsf\.(?:com|eu)|talent-soft\.com|talentsoft\.com|'
                       r'digitalrecruiters\.com|csod\.com|cornerstoneondemand|flatchr\.io|jobaffinity\.fr|taleez\.com|join\.com|softgarden\.io|hrmos|'
                       r'welcomekit\.co|jobteaser\.com|myworkdayjobs\.com|greenhouse\.io|lever\.co|smartrecruiters\.com|recruitee\.com|personio\.|'
                       r'oraclecloud\.com|eightfold\.ai|phenompeople\.com|radancy|tbcdn|ultipro\.com|ukg\.|hirebridge|bullhorn|jobs\.net|beetween\.com|'
                       r'werecruit\.io|kenjo\.io|factorial|zohorecruit|manatal|ats\.rippling|dover\.com|homerun\.co|jobylon|varbi|emply|hr-manager\.net)', re.I)
BAD_SLUG = {'www', 'app', 'api', 'career', 'assets-aws', 'embed', 'js', 'static', 'assets', 'cdn', 'login', 'careers', 'jobs', 'cookie-policy-scripts', 'widget', 'widgets', 'boards'}


def detect_ats(text):
    found = {}
    for k, rx in ATS_RE.items():
        for m in rx.finditer(text or ''):
            if k == 'workdaysite':
                found.setdefault('workday', (f'{m.group(1)}.myworkdaysite.com', m.group(2), m.group(3))); break
            if k == 'workday':
                host = f'{m.group(1)}.{m.group(2)}.{m.group(3)}.com'
                segs = [s for s in m.group(4).split('/') if s and not re.fullmatch(r'[a-z]{2}-[A-Z]{2}', s)]
                if segs and segs[0] == 'recruiting' and len(segs) >= 3: tenant, site = segs[1], segs[2]
                else: tenant, site = m.group(1), (segs[0] if segs else '')
                if site and site.lower() not in ('login', 'userhome', 'job', 'details', 'wday'): found.setdefault(k, (host, tenant, site)); break
            elif k in ('oracle', 'oracleapi'):
                found.setdefault('oracle', (m.group(1).lower(), m.group(2))); break
            elif k == 'lever':
                if m.group(2).lower() not in BAD_SLUG: found.setdefault(k, (m.group(2), bool(m.group(1)))); break
            else:
                slug = m.group(1)
                if slug.lower() not in BAD_SLUG: found.setdefault(k, slug); break
    return found


def _norm(x): return re.sub(r'[^a-z0-9]', '', (x or '').lower())

STOP_TOK = {'capital', 'partners', 'partner', 'group', 'groupe', 'finance', 'financial', 'invest', 'investment', 'investments', 'ventures', 'venture', 'asset',
            'management', 'the', 'and', 'des', 'bank', 'banque', 'conseil', 'advisory', 'advisors', 'associes', 'associés', 'corporate', 'private', 'equity',
            'gestion', 'company', 'holding', 'international', 'global', 'france', 'paris', 'london', 'securities', 'fund', 'funds', 'family', 'office'}


def name_tokens(c):
    host = host_of(site_of(c) or c.get('url'))
    toks = {_norm(host.split('.')[0])} | {_norm(w) for w in re.split(r"[\s&()/,.'’-]+", c.get('name', '')) if len(_norm(w)) >= 3}
    full = _norm(c.get('name', ''))
    if len(full) >= 4: toks.add(full)
    return {t for t in toks if len(t) >= 3 and t not in STOP_TOK}


def relevant(c, slug):
    """Le compte de la plateforme appartient-il bien à la structure (et pas à une participation d'un fonds) ?"""
    s = _norm(slug)
    if not s: return False
    return any(t in s or s in t for t in name_tokens(c))


def ats_ok(c, k, v):
    if k in ('workday', 'oracle', 'yello'): return True
    return relevant(c, v[0] if k == 'lever' else str(v))


class Partial(list):
    """Offres d'une lecture incomplète (une requête a échoué en route) : les absentes ne sont pas comptées comme fermées."""
    partial = True

WD_FACET_MAX = int(os.environ.get('WD_FACET_MAX', '1000'))  # offres lues au plus par filtre « stage » de Workday
# filtre de la plateforme dont la valeur désigne un stage (« Job Type : Intern (Paid) », « Worker Sub-Type : Stagiaire », « Apprentice »…)
WD_INTERN_FACET = re.compile(r"\binterns?\b|internship|\bintern\s*\(|stagiai|\bstages?\b|trainee|praktik|werkstudent|working\s+student|apprenti|alternan|"
                             r"\bstudents?\b|[ée]tudiant|summer|off[- ]?cycle|early\s+careers?|tirocin|pr[aá]cticas|becari|\bv\.?i\.?e\b|volontariat", re.I)
WD_FACET_SKIP = re.compile(r"locat|country|state|city|region|site|office|area", re.I)
# libellé qui nomme vraiment un stage ; les autres (« Students », « Early Careers », « Summer ») mêlent stages, graduate programmes et CDI débutants
WD_STRICT = re.compile(r"\binterns?\b|internship|stagiai|\bstages?\b|\btrainees?\b|praktik|werkstudent|working\s+student|apprenti|alternan|off[- ]?cycle|"
                       r"tirocin|pr[aá]cticas|becari|\bv\.?i\.?e\b|volontariat", re.I)
# « Stagiaire régulier » (RBC : conseiller en formation, en CDI), « Graduate / Intern » : pas un type de contrat « stage »
WD_NOT_STAGE = re.compile(r"regular|r[ée]gulier|permanent|\bcdi\b|unbefristet|indefinido|graduate|dipl[ôo]m|experienced|professional|full[- ]?time|temps plein", re.I)


def wd_strict(label):
    return bool(WD_STRICT.search(label or '') and not WD_NOT_STAGE.search(label or ''))


def wd_intern_facets(js):
    """[(paramètre, identifiant, libellé)] des valeurs de filtre Workday qui désignent un stage (hors filtres de lieu)."""
    out = []

    def walk(fs, param=None):
        for f in fs or []:
            p = f.get('facetParameter') or param
            if not p or WD_FACET_SKIP.search(p): continue
            for v in f.get('values') or []:
                if v.get('facetParameter'): walk([v], p); continue
                d = v.get('descriptor') or ''
                if v.get('id') and WD_INTERN_FACET.search(d) and not re.search(r'\binternal|international', d, re.I): out.append((p, v['id'], d))
    walk(js.get('facets'))
    return out


def j_workday(c, a):
    host, tenant, site = a
    base = f'https://{host}/wday/cxs/{tenant}/{site}'
    out, seen, okq, errs = [], set(), 0, 0

    def add(posts, commit=''):
        for p in posts:
            path = p.get('externalPath') or ''
            if not path or path in seen: continue
            seen.add(path)
            row = {'title': p.get('title'), 'url': f'https://{host}/{site}{path}', 'location': p.get('locationsText') or '',
                   'posted': posted_from_text(p.get('postedOn')), 'ext': path, 'detail': ('workday', base + path), 'commit': commit}
            if commit: row['weak'] = 1  # rangée dans un filtre « stage » : sans mot de stage dans l'intitulé, la fiche doit le confirmer
            out.append(row)
    # 1. filtres « stage » de la plateforme : toutes les offres de stage, même celles dont l'intitulé ne dit pas « stage ».
    #    Filtre qui nomme un stage (« Intern (Fixed Term) ») : type de contrat transmis, confirmé par la fiche quand l'intitulé ne le dit pas.
    #    Filtre large (« Students », « Early Careers ») : offres lues sans type de contrat, l'intitulé décide comme pour une recherche par mots-clés.
    facets = []
    try:
        js = post(base + '/jobs', {'appliedFacets': {}, 'limit': 20, 'offset': 0, 'searchText': ''}).json(); okq += 1
        facets = wd_intern_facets(js)
    except Exception:
        pass  # filtres illisibles : la recherche par mots-clés ci-dessous suffit, la lecture n'est pas incomplète pour autant
    facet_err = 0
    for param, fid, label in facets:
        total = None
        for off in range(0, WD_FACET_MAX, 20):
            try: js = post(base + '/jobs', {'appliedFacets': {param: [fid]}, 'limit': 20, 'offset': off, 'searchText': ''}).json(); okq += 1
            except Exception: errs += 1; facet_err += 1; break
            if off == 0: total = js.get('total')
            posts = js.get('jobPostings') or []
            add(posts, (label if INTERN_COMMIT.search(label) else label + ' (stage)') if wd_strict(label) else '')
            if len(posts) < 20 or (total and off + 20 >= total): break
    # 2. recherche par mots-clés (sites sans filtre de type de poste, intitulés explicites). Quand les filtres « stage » ont tout rendu,
    #    les stages sont déjà là : six mots-clés et trois pages suffisent pour le reste (programmes, intitulés sans type de contrat).
    #    Workday ralentit ou refuse les serveurs qui envoient trop de requêtes (mesuré le 20/11/2026 : lectures partielles depuis GitHub).
    full = bool(facets) and not facet_err
    kws = ['intern', 'stage', 'summer', 'off-cycle', 'analyst', 'graduate'] if full else \
          ['intern', 'stage', 'stagiaire', 'summer', 'analyst', 'off-cycle', 'trainee', 'praktikum', 'werkstudent', 'tirocinio', 'prácticas', 'alternance', 'graduate', 'VIE']
    for q in kws:
        for off in range(0, 60 if full else 200, 20):
            try: js = post(base + '/jobs', {'appliedFacets': {}, 'limit': 20, 'offset': off, 'searchText': q}).json(); okq += 1
            except Exception: errs += 1; break
            posts = js.get('jobPostings') or []
            add(posts)
            if len(posts) < 20: break
    if not okq: raise RuntimeError('workday injoignable')
    return Partial(out) if errs else out


def j_greenhouse(c, slug):
    try: js = get(f'https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true').json()
    except Exception: js = get(f'https://boards-api.eu.greenhouse.io/v1/boards/{slug}/jobs?content=true').json()  # comptes hébergés en Europe
    return [{'title': j.get('title'), 'url': j.get('absolute_url'), 'location': (j.get('location') or {}).get('name', ''),
             'posted': iso(j.get('first_published') or j.get('updated_at')), 'ext': str(j.get('id')), 'desc': clean(html.unescape(j.get('content') or ''))} for j in js.get('jobs', [])]


def j_lever(c, a):
    slug, eu = a
    js = get(f'https://api.{"eu." if eu else ""}lever.co/v0/postings/{slug}?mode=json').json()
    return [{'title': j.get('text'), 'url': j.get('hostedUrl'), 'location': (j.get('categories') or {}).get('location', ''),
             'posted': iso(j.get('createdAt')), 'ext': j.get('id'), 'desc': clean(j.get('descriptionPlain') or '') + ' ' + clean(' '.join(l.get('content', '') for l in j.get('lists', []))),
             'commit': (j.get('categories') or {}).get('commitment', '')} for j in js]


def j_smartrecruiters(c, cid):
    out = []
    for off in range(0, 1000, 100):
        js = get(f'https://api.smartrecruiters.com/v1/companies/{cid}/postings?limit=100&offset={off}').json()
        for j in js.get('content', []):
            loc = j.get('location') or {}
            out.append({'title': j.get('name'), 'url': f"https://jobs.smartrecruiters.com/{cid}/{j.get('id')}", 'location': ', '.join(x for x in [loc.get('city'), loc.get('country', '').upper()] if x),
                        'posted': iso(j.get('releasedDate')), 'ext': j.get('id'), 'commit': (j.get('typeOfEmployment') or {}).get('label', '') + ' ' + (j.get('experienceLevel') or {}).get('label', ''),
                        'detail': ('sr', f"https://api.smartrecruiters.com/v1/companies/{cid}/postings/{j.get('id')}")})
        if len(js.get('content', [])) < 100: break
    return out


def j_ashby(c, slug):
    js = get(f'https://api.ashbyhq.com/posting-api/job-board/{slug}').json()
    return [{'title': j.get('title'), 'url': j.get('jobUrl'), 'location': j.get('location') or '', 'posted': iso(j.get('publishedAt')),
             'ext': j.get('id'), 'desc': clean(j.get('descriptionPlain') or j.get('descriptionHtml') or ''), 'commit': j.get('employmentType', '')} for j in js.get('jobs', [])]


def j_recruitee(c, slug):
    # « slug » avec un point : site carrières Recruitee servi sur le domaine de l'entreprise (carrieresfrance.grant-thornton.fr)
    js = get(f"https://{slug if '.' in str(slug) else str(slug) + '.recruitee.com'}/api/offers/").json()
    return [{'title': j.get('title'), 'url': j.get('careers_url'), 'location': ', '.join(x for x in [j.get('city'), j.get('country')] if x) or j.get('location', ''),
             'posted': iso(j.get('published_at') or j.get('created_at')), 'ext': str(j.get('id')), 'desc': clean((j.get('description') or '') + ' ' + (j.get('requirements') or '')),
             'commit': j.get('employment_type_code') or '', 'deadline': (j.get('close_at') or '')[:10] or None} for j in js.get('offers', [])]


def j_personio(c, a):
    slug = a
    x = get(f'https://{slug}.jobs.personio.de/xml?language=fr').text
    out = []
    for p in re.findall(r'<position>(.*?)</position>', x, re.S):
        g = lambda tag: clean((re.search(rf'<{tag}>(.*?)</{tag}>', p, re.S) or [None, ''])[1].replace('<![CDATA[', '').replace(']]>', ''))
        pid = g('id')
        out.append({'title': g('name'), 'url': f'https://{slug}.jobs.personio.de/job/{pid}', 'location': g('office'), 'posted': iso(g('createdAt')), 'ext': pid,
                    'desc': clean(' '.join(re.findall(r'<value>(.*?)</value>', p, re.S)).replace('<![CDATA[', '').replace(']]>', '')), 'commit': g('employmentType') + ' ' + g('schedule')})
    return out


def j_workable(c, slug):
    js = post(f'https://apply.workable.com/api/v3/accounts/{slug}/jobs', {'query': '', 'location': [], 'department': [], 'worktype': [], 'remote': []}).json()
    return [{'title': j.get('title'), 'url': f"https://apply.workable.com/{slug}/j/{j.get('shortcode')}/", 'location': ', '.join(x for x in [(j.get('location') or {}).get('city'), (j.get('location') or {}).get('country')] if x),
             'posted': iso(j.get('published')), 'ext': j.get('shortcode'), 'commit': j.get('type') or ''} for j in js.get('results', [])]


def j_pinpoint(c, slug):
    js = get(f'https://{slug}.pinpointhq.com/postings.json').json()
    return [{'title': j.get('title'), 'url': j.get('url'), 'location': (j.get('location') or {}).get('name', ''), 'posted': None, 'ext': str(j.get('id')),
             'desc': clean(j.get('description') or ''), 'commit': j.get('employment_type') or '', 'deadline': (j.get('deadline_at') or '')[:10] or None} for j in js.get('data', [])]


def j_bamboohr(c, slug):
    js = get(f'https://{slug}.bamboohr.com/careers/list').json()
    return [{'title': j.get('jobOpeningName'), 'url': f"https://{slug}.bamboohr.com/careers/{j.get('id')}", 'location': ', '.join(x for x in [(j.get('location') or {}).get('city'), (j.get('location') or {}).get('state')] if x),
             'posted': None, 'ext': str(j.get('id')), 'commit': j.get('employmentStatusLabel') or ''} for j in js.get('result', [])]


def j_breezy(c, slug):
    js = get(f'https://{slug}.breezy.hr/json').json()
    return [{'title': j.get('name'), 'url': j.get('url'), 'location': (j.get('location') or {}).get('name', ''), 'posted': iso(j.get('published_date')), 'ext': j.get('id'),
             'commit': (j.get('type') or {}).get('name', '') if isinstance(j.get('type'), dict) else str(j.get('type') or '')} for j in js]


EIGHTFOLD_PAGES = 10


def j_eightfold(c, slug):
    dom = host_of(site_of(c))
    out, seen, okq, errs = [], set(), 0, 0
    for q in ['intern', 'internship', 'stage', 'stagiaire', 'summer', 'off-cycle', 'analyst program']:
        start = 0
        for _ in range(EIGHTFOLD_PAGES):  # la plateforme peut renvoyer moins que « num » : on avance du nombre d'offres reçues
            try: js = get(f'https://{slug}.eightfold.ai/api/apply/v2/jobs', params={'domain': dom, 'start': start, 'num': 100, 'query': q}).json(); okq += 1
            except Exception: errs += 1; break
            lst = js.get('positions') or []
            new = 0
            for j in lst:
                jid = str(j.get('id'))
                if jid in seen: continue
                seen.add(jid); new += 1
                out.append({'title': j.get('name'), 'url': j.get('canonicalPositionUrl') or f"https://{slug}.eightfold.ai/careers?pid={j.get('id')}", 'location': j.get('location', ''),
                            'posted': iso(j.get('t_create')), 'ext': jid})
            start += len(lst)
            if not lst or not new or start >= (js.get('count') or 10 ** 6): break
    if not okq: raise RuntimeError('eightfold injoignable')
    return Partial(out) if errs else out


KW_SEARCH = ['intern', 'internship', 'stage', 'stagiaire', 'summer', 'analyst', 'off-cycle', 'graduate', 'trainee', 'alternance', 'praktikum', 'werkstudent', 'tirocinio', 'prácticas', 'VIE']
API_KW = ['intern', 'stage', 'stagiaire', 'summer', 'graduate', 'alternance', 'off-cycle', 'trainee']


ORACLE_MAX = int(os.environ.get('ORACLE_MAX', '1000'))  # offres lues au plus par mot-clé
ORACLE_BUDGET_S = float(os.environ.get('ORACLE_BUDGET_S', '45'))  # au-delà, plus de page suivante (lecture marquée partielle)
ORACLE_EN = 'en-US,en;q=0.9'
ORACLE_EN_BUDGET_S = float(os.environ.get('ORACLE_EN_BUDGET_S', '20'))  # temps maximum de la seconde lecture, en anglais
ORACLE_EN_PROBE = 30  # autant d'offres comparées sans aucun intitulé différent : le site n'est pas traduit, la lecture anglaise s'arrête


def _oracle_url(host, site, q, off):
    return (f'https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true&expand=requisitionList.secondaryLocations'
            f'&finder=findReqs;siteNumber={site},facetsList=LOCATIONS,limit=200,offset={off},keyword=%22{quote(q)}%22,sortBy=RELEVANCY')


def _title_when(t):
    """(année la plus tardive de l'intitulé, mois de début écrit) : sert à dire laquelle de deux traductions est la plus à jour."""
    ys = [int(y) if len(y) == 4 else 2000 + int(y) for m in YEAR_RE.finditer(t or '') for y in m.groups() if y]
    return (max(ys) if ys else 0, _start_of(t) or '')


def oracle_title(fr, en, now=None):
    """Une offre Oracle a un intitulé par langue, et une traduction peut rester à l'ancienne session (Lazard, 07/12/2026 :
    « October 2026 - M&A Internship - FIG » en français, « July 2027 - M&A internship – FIG » en anglais, pour la même offre).
    L'intitulé français est gardé, sauf quand l'anglais est seul à viser une période à venir ou porte une date plus tardive."""
    a, b = (fr or '').strip(), (en or '').strip()
    if not a or not b or a == b: return fr if a else (en or fr)
    pa, pb = past_title(a, now), past_title(b, now)
    if pa != pb: return en if pa else fr
    wa, wb = _title_when(a), _title_when(b)
    if wa[0] and wb[0] and wa[0] != wb[0]: return en if wb[0] > wa[0] else fr
    if wa[0] and wa[1] and wb[1] > wa[1]: return en
    return fr


def _oracle_en(host, site, calls, fr, t_site):
    """Seconde lecture, en anglais, des pages qui ont donné des offres : {identifiant: (intitulé, résumé)}.
    Arrêt dès qu'un site se montre non traduit (mêmes intitulés), au premier incident ou à la fin du temps prévu
    (le sien, et celui de toute la lecture du site, compté depuis t_site : une structure trop longue est coupée par veille.py) :
    les offres pas relues gardent alors leur intitulé français, comme avant."""
    import time as _t
    en, t0 = {}, _t.time()
    for q, off in calls:
        if _t.time() - t0 > ORACLE_EN_BUDGET_S or _t.time() - t_site > ORACLE_BUDGET_S: break
        try: js = get(_oracle_url(host, site, q, off), headers={'Accept': 'application/json', 'Accept-Language': ORACLE_EN}).json()
        except Exception: break
        for it in js.get('items', []) or []:
            for r in it.get('requisitionList', []) or []:
                rid = str(r.get('Id') or '')
                if rid in fr and rid not in en: en[rid] = (r.get('Title') or '', clean(r.get('ShortDescriptionStr') or ''))
        if len(en) >= ORACLE_EN_PROBE and not any(t and clean(t) != clean(fr[i]) for i, (t, _) in en.items()): break
    return en


def j_oracle(c, a):
    """Recherche par mot-clé triée par pertinence (les intitulés qui contiennent le mot d'abord), pages suivantes tant qu'elles
    contiennent des stages. Mesuré chez JPMorgan (« intern », 3 349 résultats) : tri par date, 7 stages dans les 200 premiers ;
    tri par pertinence, tous dans les 600 premiers."""
    import time as _t
    host, site = a
    out, seen, okq, errs, cut, t0, calls = [], set(), 0, 0, False, _t.time(), []
    for q in KW_SEARCH:
        off, total = 0, None
        cap = 200 if q in ('analyst', 'graduate') else ORACLE_MAX  # mots très larges (surtout des CDI) : une page, comme avant
        while off < cap:
            if off and _t.time() - t0 > ORACLE_BUDGET_S: cut = True; break
            try: js = get(_oracle_url(host, site, q, off), headers={'Accept': 'application/json'}).json(); okq += 1
            except Exception: errs += 1; break
            page_off = off
            got = hits = 0
            for it in js.get('items', []) or []:
                if total is None and isinstance(it.get('TotalJobsCount'), int): total = it['TotalJobsCount']
                for r in it.get('requisitionList', []) or []:
                    got += 1
                    if is_intern(r.get('Title') or ''): hits += 1
                    rid = str(r.get('Id') or '')
                    if not rid or rid in seen: continue
                    seen.add(rid)
                    out.append({'title': r.get('Title'), 'url': f'https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{rid}', 'location': r.get('PrimaryLocation') or '',
                                'posted': iso(r.get('PostedDate')), 'ext': rid, 'desc': clean(r.get('ShortDescriptionStr') or ''), 'commit': r.get('JobSchedule') or '',
                                'detail': ('oracle', f'{host}|{site}|{rid}')})
            if got: calls.append((q, page_off))
            off += got
            # page sans aucun stage : la suite (moins pertinente) n'en a plus ; le site peut plafonner « limit » : on avance du nombre reçu
            if not got or not hits or (total is not None and off >= total) or (total is None and got < 25): break
    if not okq: raise RuntimeError('oracle injoignable')
    # même offre, autre langue : l'intitulé à jour l'emporte, et sa fiche sera lue dans cette langue
    en = _oracle_en(host, site, calls, {x['ext']: x['title'] or '' for x in out}, t0) if out else {}
    for x in out:
        t, d = en.get(x['ext'], ('', ''))
        if t and t.strip() != (x['title'] or '').strip() and oracle_title(x['title'], t) == t:
            x.update(title=t, desc=d or x['desc'], lang='en', detail=('oracle', f"{host}|{site}|{x['ext']}|en"))
    return Partial(out) if (errs or cut) else out


# Welcome to the Jungle : l'ancienne adresse /api/v1/organizations/<slug>/jobs répond 404 (vérifié le 20/11/2026, y compris pour des entreprises
# qui ont des offres en ligne) ; le site lit désormais les offres d'une entreprise dans son index Algolia, filtré sur l'entreprise.
WTTJ_ALGOLIA = ('https://csekhvms53-dsn.algolia.net/1/indexes/wttj_jobs_production_fr/query'
                '?x-algolia-application-id=CSEKHVMS53&x-algolia-api-key=4bd8f6215d0cc52b26430765769e65a0')
WTTJ_HDR = {'Referer': 'https://www.welcometothejungle.com/', 'Origin': 'https://www.welcometothejungle.com', 'Accept': 'application/json'}


def _wttj_text(v):
    if isinstance(v, list): return ' '.join(_wttj_text(x) for x in v)
    if isinstance(v, dict): return ' '.join(_wttj_text(x) for x in v.values())
    return str(v or '')


def j_wttj(c, slug):
    """Toutes les offres d'une entreprise sur Welcome to the Jungle (tous contrats : le tri « stage » se fait ensuite sur le type de contrat)."""
    out = []
    for page in range(10):
        r = S.post(WTTJ_ALGOLIA, json={'query': '', 'hitsPerPage': 1000, 'page': page, 'facetFilters': [[f'organization.slug:{slug}']]}, headers=WTTJ_HDR, timeout=TIMEOUT)
        r.raise_for_status(); js = r.json()
        for h in js.get('hits') or []:
            if not h.get('slug') or not h.get('name'): continue
            o = (h.get('offices') or [{}])[0] or {}
            ct = h.get('contract_type') or ''
            if isinstance(ct, dict): ct = ct.get('en') or ct.get('fr') or ''
            months = h.get('contract_duration_maximum') or h.get('contract_duration_minimum')
            x = {'title': h.get('name'), 'url': f"https://www.welcometothejungle.com/fr/companies/{slug}/jobs/{h['slug']}",
                 'location': ', '.join(v for v in [o.get('city'), o.get('country') if isinstance(o.get('country'), str) else ''] if v),
                 'posted': iso(h.get('published_at')), 'ext': h['slug'], 'commit': str(ct),
                 'desc': clean(' '.join(_wttj_text(h.get(k)) for k in ('summary', 'key_missions', 'profile')) + (f' Durée {months} mois.' if months else ''))[:3000]}
            if isinstance(months, int) and 0 < months <= 24: x['months'] = months
            out.append(x)
        if page + 1 >= (js.get('nbPages') or 0): break
    return out


def _tag(x, name):
    m = re.search(rf'<{name}(?:\s[^>]*)?>(.*?)</{name}>', x, re.S)
    return clean(html.unescape(re.sub(r'^\s*<!\[CDATA\[|\]\]>\s*$', '', m.group(1).strip()))) if m else ''


def j_teamtailor(c, slug):
    """Site carrières Teamtailor (compte « x » de x.teamtailor.com, ou domaine de l'entreprise : recrutement.bdo.fr).
    Le flux /jobs.rss donne toutes les offres avec description, lieu et date, 100 par page (offset)."""
    host = slug if '.' in str(slug) else f'{slug}.teamtailor.com'
    out, seen = [], set()
    for off in range(0, 2000, 100):
        x = get(f'https://{host}/jobs.rss', params={'offset': off} if off else None).text
        if off == 0 and '<rss' not in x[:600] and '<item>' not in x: raise RuntimeError('teamtailor : pas de flux')
        items = x.split('<item>')[1:]
        for it in items:
            url, title = _tag(it, 'link'), _tag(it, 'title')
            if not url or not title or url in seen: continue
            seen.add(url)
            loc = ', '.join(v for v in (_tag(it, 'tt:city') or _tag(it, 'tt:name'), _tag(it, 'tt:country')) if v)
            out.append({'title': title, 'url': url, 'location': loc, 'posted': iso(_rss_date(_tag(it, 'pubDate'))), 'ext': _tag(it, 'guid') or url,
                        'desc': (_tag(it, 'description') + ' ' + _tag(it, 'tt:department'))[:6000], 'commit': ''})
        if len(items) < 100: break
    return out


def _rss_date(s):
    try:
        from email.utils import parsedate_to_datetime
        return parsedate_to_datetime(s).astimezone(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    except Exception:
        return None


TB_LINK = re.compile(r'<a\b[^>]*href="([^"]+)"[^>]*data-job-id="(\d+)"[^>]*>(.*?)</a>', re.S | re.I)
TB_LINK2 = re.compile(r'<a\b[^>]*data-job-id="(\d+)"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', re.S | re.I)
TB_Q = ('ActiveFacetID=0&CurrentPage={p}&RecordsPerPage=100&Distance=50&RadiusUnitType=0&Keywords=&Location=&ShowRadius=False&IsPagination=False'
        '&CustomFacetName=&FacetTerm=&FacetType=0&SearchResultsModuleName=Search+Results&SearchFiltersModuleName=Search+Filters'
        '&SortCriteria=0&SortDirection=0&SearchType=5&PostalCode=&ResultsType=0&fc=&fl=&fcf=&afc=&afl=&afcf=')


def j_talentbrew(c, base):
    """Site carrières Radancy / TalentBrew (emplois.kpmg.fr…) : la recherche du site répond en JSON, 100 offres par page,
    chaque offre avec son métier, son lieu et son type de contrat (« Stage », « Alternance », « CDI »)."""
    base = (base if str(base).startswith('http') else 'https://' + str(base)).rstrip('/')
    out, seen = [], set()
    for p in range(1, 31):
        js = get(f'{base}/search-jobs/results?' + TB_Q.format(p=p), headers={'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'}).json()
        frag = js.get('results') or ''
        got = [(m.group(1), m.group(2), m.group(3)) for m in TB_LINK.finditer(frag)] or [(m.group(2), m.group(1), m.group(3)) for m in TB_LINK2.finditer(frag)]
        for href, jid, inner in got:
            if jid in seen: continue
            seen.add(jid)
            t = re.search(r'<h[1-5][^>]*>(.*?)</h[1-5]>', inner, re.S)
            spans = {k.lower(): clean(v) for k, v in re.findall(r'<span[^>]*class="([^"]*)"[^>]*>(.*?)</span>', inner, re.S)}
            pick = lambda rx: next((v for k, v in spans.items() if re.search(rx, k) and v), '')
            title = clean(t.group(1)) if t else clean(re.sub(r'<span.*', '', inner, flags=re.S))
            if not title: continue
            u = urljoin(base + '/', html.unescape(href))
            out.append({'title': title, 'url': u, 'location': pick(r'location|lieu'), 'posted': None, 'ext': jid,
                        'commit': pick(r'contract|contrat|job-?type|employment'), 'detail': ('page', u)})
        m = re.search(r'data-total-pages="(\d+)"', frag)
        if not got or (m and p >= int(m.group(1))) or (not m and len(got) < 100): break
    if not out and not seen: raise RuntimeError('talentbrew : aucune offre lue')
    return out


YELLO_ITEM = re.compile(r'<a\b[^>]*class="[^"]*search-results__req_title[^"]*"[^>]*href="(/jobs/[^"?]+)[^"]*"[^>]*>(.*?)</a>', re.S | re.I)


def j_yello(c, a):
    """Tableau d'offres Yello (EY : stages et jeunes diplômés, absents de careers.ey.com). a = [hôte, tableau, filtres de pays…] ;
    la recherche répond en JSON ({html, more_requisitions}), 25 offres par page. Le lieu est écrit sur la fiche, lue ensuite."""
    host, board = a[0], a[1]
    filters = [str(x) for x in a[2:]] or ['']  # « 29994=France » : identifiant du filtre de pays, et le pays à noter comme lieu par défaut
    out, seen, errs = [], set(), 0
    for f in filters:
        f, _, country = f.partition('=')
        for page in range(1, 60):
            try:
                js = get(f'https://{host}/job_boards/{board}/search', params={'locale': 'fr', 'query': '', 'filters': f, 'page_number': page},
                         headers={'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'}).json()
            except Exception:
                errs += 1; break
            got = YELLO_ITEM.findall(js.get('html') or '')
            for path, title in got:
                if path in seen: continue
                seen.add(path)
                u = f'https://{host}{path}?job_board_id={board}&locale=fr'
                out.append({'title': clean(html.unescape(title)), 'url': u, 'location': country, 'posted': None, 'ext': path.rsplit('/', 1)[-1], 'commit': '', 'detail': ('page', u)})
            if not got or not js.get('more_requisitions'): break
    if errs and not out: raise RuntimeError('yello injoignable')
    return Partial(out) if errs else out


FETCHERS = {'workday': j_workday, 'greenhouse': j_greenhouse, 'lever': j_lever, 'smartrecruiters': j_smartrecruiters, 'ashby': j_ashby, 'recruitee': j_recruitee,
            'personio': j_personio, 'workable': j_workable, 'pinpoint': j_pinpoint, 'bamboohr': j_bamboohr, 'breezy': j_breezy, 'eightfold': j_eightfold,
            'oracle': j_oracle, 'wttj': j_wttj, 'teamtailor': j_teamtailor, 'talentbrew': j_talentbrew, 'yello': j_yello}


def wttj_org(slug):
    """Fiche d'une entreprise sur Welcome to the Jungle (None si inconnue)."""
    try:
        r = S.get(f'https://api.welcometothejungle.com/api/v1/organizations/{slug}', timeout=TIMEOUT,
                  headers={'Accept': 'application/json', 'Referer': 'https://www.welcometothejungle.com/'})
        if r.status_code != 200: return None
        js = r.json()
        return js.get('organization') or js
    except Exception:
        return None


def slugify(s):
    s = html.unescape(s or '').lower()
    for a, b in (('àâä', 'a'), ('éèêë', 'e'), ('îï', 'i'), ('ôö', 'o'), ('ùûü', 'u'), ('ç', 'c')):
        for ch in a: s = s.replace(ch, b)
    s = re.sub(r'\([^)]*\)', ' ', s).replace('&', ' ')
    return re.sub(r'[^a-z0-9]+', '-', s).strip('-')


# ---------------------------------------------------------------- pages carrières
JOBLINK = re.compile(r'(/jobs?/|/job[-_]|/offres?[/-]|/offre-|/emplois?/|/postes?/|/vacanc|/vacatures?/|/positions?/|/opportunit|/careers?/[^/]+/[^/]+|/carrieres?/[^/]+/[^/]+|'
                     r'/stages?/|/annonce|/stellen|/karriere/[^/]+|/apply/|/requisition|jobid=|job_id=|jobreq|/o/|/j/|/jobdetail|/job-detail|/details?/|reqid|/posting|/vacature|\.pdf$)', re.I)
A_RE = re.compile(r'<a\b[^>]*?href\s*=\s*["\']([^"\'#]+)["\'][^>]*>(.*?)</a>', re.I | re.S)


def jsonld_jobs(htmltext, base):
    out = []
    for blk in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', htmltext or '', re.S | re.I):
        try: data = json.loads(blk.strip())
        except Exception: continue
        items = data if isinstance(data, list) else data.get('@graph', [data]) if isinstance(data, dict) else []
        for it in items:
            if isinstance(it, dict) and it.get('@type') in ('JobPosting', ['JobPosting']):
                loc = it.get('jobLocation') or {}
                if isinstance(loc, list): loc = loc[0] if loc else {}
                addr = (loc.get('address') or {}) if isinstance(loc, dict) else {}
                if not isinstance(addr, dict): addr = {}
                out.append({'title': clean(it.get('title')), 'url': urljoin(base, it.get('url') or base), 'posted': iso(it.get('datePosted')),
                            'deadline': (str(it.get('validThrough') or '')[:10] or None), 'location': ', '.join(x for x in [addr.get('addressLocality'), addr.get('addressCountry') if isinstance(addr.get('addressCountry'), str) else ''] if x),
                            'desc': clean(it.get('description'))[:4000], 'commit': str(it.get('employmentType') or ''), 'ext': it.get('url') or clean(it.get('title'))})
    return out


# bouton rangé dans le même lien que l'intitulé (« Stagiair Corporate Finance Amsterdam Read More ») : retiré, sinon l'offre passait pour un élément de navigation
CTA_TAIL = re.compile(r"(?:\s*[-–|·:>»→›]*\s*(?:read more|learn more|more info(?:rmation)?|find out more|view (?:job|role|details|vacancy|position)|apply(?: now| here)?|"
                      r"lire la suite|en savoir plus|voir l['’]offre|postuler|d[ée]couvrir(?: l['’]offre)?|meer lezen|lees meer|bekijk(?: de)? vacature|solliciteer(?: direct| nu)?|"
                      r"mehr erfahren|mehr lesen|weiterlesen|jetzt bewerben|zur stelle|leer m[áa]s|ver oferta|scopri di pi[ùu]|leggi di pi[ùu]|candidati)\s*[>»→›]*\s*)+$", re.I)


def page_jobs(c, htmltext, base, hosts=(), cand=False):
    """Liens d'offres de stage trouvés dans une page (HTML statique ou rendu par le navigateur).
    cand : garde aussi les fiches à intitulé finance junior sans mot de stage (« Analyste M&A – Juillet 2027 ») ; leur fiche tranchera."""
    out, seen = jsonld_jobs(htmltext, base), set()
    own_hosts = {host_of(base), host_of(site_of(c))} | {h for h in hosts if h}
    own_hosts = {h for h in own_hosts if h}
    for href, txt in A_RE.findall(htmltext or ''):
        t = clean(txt)
        t = CTA_TAIL.sub('', t).strip() or t
        if not (6 <= len(t) <= 180): continue
        u = urljoin(base, html.unescape(href.strip()))
        if not u.startswith('http') or u in seen: continue
        uh = host_of(u)
        own = any(uh == h or uh.endswith('.' + h) or h.endswith('.' + uh) for h in own_hosts)
        atsm = detect_ats(u)
        if not own and not (atsm and all(ats_ok(c, k, v) for k, v in atsm.items())) and not ATS_HOSTS.search(uh): continue
        pq = urlparse(u).path + '?' + urlparse(u).query
        if not (JOBLINK.search(pq) or atsm): continue
        if not is_intern(t) and not (is_intern(urlparse(u).path.replace('-', ' ').replace('_', ' ')) and len(t) > 12) and not (cand and cand_title(t)): continue
        if re.fullmatch(r'(postuler|apply|voir l.offre|en savoir plus|read more|learn more|d[ée]couvrir|view job|candidater|details?)', t, re.I): continue
        if not is_job_url(u): continue
        seen.add(u)
        out.append({'title': t, 'url': u, 'location': '', 'posted': None, 'ext': u, 'detail': ('page', u)})
    return out


HTML_PAGES = int(os.environ.get('HTML_PAGES', '8'))  # pages lues au plus par liste d'offres en HTML
A_TAG = re.compile(r'<a\b([^>]*)>(.*?)</a>', re.I | re.S)
NEXT_LABEL = re.compile(r"^(?:next|next\s+page|suivant|suivante|page\s+suivante|weiter|n[äa]chste(?:\s+seite)?|siguiente|successiva|volgende|[›»>→]|>>|&gt;|&raquo;|&rsaquo;)$", re.I)
PAGE_PATH = re.compile(r'/page/(\d+)/?$', re.I)


def _page_no(u):
    """Numéro de page d'une adresse de liste (paramètre page / p / paged…, ou /page/N/) ; 1 sans indication."""
    p = urlparse(u)
    m = PAGE_PATH.search(p.path)
    if m: return int(m.group(1))
    for k, v in parse_qsl(p.query):
        if k in PAGE_KEYS + ['paged'] and v.isdigit(): return int(v)
    return 1


def _same_list(a, b):
    """Deux adresses de la même liste (même site, même chemin sans /page/N)."""
    pa, pb = urlparse(a), urlparse(b)
    return host_of(a) == host_of(b) and PAGE_PATH.sub('', pa.path).rstrip('/') == PAGE_PATH.sub('', pb.path).rstrip('/')


def next_page_url(htmltext, base, seen=()):
    """Adresse de la page suivante d'une liste d'offres : lien rel="next", bouton « Suivant » / « › », ou page n + 1 de la même liste."""
    cur = _page_no(base)
    m = re.search(r'<(?:link|a)\b[^>]*\brel\s*=\s*["\']?next\b[^>]*>', htmltext or '', re.I)
    if m:
        h = re.search(r'href\s*=\s*["\']([^"\']+)', m.group(0), re.I)
        if h:
            u = urljoin(base, html.unescape(h.group(1)))
            if u.startswith('http') and u not in seen and host_of(u) == host_of(base): return u
    numbered = None
    for attrs, inner in A_TAG.findall(htmltext or ''):
        h = re.search(r'href\s*=\s*["\']([^"\'#][^"\']*)', attrs, re.I)
        if not h or h.group(1).lower().startswith(('javascript', 'mailto')): continue
        u = urljoin(base, html.unescape(h.group(1)))
        if not u.startswith('http') or u in seen or u == base or host_of(u) != host_of(base): continue
        lab = clean(inner) or clean((re.search(r'(?:aria-label|title)\s*=\s*["\']([^"\']+)', attrs, re.I) or [None, ''])[1])
        aria = clean((re.search(r'aria-label\s*=\s*["\']([^"\']+)', attrs, re.I) or [None, ''])[1])
        if (NEXT_LABEL.match(lab) or re.match(r'^(?:next|suivant|page suivante|next page)\b', aria, re.I)) and _same_list(u, base) and _page_no(u) > cur: return u
        if numbered is None and _same_list(u, base) and _page_no(u) == cur + 1: numbered = u
    return numbered


def joblink_set(htmltext, base):
    """Adresses des liens qui ressemblent à des fiches d'offres (pour voir si une page suivante apporte du nouveau)."""
    out = set()
    for href, txt in A_RE.findall(htmltext or ''):
        u = urljoin(base, html.unescape(href.strip()))
        if u.startswith('http') and (JOBLINK.search(urlparse(u).path + '?' + urlparse(u).query) or detect_ats(u)) and is_job_url(u): out.add(u)
    return out


def html_pages(c, url, max_pages=None):
    """Liste d'offres d'un site en HTML, pages suivantes comprises. Une page suivante en panne : lecture partielle (rien n'est fermé)."""
    r = get(url)
    out = list(page_jobs(c, r.text, r.url, cand=True))
    keys, seen, links = {x['url'] for x in out}, {url, r.url}, joblink_set(r.text, r.url)
    h, base = r.text, r.url
    for _ in range((max_pages or HTML_PAGES) - 1):
        nu = next_page_url(h, base, seen)
        if not nu: break
        seen.add(nu)
        try: r = get(nu)
        except Exception: return Partial(out)
        nl = joblink_set(r.text, r.url)
        if not nl or nl <= links: break  # page vide, ou le site ignore le numéro de page
        links |= nl
        for x in page_jobs(c, r.text, r.url, cand=True):
            if x['url'] not in keys: keys.add(x['url']); out.append(x)
        h, base = r.text, r.url
    return out


CATEGORY = re.compile(r'^(?:early[-_]?careers?|graduates?|graduate[-_](?:jobs|programmes?|programs?|schemes?)|internships?|stages?|apprenticeships?|apprentices?|'
                      r'alternances?|students?|students[-_]and[-_]graduates|etudiants?|jeunes[-_]diplomes|programmes?|programs?|offres?|jobs?|careers?|carrieres?|'
                      r'vacatures?|vacancies|opportunities|opportunites|postes?|emplois?|join[-_]us|nous[-_]rejoindre|summer[-_]internships?|spring[-_]weeks?)$', re.I)
SEARCHY = re.compile(r'(?:^|[?&])(?:f%5B|f\[|filter|facet|search|keywords?|q|page|sort|category|categories|department)=', re.I)


def is_job_url(u):
    """Adresse d'une fiche d'offre (et pas d'une page de catégorie, d'une recherche ou d'une liste)."""
    p = urlparse(u)
    segs = [x for x in p.path.split('/') if x]
    last = (segs[-1] if segs else '').lower()
    last = re.sub(r'\.(html?|aspx?|php)$', '', last)
    if re.search(r'(?:^|[?&])(?:id|jobid|job_id|reqid|req_id|gh_jid|pid|jid|offerid|offer_id|vacancyid|ref|annonce)=\w', p.query, re.I): return True
    if SEARCHY.search(p.query): return False
    if not last or CATEGORY.match(last): return False
    if u.lower().endswith('.pdf'): return True
    return bool(re.search(r'\d', last)) or len(re.split(r'[-_]+', last)) >= 2


def count_joblinks(htmltext, base):
    """Nombre de liens qui ressemblent à des fiches d'offres (stage ou non) : indique qu'une page liste des offres."""
    n, seen = 0, set()
    for href, txt in A_RE.findall(htmltext or ''):
        u = urljoin(base, html.unescape(href.strip()))
        if u in seen or not u.startswith('http'): continue
        seen.add(u)
        t = clean(txt)
        if 6 <= len(t) <= 180 and (JOBLINK.search(urlparse(u).path + '?' + urlparse(u).query) or detect_ats(u)): n += 1
    return n


ROLE = re.compile(r"analyst|analyste|associate|assistant|m&a|private equity|capital[- ]investissement|investissement|investment|financ|audit|transaction|venture|"
                  r"fusions|acquisitions|corporate|banking|dette|debt|credit|cr[ée]dit|valuation|[ée]valuation|asset|gestion|trading|market|conseil|advisory|"
                  r"fund|fonds|equity|immobilier|real estate|infrastructure|business|stratég|strategy|risk|risque|compliance", re.I)
BLOCK_RE = re.compile(r'<(h[1-5]|li|a|strong|b|p|dt|td|span|div|button)\b([^>]*)>(.*?)</\1>', re.I | re.S)


BLOG = re.compile(r"[’']s\b|\b(?:closes|raises|announces?|launch(?:es)?|blog|post|news|article|interview|portrait|t[ée]moignage|retour d.exp|meet\b|day in the life|"
                  r"a day at|weeks? at|my |our story|we invest|we are|nous sommes|respecte|cookies?|privacy|is a graduate|congrat|welcome)", re.I)


def foreign(c, url):
    """L'offre est-elle publiée sur le compte d'une AUTRE entreprise (ex. job board des participations d'un fonds) ?"""
    found = detect_ats(url or '')
    m = (re.search(r'welcomekit\.co/companies/([\w-]+)', url or '', re.I) or re.search(r'([\w-]+)\.teamtailor\.com', url or '', re.I)
         or re.search(r'([\w-]+)\.welcomekit\.co', url or '', re.I))
    if m: found['wk'] = m.group(1)
    for k, v in found.items():
        if k in ('workday', 'oracle'): continue
        slug = v[0] if k == 'lever' else v
        if isinstance(slug, str) and not relevant(c, slug): return True
    return False


def mentions(htmltext, base):
    """Stages annoncés dans le texte d'une page « Nous rejoindre » (sans fiche d'offre à part).
    Ne garde que des intitulés courts qui nomment un poste (ex. « Stage Analyste M&A – janvier 2027 »)."""
    out, seen = [], set()
    body = re.sub(r'(?is)<(script|style|noscript|svg|nav|footer|header)[^>]*>.*?</\1>', ' ', htmltext or '')
    for tag, attrs, inner in BLOCK_RE.findall(body):
        if tag.lower() in ('div', 'span') and re.search(r'<(div|p|li|h\d|ul|table)\b', inner, re.I): continue
        t = clean(inner)
        if not (12 <= len(t) <= 140) or (t.endswith(('.', '?', ':')) and len(t) > 80): continue
        if len(t.split()) > 16 or not is_intern(t) or not ROLE.search(t): continue
        if BLOG.search(t): continue
        k = _norm(t)
        if k in seen: continue
        seen.add(k)
        href = None
        m2 = re.search(r'href\s*=\s*["\']([^"\'#]+)', attrs, re.I) if tag.lower() == 'a' else None
        m2 = m2 or re.search(r'<a\b[^>]*href\s*=\s*["\']([^"\'#]+)', inner, re.I)
        if m2:
            u = urljoin(base, html.unescape(m2.group(1)))
            if u.startswith('http'): href = u
        out.append({'title': t, 'url': href or base, 'location': '', 'posted': None, 'ext': 'm:' + k[:80]})
    return out


# ---------------------------------------------------------------- API cachées (réponses JSON d'un site)
TITLE_KEYS = ['title', 'jobTitle', 'job_title', 'postingTitle', 'positionTitle', 'requisitionTitle', 'displayJobTitle', 'jobName', 'job_name', 'jobPostingTitle',
              'PositionTitle', 'Title', 'titre', 'intitule', 'intitulePoste', 'libelle', 'name', 'text', 'label', 'position', 'role', 'designation']
URL_KEYS = ['url', 'jobUrl', 'job_url', 'absolute_url', 'hostedUrl', 'applyUrl', 'apply_url', 'jobDetailUrl', 'detailUrl', 'detailsUrl', 'canonicalPositionUrl',
            'externalUrl', 'externalPath', 'PositionURI', 'link', 'href', 'permalink', 'jobLink', 'job_link', 'urlPath', 'Url', 'Link', 'path', 'slug', 'seoUrl', 'friendlyUrl']
ID_KEYS = ['jobId', 'job_id', 'jobID', 'JobId', 'reqId', 'requisitionId', 'jobReqId', 'jobPostingId', 'postingId', 'PositionID', 'jobSeqNo', 'referenceNumber',
           'reference', 'ref', 'shortcode', 'externalId', 'uuid', 'code', 'objectID', 'id', 'Id', 'ID']
LOC_KEYS = ['locationsText', 'location', 'locations', 'locationName', 'primaryLocation', 'PrimaryLocation', 'PositionLocation', 'jobLocation', 'city', 'cityState',
            'office', 'address', 'country', 'ville', 'lieu', 'Location', 'multi_location', 'workplace']
DATE_KEYS = ['postedDate', 'datePosted', 'posted', 'postedOn', 'publishedAt', 'published_at', 'publicationDate', 'PostedDate', 'PublicationStartDate',
             'first_published', 'releasedDate', 'dateCreated', 'created_at', 'createdAt', 'creationDate', 'posted_date', 'publishDate', 'date', 'updated_at']
DESC_KEYS = ['description', 'shortDescription', 'ShortDescriptionStr', 'descriptionTeaser', 'summary', 'jobSummary', 'teaser', 'excerpt', 'descriptionPlain', 'content']
# « endDate » n'est PAS une date limite : c'est souvent la fin du stage (lue à part, pour calculer la durée)
DEADLINE_KEYS = ['validThrough', 'closingDate', 'expirationDate', 'applicationDeadline', 'deadline', 'expiryDate', 'close_at', 'applyBefore', 'dateLimite', 'date_limite']
START_KEYS = ['contractStartDate', 'start_date', 'startingDate', 'dateDebut', 'date_debut', 'beginDate', 'jobStartDate', 'desiredStartDate', 'internshipStartDate']
END_KEYS = ['endDate', 'end_date', 'contractEndDate', 'dateFin', 'date_fin', 'internshipEndDate']
COMMIT_KEYS = ['employmentType', 'contractType', 'contract_type', 'contract', 'jobType', 'typeOfEmployment', 'type', 'jobSchedule', 'workType', 'contrat', 'typeContrat', 'category']
KW_KEYS = ['keyword', 'keywords', 'keyWords', 'searchText', 'searchTerm', 'searchKeyword', 'search_query', 'query', 'q', 'search', 'text', 'term', 'kw', 'what', 'motsCles', 'motcle']
PAGE_KEYS = ['page', 'pageNumber', 'page_number', 'pageIndex', 'pageNo', 'currentPage', 'pg', 'p']
OFFSET_KEYS = ['offset', 'start', 'from', 'skip', 'startIndex', 'startrow', 'first', 'begin']
SIZE_KEYS = ['limit', 'size', 'pageSize', 'page_size', 'per_page', 'perPage', 'rows', 'num', 'count', 'hitsPerPage', 'max', 'top', 'results_per_page', 'take', 'resultsPerPage']


def _first(d, keys):
    lk = {str(k).lower(): k for k in d}
    for k in keys:
        rk = lk.get(k.lower())
        if rk is not None and d[rk] not in (None, '', [], {}): return rk, d[rk]
    return None, None


def _text(v):
    if isinstance(v, str): return clean(v)
    if isinstance(v, (int, float)) and not isinstance(v, bool): return str(v)
    if isinstance(v, dict):
        for k in ('name', 'label', 'displayName', 'text', 'value', 'city', 'title', 'formatted', 'LocationName', 'fr', 'en'):
            if isinstance(v.get(k), str) and v.get(k): return clean(v[k])
        return clean(' '.join(str(x) for x in v.values() if isinstance(x, str)))[:120]
    if isinstance(v, list): return ', '.join(dict.fromkeys(filter(None, (_text(x) for x in v[:3]))))
    return ''


def _title(d):
    k, v = _first(d, TITLE_KEYS)
    if k is None: return None, ''
    t = _text(v)
    if not (3 <= len(t) <= 250) or re.match(r'https?://', t): return None, ''
    return k, t


def get_path(obj, path):
    """Éléments au bout d'un chemin ('*' = tous les éléments d'une liste)."""
    cur = [obj]
    for p in path:
        nxt = []
        for x in cur:
            if p == '*':
                if isinstance(x, list): nxt.extend(x)
            elif isinstance(x, dict) and p in x: nxt.append(x[p])
            elif isinstance(x, list) and isinstance(p, int) and -len(x) <= p < len(x): nxt.append(x[p])
        cur = nxt
    out = []
    for x in cur:
        if isinstance(x, list): out.extend(y for y in x if isinstance(y, dict))
        elif isinstance(x, dict): out.append(x)
    return out


def _walk_lists(obj, path=(), depth=0, out=None):
    if out is None: out = []
    if depth > 9: return out
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (dict, list)): _walk_lists(v, path + (k,), depth + 1, out)
    elif isinstance(obj, list):
        if any(isinstance(x, dict) for x in obj): out.append(path)
        for x in obj[:3]:
            if isinstance(x, (dict, list)): _walk_lists(x, path + ('*',), depth + 1, out)
    return out


def best_job_list(js):
    """Chemin de la liste d'offres la plus probable dans une réponse JSON, avec sa note (0 si aucune)."""
    best, best_score = None, 0.0
    for path in set(_walk_lists(js)):
        items = get_path(js, path)
        if not items: continue
        tk, n_t, n_x, lens, n_job = None, 0, 0, [], 0
        for d in items[:200]:
            k, t = _title(d)
            if k is None: continue
            n_t += 1; tk = tk or k; lens.append(len(t))
            if _first(d, URL_KEYS)[0] or _first(d, ID_KEYS)[0]: n_x += 1
            if _first(d, LOC_KEYS)[0] or _first(d, DATE_KEYS)[0]: n_x += 0.5
            if INTERN.search(t) or ROLE.search(t) or re.search(r'engineer|manager|developer|sales|director|officer|specialist|consultant|head|lead', t, re.I): n_job += 1
        n = min(len(items), 200)
        if n_t < max(1, 0.6 * n): continue
        avg = sum(lens) / len(lens)
        if tk and tk.lower() in ('name', 'text', 'label', 'value') and (avg < 10 or n_x < 0.5 * n_t): continue
        if n_job < 0.3 * n_t: continue
        score = n_t * (1 + n_x / max(n_t, 1)) * (1 + n_job / max(n_t, 1))
        if score > best_score or (score == best_score and best is not None and len(path) < len(best)): best, best_score = path, score
    return (list(best) if best is not None else None), best_score


def map_item(d, base, tpl=None, tkey=None):
    _, title = _title(d)
    uk, uv = _first(d, URL_KEYS)
    if isinstance(uv, dict): uv = uv.get('url')  # certaines API renvoient {"url": ...}
    ik, iv = _first(d, ID_KEYS)
    url = None
    if tpl and tkey and d.get(tkey) not in (None, ''):
        url = tpl.replace('{id}', str(d.get(tkey)))
    elif isinstance(uv, str) and uv:
        if uv.startswith('http'): url = uv
        elif uv.startswith('/') or '/' in uv: url = urljoin(base, uv)
    if not url and tpl and iv not in (None, ''): url = tpl.replace('{id}', str(iv))
    lk, lv = _first(d, LOC_KEYS)
    dk, dv = _first(d, DATE_KEYS)
    sk, sv = _first(d, DESC_KEYS)
    xk, xv = _first(d, DEADLINE_KEYS)
    ck, cv = _first(d, COMMIT_KEYS)
    dl = _future_day(xv) if xv else None
    _, st = _first(d, START_KEYS)
    _, en = _first(d, END_KEYS)
    st, en = _future_day(st) if st else None, _future_day(en) if en else None
    out = {'title': title, 'url': url, 'location': _text(lv)[:120] if lv else '', 'posted': iso(dv) if dv else None,
           'ext': str(iv) if iv not in (None, '') else (url or title), 'desc': _text(sv)[:3000] if sv else '',
           'deadline': dl, 'commit': _text(cv)[:80] if cv else ''}
    if st: out['start'] = st[:7]
    if st and en and en > st:
        n = _months_between(int(st[:4]), int(st[5:7]), int(en[:4]), int(en[5:7]), int(st[8:10]), int(en[8:10]))
        if n: out['months'] = n
    return out


def _future_day(v):
    """Date (AAAA-MM-JJ) d'un champ d'API, sans le contrôle « pas dans le futur » d'iso() (une date limite ou un début sont dans le futur)."""
    s = str(v or '').strip()
    m = re.match(r'(20\d{2})-(\d{2})-(\d{2})', s)
    if m: return ymd(*m.groups())
    if re.fullmatch(r'\d{10,13}', s):
        x = int(s); x = x / 1000 if x > 1e11 else x
        try: return dt.datetime.fromtimestamp(x, dt.timezone.utc).date().isoformat()
        except Exception: return None
    return find_date(s.lower()) if s else None


def html_in_json(js, out=None, depth=0):
    """Morceaux de HTML renvoyés dans du JSON (certaines plateformes renvoient la liste déjà mise en page)."""
    if out is None: out = []
    if depth > 8: return out
    if isinstance(js, str):
        if len(js) > 200 and '<a' in js and 'href' in js: out.append(js)
    elif isinstance(js, dict):
        for v in js.values(): html_in_json(v, out, depth + 1)
    elif isinstance(js, list):
        for v in js[:500]: html_in_json(v, out, depth + 1)
    return out


# -- réglage d'un paramètre dans une requête captée (adresse, corps JSON, formulaire, « params » à la Algolia)
def _qs(url): return parse_qsl(urlparse(url).query, keep_blank_values=True)


def find_param(spec, names):
    low = [n.lower() for n in names]
    for k, _ in _qs(spec['url']):
        if k.lower() in low: return ['q', k]
    body = spec.get('body')
    if body is None: return None
    if isinstance(body, (dict, list)):
        def walk(o, path, depth):
            if depth > 4: return None
            if isinstance(o, dict):
                for k, v in o.items():
                    if k.lower() in low and isinstance(v, (str, int, float, type(None))) and not isinstance(v, bool): return ['j', path + [k]]
                for k, v in o.items():
                    if k == 'params' and isinstance(v, str) and '=' in v:
                        for kk, _ in parse_qsl(v, keep_blank_values=True):
                            if kk.lower() in low: return ['jp', path + [k], kk]
                    if isinstance(v, (dict, list)):
                        r = walk(v, path + [k], depth + 1)
                        if r: return r
            elif isinstance(o, list):
                for i, v in enumerate(o[:3]):
                    r = walk(v, path + [i], depth + 1)
                    if r: return r
            return None
        return walk(body, [], 0)
    if isinstance(body, str) and '=' in body and not body.lstrip().startswith(('{', '[')):
        for k, _ in parse_qsl(body, keep_blank_values=True):
            if k.lower() in low: return ['f', k]
    return None


def _dig(o, path):
    for p in path: o = o[p]
    return o


def get_param(spec, loc):
    try:
        if loc[0] == 'q': return dict(_qs(spec['url'])).get(loc[1])
        if loc[0] == 'f': return dict(parse_qsl(spec['body'], keep_blank_values=True)).get(loc[1])
        if loc[0] == 'j': return _dig(spec['body'], loc[1])
        if loc[0] == 'jp': return dict(parse_qsl(_dig(spec['body'], loc[1]), keep_blank_values=True)).get(loc[2])
    except Exception:
        return None


def set_param(spec, loc, value):
    s = copy.deepcopy(spec)
    if loc[0] == 'q':
        u = urlparse(s['url']); q = [(k, (str(value) if k == loc[1] else v)) for k, v in _qs(s['url'])]
        s['url'] = urlunparse(u._replace(query=urlencode(q)))
    elif loc[0] == 'f':
        s['body'] = urlencode([(k, (str(value) if k == loc[1] else v)) for k, v in parse_qsl(s['body'], keep_blank_values=True)])
    elif loc[0] == 'j':
        par = _dig(s['body'], loc[1][:-1]); old = par[loc[1][-1]]
        par[loc[1][-1]] = (int(value) if isinstance(old, int) and str(value).lstrip('-').isdigit() else value)
    elif loc[0] == 'jp':
        par = _dig(s['body'], loc[1][:-1]); key = loc[1][-1]
        par[key] = urlencode([(k, (str(value) if k == loc[2] else v)) for k, v in parse_qsl(par[key], keep_blank_values=True)])
    return s


def send(spec, timeout=TIMEOUT):
    h = dict(spec.get('headers') or {})
    h.setdefault('Accept', 'application/json, text/plain, */*')
    body = spec.get('body')
    if spec.get('method', 'GET').upper() == 'GET':
        r = S.get(spec['url'], headers=h, timeout=timeout)
    elif isinstance(body, (dict, list)):
        r = S.request(spec['method'], spec['url'], json=body, headers=h, timeout=timeout)
    else:
        r = S.request(spec['method'], spec['url'], data=(body or '').encode('utf-8'), headers=h, timeout=timeout)
    r.raise_for_status()
    return r


def parse_json(text):
    t = (text or '').strip()
    if t.startswith(")]}'"): t = t.split('\n', 1)[-1]
    m = re.match(r'^[\w.$]+\((.*)\)\s*;?$', t, re.S)  # JSONP
    if m: t = m.group(1)
    return json.loads(t)


def items_from(js, rec, base):
    """Offres brutes extraites d'une réponse JSON selon la recette (chemin de la liste + modèle d'adresse)."""
    out = []
    if rec.get('path') is not None:
        for d in get_path(js, rec['path']):
            o = map_item(d, rec.get('base') or base, rec.get('tpl'), rec.get('tkey'))
            if o['title'] and o['url']: out.append(o)
    if rec.get('html'):
        for frag in html_in_json(js):
            out += page_jobs(rec.get('_c') or {}, frag, rec.get('base') or base, hosts=(host_of(base),))
    return out


API_KW_PAGES = int(os.environ.get('API_KW_PAGES', '10'))  # pages lues par mot-clé (s'arrête dès qu'une page n'apporte rien)


def fetch_api(c, rec, max_pages=None):
    """Lit une API cachée découverte sur le site : recherche par mots-clés « stage » si l'API en accepte, sinon toutes les pages."""
    spec = rec['req']; base = rec.get('base') or spec['url']
    rec = dict(rec); rec['_c'] = c
    kw, pg = rec.get('kw'), rec.get('page')
    out, keys, ok, err = [], set(), [0], [0]

    def run(s, max_pages):
        start = 0
        if pg:
            try: start = int(get_param(s, pg['loc']) or 0)
            except Exception: start = 0
        first = None
        for i in range(max_pages):
            s2 = set_param(s, pg['loc'], start + i * (pg.get('step') or 1)) if (pg and i) else s
            try:
                js = parse_json(send(s2).text); ok[0] += 1
            except Exception:
                if i == 0: err[0] += 1
                break
            got = items_from(js, rec, base)
            if i == 0: first = tuple(sorted((o['url'] or o['ext']) for o in got))
            new = 0
            for o in got:
                k = o['url'] or o['ext']
                if k in keys: continue
                keys.add(k); out.append(o); new += 1
            if not pg or new == 0: break
        return first

    if kw:
        firsts = []
        for q in API_KW:
            firsts.append(run(set_param(spec, kw, q), max_pages or API_KW_PAGES))
            # le site ignore le mot-clé (mêmes résultats pour deux mots différents) : on lit tout
            if len(firsts) == 2 and firsts[0] and firsts[0] == firsts[1]:
                run(spec, max_pages or 30); break
    else:
        run(spec, max_pages or 30)
    if not ok[0]: raise RuntimeError('api injoignable')
    return Partial(out) if err[0] else out


# ---------------------------------------------------------------- fiches détaillées
LI_DESC = re.compile(r'(?is)class="show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>')
LI_CRIT = re.compile(r'(?is)<li class="description__job-criteria-item">(.*?)</li>')


def detail_text(kind, url):
    if kind == 'oracle':
        host, site, rid, *lg = url.split('|')
        hd = {'Accept': 'application/json'}
        if lg[:1] == ['en']: hd['Accept-Language'] = ORACLE_EN  # offre dont l'intitulé à jour est l'anglais : sa fiche aussi
        js = get(f'https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails?expand=all&onlyData=true'
                 f'&finder=ById;Id=%22{rid}%22,siteNumber={site}', headers=hd).json()
        it = (js.get('items') or [{}])[0]
        txt = clean(' '.join(it.get(k) or '' for k in ('ExternalDescriptionStr', 'ExternalResponsibilitiesStr', 'ExternalQualificationsStr', 'ShortDescriptionStr')))
        end = str(it.get('ExternalPostedEndDate') or '')[:10] or None
        ct = it.get('ContractType') or ''
        return txt + (' . Contract type: ' + ct if ct else '') + ' ' + (it.get('JobSchedule') or ''), end, it.get('PrimaryLocation') or '', None
    if kind == 'workday':
        js = get(url).json().get('jobPostingInfo', {})
        return clean(js.get('jobDescription')) + ' ' + (js.get('timeType') or ''), None, js.get('location') or '', iso(js.get('startDate'))
    if kind == 'sr':
        js = get(url).json(); sec = (js.get('jobAd') or {}).get('sections') or {}
        return clean(' '.join((v or {}).get('text', '') for v in sec.values())), None, '', None
    if kind == 'gh':
        import html as _html
        js = get(url).json()
        return clean(_html.unescape(js.get('content') or '')), None, (js.get('location') or {}).get('name') or '', None
    if kind == 'lever':
        js = get(url).json()
        parts = [js.get('descriptionPlain') or ''] + [clean(x.get('content') or '') for x in js.get('lists') or []] + [js.get('additionalPlain') or '']
        return clean(' '.join(parts)), None, (js.get('categories') or {}).get('location') or '', None
    if kind == 'efc':  # fiche eFinancialCareers : sa page bloque les robots, son API de recherche donne la description complète
        jid, title = url.split('|', 1)
        for q in dict.fromkeys([title.split(' - ')[0][:80], title[:80]]):
            js = get('https://job-search-api.efinancialcareers.com/v1/efc/jobs/search', params={'q': q, 'page': 1, 'pageSize': 50, 'language': 'en'}).json()
            for j in js.get('data') or []:
                if str(j.get('jobId')) == jid and (j.get('description') or j.get('summary')):
                    txt = clean(j.get('description') or j.get('summary'))
                    official = efc_official(j.get('id'))
                    if official:  # la fiche de l'employeur donne souvent la date de début que la copie eFC n'a pas
                        try: txt += ' . ' + detail_text('page', official)[0][:6000]
                        except Exception: pass
                    return txt, None, (j.get('jobLocation') or {}).get('displayName') or '', None  # fin d'annonce eFC : pas une date limite
        raise RuntimeError('offre eFinancialCareers introuvable dans l\'API')
    r = get(url); h = r.text
    if 'linkedin.com' in host_of(r.url or url):  # LinkedIn : seulement le bloc de description, jamais les « offres similaires » de la page
        m = LI_DESC.search(h)
        if not m: raise RuntimeError('fiche LinkedIn sans description (expirée ou page de connexion)')
        body = clean(m.group(1))
        crit = ' . '.join(clean(x) for x in LI_CRIT.findall(h))
        if bad_page(body): raise RuntimeError('page de blocage ou de maintenance au lieu de la fiche')
        return body + (' . ' + crit if crit else ''), None, '', None
    lds = jsonld_jobs(h, url)
    if not lds and 'jobijoba.com' in host_of(url): raise RuntimeError('fiche Jobijoba sans données d\'offre')  # le reste de la page montre d'autres annonces
    hidden = data_dates(h)  # date de début rangée dans les données de la page (WTTJ, schema.org jobStartDate…) et pas dans le texte
    if lds:
        l = lds[0]
        sl = _start_line(clean(re.sub(r'(?is)<(script|style)[^>]*>.*?</\1>', ' ', h))) if l['desc'] and not START_KW.search(l['desc']) else ''  # date de début affichée hors du JSON-LD
        com = l.get('commit', '')
        return (l['desc'] or clean(h)[:6000]) + (' . Employment type: ' + com if com else '') + ' ' + sl + hidden, l.get('deadline'), l.get('location', ''), l.get('posted')
    body = clean(re.sub(r'(?is)<(script|style|nav|footer|header)[^>]*>.*?</\1>', ' ', h))[:8000]
    if bad_page(body): raise RuntimeError('page de blocage ou de maintenance au lieu de la fiche')  # relue plus tard, jamais gardée comme texte
    return body + hidden, None, '', None


# clés de date de début des données de page ; « startDate » seul est exclu (date de publication chez Workday, d'événement ailleurs)
DATA_START = re.compile(r'''\\?["'](?:jobStartDate|job_start_date|start_date|contractStartDate|contract_start_date|internshipStartDate|desiredStartDate|dateDebut|date_debut|startingDate)\\?["']\s*:\s*\\?["'](20\d\d)-(\d\d)''')


def data_dates(h):
    """Phrase « Date de début … » tirée des données de la page ; une date déjà passée sur une offre ouverte veut dire « dès que possible »."""
    m = DATA_START.search(h or '')
    if not m: return ''
    y, mo = m.group(1), m.group(2)
    if f'{y}-{mo}' < NOW.strftime('%Y-%m'): return ' . Date de début : dès que possible.'
    return f' . Date de début : {mo}/{y}.'


def efc_official(eid):
    """Lien de l'offre chez l'employeur, donné par l'API publique de candidature d'eFinancialCareers."""
    if not eid: return ''
    try:
        js = get(f'https://job-application.efinancialcareers.com/v1/jobs/{eid}/apply-information').json().get('data') or {}
        u = js.get('external_job_application_url') or ''
        return u if direct_ok(u) else ''
    except Exception:
        return ''


# ---------------------------------------------------------------- sitemap du site carrières
# Sites dont la recherche d'offres ne marche qu'en JavaScript (Société Générale…) : le sitemap liste toutes les fiches,
# chaque fiche est lue une seule fois (titre, contrat, lieu, date de début écrite sur la page) puis gardée en cache.
SITEMAP_NEW_MAX = int(os.environ.get('SITEMAP_NEW_MAX', '60'))  # fiches nouvelles lues par passage et par site
SITEMAP_BUDGET_S = float(os.environ.get('SITEMAP_BUDGET_S', '25'))


def j_sitemap(c, m):
    import time as _t
    pat = re.compile(m.get('pat') or r'/(?:offres?-d-emploi|emplois?|jobs?|careers?|postes?)/[^/]+', re.I)
    xml = get(m['url']).text
    urls = []
    for u in re.findall(r'<loc>\s*([^<\s]+)\s*</loc>', xml):
        u = html.unescape(u)
        if pat.search(u) and u not in urls: urls.append(u)
    if not urls: raise RuntimeError('sitemap sans fiche d\'offre')
    keep = set(urls)
    name = f"sitemaps/{c['id']}.json"
    cache = {u: v for u, v in (load(name, {}) or {}).items() if u in keep}  # fiches retirées du sitemap : oubliées
    todo = [u for u in urls if u not in cache][:SITEMAP_NEW_MAX]
    t0 = _t.time()
    for u in todo:
        if _t.time() - t0 > SITEMAP_BUDGET_S: break
        try:
            h = get(u).text
            body = clean(re.sub(r'(?is)<(script|style|nav|footer)[^>]*>.*?</\1>', ' ', h))[:8000]
            if bad_page(body): continue  # site qui bloque : relue au passage suivant
            lds = jsonld_jobs(h, u)
            l = lds[0] if lds else {}
            title = l.get('title') or clean((re.search(r'(?is)<h1[^>]*>(.*?)</h1>', h) or re.search(r'(?is)<title>(.*?)</title>', h) or [None, ''])[1])
            if not title: continue
            desc = l.get('desc') or body
            cache[u] = {'title': title[:200], 'commit': l.get('commit') or '', 'location': l.get('location') or '', 'posted': l.get('posted'),
                        'deadline': l.get('deadline'), 'start': start_of(body, loose=False), 'months': months_of(desc) or months_of(body),
                        'desc': (_start_line(body) + ' . ' + desc[:2500]).strip(' .')}  # ligne « Date de début » en tête : gardée dans l'extrait de l'offre
        except Exception:
            continue
    save(name, cache)
    out = Partial() if any(u not in cache for u in urls) else []
    for u, v in cache.items():
        if v: out.append({'title': v['title'], 'url': u, 'location': v['location'], 'posted': v['posted'], 'deadline': v['deadline'],
                          'commit': v['commit'], 'desc': v['desc'], 'start': v['start'], 'months': v['months'], 'ext': u})
    return out


def _start_line(body):
    """Phrase « Date de début … » de la page, gardée avec la description (le JSON-LD ne la donne pas toujours)."""
    m = START_KW.search(body or '')
    return body[m.start():m.start() + 60] if m else ''


# page servie à la place de la fiche (maintenance, anti-robot, erreur) : ce n'est pas le texte de l'offre
BAD_PAGE = re.compile(r"system maintenance|scheduled maintenance|currently undergoing|maintenance (?:en cours|programm)|try again later|r[ée]essayez plus tard|"
                      r"just a moment|checking your browser|verify(?:ing)? you are (?:a )?human|are you a robot|captcha|access denied|acc[èe]s refus[ée]|"
                      r"request blocked|unusual traffic|too many requests|enable javascript|activez javascript|attention required|cloudflare ray id", re.I)


def bad_page(text):
    t = text or ''
    return len(t) < 200 or (len(t) < 2500 and bool(BAD_PAGE.search(t[:1500])))  # une vraie fiche est plus longue


# ---------------------------------------------------------------- liens des agrégateurs
AGG_HOST = re.compile(r"(?:^|\.)(?:indeed|glassdoor|google|linkedin|ziprecruiter|jooble|talent|adzuna|monster|simplyhired)\.", re.I)
EXPIRED = re.compile(r"(?:this|the) (?:job|position|posting|vacancy|offer|role) (?:has |is |was )?(?:now )?(?:expired|closed|been filled|no longer (?:available|active|open))|"
                     r"no longer accepting applications|job (?:is )?no longer available|position has been filled|job not found|"
                     r"(?:cette |l['’])\s*(?:offre|annonce)\s+(?:d['’]emploi\s+)?(?:n['’]est plus (?:disponible|active|en ligne|valable)|a expir[ée]|est expir[ée]e|est pourvue|a [ée]t[ée] pourvue|est cl[ôo]tur[ée]e)|"
                     r"offre (?:expir[ée]e|pourvue|cl[ôo]tur[ée]e)|annonce expir[ée]e", re.I)
_LINK = requests.Session()
_LINK.headers.update({'User-Agent': UA, 'Accept-Language': 'fr-FR,fr;q=0.9,en;q=0.8'})


def visible_text(h):
    """Texte affiché d'une page : sans scripts ni styles, où traînent des libellés jamais montrés (« this job has expired »). Page coupée en route comprise."""
    return clean(re.sub(r'(?is)<(script|style|noscript|template)\b.*?(?:</\1\s*>|\Z)', ' ', h or ''))


def direct_ok(u):
    """Lien officiel utilisable : fiche d'une offre hors agrégateur."""
    u = u or ''
    return u.startswith('http') and not AGG_HOST.search(host_of(u) + '.') and (bool(detect_ats(u)) or is_job_url(u))


def link_state(url):
    """'dead' (404, 410, page expirée), 'ok', 'blocked' (403, 429) ou 'unknown'. Sans nouvel essai : le budget est compté par passage."""
    try:
        r = _LINK.get(url, timeout=8, stream=True, allow_redirects=True)
        try:
            if r.status_code in (404, 410): return 'dead'
            if r.status_code in (401, 403, 429): return 'blocked'
            if r.status_code != 200: return 'unknown'
            if 'linkedin.com' in host_of(url) and '/jobs/view/' not in r.url:  # annonce retirée : renvoyée vers une liste ; sinon page de connexion
                return 'blocked' if re.search(r'authwall|login|signup|checkpoint', r.url) else 'dead'
            buf = b''
            for chunk in r.iter_content(32768):
                buf += chunk
                if len(buf) > 200_000: break
            return 'dead' if EXPIRED.search(visible_text(buf.decode('utf-8', 'ignore'))) else 'ok'
        finally:
            r.close()
    except Exception:
        return 'unknown'


# ---------------------------------------------------------------- grands noms sans lecture fiable
LECTURE_OK = ('ats', 'api', 'html', 'render', 'wttj')


def prio_ids(structs, recettes):
    """Grands noms dont la lecture est faible (rien, ou texte surveillé) : découverte retentée en premier. data/prio.json ajoute des identifiants à la main."""
    out = {x for x in (load('prio.json') or []) if isinstance(x, str)}
    for c in structs or []:
        if c.get('size') != 'large' and c.get('fam') not in ('bb', 'eb'): continue
        ms = (recettes.get(c['id']) or {}).get('methods') or []
        if not any(m.get('m') in LECTURE_OK for m in ms): out.add(c['id'])
    return out
