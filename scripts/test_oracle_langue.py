#!/usr/bin/env python3
"""
Oracle Recruiting : une offre existe en plusieurs langues, et une traduction peut rester à l'ancien intitulé.
Cas réel (Lazard, 07/12/2026) : l'offre 6685 s'appelle « July 2027 - M&A internship – FIG » en anglais et encore
« October 2026 - M&A Internship - FIG » en français. Lue en français seulement, elle était jetée comme « année passée ».

Lancer : python3 scripts/test_oracle_langue.py  (ou python3 -m pytest scripts/test_oracle_langue.py). Aucun accès réseau.
"""
import datetime as dt
import os, re, sys
from urllib.parse import unquote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import commun
import veille

NOW = dt.datetime(2026, 12, 7, tzinfo=dt.timezone.utc)
HOST, SITE = 'exemple.fa.ocs.oraclecloud.com', 'MaisonCareers'


class FauxOracle:
    """Remplace commun.get : répond comme l'API Oracle, en français par défaut, en anglais quand l'en-tête le demande."""

    def __init__(self, offres, panne_en=False):
        self.offres = offres            # {id: (titre français, titre anglais)}
        self.panne_en = panne_en
        self.appels = []                # (genre, langue)

    def __call__(self, url, **kw):
        lang = (kw.get('headers') or {}).get('Accept-Language', 'fr-FR')
        en = lang.lower().startswith('en')
        if 'recruitingCEJobRequisitionDetails' in url:
            self.appels.append(('fiche', 'en' if en else 'fr'))
            rid = re.search(r'Id=%22(\d+)%22', url).group(1)
            t = self.offres[rid][1 if en else 0]
            return Rep({'items': [{'ExternalDescriptionStr': 'Texte ' + ('anglais' if en else 'français') + ' : ' + t, 'PrimaryLocation': 'Paris, France'}]})
        self.appels.append(('liste', 'en' if en else 'fr'))
        if en and self.panne_en: raise RuntimeError('panne')
        off = int(re.search(r'offset=(\d+)', url).group(1))
        mot = unquote(re.search(r'keyword=%22(.*?)%22', url).group(1)).lower()
        lignes = [{'Id': int(i), 'Title': (b if en else a), 'PrimaryLocation': 'France', 'PostedDate': '2026-10-01',
                   'ShortDescriptionStr': 'Résumé ' + (b if en else a), 'JobSchedule': ''}
                  for i, (a, b) in self.offres.items() if mot in (b if en else a).lower()]
        if off: lignes = []
        return Rep({'items': [{'TotalJobsCount': len(lignes), 'requisitionList': lignes}]})


class Rep:
    def __init__(self, js): self._js = js
    def json(self): return self._js


def lire(offres, **kw):
    faux = FauxOracle(offres, **kw)
    ancien = commun.get
    commun.get = faux
    try: lignes = list(commun.j_oracle({'id': 'maison', 'name': 'Maison'}, (HOST, SITE)))
    finally: commun.get = ancien
    return {x['ext']: x for x in lignes}, faux


LAZARD = {
    '6685': ('October 2026 - M&A Internship - Financial Institution Group (FIG) - Paris', 'July 2027 - M&A internship – Financial Institution Group (FIG) - Paris'),
    '6656': ('January 2027 - M&A Internship - Generalist team - Paris', 'July 2027 - M&A Internship - Generalist team - Paris'),
    '6675': ('July 2027 - M&A Internship - Telecom, Media & Entertainment team - Paris', 'July 2027 - M&A Internship - Telecom, Media & Entertainment team - Paris'),
}


# ------------------------------------------------------------ choix de l'intitulé
def test_intitule_francais_perime_remplace_par_l_anglais():
    assert commun.oracle_title(*LAZARD['6685'], now=NOW) == LAZARD['6685'][1]


def test_deux_dates_a_venir_la_plus_tardive_gagne():
    assert commun.oracle_title(*LAZARD['6656'], now=NOW) == LAZARD['6656'][1]


def test_francais_plus_recent_que_l_anglais_garde():
    fr, en = 'Stage Analyste M&A - Juillet 2027', 'M&A Analyst Internship - January 2027'
    assert commun.oracle_title(fr, en, now=NOW) == fr


def test_anglais_perime_francais_a_jour_garde():
    fr, en = 'Stage Analyste M&A - Juillet 2027', 'M&A Analyst Internship - July 2026'
    assert commun.oracle_title(fr, en, now=NOW) == fr


def test_simple_traduction_sans_date_garde_le_francais():
    fr, en = 'Stage H/F - Analyste M&A', 'M&A Analyst Intern'
    assert commun.oracle_title(fr, en, now=NOW) == fr


def test_anglais_absent_garde_le_francais():
    assert commun.oracle_title('Stage Analyste M&A', '', now=NOW) == 'Stage Analyste M&A'


# ------------------------------------------------------------ lecture de la plateforme
def test_offre_au_titre_francais_perime_sort_avec_son_titre_a_jour():
    lignes, _ = lire(LAZARD)
    assert lignes['6685']['title'] == LAZARD['6685'][1]
    assert not commun.past_title(lignes['6685']['title'], NOW)


def test_offre_corrigee_garde_sa_fiche_en_anglais():
    lignes, _ = lire(LAZARD)
    assert lignes['6685']['lang'] == 'en'
    assert tuple(lignes['6685']['detail']) == ('oracle', f'{HOST}|{SITE}|6685|en')
    assert LAZARD['6685'][1] in lignes['6685']['desc']


def test_offre_identique_dans_les_deux_langues_inchangee():
    lignes, _ = lire(LAZARD)
    assert lignes['6675']['title'] == LAZARD['6675'][0]
    assert 'lang' not in lignes['6675']
    assert tuple(lignes['6675']['detail']) == ('oracle', f'{HOST}|{SITE}|6675')


def test_site_sans_traduction_une_seule_question_en_anglais():
    memes = {str(7000 + i): (f'Stage Analyste M&A {i} - Juillet 2027',) * 2 for i in range(40)}
    lignes, faux = lire(memes)
    assert len(lignes) == 40
    assert all('lang' not in x for x in lignes.values())
    assert faux.appels.count(('liste', 'en')) == 1


def test_panne_de_la_lecture_anglaise_rend_les_lignes_francaises():
    lignes, faux = lire(LAZARD, panne_en=True)
    assert set(lignes) == set(LAZARD)
    assert lignes['6685']['title'] == LAZARD['6685'][0]


def test_temps_de_lecture_epuise_pas_de_lecture_anglaise():
    """Une structure lue trop longtemps est coupée par veille.py (SCAN_MAX_S) : la lecture anglaise ne doit jamais faire dépasser."""
    ancien = commun.ORACLE_BUDGET_S
    commun.ORACLE_BUDGET_S = -1
    try: lignes, faux = lire(LAZARD)
    finally: commun.ORACLE_BUDGET_S = ancien
    assert set(lignes) == set(LAZARD)
    assert faux.appels.count(('liste', 'en')) == 0
    assert lignes['6685']['title'] == LAZARD['6685'][0]


# ------------------------------------------------------------ fiche détaillée
def fiche(cle):
    faux = FauxOracle(LAZARD)
    ancien = commun.get
    commun.get = faux
    try: return commun.detail_text('oracle', cle), faux
    finally: commun.get = ancien


def test_fiche_marquee_anglais_lue_en_anglais():
    (texte, _, lieu, _), faux = fiche(f'{HOST}|{SITE}|6685|en')
    assert 'July 2027' in texte and 'October 2026' not in texte
    assert lieu == 'Paris, France'
    assert faux.appels == [('fiche', 'en')]


def test_fiche_sans_marque_lue_comme_avant():
    (texte, _, _, _), faux = fiche(f'{HOST}|{SITE}|6685')
    assert 'October 2026' in texte
    assert faux.appels == [('fiche', 'fr')]


# ------------------------------------------------------------ offre déjà enregistrée
def connue():
    return {'id': 'abc', 'company_id': 'maison', 'title': LAZARD['6656'][0], 'via': 'oracle', 'status': 'open', 'start': '2027-01', 'start_src': 'texte',
            'months': 6, 'reread': 1, 'reread2': 1, 'url': f'https://{HOST}/hcmUI/CandidateExperience/en/sites/{SITE}/job/6656'}


def test_offre_connue_reprend_l_intitule_a_jour_et_sa_fiche_est_relue():
    o = connue()
    x = {'title': LAZARD['6656'][1], 'lang': 'en', 'detail': ('oracle', f'{HOST}|{SITE}|6656|en')}
    assert veille.retitle(o, x) is True
    assert o['title'] == LAZARD['6656'][1]
    assert o['olang'] == 'en'
    assert o['dk'] == ['oracle', f'{HOST}|{SITE}|6656|en']
    assert o['start'] is None


def test_offre_connue_sans_marque_de_langue_jamais_renommee():
    o = connue()
    assert veille.retitle(o, {'title': 'Autre intitulé', 'detail': ('oracle', f'{HOST}|{SITE}|6656')}) is False
    assert o['title'] == LAZARD['6656'][0] and o['start'] == '2027-01' and 'dk' not in o


def test_offre_connue_deja_a_jour_pas_relue_une_seconde_fois():
    o = connue(); o['title'] = LAZARD['6656'][1]; o['olang'] = 'en'; o['start'] = '2027-07'
    assert veille.retitle(o, {'title': LAZARD['6656'][1], 'lang': 'en', 'detail': ('oracle', f'{HOST}|{SITE}|6656|en')}) is False
    assert o['start'] == '2027-07' and 'dk' not in o


def test_relecture_d_une_offre_anglaise_demande_la_fiche_anglaise():
    o = connue(); o['olang'] = 'en'
    assert veille.reread_key(o, (HOST, SITE)) == ['oracle', f'{HOST}|{SITE}|6656|en']
    assert veille.reread_url(o) == ['oracle', f'{HOST}|{SITE}|6656|en']


def test_relecture_d_une_offre_francaise_inchangee():
    o = connue()
    assert veille.reread_key(o, (HOST, SITE)) == ['oracle', f'{HOST}|{SITE}|6656']


if __name__ == '__main__':
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_') and callable(f)]
    rates = 0
    for n, f in tests:
        try: f(); print('ok   ', n)
        except Exception as e: rates += 1; print('ÉCHEC', n, '->', type(e).__name__, e)
    print(f'{len(tests) - rates} réussis, {rates} échoués')
    sys.exit(1 if rates else 0)
