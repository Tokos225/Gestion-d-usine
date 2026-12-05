"""
Modèles du projet commun « Gestion d'usine ».

Deux parties dans la même base :

  Partie stocks / maintenance / incidents      Partie production / personnel / ateliers
  -----------------------------------------    ------------------------------------------
  Fournisseur, Piece, AchatPiece, Nomenclature  Equipe, Operateur, Atelier, LigneFabrication,
  TypeIncident, Incident, Maintenance,          Machine, Produit, LotProduction
  ConsommerPiece

Les deux parties se rejoignent à deux endroits :
  - Incident.lot        -> LotProduction  (avant : simple entier id_lot)
  - Maintenance.machine -> Machine        (avant : simple entier id_machine)

Tous les modèles sont gérés par Django (pas de managed = False) : `migrate` crée
toutes les tables, il n'y a plus de script SQL à lancer à la main.
"""

from django.contrib.auth.hashers import check_password, make_password
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q


# ==========================================================
# PARTIE PRODUCTION / PERSONNEL / ATELIERS
# ==========================================================
class Equipe(models.Model):
    num_equipe = models.IntegerField(primary_key=True)
    libelle = models.CharField(max_length=30)
    # Equipe et Operateur se référencent l'un l'autre : le responsable est donc
    # facultatif ici (on crée l'équipe, puis ses opérateurs, puis on désigne le responsable).
    responsable = models.ForeignKey(
        'Operateur',
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='equipes_dirigees',
    )

    class Meta:
        db_table = 'equipe'
        ordering = ['num_equipe']

    def __str__(self):
        return f'{self.num_equipe} - {self.libelle}'


class Operateur(models.Model):
    matricule = models.IntegerField(primary_key=True)
    nom = models.CharField(max_length=30)
    prenom = models.CharField(max_length=30, blank=True)
    date_entree = models.DateField()
    identifiant = models.CharField(max_length=50, unique=True)
    # Mot de passe HACHÉ (jamais en clair), d'où max_length=128.
    # La connexion à l'application passe par les comptes Django (page /connexion/).
    mot_de_passe = models.CharField(max_length=128)
    role = models.CharField(max_length=50)
    equipe = models.ForeignKey(
        Equipe,
        on_delete=models.PROTECT,
        related_name='membres',
    )

    class Meta:
        db_table = 'operateur'
        ordering = ['matricule']

    def __str__(self):
        return f'{self.matricule} - {self.nom} {self.prenom}'.strip()

    def definir_mot_de_passe(self, mot_de_passe_clair):
        """Enregistre le mot de passe sous forme hachée (appeler save() ensuite)."""
        self.mot_de_passe = make_password(mot_de_passe_clair)

    def verifier_mot_de_passe(self, mot_de_passe_clair):
        return check_password(mot_de_passe_clair, self.mot_de_passe)


class Atelier(models.Model):
    num_atelier = models.IntegerField(primary_key=True)
    libelle = models.CharField(max_length=30)
    responsable = models.ForeignKey(
        Operateur,
        on_delete=models.PROTECT,
        related_name='ateliers_diriges',
    )

    class Meta:
        db_table = 'atelier'
        ordering = ['num_atelier']

    def __str__(self):
        return f'{self.num_atelier} - {self.libelle}'


class LigneFabrication(models.Model):
    num_ligne = models.AutoField(primary_key=True)
    nb_operateurs_necessaires = models.IntegerField(validators=[MinValueValidator(1)])
    atelier = models.ForeignKey(
        Atelier,
        on_delete=models.PROTECT,
        related_name='lignes',
    )

    class Meta:
        db_table = 'ligne_fabrication'
        ordering = ['num_ligne']
        verbose_name = 'ligne de fabrication'
        verbose_name_plural = 'lignes de fabrication'
        constraints = [
            models.CheckConstraint(
                condition=Q(nb_operateurs_necessaires__gt=0),
                name='ligne_nb_operateurs_positif',
            ),
        ]

    def __str__(self):
        return f'Ligne {self.num_ligne} ({self.atelier})'


class Machine(models.Model):
    num_machine = models.IntegerField(primary_key=True)
    designation = models.CharField(max_length=30)
    ligne = models.ForeignKey(
        LigneFabrication,
        on_delete=models.PROTECT,
        related_name='machines',
    )

    class Meta:
        db_table = 'machine'
        ordering = ['num_machine']

    def __str__(self):
        return f'{self.num_machine} - {self.designation}'


class Produit(models.Model):
    reference = models.IntegerField(primary_key=True)
    designation = models.CharField(max_length=50)
    prix_vente_unitaire = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(0)],
    )
    quantite_stock = models.IntegerField(default=0, validators=[MinValueValidator(0)])

    class Meta:
        db_table = 'produit'
        ordering = ['reference']
        constraints = [
            models.CheckConstraint(
                condition=Q(prix_vente_unitaire__gte=0),
                name='produit_prix_positif',
            ),
            models.CheckConstraint(
                condition=Q(quantite_stock__gte=0),
                name='produit_stock_positif',
            ),
        ]

    def __str__(self):
        return f'{self.reference} - {self.designation}'


class LotProduction(models.Model):
    id_lot = models.AutoField(primary_key=True)
    date_production = models.DateField()
    quantite = models.IntegerField(validators=[MinValueValidator(1)])
    produit = models.ForeignKey(
        Produit,
        on_delete=models.PROTECT,
        related_name='lots',
    )
    ligne = models.ForeignKey(
        LigneFabrication,
        on_delete=models.PROTECT,
        related_name='lots',
    )
    # Table OEUVRER du SQL : les opérateurs qui ont travaillé sur le lot.
    operateurs = models.ManyToManyField(
        Operateur,
        blank=True,
        related_name='lots',
        db_table='oeuvrer',
    )

    class Meta:
        db_table = 'lot_production'
        ordering = ['-date_production', '-id_lot']
        verbose_name = 'lot de production'
        verbose_name_plural = 'lots de production'
        constraints = [
            models.CheckConstraint(
                condition=Q(quantite__gt=0),
                name='lot_quantite_positive',
            ),
        ]

    def __str__(self):
        return f'Lot {self.id_lot} - {self.produit} ({self.date_production})'


# ==========================================================
# PARTIE STOCKS / MAINTENANCE / INCIDENTS
# ==========================================================
class Fournisseur(models.Model):
    code_fournisseur = models.CharField(max_length=20, primary_key=True)
    raison_sociale = models.CharField(max_length=120)
    adresse = models.TextField(blank=True, null=True)
    telephone = models.CharField(max_length=30, blank=True, null=True)

    class Meta:
        db_table = 'fournisseur'

    def __str__(self):
        return f"{self.code_fournisseur} - {self.raison_sociale}"


class Piece(models.Model):
    ref_piece = models.CharField(max_length=30, primary_key=True)
    libelle = models.CharField(max_length=120)
    prix_unitaire_ht = models.DecimalField(max_digits=12, decimal_places=2)
    qte_stock = models.IntegerField()

    class Meta:
        db_table = 'piece'

    def __str__(self):
        return f"{self.ref_piece} - {self.libelle} (Stock: {self.qte_stock})"


class AchatPiece(models.Model):
    id_achat = models.AutoField(primary_key=True)
    ref_piece = models.ForeignKey(Piece, models.DO_NOTHING, db_column='ref_piece')
    code_fournisseur = models.ForeignKey(Fournisseur, models.DO_NOTHING, db_column='code_fournisseur')
    prix_achat = models.DecimalField(max_digits=12, decimal_places=2)
    date_achat = models.DateField()
    quantite_achetee = models.IntegerField()

    class Meta:
        db_table = 'achat_piece'


class Nomenclature(models.Model):
    ref_piece_composee = models.ForeignKey(
        Piece, models.DO_NOTHING, db_column='ref_piece_composee', related_name='composantes'
    )
    ref_piece_composante = models.ForeignKey(
        Piece, models.DO_NOTHING, db_column='ref_piece_composante', related_name='composees'
    )
    quantite_exemplaires = models.IntegerField()

    class Meta:
        db_table = 'nomenclature'
        unique_together = (('ref_piece_composee', 'ref_piece_composante'),)


class TypeIncident(models.Model):
    # Table commune aux deux parties (TYPE_INCIDENT du SQL = type_incident du voisin).
    code_type = models.CharField(max_length=30, primary_key=True)
    libelle = models.CharField(max_length=120)

    class Meta:
        db_table = 'type_incident'

    def __str__(self):
        return f"{self.code_type} - {self.libelle}"


class Incident(models.Model):
    # Table commune aux deux parties. Identifiant texte et durée en timedelta
    # (format utilisé par les pages du voisin), lot relié à LotProduction.
    num_incident = models.CharField(max_length=30, primary_key=True)
    temps_arret = models.DurationField()
    lot = models.ForeignKey(
        LotProduction,
        on_delete=models.PROTECT,
        db_column='id_lot',
        related_name='incidents',
    )
    code_type = models.ForeignKey(TypeIncident, models.DO_NOTHING, db_column='code_type')

    class Meta:
        db_table = 'incident'

    def __str__(self):
        return f'Incident {self.num_incident}'


class Maintenance(models.Model):
    id_maintenance = models.AutoField(primary_key=True)
    date_heure_debut = models.DateTimeField()
    duree = models.DurationField()
    machine = models.ForeignKey(
        Machine,
        on_delete=models.PROTECT,
        db_column='id_machine',
        related_name='maintenances',
    )

    class Meta:
        db_table = 'maintenance'

    def __str__(self):
        return f'Maintenance {self.id_maintenance} (machine {self.machine_id})'


class ConsommerPiece(models.Model):
    id_maintenance = models.ForeignKey(Maintenance, models.DO_NOTHING, db_column='id_maintenance')
    ref_piece = models.ForeignKey(Piece, models.DO_NOTHING, db_column='ref_piece')
    quantite_consommee = models.IntegerField()

    class Meta:
        db_table = 'consommer_piece'
        unique_together = (('id_maintenance', 'ref_piece'),)
