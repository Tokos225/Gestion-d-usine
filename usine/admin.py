from django.contrib import admin
from django.contrib.auth.hashers import identify_hasher, make_password

from .models import (
    AchatPiece,
    Atelier,
    ConsommerPiece,
    Equipe,
    Fournisseur,
    Incident,
    LigneFabrication,
    LotProduction,
    Machine,
    Maintenance,
    Nomenclature,
    Operateur,
    Piece,
    Produit,
    TypeIncident,
)


# ---------- Partie production / personnel / ateliers ----------
@admin.register(Equipe)
class EquipeAdmin(admin.ModelAdmin):
    list_display = ('num_equipe', 'libelle', 'responsable')


@admin.register(Operateur)
class OperateurAdmin(admin.ModelAdmin):
    list_display = ('matricule', 'nom', 'prenom', 'role', 'equipe', 'date_entree')
    list_filter = ('equipe', 'role')
    search_fields = ('nom', 'prenom', 'identifiant')

    def save_model(self, request, obj, form, change):
        # Si le mot de passe saisi n'est pas déjà haché, on le hache avant l'enregistrement.
        try:
            identify_hasher(obj.mot_de_passe)
        except ValueError:
            obj.mot_de_passe = make_password(obj.mot_de_passe)
        super().save_model(request, obj, form, change)


@admin.register(Atelier)
class AtelierAdmin(admin.ModelAdmin):
    list_display = ('num_atelier', 'libelle', 'responsable')


@admin.register(LigneFabrication)
class LigneFabricationAdmin(admin.ModelAdmin):
    list_display = ('num_ligne', 'atelier', 'nb_operateurs_necessaires')
    list_filter = ('atelier',)


@admin.register(Machine)
class MachineAdmin(admin.ModelAdmin):
    list_display = ('num_machine', 'designation', 'ligne')
    list_filter = ('ligne',)


@admin.register(Produit)
class ProduitAdmin(admin.ModelAdmin):
    list_display = ('reference', 'designation', 'prix_vente_unitaire', 'quantite_stock')
    search_fields = ('designation',)


@admin.register(LotProduction)
class LotProductionAdmin(admin.ModelAdmin):
    list_display = ('id_lot', 'date_production', 'produit', 'ligne', 'quantite')
    list_filter = ('ligne', 'produit')
    date_hierarchy = 'date_production'
    filter_horizontal = ('operateurs',)


# ---------- Partie stocks / maintenance / incidents ----------
@admin.register(Fournisseur)
class FournisseurAdmin(admin.ModelAdmin):
    list_display = ('code_fournisseur', 'raison_sociale', 'telephone')


@admin.register(Piece)
class PieceAdmin(admin.ModelAdmin):
    list_display = ('ref_piece', 'libelle', 'prix_unitaire_ht', 'qte_stock')
    search_fields = ('ref_piece', 'libelle')


@admin.register(AchatPiece)
class AchatPieceAdmin(admin.ModelAdmin):
    list_display = ('id_achat', 'ref_piece', 'code_fournisseur', 'quantite_achetee', 'date_achat')


admin.site.register(Nomenclature)


@admin.register(TypeIncident)
class TypeIncidentAdmin(admin.ModelAdmin):
    list_display = ('code_type', 'libelle')


@admin.register(Incident)
class IncidentAdmin(admin.ModelAdmin):
    list_display = ('num_incident', 'code_type', 'lot', 'temps_arret')
    list_filter = ('code_type',)


@admin.register(Maintenance)
class MaintenanceAdmin(admin.ModelAdmin):
    list_display = ('id_maintenance', 'machine', 'date_heure_debut', 'duree')


admin.site.register(ConsommerPiece)
