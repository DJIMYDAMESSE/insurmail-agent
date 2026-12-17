# InsurMail Agent

**Agent IA de traitement du courrier entrant pour un cabinet d'assurance**, connecté à Microsoft 365 (Outlook, SharePoint) et orchestré avec n8n.

L'agent lit les e-mails des clients, masque leurs données personnelles, classe chaque demande (sinistre, devis, réclamation, résiliation, attestation), extrait les informations utiles, range les pièces jointes dans SharePoint et prépare une réponse. **Aucune réponse ne part sans la validation d'un gestionnaire.** Chaque action est tracée dans un journal d'audit infalsifiable, et un tableau de bord suit le temps gagné, la fiabilité et le coût d'usage du LLM.

![CI](https://github.com/DJIMYDAMESSE/insurmail-agent/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Licence](https://img.shields.io/badge/licence-MIT-green)

![Tableau de bord](docs/dashboard.png)

---

## Le problème

Dans un cabinet d'assurance, une boîte mail partagée reçoit chaque jour des dizaines de messages très différents. Un gestionnaire doit les lire, comprendre la demande, retrouver le contrat, enregistrer les pièces jointes au bon endroit et rédiger un accusé de réception. Ces tâches répétitives prennent de 5 à 15 minutes par mail.

## Ce que fait l'agent

| Étape | Détail |
|---|---|
| 1. Lecture | Récupère les mails non lus d'une boîte Outlook (Microsoft Graph) ou reçoit les mails envoyés par n8n |
| 2. RGPD | Remplace les noms, e-mails, téléphones, IBAN, numéros de sécurité sociale et plaques par des jetons **avant** tout envoi au LLM |
| 3. Analyse IA | Classe la demande et extrait le numéro de contrat, la date, le montant, le type de bien et l'urgence (OpenAI, Claude ou mode local sans clé) |
| 4. Qualité | Vérifie les champs obligatoires par type de demande, la cohérence des dates, le format et la taille des pièces jointes |
| 5. Classement | Range les pièces jointes dans SharePoint : `type/année/contrat/date_type_contrat_fichier` |
| 6. Brouillon | Prépare une réponse à partir de modèles validés, en demandant les informations manquantes |
| 7. Validation humaine | Place le brouillon dans une file priorisée par niveau de risque ; le gestionnaire le modifie, le valide ou le refuse |
| 8. Suivi | Journal d'audit chaîné par SHA-256, temps gagné, tokens, coût, taux d'acceptation des brouillons |

## Architecture

```mermaid
flowchart LR
    A[Boîte Outlook partagée] -->|déclencheur| N[n8n]
    N -->|POST /process| API[API FastAPI]
    A -.->|Microsoft Graph| AG
    API --> AG[InboxAgent]
    AG --> P[Masquage RGPD]
    P --> L[LLM : OpenAI / Claude / local]
    L --> Q[Contrôles qualité]
    Q --> S[(SharePoint)]
    Q --> V[File de validation]
    V -->|gestionnaire| D[Tableau de bord]
    D -->|réponse validée| A
    AG --> DB[(SQLite : audit, indicateurs)]
    N -->|risque élevé| T[Alerte aux gestionnaires]
```

```
src/insurmail_agent/
├── agent.py            orchestration du traitement et de la validation
├── privacy.py          masquage des données personnelles
├── llm.py              classification et extraction (mock, OpenAI, Anthropic)
├── rules.py            règles de qualité, de classement et de risque
├── replies.py          modèles de réponse
├── storage.py          SQLite : mails traités, actions, audit chaîné, indicateurs
├── api.py              API REST + droits d'accès
├── dashboard.html      tableau de bord de validation
├── cli.py              ligne de commande
└── connectors/
    ├── local.py        démo sur des dossiers (simule Outlook et SharePoint)
    └── graph.py        Outlook + SharePoint via Microsoft Graph
n8n/insurmail_workflow.json   workflow n8n à importer
data/                         12 mails fictifs et leurs pièces jointes
tests/                        23 tests (pytest)
```

## Démarrage rapide (5 minutes, sans compte Microsoft ni clé API)

Prérequis : Python 3.10 ou plus et Git.

```bash
git clone https://github.com/DJIMYDAMESSE/insurmail-agent.git
cd insurmail-agent

python -m venv .venv
# Windows : .venv\Scripts\activate      macOS / Linux : source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env        # Windows : copy .env.example .env
```

Lancer la démo :

```bash
insurmail run          # traite les 12 mails fictifs de data/sample_emails
insurmail serve        # ouvre l'API et le tableau de bord
```

Ouvrez http://127.0.0.1:8000, saisissez la clé `demo-key`, puis validez ou refusez les brouillons. Les pièces jointes classées apparaissent dans `output/sharepoint/` et les réponses envoyées dans `output/outbox/`.

Autres commandes :

```bash
insurmail evaluate     # précision de la classification sur les mails annotés
insurmail metrics      # temps gagné, tokens, coût, taux d'acceptation...
insurmail reset        # remet la démo à zéro
pytest                 # lance les tests
```

La documentation interactive de l'API est disponible sur http://127.0.0.1:8000/docs.

## Utiliser un vrai LLM

Dans `.env` :

```ini
LLM_PROVIDER=openai          # ou anthropic
LLM_MODEL=gpt-4o-mini        # ou claude-haiku-4-5
OPENAI_API_KEY=sk-...        # ou ANTHROPIC_API_KEY=...
```

puis `pip install -e ".[openai]"` (ou `".[anthropic]"`). Le LLM ne reçoit que le texte masqué. Le coût réel est calculé à partir des tokens renvoyés par l'API et du tarif `LLM_COST_PER_1K_TOKENS`.

## Brancher Microsoft 365

1. Dans le portail Entra ID, créez une inscription d'application avec un secret client.
2. Accordez les permissions d'application **Mail.ReadWrite**, **Mail.Send** et **Sites.Selected**, puis le consentement administrateur.
3. Limitez l'accès à la seule boîte partagée avec une *Application Access Policy* Exchange, et donnez à l'application un accès en écriture au seul site SharePoint du courrier (moindre privilège).
4. Renseignez dans `.env` : `CONNECTOR=graph`, `MS_TENANT_ID`, `MS_CLIENT_ID`, `MS_CLIENT_SECRET`, `MS_MAILBOX` et `MS_SHAREPOINT_SITE_ID`.

## Orchestration avec n8n

Le fichier `n8n/insurmail_workflow.json` contient le workflow : déclencheur Outlook → préparation du mail → appel de l'agent → alerte aux gestionnaires si le risque est élevé.

```bash
docker compose up --build    # agent sur :8000, n8n sur :5678
```

Dans n8n : *Workflows → Import from file*, choisissez le fichier, puis reliez vos identifiants Microsoft Outlook aux nœuds « Nouveau mail Outlook » et « Alerter les gestionnaires ». Les paramètres des nœuds peuvent varier selon votre version de n8n.

## Sécurité et RGPD

- **Minimisation** : le corps des mails n'est jamais stocké en base, seulement le résumé et les données métier.
- **Pseudonymisation** avant l'appel au LLM ; la table de correspondance reste en local.
- **Validation humaine** de toute réponse ; les résiliations, réclamations et montants élevés sont classés en risque élevé.
- **Droits d'accès** : clé de service pour n8n (soumission uniquement) et clés nominatives pour les gestionnaires (validation, audit).
- **Traçabilité** : chaque événement est enregistré avec son auteur dans un journal chaîné par empreintes SHA-256 ; toute modification est détectée.
- **Pièces jointes** : liste blanche de formats et taille maximale.
- **Secrets** : dans `.env`, exclu de Git.

## Indicateurs suivis

| Indicateur | Calcul |
|---|---|
| Temps gagné | temps de traitement manuel estimé par type de mail, moins le temps de relecture |
| Fiabilité | confiance moyenne, mails avec anomalie, taux de brouillons acceptés, brouillons modifiés avant envoi |
| Coût d'usage | tokens consommés × tarif du modèle, total et par mail |
| Conformité | données personnelles masquées, intégrité du journal d'audit |

Sur les 12 mails fictifs fournis, le classifieur local par règles classe correctement 12 mails sur 12 et le traitement prend quelques millisecondes par mail. Ce jeu de données est volontairement petit et sert à la démonstration ; les performances doivent être mesurées sur de vrais mails (annotés) avant toute mise en production.

## Pistes d'amélioration

- Lecture du contenu des pièces jointes (OCR des constats et factures).
- Recherche du contrat dans le système de gestion à partir du nom du client.
- Réponses rédigées par le LLM à partir des modèles, avec garde-fous.
- Authentification des gestionnaires via Entra ID au lieu des clés.

## Auteur

**Djimy Damesse NANKENG** – Ingénieur IA & Data · [LinkedIn](https://www.linkedin.com/in/djimy-damesse-nankeng-307b96224) · [GitHub](https://github.com/DJIMYDAMESSE)

Projet sous licence MIT. Toutes les données de `data/` sont fictives.
