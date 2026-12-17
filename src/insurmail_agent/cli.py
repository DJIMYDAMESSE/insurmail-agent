"""Ligne de commande.

python -m insurmail_agent run        traite la boîte de réception
python -m insurmail_agent serve      lance l'API et le tableau de bord (http://127.0.0.1:8000)
python -m insurmail_agent evaluate   mesure la précision de la classification sur les mails annotés
python -m insurmail_agent metrics    affiche les indicateurs (temps gagné, coûts...)
python -m insurmail_agent reset      efface la base et les dossiers de sortie de la démo
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
from collections import Counter
from pathlib import Path

from .agent import InboxAgent
from .config import Settings, get_settings
from .connectors import build_connector
from .llm import build_llm
from .privacy import mask_pii
from .storage import Store


def build_agent(settings: Settings | None = None) -> InboxAgent:
    settings = settings or get_settings()
    return InboxAgent(
        settings,
        Store(settings.db_path),
        build_connector(settings),
        build_llm(settings.llm_provider, settings.llm_model),
    )


def cmd_run(_: argparse.Namespace) -> None:
    agent = build_agent()
    results = agent.process_inbox()
    if not results:
        print("Aucun nouveau mail à traiter.")
        return
    print(f"{len(results)} mail(s) traité(s) avec le LLM « {agent.llm.name} » :\n")
    for r in results:
        flag = "⚠ " + "; ".join(r.quality_issues) if r.quality_issues else "OK"
        print(
            f"- {r.email_id:<10} {r.category.value:<12} confiance {r.confidence:.0%}  "
            f"pièces classées : {len(r.filed_paths)}  contrôles : {flag}"
        )
    print("\nLes brouillons de réponse attendent une validation : lancez « serve » puis ouvrez le tableau de bord.")


def cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    from .api import create_app

    uvicorn.run(create_app(build_agent()), host=args.host, port=args.port)


def cmd_evaluate(_: argparse.Namespace) -> None:
    settings = get_settings()
    llm = build_llm(settings.llm_provider, settings.llm_model)
    files = sorted(settings.local_inbox_dir.glob("*.json"))
    total, correct, errors = 0, 0, Counter()
    for file in files:
        raw = json.loads(file.read_text(encoding="utf-8"))
        expected = raw.get("expected_category")
        if not expected:
            continue
        name = raw.get("from_name", "")
        analysis = llm.analyze(mask_pii(raw["subject"], [name]).text, mask_pii(raw["body"], [name, *name.split()]).text)
        total += 1
        if analysis.category.value == expected:
            correct += 1
        else:
            errors[f"{expected} → {analysis.category.value}"] += 1
    if not total:
        print("Aucun mail annoté (champ expected_category).")
        return
    print(f"LLM « {llm.name} » : {correct}/{total} mails bien classés ({correct / total:.0%}).")
    for err, n in errors.most_common():
        print(f"  erreur {err} : {n}")


def cmd_metrics(_: argparse.Namespace) -> None:
    settings = get_settings()
    print(json.dumps(Store(settings.db_path).metrics(), ensure_ascii=False, indent=2))


def cmd_reset(_: argparse.Namespace) -> None:
    settings = get_settings()
    for path in (settings.db_path,):
        Path(path).unlink(missing_ok=True)
    for folder in (settings.local_sharepoint_dir, settings.local_outbox_dir):
        shutil.rmtree(folder, ignore_errors=True)
    print("Démo réinitialisée.")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s : %(message)s")
    parser = argparse.ArgumentParser(prog="insurmail", description="Agent IA de traitement des e-mails d'assurance")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="traiter la boîte de réception").set_defaults(func=cmd_run)
    serve = sub.add_parser("serve", help="lancer l'API et le tableau de bord")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(func=cmd_serve)
    sub.add_parser("evaluate", help="mesurer la précision de la classification").set_defaults(func=cmd_evaluate)
    sub.add_parser("metrics", help="afficher les indicateurs").set_defaults(func=cmd_metrics)
    sub.add_parser("reset", help="réinitialiser la démo").set_defaults(func=cmd_reset)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
