#!/usr/bin/env python3
"""
Dates de début écrites dans des offres réelles mais pas reconnues (relevé du 07/12/2026 sur les stages ouverts sans date) :
dates à l'américaine (« Starting: January 15, 2027 »), dates à points (« ab dem 01.03.2027 », « à partir du 15.02.2027 »),
jour allemand (« Ab 1. April 2027 »), trimestre après un mot de début (« start date: Q1 2027 »), quelques mots de début manquants.
Les contre-exemples viennent des mêmes offres : fin d'études, date limite, fin de publication ne sont jamais un début.

Lancer : python3 scripts/test_dates_debut.py  (ou python3 -m pytest scripts/test_dates_debut.py). Aucun accès réseau.
"""
import datetime as dt
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import commun

JOUR = dt.datetime(2026, 12, 7, tzinfo=dt.timezone.utc)


def debut(texte, titre='Stage'):
    ancien = commun.NOW
    commun.NOW = JOUR
    try: return commun.start_with_title(titre, texte)
    finally: commun.NOW = ancien


# ------------------------------------------------------------ dates à l'américaine : mois, jour, année
def test_starting_mois_jour_annee():
    assert debut('Posted: September 16, 2026 Closing: November 15, 2026 Starting: January 15, 2027 Relevant industry profiles') == '2027-01'


def test_start_date_mois_jour_annee():
    assert debut('Start date: March 1, 2027') == '2027-03'


def test_starting_mois_jour_ordinal_annee():
    assert debut('Starting June 1st, 2027 for 6 months') == '2027-06'


def test_mois_et_jour_sans_annee_apres_un_mot_de_debut():
    assert debut('pragmatism and proactivity Starting date January 1st with a duration of 5 – 9 months') == '2027-01'


# ------------------------------------------------------------ dates à points (Suisse, Allemagne, Luxembourg, Belgique)
def test_date_de_debut_a_points():
    assert debut('Date de début : 01.03.2027') == '2027-03'


def test_a_partir_du_date_a_points():
    assert debut('Stage à pourvoir à partir du 15.02.2027 pour 6 mois') == '2027-02'


def test_allemand_ab_dem_date_a_points():
    assert debut('Zeitliche und örtliche Verfügbarkeit. Du kannst uns ab dem 01.03.2027 für 3 Monate unterstützen und bist') == '2027-03'


def test_allemand_jour_point_mois():
    assert debut('Standort Stuttgart in 2027 . Einstiegstermin / Dauer Ab 1. April 2027 für drei Monate Das erwartet dich') == '2027-04'


def test_allemand_beginn_jour_point_mois():
    assert debut('Beginn: 1. April 2027') == '2027-04'


# ------------------------------------------------------------ trimestre après un mot de début
def test_start_date_within_trimestre():
    assert debut('Minimum commitment of 4–6 months, with a flexible start date within Q1 2027 Back to search results') == '2027-01'


def test_preferred_start_date_trimestre():
    assert debut('Contexte et environnement Preferred start date: Q1 2027 Passionate about quantitative') == '2027-01'


def test_trimestre_passe_ou_trimestre_a_venir():
    assert debut('CV must be in PDF format Available to start in Q4 2026 or Q1 2027, for 4-6 months Application Deadline') == '2027-01'


# ------------------------------------------------------------ mots de début manquants
def test_periode_souhaitee():
    assert debut('Informations complémentaires sur le poste Période souhaitée : mars 2027 Durée du stage : 6 mois Lieu : Bois') == '2027-03'


def test_espagnol_desde():
    assert debut('Disponibilidad Fulltime para hacer la práctica desde Enero 2027. Modalidad híbrida.') == '2027-01'


def test_a_pourvoir_avec_faute_de_frappe():
    assert debut("Stage de fin d'études à pouvoir en septembre 2027 (6 mois) ou janvier 2028 (de 3 à 6 mois) . Être auditeur") == '2027-09'


# ------------------------------------------------------------ ce qui n'est pas un début (mêmes offres réelles)
def test_fin_d_etudes_entre_deux_dates():
    assert debut('master’s program and graduating between September 2027 and July 2028 with relevant') is None


def test_fin_d_etudes_americaine():
    assert debut('bachelor’s degree program with a target graduation date of May 15, 2028 Preferred Majors') is None


def test_fin_de_publication_a_points():
    assert debut("Cette offre vous intéresse ? Offre en ligne jusqu'au 02.01.2027. Merci d'adresser votre candidature") is None


def test_date_de_fin():
    assert debut('publiée il y a 7 jours time left to apply Date de fin : 13 janvier 2027 (Il reste plus de 30 jours') is None


def test_cloture_des_candidatures():
    assert debut('Applications for this opportunity will close on 31 January 2027; as we will recruit') is None


def test_date_limite_americaine():
    assert debut('Application deadline: March 1, 2027') is None


def test_closing_americaine_seule():
    assert debut('Posted: September 16, 2026 Closing: November 15, 2027 Relevant industry profiles') is None


def test_trimestre_de_candidature():
    assert debut('Applications close in Q1 2027') is None


def test_annee_puis_phrase_suivante_sur_les_candidatures():
    assert debut('démarrage en 2027. Candidatures avant janvier 2028') is None


def test_phrase_suivante_sans_rapport_apres_un_point():
    assert debut('Start. 12.03.2027 is the deadline for applications') is None


def test_debut_de_publication_n_est_pas_un_debut_de_stage():
    """« Posting Start Date » : date de mise en ligne de l'annonce (constaté au contrôle sur toutes les offres ouvertes, 07/12/2026)."""
    assert debut('Royaume-Uni Worker Type: Regular Posting Start Date: September 15, 2026 Job Description: Finance is at',
                 titre='Finance - Shell Graduate Programme 2027 - United Kingdom') is None


def test_jour_ordinal_suivi_d_un_point_puis_d_une_annee_passee():
    assert debut('a student/trainee for a 6-month period (minimum), starting November 1st. 2026. The job offers the possibility',
                 titre='Intern Risk Management - 6-month Internship') is None


def test_jour_ordinal_suivi_d_un_point_puis_d_une_annee_a_venir():
    assert debut('for a 6-month period (minimum), starting March 1st. 2027. The job offers') == '2027-03'


def test_debut_de_l_embauche_apres_le_stage_n_est_pas_le_debut_du_stage():
    """« able to intern in June 2027, and start full time in July 2028 » : le stage est en juin 2027 (contrôle du 07/12/2026)."""
    assert debut('You should be a penultimate year student, able to intern in June 2027, and start full time in July 2028. You should have',
                 titre='Audit Internship Programme 2027') == '2027-06'


def test_start_full_time_reste_un_debut_quand_aucun_stage_n_est_date_avant():
    """Contrôle regles #8 : écarter tout « start full time » faisait perdre 9 débuts justes. Seul le cas « intern in …, and start full time in … » est écarté."""
    assert debut('Fluent in Spanish and English. * Availability to start full-time in January 2027. Preferred * Knowledge of French.',
                 titre='Off-Cycle M&A Global Banking') == '2027-01'
    assert debut('graduating in 2027 and be available to start full time work from September 2027 Desire to work and succeed',
                 titre='Corporate Graduate - ETF Capital Markets') == '2027-09'


# ------------------------------------------------------------ ce qui marchait déjà
def test_jour_mois_annee_inchange():
    assert debut('Start date: 1 March 2027') == '2027-03'
    assert debut('Début : 4 janvier 2027') == '2027-01'
    assert debut('Start date: 01/03/2027') == '2027-03'
    assert debut("Stage de fin d'études à pourvoir en septembre 2027 (6 mois)") == '2027-09'
    assert debut('Incorporación: julio 2027. Duración 6 meses') == '2027-07'


if __name__ == '__main__':
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith('test_') and callable(f)]
    rates = 0
    for n, f in tests:
        try: f(); print('ok   ', n)
        except Exception as e: rates += 1; print('ÉCHEC', n, '->', type(e).__name__, e)
    print(f'{len(tests) - rates} réussis, {rates} échoués')
    sys.exit(1 if rates else 0)
