"""Command line: python -m backup {run,list,status,restore,schedule}"""
import argparse
import json
import sys

from dotenv import load_dotenv

from . import core


def main(argv=None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(prog="python -m backup", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run", help="back up now")
    commands.add_parser("list", help="list backups on Google Drive")
    commands.add_parser("status", help="show the last success and failure")
    commands.add_parser("schedule", help="watch for commit-triggered backups (started by gunicorn.conf.py)")
    restore = commands.add_parser("restore", help="restore a backup")
    restore.add_argument("name", nargs="?", default="latest", help="file name from `list`")
    restore.add_argument("--replace", action="store_true", help="overwrite a database that has data")
    restore.add_argument("--target", help="write to this file instead of the app database")
    args = parser.parse_args(argv)

    try:
        if args.command == "run":
            return 0 if core.run_backup() else 2
        if args.command == "list":
            print("\n".join(core.list_backups()) or "No backups yet.")
        elif args.command == "status":
            print(json.dumps(core.read_status(), indent=2))
        elif args.command == "restore":
            core.restore(args.name, args.target, args.replace)
        else:
            core.schedule()
    except Exception as error:
        print(f"Error: {core.redact(str(error))}", file=sys.stderr)
        return 1  # never 3 or 4: gunicorn would treat those as a worker boot failure
    return 0


if __name__ == "__main__":
    sys.exit(main())
