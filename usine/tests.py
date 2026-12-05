from datetime import date, timedelta

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase

from .models import (
    Atelier,
    Equipe,
    Incident,
    LigneFabrication,
    LotProduction,
    Machine,
    Maintenance,
    Operateur,
    Piece,
    Produit,
    TypeIncident,
)


class FusionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.equipe = Equipe.objects.create(num_equipe=1, libelle='Equipe A')
        cls.chef = Operateur.objects.create(
            matricule=100, nom='Kone', prenom='Awa', date_entree=date(2024, 1, 15),
            identifiant='akone', mot_de_passe='x', role='Chef', equipe=cls.equipe,
        )
        cls.equipe.responsable = cls.chef
        cls.equipe.save()
        cls.atelier = Atelier.objects.create(num_atelier=1, libelle='Montage', responsable=cls.chef)
        cls.ligne = LigneFabrication.objects.create(nb_operateurs_necessaires=3, atelier=cls.atelier)
        cls.machine = Machine.objects.create(num_machine=1, designation='Presse', ligne=cls.ligne)
        cls.produit = Produit.objects.create(reference=10, designation='Boulon', prix_vente_unitaire='2.50')
        cls.lot = LotProduction.objects.create(
            date_production=date(2026, 11, 1), quantite=500, produit=cls.produit, ligne=cls.ligne,
        )
        cls.piece = Piece.objects.create(ref_piece='P1', libelle='Joint', prix_unitaire_ht='5.00', qte_stock=20)

    def connecter(self, role):
        """Connecte un utilisateur du groupe `role` (même mécanisme que la page d'inscription)."""
        user = User.objects.create_user(username=f'u_{role}', password='motdepasse123')
        user.groups.add(Group.objects.get_or_create(name=role)[0])
        self.client.force_login(user)

    # ---- les deux parties s'ouvrent ensemble ----
    def test_toutes_les_pages_s_ouvrent(self):
        admin = User.objects.create_superuser('admin', password='motdepasse123')
        self.client.force_login(admin)
        for url in ['/', '/stocks/', '/maintenance/', '/responsable/', '/ateliers/', '/personnel/', '/production/']:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_pages_production_affichent_les_donnees(self):
        self.client.force_login(User.objects.create_superuser('admin', password='motdepasse123'))
        self.assertContains(self.client.get('/production/'), 'Boulon')
        self.assertContains(self.client.get('/personnel/'), 'Kone')
        self.assertContains(self.client.get('/ateliers/'), 'Montage')

    # ---- jonction : Incident -> LotProduction ----
    def test_responsable_cree_lot_et_incident(self):
        self.connecter('Responsable')
        reponse = self.client.post('/responsable/', {
            'action': 'lot_production', 'num_ligne': self.ligne.num_ligne,
            'ref_produit': self.produit.reference, 'quantite': 50,
        })
        self.assertEqual(reponse.status_code, 302)
        self.assertEqual(LotProduction.objects.count(), 2)

        self.client.post('/responsable/', {
            'action': 'incident', 'id_lot': self.lot.id_lot,
            'raison_incident': 'Panne moteur', 'temps_arret_minutes': 30,
        })
        incident = Incident.objects.get()
        self.assertEqual(incident.lot, self.lot)
        self.assertEqual(incident.temps_arret, timedelta(minutes=30))
        self.assertEqual(self.lot.incidents.count(), 1)

    def test_incident_sur_lot_inconnu_refuse(self):
        self.connecter('Responsable')
        self.client.post('/responsable/', {
            'action': 'incident', 'id_lot': 999, 'raison_incident': 'Panne', 'temps_arret_minutes': 5,
        })
        self.assertEqual(Incident.objects.count(), 0)
        self.assertIn('introuvable', self.client.session['erreur_resp'])

    # ---- jonction : Maintenance -> Machine ----
    def test_maintenance_consomme_une_piece(self):
        self.connecter('Maintenance')
        self.client.post('/maintenance/', {
            'action': 'maintenance', 'id_machine': 1, 'duree_minutes': 45,
            'ref_piece': 'P1', 'quantite_consommee': 5,
        })
        maintenance = Maintenance.objects.get()
        self.assertEqual(maintenance.machine, self.machine)
        self.piece.refresh_from_db()
        self.assertEqual(self.piece.qte_stock, 15)

    def test_maintenance_sur_machine_inconnue_refusee(self):
        self.connecter('Maintenance')
        self.client.post('/maintenance/', {'action': 'maintenance', 'id_machine': 42, 'duree_minutes': 10})
        self.assertEqual(Maintenance.objects.count(), 0)

    # ---- modèles ----
    def test_mot_de_passe_hache(self):
        self.chef.definir_mot_de_passe('motdepasse123')
        self.assertNotEqual(self.chef.mot_de_passe, 'motdepasse123')
        self.assertTrue(self.chef.verifier_mot_de_passe('motdepasse123'))
        self.assertFalse(self.chef.verifier_mot_de_passe('autre'))

    def test_contraintes_check(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                LigneFabrication.objects.create(nb_operateurs_necessaires=0, atelier=self.atelier)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Produit.objects.create(reference=11, designation='Ecrou', prix_vente_unitaire='1', quantite_stock=-5)

    def test_donnees_demo_relancable(self):
        call_command('donnees_demo', verbosity=0)
        call_command('donnees_demo', verbosity=0)
        self.assertEqual(TypeIncident.objects.filter(code_type='PANNE').count(), 1)
        self.assertEqual(Incident.objects.filter(num_incident='INC-DEMO-1').count(), 1)
