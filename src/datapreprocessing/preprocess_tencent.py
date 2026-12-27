"""Convert a Tencent Photo CDN trace into the CSV format used by the simulator.

Input:  whitespace-separated text without a header, from a file or a pipe, with
        the columns timestamp (YYYYMMDDHHMMSS), photo ID, image format, size
        category, return size, cache hit/miss, terminal type, response time
Output: headerless CSV with the columns timestamp,object_id,object_size
"""

import argparse
import hashlib
import sys
from datetime import datetime
from itertools import islice
from pathlib import Path

COLUMN_COUNT = 8
IMAGE_FORMATS = {"0", "5"}  # JPG and WebP
SIZE_CATEGORIES = {"l", "a", "o", "m", "c", "b"}


def parse_timestamp(text):
    """Parse YYYYMMDDHHMMSS."""
    # strptime() alone would also accept fewer digits.
    if len(text) != 14 or not text.isdecimal():
        raise ValueError(f"invalid timestamp {text!r}")
    try:
        return datetime.strptime(text, "%Y%m%d%H%M%S")
    except ValueError as error:
        raise ValueError(f"invalid timestamp {text!r}") from error


def is_sampled(key, sample_rate):
    """Decide from a stable hash, which is the same in every process."""
    digest = hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") % 100 < sample_rate


def sample_requests(source, destination, sample_rate, max_requests):
    """Copy the sampled requests from source to destination.

    Both arguments are open text files. Reads exactly max_requests lines and
    returns the summary statistics. A malformed line raises a ValueError.
    """
    object_ids = {}  # "photo_id image_format size_category" -> 1, 2, 3, ...
    first_sizes = []  # first observed size of object 1, 2, 3, ...
    changed_objects = set()  # IDs of objects seen with another size

    total_requests = 0
    invalid_format_requests = 0
    nonpositive_size_requests = 0
    valid_requests = 0
    sampled_requests = 0
    positive_bytes = 0
    valid_bytes = 0

    first_time = previous_time = previous_text = None
    elapsed = 0

    # islice() stops at the limit without waiting for another line.
    for line in islice(source, max_requests):
        total_requests += 1

        try:
            fields = line.split()
            if len(fields) != COLUMN_COUNT:
                raise ValueError(
                    f"expected {COLUMN_COUNT} columns, found {len(fields)}"
                )
            time_text, photo_id, image_format, category, size_text = fields[:5]

            # Many consecutive requests share a timestamp: parse it only once.
            if time_text != previous_text:
                time = parse_timestamp(time_text)
                if first_time is None:
                    first_time = time
                elif time < previous_time:
                    raise ValueError(
                        f"timestamp {time_text} is earlier than the previous "
                        f"one, {previous_text}"
                    )
                elapsed = int((time - first_time).total_seconds())
                previous_time, previous_text = time, time_text

            size = int(size_text)
            if size > 0:
                positive_bytes += size

            # A request that breaks both rules counts only as invalid format.
            if image_format not in IMAGE_FORMATS:
                invalid_format_requests += 1
                continue
            if category not in SIZE_CATEGORIES:
                raise ValueError(f"unknown size category {category!r}")
            if size <= 0:
                nonpositive_size_requests += 1
                continue
        except ValueError as error:
            raise ValueError(f"line {total_requests}: {error}") from error

        valid_requests += 1
        valid_bytes += size

        # Unambiguous, because split() leaves no spaces inside a field.
        key = f"{photo_id} {image_format} {category}"
        object_id = object_ids.get(key)
        if object_id is None:
            if not is_sampled(key, sample_rate):
                continue
            object_id = len(object_ids) + 1
            object_ids[key] = object_id
            first_sizes.append(size)

        first_size = first_sizes[object_id - 1]
        if size != first_size:
            changed_objects.add(object_id)

        destination.write(f"{elapsed},{object_id},{first_size}\n")
        sampled_requests += 1

    if total_requests < max_requests:
        raise ValueError(
            f"input ended after {total_requests:,} of {max_requests:,} "
            "requests: the stream was cut off, or --max-requests is larger "
            "than the trace"
        )

    unique_bytes = sum(first_sizes)

    return {
        "total_requests": total_requests,
        "invalid_format_requests": invalid_format_requests,
        "nonpositive_size_requests": nonpositive_size_requests,
        "valid_requests": valid_requests,
        "positive_bytes": positive_bytes,
        "valid_bytes": valid_bytes,
        "duration_seconds": elapsed,
        "sampled_requests": sampled_requests,
        "unique_objects": len(object_ids),
        "changed_objects": len(changed_objects),
        "unique_bytes": unique_bytes,
        "cache_capacity": unique_bytes // 100,
    }


def open_input(input_path):
    """Open the input file, or standard input for "-"."""
    if input_path == "-":
        return open(sys.stdin.fileno(), encoding="utf-8", closefd=False)
    return open(Path(input_path).expanduser(), encoding="utf-8")


def preprocess_tencent(
    input_path, output_path, sample_rate=5, max_requests=20_000_000
):
    """Sample a Tencent trace into a CSV file and return summary statistics."""
    output_path = Path(output_path).expanduser()

    if not 1 <= sample_rate <= 100:
        raise ValueError("--sample-rate must be from 1 to 100")
    if max_requests < 1:
        raise ValueError("--max-requests must be at least 1")
    if (
        input_path != "-"
        and Path(input_path).expanduser().resolve() == output_path.resolve()
    ):
        raise ValueError("input and output must be different files")

    # Write to a temporary file first, so a failed run never leaves a partial
    # trace at the output path.
    partial_path = output_path.with_name(output_path.name + ".partial")
    with open_input(input_path) as source:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(
                partial_path, "w", encoding="utf-8", newline=""
            ) as destination:
                stats = sample_requests(
                    source, destination, sample_rate, max_requests
                )
            partial_path.replace(output_path)
        finally:
            partial_path.unlink(missing_ok=True)

    return stats


def percentage(part, whole):
    return f"{100 * part / whole if whole else 0:.2f}%"


def print_summary(stats):
    total = stats["total_requests"]
    valid = stats["valid_requests"]
    sampled = stats["sampled_requests"]
    objects = stats["unique_objects"]
    changed = stats["changed_objects"]

    print("Filtering (does not depend on the sample rate)")
    print(f"  Total original requests:         {total:,}")
    print(f"  Invalid image format requests:   "
          f"{stats['invalid_format_requests']:,}")
    print(f"  Nonpositive size requests:       "
          f"{stats['nonpositive_size_requests']:,}")
    print(f"  Valid requests:                  {valid:,}")
    print(f"  Requests retained:               {percentage(valid, total)}")
    print(f"  Total positive response bytes:   {stats['positive_bytes']:,}")
    print(f"  Valid response bytes:            {stats['valid_bytes']:,}")
    print(f"  Response traffic retained:       "
          f"{percentage(stats['valid_bytes'], stats['positive_bytes'])}")
    print(f"  Trace duration:                  "
          f"{stats['duration_seconds']:,} seconds")
    print("Sampling")
    print(f"  Sampled requests:                {sampled:,}")
    print(f"  Original requests sampled:       {percentage(sampled, total)}")
    print(f"  Unique sampled objects:          {objects:,}")
    print(f"  Objects with changing sizes:     {changed:,} "
          f"({percentage(changed, objects)})")
    print(f"  Total normalized unique bytes:   {stats['unique_bytes']:,}")
    print(f"  Recommended cache capacity:      "
          f"{stats['cache_capacity']:,} bytes")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Preprocess a Tencent Photo CDN trace for the simulator."
    )
    parser.add_argument(
        "--input", required=True, help='input text file, or "-" for a pipe'
    )
    parser.add_argument(
        "--output", required=True, help="path to the processed CSV"
    )
    parser.add_argument(
        "--sample-rate",
        type=int,
        default=5,
        help="percentage of objects to keep, 1-100 (default: 5)",
    )
    parser.add_argument(
        "--max-requests",
        type=int,
        default=20_000_000,
        help="exact number of original requests to read; a shorter input is "
             "an error (default: 20000000)",
    )
    args = parser.parse_args(argv)

    try:
        stats = preprocess_tencent(
            args.input, args.output, args.sample_rate, args.max_requests
        )
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    print_summary(stats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
