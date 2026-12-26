#!/usr/bin/env python3
"""
Essai en lecture seule des sources, depuis un serveur GitHub (workflow diag, mode « sources »). N'écrit aucune donnée.
Pour chaque recette dédiée (data/dedies.json, plus les candidates ci-dessous) : la source répond-elle, combien d'offres,
combien de stages gardés, la fiche d'un stage se lit-elle ? Puis le balayage complet de Welcome to the Jungle et un lot LinkedIn à blanc.
Le journal (dépôt public) ne contient que des comptes : aucune adresse, aucun titre, aucun texte d'offre.
"""
import os, sys, threading, time
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import commun
from commun import load, FETCHERS, keep_offer, detail_text, stage_in_text, bad_page, months_of
from sources import merge_dedies

MAX_S = float(os.environ.get('ESSAI_MAX_S', '150'))  # temps maximum d'une source

CANDIDATES = {}  # {identifiant de structure: [méthodes]} : recettes à essayer avant de les ranger dans data/dedies.json


def recipes():
    only = [x for x in os.environ.get('ESSAI_IDS', '').split(',') if x]
    ded = load('dedies.json') or {}
    out = {}
    for cid, v in list(CANDIDATES.items()) + [(k, (v.get('methods') if isinstance(v, dict) else v)) for k, v in ded.items() if k not in CANDIDATES]:
        if only and cid not in only: continue
        out[cid] = [m for m in v or [] if isinstance(m, dict) and m.get('m') == 'ats' and m.get('k') in FETCHERS]
    return out


def verif_audit():
    """Mode « verif » : relit la fiche des offres ouvertes affichées sur la seule foi d'un filtre « stage » (agrégateur, Workday), intitulé sans
    mot de stage, et dit pour chacune si sa fiche parle d'un stage. Journal : identifiant interne de l'offre, source et verdict, rien d'autre."""
    from concurrent.futures import ThreadPoolExecutor
    import veille
    budget = float(os.environ.get('VERIF_BUDGET_S', '420'))
    offers = [o for o in (load('offers.json') or {}).get('offers') or []
              if o.get('status') == 'open' and o.get('via') in commun.VERIF_VIA and not (o.get('cand') or o.get('trust') or commun.is_intern(o.get('title') or ''))]
    t0, res = time.time(), Counter()

    def one(o):
        k = veille.reread_url(o) or veille.reread_key(o, None)
        if not k or veille.server_blocked(o, k): return o, 'b'
        if time.time() - t0 > budget: return o, 't'
        for attempt in range(2):
            try:
                txt = detail_text(k[0], k[1])[0] or ''
                if len(txt) < 300: return o, 'x'
                return o, ('s' if stage_in_text(txt) else 'n')
            except Exception:
                time.sleep(3 + 4 * attempt)
        return o, 'x'
    print(f'verif : {len(offers)} offres ouvertes sans mot de stage dans l\'intitulé, gardées sur la foi d\'un filtre', flush=True)
    with ThreadPoolExecutor(int(os.environ.get('VERIF_WORKERS', '4'))) as ex:
        for o, v in ex.map(one, offers):
            res[(o.get('via'), v)] += 1
            if v in 'sn': print(f"verif : {o['id']} | {o.get('via')} | {'stage' if v == 's' else 'pas un stage'}", flush=True)
    for via in sorted({k[0] for k in res}):
        print(f"verif : bilan {via} | stage {res[(via, 's')]} | pas un stage {res[(via, 'n')]} | fiche illisible {res[(via, 'x')]} | "
              f"site qui bloque le serveur {res[(via, 'b')]} | pas lues (budget) {res[(via, 't')]}", flush=True)


def main():
    if os.environ.get('MODE') == 'verif':
        return verif_audit()
    structs = load('structures.json') or []
    byid = {c['id']: c for c in structs}
    urls = set()
    for o in (load('offers.json') or {}).get('offers') or []:
        if o.get('status') == 'open': urls.add(o.get('url')); urls.add(o.get('url_agg'))
    print('essai : structure | plateforme | secondes | offres lues | stages gardés | à vérifier (intitulé sans « stage ») | déjà connues | fiches lues / essayées | fiches « stage » | avec durée | erreur', flush=True)
    for cid, meths in recipes().items():
        c = byid.get(cid) or {'id': cid, 'name': cid}
        for m in meths:
            v = tuple(m['v']) if isinstance(m['v'], list) else m['v']
            t0, err, raw = time.time(), '', []
            box = {}

            def work():
                try: box['raw'] = FETCHERS[m['k']](c, v)
                except Exception as e: box['err'] = type(e).__name__ + ' ' + str(e)[:60].replace('http', 'h..p')
            th = threading.Thread(target=work, daemon=True); th.start(); th.join(MAX_S)
            if th.is_alive(): err = f'plus de {MAX_S:.0f} s : abandonné'
            raw, err = box.get('raw') or [], err or box.get('err', '')
            for x in raw: x['src'] = m['k']
            commun.CAND_PENDING.clear()
            kept = [x for x in raw if keep_offer(x)]
            pending = len(commun.CAND_PENDING)
            known = sum(1 for x in kept if x.get('url') in urls)
            ok = stg = dur = tried = 0
            for x in kept[:4]:
                if x.get('desc') and len(x['desc']) > 400:
                    tried += 1; ok += 1; stg += bool(stage_in_text(x['desc'])); dur += bool(months_of(x['desc'])); continue
                d = x.get('detail') or ('page', x['url'])
                tried += 1
                try:
                    txt = detail_text(d[0], d[1])[0] or ''
                    if bad_page(txt): continue
                    ok += 1; stg += bool(stage_in_text(txt)); dur += bool(months_of(txt))
                except Exception:
                    pass
            print(f"essai : {cid} | {m['k']} | {time.time() - t0:.0f} | {len(raw)} | {len(kept)} | {pending} | {known} | {ok}/{tried} | {stg} | {dur} | {err}", flush=True)
    commun.CAND_PENDING.clear()

    if os.environ.get('ESSAI_AGR', '1') == '1':
        import agregateurs, plus, veille
        for site, q in (('indeed', 'stage M&A'), ('linkedin', 'stage M&A'), ('google', 'stage M&A')):
            _, got, e = agregateurs.one(('js', site, 'france', 'Paris', q))
            print(f'essai : agrégateur {site} | {len(got)} annonces | {(e or "").replace("http", "h..p")}', flush=True)
        for name in ('efc', 'jobijoba', 'meteojob'):
            t0 = time.time()
            try: got, e = plus.SOURCES[name](), ''
            except Exception as x: got, e = [], str(x)[:120].replace('http', 'h..p')
            res, pseudo = agregateurs.attach([dict(x) for x in got], structs, load('recettes.json') or {})
            b2 = dict(byid); b2.update({p['id']: p for p in pseudo})
            kept = [x for rid, (raw, _) in res.items() if b2.get(rid) for x in veille.filter_raw(b2[rid], rid, raw)]
            ok = dur = 0
            for x in kept[:5]:
                try: txt = detail_text('page', x['url'])[0] or ''; ok += len(txt) > 300; dur += bool(months_of(txt))
                except Exception: pass
            print(f'essai : source {name} | {time.time() - t0:.0f} s | {len(got)} stages lus | {len(kept)} gardés (finance), {sum(1 for x in kept if x["url"] not in urls)} pas encore connus | {len(res)} sociétés, {len(pseudo)} hors liste | fiches lues {ok}/{min(5, len(kept))}, avec durée {dur} | {e}', flush=True)

    if os.environ.get('ESSAI_WTTJ', '1') == '1':
        import plus, veille
        from agregateurs import attach
        t0 = time.time()
        try:
            rows = [x for x in plus.s_wttj() if x['title'] and x['company'] and x['url']]
            n_rows = len(rows)
            recettes = merge_dedies(load('recettes.json') or {}, load('dedies.json'))
            results, pseudo = attach(rows, structs, recettes)
            byid2 = dict(byid); byid2.update({p['id']: p for p in pseudo})
            kept = new = hl = 0
            fams = Counter()
            for rid, (raw, info) in results.items():
                c = byid2.get(rid)
                if c is None: continue
                k = veille.filter_raw(c, rid, raw)
                kept += len(k); new += sum(1 for x in k if x['url'] not in urls)
                if rid.startswith('h_'): hl += len(k)
                else: fams[c.get('fam') or '?'] += len(k)
            print(f'essai : wttj balayage | {time.time() - t0:.0f} s | {n_rows} annonces retenues | {len(results)} structures ou sociétés | {kept} stages gardés | {new} pas encore connus | {hl} hors liste', flush=True)
            print('essai : wttj par famille | ' + ', '.join(f'{k} {v}' for k, v in fams.most_common(12)), flush=True)
        except Exception as e:
            print('essai : wttj en échec |', type(e).__name__, str(e)[:100].replace('http', 'h..p'), flush=True)

    if os.environ.get('ESSAI_LINKEDIN', '1') == '1':
        os.environ['LI_DRY'] = '1'
        try:
            import linkedin
            linkedin.main()
        except Exception as e:
            print('essai : linkedin en échec |', type(e).__name__, str(e)[:100], flush=True)


if __name__ == '__main__':
    main()
    sys.stdout.flush()
    os._exit(0)
