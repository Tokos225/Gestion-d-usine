from datetime import datetime, timedelta
import uuid

from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group, User
from django.db import connection
from django.db.models import F, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from functools import wraps

from .models import (
    AchatPiece,
    ConsommerPiece,
    Fournisseur,
    Incident,
    Maintenance,
    Piece,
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
@login_required(login_url='connexion')
def accueil(request):
    _assurer_tables_atelier_rh_prod()

    total_stock = 0
    nb_achats = 0
    nb_incidents = 0
    nb_maintenances = 0
    nb_ateliers = 0
    nb_personnel = 0
    nb_productions = 0

    achats_recents = []
    incidents_recents = []
    ateliers_recents = []
    personnel_recents = []
    productions_recents = []

    with connection.cursor() as cursor:
        try:
            cursor.execute("SELECT COALESCE(SUM(quantite_stock), 0) FROM piece")
            total_stock = cursor.fetchone()[0] or 0
        except Exception:
            total_stock = 0

        try:
            cursor.execute("SELECT COUNT(*) FROM achat_piece")
            nb_achats = cursor.fetchone()[0] or 0
            cursor.execute(
                """
                SELECT a.id_achat, p.designation, a.fournisseur, a.quantite_achetee, a.prix_achat, a.date_achat
                FROM achat_piece a
                LEFT JOIN piece p ON p.id_piece = a.id_piece
                ORDER BY a.id_achat DESC
                LIMIT 5
                """
            )
            achats_recents = [
                {
                    'id_achat': r[0],
                    'piece': r[1] or '-',
                    'fournisseur': r[2],
                    'quantite': r[3],
                    'prix_achat': r[4],
                    'date_achat': r[5],
                }
                for r in cursor.fetchall()
            ]
        except Exception:
            pass

        try:
            cursor.execute("SELECT COUNT(*) FROM incident")
            nb_incidents = cursor.fetchone()[0] or 0
            cursor.execute(
                """
                SELECT num_incident, num_lot, type_incident, temps_arret
                FROM incident
                ORDER BY num_incident DESC
                LIMIT 5
                """
            )
            incidents_recents = [
                {
                    'num_incident': r[0],
                    'num_lot': r[1],
                    'type_incident': r[2],
                    'temps_arret': r[3],
                }
                for r in cursor.fetchall()
            ]
        except Exception:
            pass

        try:
            cursor.execute("SELECT COUNT(*) FROM maintenance")
            nb_maintenances = cursor.fetchone()[0] or 0
        except Exception:
            nb_maintenances = 0

        try:
            cursor.execute("SELECT COUNT(*) FROM module_atelier")
            nb_ateliers = cursor.fetchone()[0] or 0
            cursor.execute(
                """
                SELECT id_atelier, code_atelier, nom_atelier, statut
                FROM module_atelier
                ORDER BY id_atelier DESC
                LIMIT 5
                """
            )
            ateliers_recents = [
                {
                    'id_atelier': r[0],
                    'code_atelier': r[1],
                    'nom_atelier': r[2],
                    'statut': r[3],
                }
                for r in cursor.fetchall()
            ]
        except Exception:
            pass

        try:
            cursor.execute("SELECT COUNT(*) FROM module_personnel")
            nb_personnel = cursor.fetchone()[0] or 0
            cursor.execute(
                """
                SELECT p.id_personnel, p.matricule, p.nom_complet, p.poste, COALESCE(a.nom_atelier, p.code_atelier, 'Non affecté')
                FROM module_personnel p
                LEFT JOIN module_atelier a ON a.code_atelier = p.code_atelier
                ORDER BY p.id_personnel DESC
                LIMIT 5
                """
            )
            personnel_recents = [
                {
                    'id_personnel': r[0],
                    'matricule': r[1],
                    'nom_complet': r[2],
                    'poste': r[3],
                    'atelier': r[4],
                }
                for r in cursor.fetchall()
            ]
        except Exception:
            pass

        try:
            cursor.execute("SELECT COUNT(*) FROM module_production")
            nb_productions = cursor.fetchone()[0] or 0
            cursor.execute(
                """
                SELECT pr.id_production, pr.reference_lot, COALESCE(a.nom_atelier, pr.code_atelier, 'Non affecté'), pr.quantite_prevue, pr.etat
                FROM module_production pr
                LEFT JOIN module_atelier a ON a.code_atelier = pr.code_atelier
                ORDER BY pr.id_production DESC
                LIMIT 5
                """
            )
            productions_recents = [
                {
                    'id_production': r[0],
                    'reference_lot': r[1],
                    'atelier': r[2],
                    'quantite_prevue': r[3],
                    'etat': r[4],
                }
                for r in cursor.fetchall()
            ]
        except Exception:
            pass

    return render(request, 'usine/accueil.html', {
        'role': _groupe_principal(request.user),
        'total_stock': total_stock,
        'nb_achats': nb_achats,
        'nb_incidents': nb_incidents,
        'nb_maintenances': nb_maintenances,
        'nb_ateliers': nb_ateliers,
        'nb_personnel': nb_personnel,
        'nb_productions': nb_productions,
        'achats_recents': achats_recents,
        'incidents_recents': incidents_recents,
        'ateliers_recents': ateliers_recents,
        'personnel_recents': personnel_recents,
        'productions_recents': productions_recents,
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
    machine_id = int(id_machine)
    code_mach = f"MACH-{machine_id}"
    designation_mach = f"Machine {machine_id}"
    num_ligne_defaut = 'L01'
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO machine (id_machine, code_machine, designation, num_ligne)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (id_machine) DO NOTHING
            """,
            [machine_id, code_mach, designation_mach, num_ligne_defaut],
        )
    return machine_id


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
                    id_machine=machine_id,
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
                maint.id_machine = _assurer_machine_existe(request.POST['id_machine'])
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

    with connection.cursor() as cursor:
        cursor.execute("SELECT id_machine, code_machine, designation FROM machine ORDER BY id_machine")
        colonnes = [col[0] for col in cursor.description]
        machines_liste = [dict(zip(colonnes, row)) for row in cursor.fetchall()]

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


def _assurer_lot_existe(id_lot, num_ligne='L01', ref_prod='STANDARD', designation_prod='Produit standard', prix_prod=0):
    lot_id = int(id_lot)
    ligne_propre = (num_ligne or 'L01').strip().upper()
    prod_propre = (ref_prod or 'STANDARD').strip().upper()
    des_propre = (designation_prod or f"Produit {prod_propre}").strip()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO produit (ref_produit, designation, prix_vente_unitaire)
            VALUES (%s, %s, %s)
            ON CONFLICT (ref_produit) DO NOTHING
            """,
            [prod_propre, des_propre, prix_prod],
        )
        cursor.execute(
            """
            INSERT INTO lot_production (id_lot, num_ligne, ref_produit)
            VALUES (%s, %s, %s)
            ON CONFLICT (id_lot)
            DO UPDATE SET num_ligne = EXCLUDED.num_ligne, ref_produit = EXCLUDED.ref_produit
            """,
            [lot_id, ligne_propre, prod_propre],
        )
    return lot_id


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
                lot_id = _assurer_lot_existe(
                    request.POST['id_lot'],
                    num_ligne=request.POST.get('num_ligne', 'L01'),
                    ref_prod=request.POST.get('ref_produit', 'STANDARD'),
                    designation_prod=request.POST.get('designation_produit', 'Produit standard'),
                )
                request.session['succes_resp'] = f"Lot de production #{lot_id} enregistré / mis à jour."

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
                    id_lot=lot_id,
                    code_type=type_inc,
                )
                request.session['succes_resp'] = f"Incident {num_saisi} enregistré (Lot {lot_id})."

            elif action == 'modifier_incident':
                if not peut_gerer_responsable:
                    raise PermissionError("Seul le Responsable Atelier ou l'Admin peut modifier un incident.")
                inc = get_object_or_404(Incident, num_incident=request.POST['num_incident'])
                inc.id_lot = _assurer_lot_existe(request.POST['id_lot'])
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

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT id_lot, num_ligne, ref_produit
            FROM lot_production
            ORDER BY id_lot DESC
            """
        )
        lots_liste = [
            {'id_lot': row[0], 'num_ligne': row[1], 'ref_produit': row[2]}
            for row in cursor.fetchall()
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
def _assurer_tables_atelier_rh_prod():
    with connection.cursor() as cursor:
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS module_atelier (
                id_atelier SERIAL PRIMARY KEY,
                code_atelier VARCHAR(30) UNIQUE NOT NULL,
                nom_atelier VARCHAR(120) NOT NULL,
                statut VARCHAR(40) NOT NULL DEFAULT 'Actif'
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS module_personnel (
                id_personnel SERIAL PRIMARY KEY,
                matricule VARCHAR(30) UNIQUE NOT NULL,
                nom_complet VARCHAR(150) NOT NULL,
                poste VARCHAR(100) NOT NULL,
                code_atelier VARCHAR(30)
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS module_production (
                id_production SERIAL PRIMARY KEY,
                reference_lot VARCHAR(40) UNIQUE NOT NULL,
                code_atelier VARCHAR(30),
                quantite_prevue INTEGER NOT NULL DEFAULT 0,
                etat VARCHAR(40) NOT NULL DEFAULT 'En cours'
            )
            """
        )


@_roles_autorises('Admin', 'Responsable atelier', 'Atelier')
def espace_ateliers(request):
    _assurer_tables_atelier_rh_prod()
    erreur = None
    succes = request.session.pop('succes_atelier', None)
    erreur_session = request.session.pop('erreur_atelier', None)
    if erreur_session:
        erreur = erreur_session

    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            with connection.cursor() as cursor:
                if action == 'ajouter_atelier':
                    code = request.POST['code_atelier'].strip().upper()
                    nom = request.POST['nom_atelier'].strip()
                    statut = request.POST.get('statut', 'Actif').strip() or 'Actif'
                    if not code or not nom:
                        raise ValueError("Le code et le nom de l'atelier sont obligatoires.")
                    cursor.execute(
                        """
                        INSERT INTO module_atelier (code_atelier, nom_atelier, statut)
                        VALUES (%s, %s, %s)
                        """,
                        [code, nom, statut],
                    )
                    request.session['succes_atelier'] = f"Atelier {code} ajouté."

                elif action == 'modifier_atelier':
                    id_at = int(request.POST['id_atelier'])
                    code = request.POST['code_atelier'].strip().upper()
                    nom = request.POST['nom_atelier'].strip()
                    statut = request.POST.get('statut', 'Actif').strip() or 'Actif'
                    cursor.execute(
                        """
                        UPDATE module_atelier
                        SET code_atelier = %s, nom_atelier = %s, statut = %s
                        WHERE id_atelier = %s
                        """,
                        [code, nom, statut, id_at],
                    )
                    request.session['succes_atelier'] = f"Atelier #{id_at} mis à jour."

                elif action == 'supprimer_atelier':
                    id_at = int(request.POST['id_atelier'])
                    cursor.execute("DELETE FROM module_atelier WHERE id_atelier = %s", [id_at])
                    request.session['succes_atelier'] = f"Atelier #{id_at} supprimé."

            return redirect('espace_ateliers')
        except Exception as e:
            request.session['erreur_atelier'] = str(e)
            return redirect('espace_ateliers')

    atelier_a_modifier = None
    with connection.cursor() as cursor:
        if request.GET.get('edit_atelier'):
            cursor.execute(
                "SELECT id_atelier, code_atelier, nom_atelier, statut FROM module_atelier WHERE id_atelier = %s",
                [int(request.GET['edit_atelier'])],
            )
            row = cursor.fetchone()
            if row:
                atelier_a_modifier = {
                    'id_atelier': row[0],
                    'code_atelier': row[1],
                    'nom_atelier': row[2],
                    'statut': row[3],
                }

        cursor.execute(
            "SELECT id_atelier, code_atelier, nom_atelier, statut FROM module_atelier ORDER BY id_atelier DESC"
        )
        ateliers_liste = [
            {
                'id_atelier': r[0],
                'code_atelier': r[1],
                'nom_atelier': r[2],
                'statut': r[3],
            }
            for r in cursor.fetchall()
        ]

    return render(request, 'usine/espace_atelier.html', {
        'role': _groupe_principal(request.user),
        'ateliers': ateliers_liste,
        'atelier_a_modifier': atelier_a_modifier,
        'erreur': erreur,
        'succes': succes,
    })


# ==========================================
# 4B. GESTION DU PERSONNEL
# ==========================================
@_roles_autorises('Admin', 'Responsable atelier', 'Personnel')
def espace_personnel(request):
    _assurer_tables_atelier_rh_prod()
    erreur = None
    succes = request.session.pop('succes_personnel', None)
    erreur_session = request.session.pop('erreur_personnel', None)
    if erreur_session:
        erreur = erreur_session

    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            with connection.cursor() as cursor:
                if action == 'ajouter_personnel':
                    matricule = request.POST['matricule'].strip().upper()
                    nom_complet = request.POST['nom_complet'].strip()
                    poste = request.POST['poste'].strip()
                    code_atelier = request.POST.get('code_atelier', '').strip().upper() or None
                    if not matricule or not nom_complet or not poste:
                        raise ValueError("Matricule, nom complet et poste sont obligatoires.")
                    cursor.execute(
                        """
                        INSERT INTO module_personnel (matricule, nom_complet, poste, code_atelier)
                        VALUES (%s, %s, %s, %s)
                        """,
                        [matricule, nom_complet, poste, code_atelier],
                    )
                    request.session['succes_personnel'] = f"Agent {matricule} ajouté."

                elif action == 'modifier_personnel':
                    id_pers = int(request.POST['id_personnel'])
                    matricule = request.POST['matricule'].strip().upper()
                    nom_complet = request.POST['nom_complet'].strip()
                    poste = request.POST['poste'].strip()
                    code_atelier = request.POST.get('code_atelier', '').strip().upper() or None
                    cursor.execute(
                        """
                        UPDATE module_personnel
                        SET matricule = %s, nom_complet = %s, poste = %s, code_atelier = %s
                        WHERE id_personnel = %s
                        """,
                        [matricule, nom_complet, poste, code_atelier, id_pers],
                    )
                    request.session['succes_personnel'] = f"Agent #{id_pers} mis à jour."

                elif action == 'supprimer_personnel':
                    id_pers = int(request.POST['id_personnel'])
                    cursor.execute("DELETE FROM module_personnel WHERE id_personnel = %s", [id_pers])
                    request.session['succes_personnel'] = f"Agent #{id_pers} supprimé."

            return redirect('espace_personnel')
        except Exception as e:
            request.session['erreur_personnel'] = str(e)
            return redirect('espace_personnel')

    personnel_a_modifier = None
    with connection.cursor() as cursor:
        if request.GET.get('edit_personnel'):
            cursor.execute(
                """
                SELECT id_personnel, matricule, nom_complet, poste, code_atelier
                FROM module_personnel
                WHERE id_personnel = %s
                """,
                [int(request.GET['edit_personnel'])],
            )
            row = cursor.fetchone()
            if row:
                personnel_a_modifier = {
                    'id_personnel': row[0],
                    'matricule': row[1],
                    'nom_complet': row[2],
                    'poste': row[3],
                    'code_atelier': row[4],
                }

        cursor.execute(
            """
            SELECT p.id_personnel, p.matricule, p.nom_complet, p.poste, p.code_atelier, a.nom_atelier
            FROM module_personnel p
            LEFT JOIN module_atelier a ON a.code_atelier = p.code_atelier
            ORDER BY p.id_personnel DESC
            """
        )
        personnel_liste = [
            {
                'id_personnel': r[0],
                'matricule': r[1],
                'nom_complet': r[2],
                'poste': r[3],
                'code_atelier': r[4] or '-',
                'nom_atelier': r[5] or (r[4] or 'Non affecté'),
            }
            for r in cursor.fetchall()
        ]

        cursor.execute("SELECT code_atelier, nom_atelier FROM module_atelier ORDER BY code_atelier")
        ateliers_liste = [
            {'code_atelier': r[0], 'nom_atelier': r[1]}
            for r in cursor.fetchall()
        ]

    return render(request, 'usine/espace_personnel.html', {
        'role': _groupe_principal(request.user),
        'personnel': personnel_liste,
        'ateliers': ateliers_liste,
        'personnel_a_modifier': personnel_a_modifier,
        'erreur': erreur,
        'succes': succes,
    })


# ==========================================
# 4C. GESTION DE LA PRODUCTION
# ==========================================
@_roles_autorises('Admin', 'Responsable atelier', 'Production')
def espace_production(request):
    _assurer_tables_atelier_rh_prod()
    erreur = None
    succes = request.session.pop('succes_production', None)
    erreur_session = request.session.pop('erreur_production', None)
    if erreur_session:
        erreur = erreur_session

    if request.method == 'POST':
        action = request.POST.get('action')
        try:
            with connection.cursor() as cursor:
                if action == 'ajouter_production':
                    ref_lot = request.POST['reference_lot'].strip().upper()
                    code_atelier = request.POST.get('code_atelier', '').strip().upper() or None
                    qte = max(0, int(request.POST.get('quantite_prevue') or 0))
                    etat = request.POST.get('etat', 'En cours').strip() or 'En cours'
                    if not ref_lot:
                        raise ValueError("La référence du lot est obligatoire.")
                    cursor.execute(
                        """
                        INSERT INTO module_production (reference_lot, code_atelier, quantite_prevue, etat)
                        VALUES (%s, %s, %s, %s)
                        """,
                        [ref_lot, code_atelier, qte, etat],
                    )
                    request.session['succes_production'] = f"Ordre {ref_lot} ajouté."

                elif action == 'modifier_production':
                    id_prod = int(request.POST['id_production'])
                    ref_lot = request.POST['reference_lot'].strip().upper()
                    code_atelier = request.POST.get('code_atelier', '').strip().upper() or None
                    qte = max(0, int(request.POST.get('quantite_prevue') or 0))
                    etat = request.POST.get('etat', 'En cours').strip() or 'En cours'
                    cursor.execute(
                        """
                        UPDATE module_production
                        SET reference_lot = %s, code_atelier = %s, quantite_prevue = %s, etat = %s
                        WHERE id_production = %s
                        """,
                        [ref_lot, code_atelier, qte, etat, id_prod],
                    )
                    request.session['succes_production'] = f"Production #{id_prod} mise à jour."

                elif action == 'supprimer_production':
                    id_prod = int(request.POST['id_production'])
                    cursor.execute("DELETE FROM module_production WHERE id_production = %s", [id_prod])
                    request.session['succes_production'] = f"Production #{id_prod} supprimée."

            return redirect('espace_production')
        except Exception as e:
            request.session['erreur_production'] = str(e)
            return redirect('espace_production')

    production_a_modifier = None
    with connection.cursor() as cursor:
        if request.GET.get('edit_production'):
            cursor.execute(
                """
                SELECT id_production, reference_lot, code_atelier, quantite_prevue, etat
                FROM module_production
                WHERE id_production = %s
                """,
                [int(request.GET['edit_production'])],
            )
            row = cursor.fetchone()
            if row:
                production_a_modifier = {
                    'id_production': row[0],
                    'reference_lot': row[1],
                    'code_atelier': row[2],
                    'quantite_prevue': row[3],
                    'etat': row[4],
                }

        cursor.execute(
            """
            SELECT pr.id_production, pr.reference_lot, pr.code_atelier, a.nom_atelier, pr.quantite_prevue, pr.etat
            FROM module_production pr
            LEFT JOIN module_atelier a ON a.code_atelier = pr.code_atelier
            ORDER BY pr.id_production DESC
            """
        )
        productions_liste = [
            {
                'id_production': r[0],
                'reference_lot': r[1],
                'code_atelier': r[2] or '-',
                'nom_atelier': r[3] or (r[2] or 'Non affecté'),
                'quantite_prevue': r[4],
                'etat': r[5],
            }
            for r in cursor.fetchall()
        ]

        cursor.execute("SELECT code_atelier, nom_atelier FROM module_atelier ORDER BY code_atelier")
        ateliers_liste = [
            {'code_atelier': r[0], 'nom_atelier': r[1]}
            for r in cursor.fetchall()
        ]

    return render(request, 'usine/espace_production.html', {
        'role': _groupe_principal(request.user),
        'productions': productions_liste,
        'ateliers': ateliers_liste,
        'production_a_modifier': production_a_modifier,
        'erreur': erreur,
        'succes': succes,
    })