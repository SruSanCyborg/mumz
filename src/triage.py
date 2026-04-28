import argparse
import json
from .router import triage
from .gift_finder import find_gift


def main():
    p = argparse.ArgumentParser(description="Mumzworld Triage Engine + Gift Finder")
    p.add_argument("query", help="Parent query or gift request (in quotes)")
    p.add_argument("--age", type=int, default=None, help="Child age in months (triage mode only)")
    p.add_argument("--lang", choices=["en", "ar"], default="en")
    p.add_argument("--mode", choices=["triage", "gift"], default="triage")
    args = p.parse_args()

    if args.mode == "gift":
        result = find_gift(args.query, args.lang)
    else:
        if args.age is None:
            p.error("--age is required for triage mode")
        result = triage(args.query, args.age, args.lang)

    print(json.dumps(result.model_dump(), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
