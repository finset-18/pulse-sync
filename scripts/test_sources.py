#!/usr/bin/env python3
"""Sources muettes et nouvelles sources (26/12/2026). Lancer : python scripts/test_sources.py (n'écrit rien, aucun accès au réseau)."""
import datetime as dt, os, sys, types
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agregateurs, lent, plus, veille
from sources import AGG, ARRETEES

J = dt.date(2026, 12, 26)
UID = '8ecd55a20f7f88673ca2b4e2e6bad0dd'


def jj(contrat='Stage', partenaire='jobteaser', uid=UID):
    return ('<div class="offer" data-id="ad_%s"> <div class="offer-link" data-product="{&quot;ecommerce&quot;:{&quot;click&quot;:{&quot;products&quot;:[{&quot;name&quot;:&quot;M&amp;A Stage - 6 mois - Juillet 2027 F\\/H&quot;,'
            '&quot;brand&quot;:&quot;Clearwater&quot;,&quot;dimension24&quot;:&quot;%s&quot;}]}}}"> <span class="feature"> <span class="iconwrap"> <span class="icon-map-marker"></span> </span> <span>Paris</span> </span>'
            '<span class="feature"> <span class="iconwrap"> <span class="icon-register"></span> </span> <span>%s</span> </span> <span class="feature"> <span class="iconwrap"> <span class="icon-apartment"></span> </span>'
            '<span> Clearwater </span> </span> <a class="permalink-link" href="https://www.jobijoba.com/fr/annonce/54/%s" title="x"></a> <span class="text-primary publication_date"> 16 décembre </span></div></div>') % (uid, partenaire, contrat, uid)


def mj(contrat='Stage'):
    return ('<article _ng="" class="cc-job-offer"><h2 _ng="" class="mb-0"><a _ng="" class="cc-job-offer-list-item__link" href="/jobs/58852557">Stage Chargé d\'Affaires Corporate Finance H/F - Paris</a><!----><!----></h2>'
            '<p _ng="" class="mt-1">JOBMANIA</p><!----><span _ng="" class="cc-badge cc-badge-gray"><svg class="lucide"><path d="M2 12h2"></path></svg> Paris (75) </span><!----><span _ng="" class="cc-badge cc-badge-gray"><svg></svg> %s </span>'
            '<span>Il y a 2 jours</span></article>') % contrat


def test_jobijoba_lit_titre_societe_ville_date():
    x, = plus.jobijoba_parse(jj(), J)
    assert (x['title'], x['company'], x['location'], x['posted'], x['commit']) == ('M&A Stage - 6 mois - Juillet 2027 F/H', 'Clearwater', 'Paris, France', '2026-12-16', 'Internship'), x
    assert x['url'].endswith(UID) and x['detail'] == ('page', x['url'])


def test_jobijoba_sans_cdi_ni_doublon_wttj():
    assert plus.jobijoba_parse(jj('CDI'), J) == [] and plus.jobijoba_parse(jj(partenaire='wttj_ats'), J) == []


def test_meteojob_lit_titre_societe_ville_date():
    x, = plus.meteojob_parse(mj(), J)
    assert (x['title'], x['company'], x['location'], x['posted'], x['url']) == ("Stage Chargé d'Affaires Corporate Finance H/F - Paris", 'JOBMANIA', 'Paris (75), France', '2026-12-24', 'https://www.meteojob.com/jobs/58852557'), x


def test_meteojob_sans_cdi():
    assert plus.meteojob_parse(mj('CDI'), J) == []


def test_dates():
    assert plus._jour_fr('30 décembre', J) == '2025-12-30' and plus._jour_fr('Hier', J) == '2026-12-25' and plus._jour_fr('n importe', J) is None


class Tableau(list):
    attrs = {}
    def to_dict(self, _): return list(self)


def jobspy(rows, errors):
    t = Tableau(rows); t.attrs = {'errors': errors}
    sys.modules['jobspy'] = types.SimpleNamespace(scrape_jobs=lambda **k: t)


def test_refus_d_un_site_compte_comme_echec():
    jobspy([], {'hellowork': '403'})
    assert agregateurs.one(('js', 'hellowork', 'france', 'Paris', 'stage'))[2] == '403'


def test_recherche_vide_sans_refus_n_est_pas_un_echec():
    jobspy([], {})
    assert agregateurs.one(('js', 'indeed', 'france', 'Paris', 'stage')) == ('indeed', [], None)


def test_refus_apres_des_annonces_garde_les_annonces():
    jobspy([{'job_url': 'https://x.fr/1', 'title': 'Stage', 'company': 'X'}], {'linkedin': '429'})
    s, got, e = agregateurs.one(('js', 'linkedin', 'france', 'Paris', 'stage'))
    assert len(got) == 1 and e is None


def test_site_muet_pas_marque_lu():
    par = lent.add_sites({'indeed': [10, 0, 50]}, {'indeed': [9, 1, 40], 'hellowork': [0, 20, 0], 'google': [20, 0, 0], 'linkedin': [2, 8, 12]})
    assert par['indeed'] == [19, 1, 90] and sorted(lent.sites_lus(par)) == ['indeed', 'linkedin']


def test_alerte_une_seule_fois_puis_retour():
    t = lambda d, h: f'2026-12-{d}T{h:02d}:00:00Z'
    v, m, a = lent.muettes({}, [], {'efc': 5, 'indeed': 3}, t(20, 10)); assert a == []
    v, m, a = lent.muettes(v, m, {'indeed': 3}, t(21, 9)); assert a == []
    v, m, a = lent.muettes(v, m, {'indeed': 3}, t(21, 11)); assert a == ['efc'] and m == ['efc']
    v, m, a = lent.muettes(v, m, {'indeed': 3}, t(22, 11)); assert a == []
    v, m, a = lent.muettes(v, m, {'indeed': 3, 'efc': 1}, t(22, 12)); assert a == [] and m == []


def test_hellowork_arretee_mais_ses_offres_restent_connues():
    assert 'hellowork' in AGG and 'hellowork' in ARRETEES and not any(t[1] == 'hellowork' for t in agregateurs.tasks())
    assert veille.SWEEP_MAX < veille.SWEEP and {'jobijoba', 'meteojob'} <= set(plus.SOURCES) & set(AGG)


if __name__ == '__main__':
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_') and callable(f)]
    rates = 0
    for n, f in tests:
        try: f(); print('ok   ', n)
        except Exception as e: rates += 1; print('ÉCHEC', n, '->', type(e).__name__, e)
    print(f'{len(tests) - rates} réussis, {rates} échoués')
    sys.exit(1 if rates else 0)
