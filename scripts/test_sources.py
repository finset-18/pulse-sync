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
    assert (x['title'], x['company'], x['location'], x['posted'], x['commit']) == ('M&A Stage - 6 mois - Juillet 2027 F/H', 'Clearwater', 'Paris, France', '2026-12-16T00:00:00Z', 'Internship'), x
    assert x['url'].endswith(UID) and x['detail'] == ('page', x['url'])


def test_jobijoba_sans_cdi_ni_doublon_wttj():
    assert plus.jobijoba_parse(jj('CDI'), J) == [] and plus.jobijoba_parse(jj(partenaire='wttj_ats'), J) == []


def test_meteojob_lit_titre_societe_ville_date():
    x, = plus.meteojob_parse(mj(), J)
    assert (x['title'], x['company'], x['location'], x['posted'], x['url']) == ("Stage Chargé d'Affaires Corporate Finance H/F - Paris", 'JOBMANIA', 'Paris (75), France', '2026-12-24T00:00:00Z', 'https://www.meteojob.com/jobs/58852557'), x


def test_meteojob_sans_cdi():
    assert plus.meteojob_parse(mj('CDI'), J) == []


def test_dates_de_publication_completes_partout():
    from datetime import datetime
    for x in plus.jobijoba_parse(jj(), J) + plus.meteojob_parse(mj(), J): assert datetime.fromisoformat(x['posted'].replace('Z', '+00:00')).tzinfo, x


def test_une_date_sans_fuseau_n_arrete_plus_le_passage():
    r = [{'via': 'a', 'status': 'open', 'first_seen': '2026-12-26T00:00:00Z', 'posted': p} for p in ('2026-12-25', 'n importe quoi', '2026-12-25T12:00:00Z')]
    assert veille.delay_stats({}, r) == {'a': {'n': 2, 'median_h': 18.0}}


def _jours(n): return (veille.NOW - dt.timedelta(days=n)).isoformat().replace('+00:00', 'Z')


def _li(seen, **k): return dict({'id': 'x', 'via': 'linkedin', 'status': 'open', 'last_seen': _jours(seen), 'url': 'https://www.linkedin.com/jobs/view/1'}, **k)


def test_linkedin_absente_de_la_recherche_n_est_pas_fermee():
    assert veille.li_en_ligne(_li(9)) and not veille.li_en_ligne(_li(25)) and veille.li_en_ligne(_li(25, link_ok=_jours(2)[:10]))
    assert not veille.li_en_ligne(dict(_li(9), via='indeed'))


def test_linkedin_fermee_a_tort_rouverte_seulement_si_la_page_repond():
    def lance(etat, **k):
        o = _li(12, status='closed', closed_at=_jours(3), **k); av = veille.link_state; veille.link_state = lambda u: etat
        def close(o, r=None): o.update(status='closed', closed_reason=r)
        try: veille.check_links({'x': o, 'y': _li(1, id='y')}, close)
        finally: veille.link_state = av
        return o['status']
    assert lance('ok') == 'open' and lance('dead') == 'closed' and lance('blocked') == 'closed' and lance('ok', closed_reason='pas_stage') == 'closed'


def test_carte_propre():
    f = plus.carte_propre
    assert f('Stage : Stage Venture Capital Fellow - Biotech H/F', 'Stage') == ('Stage Venture Capital Fellow - Biotech H/F', plus.SANS_NOM)
    assert f('Stage : Analyste Financier - Stage H/F', 'X')[0] == 'Analyste Financier - Stage H/F'
    assert f('Stage : Stage - - Analyste Investissements H/F', 'none') == ('Stage - Analyste Investissements H/F', plus.SANS_NOM)
    assert f('Stage Analyste Investissement H/F - €1.000 - €1.500 Par Mois - Sans Expérience', 'Icade') == ('Stage Analyste Investissement H/F', 'Icade')
    assert f('Stage – Analyste Venture - H/F - €1.050 - €2.100 Par Mois', 'BNP')[0] == 'Stage – Analyste Venture - H/F'
    assert f('Analyste M&A H/F - Rennes', 'Baker Tilly') == ('Stage - Analyste M&A H/F - Rennes', 'Baker Tilly')
    assert f('Finance & Hr Intern', 'Global Agency') is None and f('Stage finance', 'Groupe Talents Handicap') is None
    for t in ('Stage : Stage M&A - H/F', 'Analyste M&A H/F'): a = f(t, 'Stage'); assert f(*a) == a, a  # deux passages donnent le même résultat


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


class Efc:
    """Faux site : (pays, recherche) -> pages de titres ; retient les pages demandées."""
    def __init__(self, pages, refus=False): self.pages, self.refus, self.vu = pages, refus, []
    def get(self, url, params=None, **k):
        q = (params['countryCode2'], params['q']); self.vu.append(q + (params['page'],))
        if self.refus: raise RuntimeError('403')
        t = (self.pages.get(q) or [])[params['page'] - 1:params['page']]
        data = [{'title': x, 'detailsPageUrl': '/jobs/' + x.replace(' ', '-'), 'companyName': 'X', 'id': x} for x in (t[0] if t else [])]
        return types.SimpleNamespace(raise_for_status=lambda: None, json=lambda: {'data': data})


def efc(site):
    av, lot = plus.S, plus.EFC_LOT; plus.S, plus.EFC_LOT = site, 2
    try: return plus.s_efc()
    finally: plus.S, plus.EFC_LOT = av, lot


def test_efc_s_arrete_quand_les_stages_sont_finis_et_ne_rend_pas_de_doublon():
    site = Efc({('GB', 'internship'): [['M&A Internship', 'Credit Internship'], ['Risk Internship', 'Fund Accountant'], ['Senior Trader', 'Fund Lawyer'], ['Equity Internship', 'Debt Internship']],
                ('GB', 'summer internship'): [['M&A Internship']]})
    got = sorted(x['title'] for x in efc(site))
    assert got == ['Credit Internship', 'M&A Internship', 'Risk Internship'], got  # page 3 sans stage : la page 4 n'est pas demandée
    assert max(p for c, q, p in site.vu if (c, q) == ('GB', 'internship')) == 3 and ('GB', 'summer internship', 2) not in site.vu
    assert ('FR', 'stagiaire', 1) in site.vu and ('DE', 'praktikum', 1) in site.vu and ('US', 'stagiaire', 1) not in site.vu


def test_efc_refus_general_compte_comme_panne():
    try: efc(Efc({}, refus=True))
    except RuntimeError: return
    raise AssertionError('le refus est passé pour une source vide')


def test_chaque_source_lue_est_connue_du_reste_du_robot():
    noms = {'wttj': 'wttj_search'}
    assert {noms.get(s, s) for s in plus.SOURCES} <= set(AGG) and not set(plus.SOURCES) & set(ARRETEES)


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
