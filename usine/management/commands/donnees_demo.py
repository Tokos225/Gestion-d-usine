from datetime import date, timedelta

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand

from usine.models import (
    Atelier,
    Equipe,
    Fournisseur,
    Incident,
    LigneFabrication,
    LotProduction,
    Machine,
    Operateur,
    Piece,
    Produit,
    TypeIncident,
)


class Command(BaseCommand):
    help = "Crée un petit jeu de données de démonstration (on peut la relancer sans créer de doublons)."

    def handle(self, *args, **options):
        # Partie production / personnel / ateliers
        equipe, _ = Equipe.objects.get_or_create(num_equipe=1, defaults={'libelle': 'Equipe A'})
        chef, _ = Operateur.objects.get_or_create(
            matricule=100,
            defaults={
                'nom': 'Kone', 'prenom': 'Awa', 'date_entree': date(2024, 1, 15),
                'identifiant': 'akone', 'mot_de_passe': make_password('demo12345'),
                'role': "Chef d'équipe", 'equipe': equipe,
            },
        )
        Operateur.objects.get_or_create(
            matricule=101,
            defaults={
                'nom': 'Traore', 'prenom': 'Issa', 'date_entree': date(2025, 3, 1),
                'identifiant': 'itraore', 'mot_de_passe': make_password('demo12345'),
                'role': 'Opérateur', 'equipe': equipe,
            },
        )
        if equipe.responsable_id is None:
            equipe.responsable = chef
            equipe.save()

        atelier, _ = Atelier.objects.get_or_create(
            num_atelier=1, defaults={'libelle': 'Montage', 'responsable': chef}
        )
        # Les identifiants automatiques (AutoField) ne sont jamais imposés à la main.
        ligne = LigneFabrication.objects.first() or LigneFabrication.objects.create(
            nb_operateurs_necessaires=2, atelier=atelier
        )
        Machine.objects.get_or_create(num_machine=1, defaults={'designation': 'Presse', 'ligne': ligne})
        produit, _ = Produit.objects.get_or_create(
            reference=100,
            defaults={'designation': 'Boulon M8', 'prix_vente_unitaire': '2.50', 'quantite_stock': 500},
        )
        lot = LotProduction.objects.first() or LotProduction.objects.create(
            date_production=date.today(), quantite=500, produit=produit, ligne=ligne
        )
        lot.operateurs.add(chef)

        # Partie stocks / maintenance / incidents
        Fournisseur.objects.get_or_create(
            code_fournisseur='F01', defaults={'raison_sociale': 'Fournisseur Demo', 'adresse': '', 'telephone': ''}
        )
        Piece.objects.get_or_create(
            ref_piece='P01', defaults={'libelle': 'Joint', 'prix_unitaire_ht': '5.00', 'qte_stock': 20}
        )
        type_panne, _ = TypeIncident.objects.get_or_create(
            code_type='PANNE', defaults={'libelle': 'Panne machine'}
        )
        Incident.objects.get_or_create(
            num_incident='INC-DEMO-1',
            defaults={'temps_arret': timedelta(minutes=30), 'lot': lot, 'code_type': type_panne},
        )

        self.stdout.write(self.style.SUCCESS('Données de démonstration prêtes.'))
