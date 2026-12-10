"""Write a synthetic SGX Titan market-data feed to a pcap file.

    python -m tools.synth_titan_feed --out feed.pcap [--seed N] [--events N] [--gaps N] ...

The same seed always gives the same file.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sw.pktio import pcap
from tools.synth_titan_feed.feed import Config, build, records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True, help="pcap file to write")
    defaults = Config()
    for name in ("seed", "events", "instruments", "gaps", "duplicates", "reorders", "heartbeats"):
        parser.add_argument(f"--{name}", type=int, default=getattr(defaults, name))
    parser.add_argument("--group", default=defaults.group, help="multicast group")
    parser.add_argument("--port", type=int, default=defaults.port, help="UDP port")
    args = parser.parse_args(argv)
    config = Config(
        seed=args.seed,
        events=args.events,
        instruments=args.instruments,
        gaps=args.gaps,
        duplicates=args.duplicates,
        reorders=args.reorders,
        heartbeats=args.heartbeats,
        group=args.group,
        port=args.port,
    )
    feed = build(config)
    count = pcap.write(args.out, records(feed, config))
    print(
        f"synth_titan_feed: {count} packets, {len(feed.messages)} messages to {args.out} "
        f"(dropped {len(feed.dropped)}, duplicated {len(feed.duplicated)}, "
        f"reordered {len(feed.reordered)})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
