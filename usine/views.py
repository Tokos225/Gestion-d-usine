from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps
import uuid

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group, User
from django.db import IntegrityError, connection
from django.db.models import F, ProtectedError, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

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
    Operateur,
    Piece,
    Produit,
    TypeIncident,
)

def _groupe_principal(user):
    if user.is_superuser:
        return 'Admin'
    noms = set(user.groups.values_list('name', flat=True))
    if 'Admin' in noms:
        return 'Admin'
    if 'Maintenance' in noms:
        return 'Maintenance'
    if 'Stocks' in noms:
        return 'Stocks'
    if 'Responsable atelier' in noms or 'Atelier' in noms:
        return 'Responsable atelier'
    if 'Personnel' in noms:
        return 'Personnel'
    if 'Production' in noms:
        return 'Production'
    if 'Responsable' in noms:
        return 'Responsable'
    if 'Employé' in noms or 'Employe' in noms:
        return 'Employé'
    return 'Standard'


def _roles_autorises(*roles_requis):
    def decorateur(view_func):
        @wraps(view_func)
        @login_required
        def _wrapped_view(request, *args, **kwargs):
            role = _groupe_principal(request.user)
            if role not in roles_requis:
                return render(
                    request,
                    'usine/acces_refuse.html',
                    {'role': role},
                    status=403,
                )
            return view_func(request, *args, **kwargs)
        return _wrapped_view
    return decorateur


def _minutes_depuis_duree(duree):
    if not duree:
        return 0
    return int(duree.total_seconds() // 60)


def _obtenir(modele, cle, nom):
    """Retourne l'objet de clé `cle`, ou lève une erreur lisible s'il n'existe pas."""
    objet = modele.objects.filter(pk=cle).first()
    if objet is None:
        raise ValueError(f"{nom} n°{cle} introuvable (à créer d'abord dans l'administration).")
    return objet


def connexion(request):
    if request.user.is_authenticated:
        return redirect('accueil')

    erreur = None
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        user = authenticate(request, username=username, password=password)
        if user is not None:
            login(request, user)
            return redirect('accueil')
        erreur = "Identifiant ou mot de passe incorrect."

    return render(request, 'usine/connexion.html', {'erreur': erreur})


ROLES_INSCRIPTION_AUTORISES = {
    'Admin',
    'Maintenance',
    'Stocks',
    'Responsable',
    'Employé',
    'Responsable atelier',
    'Atelier',
    'Personnel',
    'Production',
}


def inscription(request):
    if request.user.is_authenticated:
        return redirect('accueil')

    erreur = None
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')
        password2 = request.POST.get('password2', '')
        role = request.POST.get('role', 'Maintenance').strip()

        if role not in ROLES_INSCRIPTION_AUTORISES:
            role = 'Maintenance'

        if not username or not password:
            erreur = "Veuillez remplir tous les champs obligatoires."
        elif password != password2:
            erreur = "Les deux mots de passe ne correspondent pas."
        elif User.objects.filter(username=username).exists():
            erreur = "Cet identifiant est déjà utilisé."
        else:
            user = User.objects.create_user(username=username, password=password)
            groupe, _ = Group.objects.get_or_create(name=role)
            user.groups.add(groupe)
            login(request, user)
            return redirect('accueil')

    return render(request, 'usine/inscription.html', {'erreur': erreur})


def deconnexion(request):
    logout(request)
    return redirect('connexion')


@_roles_autorises(
    'Admin',
    'Responsable',
    'Maintenance',
    'Stocks',
    'Employé',
    'Responsable atelier',
    'Atelier',
    'Personnel',
    'Production',
)
def accueil(request):
    total_pieces_stock = Piece.objects.aggregate(
        total=Coalesce(Sum('qte_stock'), 0)
    )['total']

    return render(request, 'usine/accueil.html', {
        'role': _groupe_principal(request.user),
        'total_pieces_stock': total_pieces_stock,
        'pieces': Piece.objects.all().order_by('ref_piece'),
        'achats': AchatPiece.objects.select_related('ref_piece', 'code_fournisseur').order_by('-id_achat')[:10],
        'maintenances': Maintenance.objects.order_by('-id_maintenance')[:10],
        'incidents': Incident.objects.select_related('code_type').order_by('-num_incident')[:10],
    })


# ==========================================
# 1. APPROVISIONNEMENT DES PIECES (STOCKS)
# ==========================================
@_roles_autorises('Admin', 'Stocks')
def espace_stocks(request):
    erreur = None
    succes = request.session.pop('succes_stocks', None)
    erreur_session = request.session.pop('erreur_stocks', None)
    if erreur_session:
        erreur = erreur_session

    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'fournisseur':
                code_fourn = request.POST['code_fournisseur'].strip().upper()
                raison_soc = request.POST['raison_sociale'].strip()
                adresse_fourn = request.POST.get('adresse', '').strip()
                tel_fourn = request.POST.get('telephone', '').strip()

                _, cree = Fournisseur.objects.update_or_create(
                    code_fournisseur=code_fourn,
                    defaults={
                        'raison_sociale': raison_soc,
                        'adresse': adresse_fourn,
                        'telephone': tel_fourn,
                    },
                )
                if cree:
                    request.session['succes_stocks'] = f"Fournisseur {code_fourn} ajouté avec succès."
                else:
                    request.session['succes_stocks'] = f"Fournisseur {code_fourn} mis à jour."

            elif action == 'modifier_fournisseur':
                fourn = get_object_or_404(
                    Fournisseur, code_fournisseur=request.POST['code_fournisseur']
                )
                fourn.raison_sociale = request.POST['raison_sociale'].strip()
                fourn.adresse = request.POST.get('adresse', '').strip()
                fourn.telephone = request.POST.get('telephone', '').strip()
                fourn.save()
                request.session['succes_stocks'] = (
                    f"Fournisseur {fourn.code_fournisseur} modifié."
                )

            elif action == 'supprimer_fournisseur':
                fourn = get_object_or_404(
                    Fournisseur, code_fournisseur=request.POST['code_fournisseur']
                )
                code = fourn.code_fournisseur
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM achat_piece WHERE code_fournisseur = %s",
                        [code],
                    )
                fourn.delete()
                request.session['succes_stocks'] = f"Fournisseur {code} supprimé."

            elif action == 'piece':
                ref = request.POST['ref_piece'].strip().upper()
                qte_initiale = int(request.POST.get('qte_stock') or 0)
                Piece.objects.create(
                    ref_piece=ref,
                    libelle=request.POST['libelle'].strip(),
                    prix_unitaire_ht=request.POST['prix_unitaire_ht'],
                    qte_stock=max(0, qte_initiale),
                )
                request.session['succes_stocks'] = f"Pièce {ref} ajoutée au stock."

            elif action == 'modifier_piece':
                piece = get_object_or_404(Piece, ref_piece=request.POST['ref_piece'])
                piece.libelle = request.POST['libelle'].strip()
                piece.prix_unitaire_ht = request.POST['prix_unitaire_ht']
                piece.qte_stock = max(0, int(request.POST['qte_stock']))
                piece.save()
                request.session['succes_stocks'] = f"Pièce {piece.ref_piece} mise à jour."

            elif action == 'supprimer_piece':
                piece = get_object_or_404(Piece, ref_piece=request.POST['ref_piece'])
                ref = piece.ref_piece
                with connection.cursor() as cursor:
                    cursor.execute(
                        "DELETE FROM consommer_piece WHERE ref_piece = %s",
                        [ref],
                    )
                    cursor.execute(
                        "DELETE FROM achat_piece WHERE ref_piece = %s",
                        [ref],
                    )
                piece.delete()
                request.session['succes_stocks'] = f"Pièce {ref} supprimée."

            elif action == 'achat':
                ref_piece = request.POST['ref_piece'].strip().upper()
                libelle_saisi = request.POST.get('libelle_piece', '').strip() or f"Pièce {ref_piece}"
                prix_achat = request.POST['prix_achat']
                qte_achetee = int(request.POST['quantite_achetee'])
                if qte_achetee <= 0:
                    raise ValueError("La quantité achetée doit être supérieure à 0.")

                piece, _ = Piece.objects.get_or_create(
                    ref_piece=ref_piece,
                    defaults={
                        'libelle': libelle_saisi,
                        'prix_unitaire_ht': prix_achat,
                        'qte_stock': 0,
                    },
                )

                code_fourn = request.POST['code_fournisseur'].strip().upper()
                raison_saisie = request.POST.get('raison_sociale', '').strip() or f"Fournisseur {code_fourn}"
                fournisseur, _ = Fournisseur.objects.get_or_create(
                    code_fournisseur=code_fourn,
                    defaults={
                        'raison_sociale': raison_saisie,
                        'adresse': '',
                        'telephone': '',
                    },
                )

                AchatPiece.objects.create(
                    ref_piece=piece,
                    code_fournisseur=fournisseur,
                    prix_achat=prix_achat,
                    date_achat=request.POST.get('date_achat') or timezone.now().date(),
                    quantite_achetee=qte_achetee,
                )
                request.session['succes_stocks'] = (
                    f"Arrivage enregistré (+{qte_achetee} pour {piece.ref_piece} chez {fournisseur.code_fournisseur})."
                )

            elif action == 'modifier_achat':
                achat = get_object_or_404(AchatPiece, id_achat=request.POST['id_achat'])
                ancienne_piece = achat.ref_piece
                ancienne_qte = achat.quantite_achetee

                ref_piece = request.POST['ref_piece'].strip().upper()
                nouvelle_piece, _ = Piece.objects.get_or_create(
                    ref_piece=ref_piece,
                    defaults={
                        'libelle': f"Pièce {ref_piece}",
                        'prix_unitaire_ht': request.POST['prix_achat'],
                        'qte_stock': 0,
                    },
                )

                code_fourn = request.POST['code_fournisseur'].strip().upper()
                fournisseur, _ = Fournisseur.objects.get_or_create(
                    code_fournisseur=code_fourn,
                    defaults={
                        'raison_sociale': f"Fournisseur {code_fourn}",
                        'adresse': '',
                        'telephone': '',
                    },
                )

                nouvelle_qte = int(request.POST['quantite_achetee'])
                if nouvelle_qte <= 0:
                    raise ValueError("La quantité achetée doit être supérieure à 0.")

                achat.ref_piece = nouvelle_piece
                achat.code_fournisseur = fournisseur
                achat.prix_achat = request.POST['prix_achat']
                achat.quantite_achetee = nouvelle_qte
                if request.POST.get('date_achat'):
                    achat.date_achat = request.POST['date_achat']
                achat.save()

                Piece.objects.filter(pk=ancienne_piece.pk).update(
                    qte_stock=F('qte_stock') - ancienne_qte
                )
                Piece.objects.filter(pk=nouvelle_piece.pk).update(
                    qte_stock=F('qte_stock') + nouvelle_qte
                )
                request.session['succes_stocks'] = f"Achat #{achat.id_achat} modifié."

            elif action == 'supprimer_achat':
                achat = get_object_or_404(AchatPiece, id_achat=request.POST['id_achat'])
                ref_p = achat.ref_piece_id
                qte_a = achat.quantite_achetee
                achat.delete()
                Piece.objects.filter(pk=ref_p).update(
                    qte_stock=F('qte_stock') - qte_a
                )
                request.session['succes_stocks'] = f"Achat #{achat.id_achat} supprimé."

            return redirect('espace_stocks')
        except Exception as e:
            request.session['erreur_stocks'] = str(e)
            return redirect('espace_stocks')

    piece_a_modifier = None
    if request.GET.get('edit_piece'):
        piece_a_modifier = Piece.objects.filter(ref_piece=request.GET['edit_piece']).first()

    achat_a_modifier = None
    if request.GET.get('edit_achat'):
        achat_a_modifier = AchatPiece.objects.filter(id_achat=request.GET['edit_achat']).first()

    fournisseur_a_modifier = None
    if request.GET.get('edit_fournisseur'):
        fournisseur_a_modifier = Fournisseur.objects.filter(
            code_fournisseur=request.GET['edit_fournisseur']
        ).first()

    total_pieces_stock = Piece.objects.aggregate(
        total=Coalesce(Sum('qte_stock'), 0)
    )['total']

    return render(request, 'usine/espace_stocks.html', {
        'role': _groupe_principal(request.user),
        'pieces': Piece.objects.all().order_by('ref_piece'),
        'fournisseurs': Fournisseur.objects.all().order_by('code_fournisseur'),
        'achats': AchatPiece.objects.select_related('ref_piece', 'code_fournisseur').order_by('-id_achat'),
        'piece_a_modifier': piece_a_modifier,
        'achat_a_modifier': achat_a_modifier,
        'fournisseur_a_modifier': fournisseur_a_modifier,
        'total_pieces_stock': total_pieces_stock,
        'erreur': erreur,
        'succes': succes,
    })


# ==========================================
# 2. GESTION DE LA MAINTENANCE
# ==========================================
def _assurer_machine_existe(id_machine):
    # Les machines appartiennent à une ligne de fabrication (partie Ateliers) :
    # on vérifie qu'elle existe au lieu de l'inventer.
    return _obtenir(Machine, int(id_machine), "Machine").pk


@_roles_autorises('Admin', 'Maintenance')
def espace_maintenance(request):
    erreur = None
    succes = request.session.pop('succes_maint', None)
    erreur_session = request.session.pop('erreur_maint', None)
    if erreur_session:
        erreur = erreur_session

    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'maintenance':
                minutes = int(request.POST['duree_minutes'])
                date_debut = request.POST.get('date_heure_debut')
                dt = datetime.fromisoformat(date_debut) if date_debut else timezone.now()
                if timezone.is_naive(dt):
                    dt = timezone.make_aware(dt)

                machine_id = _assurer_machine_existe(request.POST['id_machine'])
                maint = Maintenance.objects.create(
                    date_heure_debut=dt,
                    duree=timedelta(minutes=minutes),
                    machine_id=machine_id,
                )

                ref_piece = request.POST.get('ref_piece')
                qte_consommee = int(request.POST.get('quantite_consommee') or 0)
                if ref_piece and qte_consommee > 0:
                    piece = get_object_or_404(Piece, ref_piece=ref_piece)
                    if piece.qte_stock < qte_consommee:
                        raise ValueError(
                            f"Stock insuffisant pour {piece.ref_piece} (disponible : {piece.qte_stock})."
                        )

                    with connection.cursor() as cursor:
                        cursor.execute(
                            """
                            INSERT INTO consommer_piece (id_maintenance, ref_piece, quantite_consommee)
                            VALUES (%s, %s, %s)
                            ON CONFLICT (id_maintenance, ref_piece)
                            DO UPDATE SET quantite_consommee = consommer_piece.quantite_consommee + EXCLUDED.quantite_consommee
                            """,
                            [maint.id_maintenance, piece.ref_piece, qte_consommee],
                        )

                    piece.qte_stock -= qte_consommee
                    piece.save(update_fields=['qte_stock'])

                request.session['succes_maint'] = "Intervention de maintenance enregistrée."

            elif action == 'modifier_maintenance':
                maint = get_object_or_404(Maintenance, id_maintenance=request.POST['id_maintenance'])
                maint.machine_id = _assurer_machine_existe(request.POST['id_machine'])
                maint.duree = timedelta(minutes=int(request.POST['duree_minutes']))
                if request.POST.get('date_heure_debut'):
                    dt = datetime.fromisoformat(request.POST['date_heure_debut'])
                    if timezone.is_naive(dt):
                        dt = timezone.make_aware(dt)
                    maint.date_heure_debut = dt
                maint.save()
                request.session['succes_maint'] = f"Maintenance #{maint.id_maintenance} modifiée."

            elif action == 'supprimer_maintenance':
                maint = get_object_or_404(Maintenance, id_maintenance=request.POST['id_maintenance'])
                with connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT ref_piece, quantite_consommee
                        FROM consommer_piece
                        WHERE id_maintenance = %s
                        """,
                        [maint.id_maintenance],
                    )
                    lignes_conso = cursor.fetchall()
                    for ref_p, qte_c in lignes_conso:
                        Piece.objects.filter(ref_piece=ref_p).update(
                            qte_stock=F('qte_stock') + qte_c
                        )
                    cursor.execute(
                        "DELETE FROM consommer_piece WHERE id_maintenance = %s",
                        [maint.id_maintenance],
                    )
                maint.delete()
                request.session['succes_maint'] = f"Maintenance #{maint.id_maintenance} supprimée."

            return redirect('espace_maintenance')
        except Exception as e:
            request.session['erreur_maint'] = str(e)
            return redirect('espace_maintenance')

    maint_a_modifier = None
    duree_minutes_edit = ''
    if request.GET.get('edit_maint'):
        maint_a_modifier = Maintenance.objects.filter(id_maintenance=request.GET['edit_maint']).first()
        if maint_a_modifier:
            duree_minutes_edit = _minutes_depuis_duree(maint_a_modifier.duree)

    total_pieces_stock = Piece.objects.aggregate(
        total=Coalesce(Sum('qte_stock'), 0)
    )['total']

    machines_liste = [
        {
            'id_machine': m.num_machine,
            'code_machine': f"MACH-{m.num_machine}",
            'designation': m.designation,
        }
        for m in Machine.objects.order_by('num_machine')
    ]

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT cp.id_maintenance, cp.ref_piece, p.libelle, cp.quantite_consommee, p.qte_stock
            FROM consommer_piece cp
            JOIN piece p ON p.ref_piece = cp.ref_piece
            ORDER BY cp.id_maintenance DESC
            """
        )
        consommations_liste = [
            {
                'id_maintenance': row[0],
                'ref_piece': row[1],
                'libelle': row[2],
                'quantite_consommee': row[3],
                'qte_stock': row[4],
            }
            for row in cursor.fetchall()
        ]

    return render(request, 'usine/espace_maintenance.html', {
        'role': _groupe_principal(request.user),
        'pieces': Piece.objects.all().order_by('ref_piece'),
        'machines': machines_liste,
        'maintenances': Maintenance.objects.order_by('-id_maintenance'),
        'consommations': consommations_liste,
        'maint_a_modifier': maint_a_modifier,
        'duree_minutes_edit': duree_minutes_edit,
        'total_pieces_stock': total_pieces_stock,
        'erreur': erreur,
        'succes': succes,
    })


# ==========================================
# 3. GESTION DES INCIDENTS (RESPONSABLE)
# ==========================================
def _obtenir_ou_creer_type_incident(libelle_saisi):
    libelle_propre = (libelle_saisi or '').strip()
    if not libelle_propre:
        libelle_propre = "Incident non spécifié"
    existant = TypeIncident.objects.filter(libelle__iexact=libelle_propre).first()
    if existant:
        return existant
    code = f"TY{uuid.uuid4().hex[:8].upper()}"
    return TypeIncident.objects.create(code_type=code, libelle=libelle_propre)


def _assurer_lot_existe(id_lot):
    # Les lots appartiennent à la partie Production : on vérifie qu'il existe.
    return _obtenir(LotProduction, int(id_lot), "Lot de production").pk


@_roles_autorises('Admin', 'Responsable', 'Employé')
def espace_responsable(request):
    erreur = None
    succes = request.session.pop('succes_resp', None)
    erreur_session = request.session.pop('erreur_resp', None)
    if erreur_session:
        erreur = erreur_session

    role = _groupe_principal(request.user)
    peut_gerer_responsable = role in ('Admin', 'Responsable')

    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            if action == 'lot_production':
                if not peut_gerer_responsable:
                    raise PermissionError("Seul le Responsable Atelier ou l'Admin peut maintenir les lots de production.")
                valeurs = {
                    'ligne': _obtenir(LigneFabrication, int(request.POST['num_ligne']), "Ligne de fabrication"),
                    'produit': _obtenir(Produit, int(request.POST['ref_produit']), "Produit"),
                    'quantite': int(request.POST['quantite']),
                    'date_production': request.POST.get('date_production') or timezone.now().date(),
                }
                if valeurs['quantite'] <= 0:
                    raise ValueError("La quantité produite doit être supérieure à 0.")
                id_saisi = request.POST.get('id_lot', '').strip()
                if id_saisi:
                    lot, _ = LotProduction.objects.update_or_create(id_lot=int(id_saisi), defaults=valeurs)
                else:
                    lot = LotProduction.objects.create(**valeurs)
                request.session['succes_resp'] = f"Lot de production #{lot.id_lot} enregistré / mis à jour."

            elif action == 'incident':
                num_saisi = request.POST.get('num_incident', '').strip()
                if not num_saisi:
                    num_saisi = f"INC-{timezone.now().strftime('%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
                lot_id = _assurer_lot_existe(request.POST['id_lot'])
                type_inc = _obtenir_ou_creer_type_incident(request.POST.get('raison_incident'))
                temps_brut = request.POST.get('temps_arret_minutes', '').strip()
                minutes = int(temps_brut) if temps_brut else 0
                Incident.objects.create(
                    num_incident=num_saisi,
                    temps_arret=timedelta(minutes=max(0, minutes)),
                    lot_id=lot_id,
                    code_type=type_inc,
                )
                request.session['succes_resp'] = f"Incident {num_saisi} enregistré (Lot {lot_id})."

            elif action == 'modifier_incident':
                if not peut_gerer_responsable:
                    raise PermissionError("Seul le Responsable Atelier ou l'Admin peut modifier un incident.")
                inc = get_object_or_404(Incident, num_incident=request.POST['num_incident'])
                inc.lot_id = _assurer_lot_existe(request.POST['id_lot'])
                inc.code_type = _obtenir_ou_creer_type_incident(request.POST.get('raison_incident'))
                inc.temps_arret = timedelta(minutes=int(request.POST['temps_arret_minutes']))
                inc.save()
                request.session['succes_resp'] = f"Incident {inc.num_incident} modifié."

            elif action == 'supprimer_incident':
                if not peut_gerer_responsable:
                    raise PermissionError("Seul le Responsable Atelier ou l'Admin peut supprimer un incident.")
                inc = get_object_or_404(Incident, num_incident=request.POST['num_incident'])
                inc.delete()
                request.session['succes_resp'] = f"Incident {inc.num_incident} supprimé."

            return redirect('espace_responsable')
        except Exception as e:
            request.session['erreur_resp'] = str(e)
            return redirect('espace_responsable')

    incident_a_modifier = None
    arret_minutes_edit = ''
    if request.GET.get('edit_incident') and peut_gerer_responsable:
        incident_a_modifier = Incident.objects.filter(num_incident=request.GET['edit_incident']).first()
        if incident_a_modifier:
            arret_minutes_edit = _minutes_depuis_duree(incident_a_modifier.temps_arret)

    lots_liste = [
        {'id_lot': lot.id_lot, 'num_ligne': lot.ligne_id, 'ref_produit': lot.produit_id}
        for lot in LotProduction.objects.order_by('-id_lot')
    ]

    return render(request, 'usine/espace_responsable.html', {
        'role': role,
        'types_incident': TypeIncident.objects.all().order_by('libelle'),
        'incidents': Incident.objects.select_related('code_type').order_by('-num_incident'),
        'lots': lots_liste,
        'incident_a_modifier': incident_a_modifier,
        'arret_minutes_edit': arret_minutes_edit,
        'erreur': erreur,
        'succes': succes,
    })


# ==========================================
# 4A. GESTION DES ATELIERS
# ==========================================

@_roles_autorises('Admin', 'Responsable atelier', 'Atelier')
def espace_ateliers(request):
    role = _groupe_principal(request.user)

    if request.method == 'POST':
        action = request.POST.get('action')

        # --- ATELIERS ---
        if action in ('ajouter_atelier', 'modifier_atelier'):
            try:
                num_atelier = int(request.POST.get('num_atelier'))
                libelle = request.POST.get('libelle', '').strip()
                responsable = get_object_or_404(Operateur, pk=request.POST.get('responsable'))
                if not libelle:
                    messages.error(request, "Le libellé de l'atelier est obligatoire.")
                elif action == 'ajouter_atelier':
                    if Atelier.objects.filter(pk=num_atelier).exists():
                        messages.error(request, f"L'atelier n° {num_atelier} existe déjà.")
                    else:
                        Atelier.objects.create(
                            num_atelier=num_atelier,
                            libelle=libelle,
                            responsable=responsable,
                        )
                        messages.success(request, f"Atelier « {libelle} » ajouté.")
                else:
                    atelier = get_object_or_404(Atelier, pk=num_atelier)
                    atelier.libelle = libelle
                    atelier.responsable = responsable
                    atelier.save()
                    messages.success(request, f"Atelier n° {num_atelier} modifié.")
            except (ValueError, TypeError):
                messages.error(request, "Données invalides pour l'atelier.")
            return redirect('espace_ateliers')

        if action == 'supprimer_atelier':
            atelier = get_object_or_404(Atelier, pk=request.POST.get('pk'))
            try:
                atelier.delete()
                messages.success(request, "Atelier supprimé.")
            except ProtectedError:
                messages.error(request, "Suppression impossible : cet atelier contient encore des lignes de fabrication.")
            return redirect('espace_ateliers')

        # --- LIGNES DE FABRICATION ---
        if action in ('ajouter_ligne', 'modifier_ligne'):
            try:
                nb_op = int(request.POST.get('nb_operateurs_necessaires'))
                atelier = get_object_or_404(Atelier, pk=request.POST.get('atelier'))
                if nb_op < 1:
                    messages.error(request, "Le nombre d'opérateurs doit être supérieur ou égal à 1.")
                elif action == 'ajouter_ligne':
                    LigneFabrication.objects.create(
                        nb_operateurs_necessaires=nb_op,
                        atelier=atelier,
                    )
                    messages.success(request, "Ligne de fabrication ajoutée.")
                else:
                    ligne = get_object_or_404(LigneFabrication, pk=request.POST.get('num_ligne'))
                    ligne.nb_operateurs_necessaires = nb_op
                    ligne.atelier = atelier
                    ligne.save()
                    messages.success(request, f"Ligne n° {ligne.num_ligne} modifiée.")
            except (ValueError, TypeError):
                messages.error(request, "Données invalides pour la ligne de fabrication.")
            return redirect('espace_ateliers')

        if action == 'supprimer_ligne':
            ligne = get_object_or_404(LigneFabrication, pk=request.POST.get('pk'))
            try:
                ligne.delete()
                messages.success(request, "Ligne de fabrication supprimée.")
            except ProtectedError:
                messages.error(request, "Suppression impossible : cette ligne est liée à des machines ou des lots.")
            return redirect('espace_ateliers')

        # --- MACHINES ---
        if action in ('ajouter_machine', 'modifier_machine'):
            try:
                num_machine = int(request.POST.get('num_machine'))
                designation = request.POST.get('designation', '').strip()
                ligne = get_object_or_404(LigneFabrication, pk=request.POST.get('ligne'))
                if not designation:
                    messages.error(request, "La désignation de la machine est obligatoire.")
                elif action == 'ajouter_machine':
                    if Machine.objects.filter(pk=num_machine).exists():
                        messages.error(request, f"La machine n° {num_machine} existe déjà.")
                    else:
                        Machine.objects.create(
                            num_machine=num_machine,
                            designation=designation,
                            ligne=ligne,
                        )
                        messages.success(request, f"Machine « {designation} » ajoutée.")
                else:
                    machine = get_object_or_404(Machine, pk=num_machine)
                    machine.designation = designation
                    machine.ligne = ligne
                    machine.save()
                    messages.success(request, f"Machine n° {num_machine} modifiée.")
            except (ValueError, TypeError):
                messages.error(request, "Données invalides pour la machine.")
            return redirect('espace_ateliers')

        if action == 'supprimer_machine':
            machine = get_object_or_404(Machine, pk=request.POST.get('pk'))
            try:
                machine.delete()
                messages.success(request, "Machine supprimée.")
            except ProtectedError:
                messages.error(request, "Suppression impossible : des interventions de maintenance sont liées à cette machine.")
            return redirect('espace_ateliers')

    atelier_edit = Atelier.objects.filter(pk=request.GET.get('edit_atelier')).first() if request.GET.get('edit_atelier') else None
    ligne_edit = LigneFabrication.objects.filter(pk=request.GET.get('edit_ligne')).first() if request.GET.get('edit_ligne') else None
    machine_edit = Machine.objects.filter(pk=request.GET.get('edit_machine')).first() if request.GET.get('edit_machine') else None

    return render(request, 'usine/espace_atelier.html', {
        'role': role,
        'ateliers': Atelier.objects.select_related('responsable').prefetch_related('lignes').all(),
        'lignes': LigneFabrication.objects.select_related('atelier').prefetch_related('machines').all(),
        'machines': Machine.objects.select_related('ligne', 'ligne__atelier').all(),
        'operateurs': Operateur.objects.all(),
        'atelier_edit': atelier_edit,
        'ligne_edit': ligne_edit,
        'machine_edit': machine_edit,
    })


@_roles_autorises('Admin', 'Responsable atelier', 'Personnel')
def espace_personnel(request):
    role_utilisateur = _groupe_principal(request.user)

    if request.method == 'POST':
        action = request.POST.get('action')

        # --- ÉQUIPES ---
        if action in ('ajouter_equipe', 'modifier_equipe'):
            try:
                num_equipe = int(request.POST.get('num_equipe'))
                libelle = request.POST.get('libelle', '').strip()
                resp_id = request.POST.get('responsable')
                responsable = Operateur.objects.filter(pk=resp_id).first() if resp_id else None
                if not libelle:
                    messages.error(request, "Le libellé de l'équipe est obligatoire.")
                elif action == 'ajouter_equipe':
                    if Equipe.objects.filter(pk=num_equipe).exists():
                        messages.error(request, f"L'équipe n° {num_equipe} existe déjà.")
                    else:
                        Equipe.objects.create(
                            num_equipe=num_equipe,
                            libelle=libelle,
                            responsable=responsable,
                        )
                        messages.success(request, f"Équipe « {libelle} » ajoutée.")
                else:
                    equipe = get_object_or_404(Equipe, pk=num_equipe)
                    equipe.libelle = libelle
                    equipe.responsable = responsable
                    equipe.save()
                    messages.success(request, f"Équipe n° {num_equipe} modifiée.")
            except (ValueError, TypeError):
                messages.error(request, "Données invalides pour l'équipe.")
            return redirect('espace_personnel')

        if action == 'supprimer_equipe':
            equipe = get_object_or_404(Equipe, pk=request.POST.get('pk'))
            try:
                equipe.delete()
                messages.success(request, "Équipe supprimée.")
            except ProtectedError:
                messages.error(request, "Suppression impossible : cette équipe contient encore des opérateurs.")
            return redirect('espace_personnel')

        # --- OPÉRATEURS ---
        if action in ('ajouter_operateur', 'modifier_operateur'):
            try:
                matricule = int(request.POST.get('matricule'))
                nom = request.POST.get('nom', '').strip()
                prenom = request.POST.get('prenom', '').strip()
                date_entree = date.fromisoformat(request.POST.get('date_entree'))
                identifiant = request.POST.get('identifiant', '').strip()
                mdp = request.POST.get('mot_de_passe', '').strip()
                poste = request.POST.get('role', '').strip()
                equipe = get_object_or_404(Equipe, pk=request.POST.get('equipe'))

                if not (nom and identifiant and poste):
                    messages.error(request, "Nom, identifiant et rôle sont obligatoires.")
                elif action == 'ajouter_operateur':
                    if not mdp:
                        messages.error(request, "Le mot de passe est obligatoire pour un nouvel opérateur.")
                    elif Operateur.objects.filter(pk=matricule).exists():
                        messages.error(request, f"Le matricule {matricule} existe déjà.")
                    else:
                        op = Operateur(
                            matricule=matricule,
                            nom=nom,
                            prenom=prenom,
                            date_entree=date_entree,
                            identifiant=identifiant,
                            role=poste,
                            equipe=equipe,
                        )
                        op.definir_mot_de_passe(mdp)
                        op.save()
                        messages.success(request, f"Opérateur {nom} {prenom} ajouté.")
                else:
                    op = get_object_or_404(Operateur, pk=matricule)
                    op.nom = nom
                    op.prenom = prenom
                    op.date_entree = date_entree
                    op.identifiant = identifiant
                    op.role = poste
                    op.equipe = equipe
                    if mdp:
                        op.definir_mot_de_passe(mdp)
                    op.save()
                    messages.success(request, f"Opérateur {matricule} modifié.")
            except IntegrityError:
                messages.error(request, "Cet identifiant est déjà utilisé par un autre opérateur.")
            except (ValueError, TypeError):
                messages.error(request, "Données invalides pour l'opérateur.")
            return redirect('espace_personnel')

        if action == 'supprimer_operateur':
            op = get_object_or_404(Operateur, pk=request.POST.get('pk'))
            try:
                op.delete()
                messages.success(request, "Opérateur supprimé.")
            except ProtectedError:
                messages.error(request, "Suppression impossible : cet opérateur est responsable d'une équipe ou d'un atelier.")
            return redirect('espace_personnel')

    equipe_edit = Equipe.objects.filter(pk=request.GET.get('edit_equipe')).first() if request.GET.get('edit_equipe') else None
    operateur_edit = Operateur.objects.filter(pk=request.GET.get('edit_operateur')).first() if request.GET.get('edit_operateur') else None

    return render(request, 'usine/espace_personnel.html', {
        'role': role_utilisateur,
        'equipes': Equipe.objects.select_related('responsable').prefetch_related('membres').all(),
        'personnel': Operateur.objects.select_related('equipe').all(),
        'equipe_edit': equipe_edit,
        'operateur_edit': operateur_edit,
    })


@_roles_autorises('Admin', 'Responsable atelier', 'Production')
def espace_production(request):
    role = _groupe_principal(request.user)

    if request.method == 'POST':
        action = request.POST.get('action')

        # --- LOTS DE PRODUCTION ---
        if action in ('ajouter_lot', 'modifier_lot'):
            try:
                date_prod = date.fromisoformat(request.POST.get('date_production'))
                quantite = int(request.POST.get('quantite'))
                produit = get_object_or_404(Produit, pk=request.POST.get('produit'))
                ligne = get_object_or_404(LigneFabrication, pk=request.POST.get('ligne'))
                operateurs_ids = request.POST.getlist('operateurs')

                if quantite < 1:
                    messages.error(request, "La quantité produite doit être supérieure ou égale à 1.")
                elif action == 'ajouter_lot':
                    lot = LotProduction.objects.create(
                        date_production=date_prod,
                        quantite=quantite,
                        produit=produit,
                        ligne=ligne,
                    )
                    if operateurs_ids:
                        lot.operateurs.set(operateurs_ids)
                    messages.success(request, f"Lot n° {lot.id_lot} enregistré.")
                else:
                    lot = get_object_or_404(LotProduction, pk=request.POST.get('id_lot'))
                    lot.date_production = date_prod
                    lot.quantite = quantite
                    lot.produit = produit
                    lot.ligne = ligne
                    lot.save()
                    lot.operateurs.set(operateurs_ids)
                    messages.success(request, f"Lot n° {lot.id_lot} modifié.")
            except (ValueError, TypeError):
                messages.error(request, "Données invalides pour le lot de production.")
            return redirect('espace_production')

        if action == 'supprimer_lot':
            lot = get_object_or_404(LotProduction, pk=request.POST.get('pk'))
            try:
                lot.delete()
                messages.success(request, "Lot de production supprimé.")
            except ProtectedError:
                messages.error(request, "Suppression impossible : des incidents sont rattachés à ce lot.")
            return redirect('espace_production')

        # --- PRODUITS ---
        if action in ('ajouter_produit', 'modifier_produit'):
            try:
                reference = int(request.POST.get('reference'))
                designation = request.POST.get('designation', '').strip()
                prix = Decimal(request.POST.get('prix_vente_unitaire'))
                stock = int(request.POST.get('quantite_stock', 0))

                if not designation or prix < 0 or stock < 0:
                    messages.error(request, "Vérifiez la désignation, le prix et le stock du produit.")
                elif action == 'ajouter_produit':
                    if Produit.objects.filter(pk=reference).exists():
                        messages.error(request, f"La référence produit {reference} existe déjà.")
                    else:
                        Produit.objects.create(
                            reference=reference,
                            designation=designation,
                            prix_vente_unitaire=prix,
                            quantite_stock=stock,
                        )
                        messages.success(request, f"Produit « {designation} » ajouté.")
                else:
                    produit = get_object_or_404(Produit, pk=reference)
                    produit.designation = designation
                    produit.prix_vente_unitaire = prix
                    produit.quantite_stock = stock
                    produit.save()
                    messages.success(request, f"Produit {reference} modifié.")
            except (ValueError, TypeError, InvalidOperation):
                messages.error(request, "Données invalides pour le produit.")
            return redirect('espace_production')

        if action == 'supprimer_produit':
            produit = get_object_or_404(Produit, pk=request.POST.get('pk'))
            try:
                produit.delete()
                messages.success(request, "Produit supprimé.")
            except ProtectedError:
                messages.error(request, "Suppression impossible : ce produit est utilisé dans des lots de production.")
            return redirect('espace_production')

    lot_edit = LotProduction.objects.filter(pk=request.GET.get('edit_lot')).first() if request.GET.get('edit_lot') else None
    produit_edit = Produit.objects.filter(pk=request.GET.get('edit_produit')).first() if request.GET.get('edit_produit') else None

    return render(request, 'usine/espace_production.html', {
        'role': role,
        'productions': LotProduction.objects.select_related('produit', 'ligne', 'ligne__atelier').prefetch_related('operateurs').all(),
        'produits': Produit.objects.all(),
        'lignes': LigneFabrication.objects.select_related('atelier').all(),
        'operateurs': Operateur.objects.all(),
        'lot_edit': lot_edit,
        'produit_edit': produit_edit,
        'lot_edit_operateurs': list(lot_edit.operateurs.values_list('matricule', flat=True)) if lot_edit else [],
    })