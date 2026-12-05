# Gestion d'usine — projet commun

Application Django (Python) : stocks, maintenance, incidents, personnel, ateliers et production.

## Lancer le projet

```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py donnees_demo        (facultatif : crée quelques données d'exemple)
python manage.py runserver
```

Puis ouvrir http://127.0.0.1:8000/ et créer un compte via « Créer un nouveau compte »
(le rôle choisi décide des pages accessibles). L'administration est sur `/admin/`
(`python manage.py createsuperuser` pour créer un compte administrateur).

## Base de données

- Par défaut : SQLite (aucune installation).
- PostgreSQL : créer une base **vide** (`CREATE DATABASE gestion_usine;`), puis définir
  les variables d'environnement avant `migrate` (PowerShell) :

```
$env:DB_PASSWORD = "mot_de_passe_postgres"
$env:DB_NAME = "gestion_usine"      # facultatif (valeur par défaut)
$env:DB_USER = "postgres"           # facultatif (valeur par défaut)
```

Les mots de passe ne sont jamais écrits dans le code. Django crée toutes les tables :
il n'y a plus de script SQL à exécuter.

## Organisation du code

| Partie | Modèles | Pages |
|---|---|---|
| Stocks / maintenance / incidents | Fournisseur, Piece, AchatPiece, Nomenclature, TypeIncident, Incident, Maintenance, ConsommerPiece | `/stocks/`, `/maintenance/`, `/responsable/` |
| Production / personnel / ateliers | Equipe, Operateur, Atelier, LigneFabrication, Machine, Produit, LotProduction | `/ateliers/`, `/personnel/`, `/production/` |

Les deux parties se rejoignent à deux endroits :
`Incident.lot` -> `LotProduction` et `Maintenance.machine` -> `Machine`.

## Tests

```
python manage.py test
```
