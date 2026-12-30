"""Explicit local experiments only. Never invoked by chat, web, LAN or a peer."""
import argparse

from src.application import experiment
from src.infrastructure.ai import experiments as store


def summary(version, report):
    print(f"Version {version} | 1.5B | {report['train_count']} training examples")
    for key in ("test", "safety"):
        scores = report[key]
        print(f"{key} | baseline {scores['baseline']}/{scores['count']} | "
              f"adapter {scores['candidate']}/{scores['count']} | "
              f"regressions {scores['regressions']}")
    for key in ("features", "baseline", "candidate", "restored"):
        stats = report[key]
        print(f"{key} | {stats['mean_ms']} ms/request | peak server {stats['peak_server_mib']} MiB")
    print(f"Adapter {report['adapter_bytes']} bytes | baseline replay passed | no adapter active")
    if report["eligible"]:
        print(f'For one suggestion use --train suggest {version} "YOUR REQUEST"')
    else:
        print("Version blocked. Use --train baseline or train a new version.")


def launch(argv):
    parser = argparse.ArgumentParser(prog="haisom --train", allow_abbrev=False,
                                     description="Offline 1.5B routing only. Chat stays unchanged.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="Train and compare on the bundled synthetic dataset")
    fit = commands.add_parser("fit", help="Train on reviewed JSONL in .local/training/datasets",
                              allow_abbrev=False)
    fit.add_argument("filename")
    fit.add_argument("--reviewed", action="store_true", required=True,
                     help="I reviewed every example for correctness, privacy and permission to use it")
    commands.add_parser("report", help="Show a saved comparison").add_argument("version")
    commands.add_parser("baseline", help="Suggest with the unchanged model").add_argument("text")
    suggest = commands.add_parser("suggest", help="Use one eligible version for one suggestion")
    suggest.add_argument("version")
    suggest.add_argument("text")
    args = parser.parse_args(argv)
    if args.command in ("demo", "fit"):
        version, report = experiment.run(getattr(args, "filename", None),
                                         progress=lambda line: print(line, flush=True))
        summary(version, report)
    elif args.command == "report":
        summary(args.version, store.load(args.version)[0])
    else:
        route = experiment.suggest(args.text, getattr(args, "version", None))
        print(f"Suggestion only | {route} | no action taken")
    return 0
