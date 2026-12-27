"""Convert a Wikimedia CDN trace into the CSV format used by the simulator.

Input:  gzip-compressed TSV with a header row. The header decides whether it is
        a Wikimedia Text or a Wikimedia Upload trace (see FORMATS).
Output: headerless CSV with the columns timestamp,object_id,object_size
"""

import argparse
import gzip
import sys
import zlib
from pathlib import Path

# The columns of each supported format, in file order.
FORMATS = {
    "Wikimedia Text": [
        "relative_unix",
        "hashed_host_path_query",
        "response_size",
        "time_firstbyte",
    ],
    "Wikimedia Upload": [
        "relative_unix",
        "hashed_path_query",
        "image_type",
        "response_size",
        "time_firstbyte",
    ],
}
# In every format, the first two columns are the timestamp and the object ID.
# Only the position of the size differs.
SIZE_COLUMN = "response_size"


def sample_rate_type(value):
    """Parse --sample-rate as an integer from 1 to 100."""
    try:
        rate = int(value)
    except ValueError:
        rate = None

    if rate is None or not 1 <= rate <= 100:
        raise argparse.ArgumentTypeError(
            f"must be an integer from 1 to 100, got {value!r}"
        )

    return rate


def detect_format(header):
    """Return the name of the format that has exactly these columns."""
    for name, columns in FORMATS.items():
        if header == columns:
            return name

    supported = "; ".join(
        f"{name} ({', '.join(columns)})" for name, columns in FORMATS.items()
    )
    raise ValueError(f"unsupported header: {header}. Supported: {supported}")


def parse_row(line, line_number, column_count, size_index):
    """Return (timestamp, object_id, size) as integers."""
    fields = line.rstrip("\r\n").split("\t")

    if len(fields) != column_count:
        raise ValueError(
            f"line {line_number}: expected {column_count} columns, "
            f"found {len(fields)}"
        )

    try:
        timestamp = int(fields[0])
        object_id = int(fields[1])
        size = int(fields[size_index])
    except ValueError as error:
        raise ValueError(f"line {line_number}: {error}") from error

    if size < 0:
        raise ValueError(f"line {line_number}: negative response size {size}")

    return timestamp, object_id, size


def sample_requests(source, destination, sample_rate):
    """Copy the sampled requests from source to destination.

    Both arguments are open text files. Returns the summary statistics.
    """
    header = source.readline().rstrip("\r\n").split("\t")
    trace_format = detect_format(header)
    column_count = len(header)
    size_index = header.index(SIZE_COLUMN)

    first_sizes = {}  # object ID -> first observed size
    total_requests = 0
    sampled_requests = 0

    for line_number, line in enumerate(source, start=2):
        timestamp, object_id, size = parse_row(
            line, line_number, column_count, size_index
        )
        total_requests += 1

        # In Python, % 100 is always 0-99, even for negative IDs.
        if object_id % 100 >= sample_rate:
            continue

        # Stores the size on the first request, then keeps returning it.
        size = first_sizes.setdefault(object_id, size)
        destination.write(f"{timestamp},{object_id},{size}\n")
        sampled_requests += 1

    unique_bytes = sum(first_sizes.values())

    return {
        "trace_format": trace_format,
        "total_requests": total_requests,
        "sampled_requests": sampled_requests,
        "unique_objects": len(first_sizes),
        "unique_bytes": unique_bytes,
        "cache_capacity": unique_bytes // 100,
    }


def preprocess_trace(input_path, output_path, sample_rate=5):
    """Sample a gzip trace into a CSV file and return summary statistics."""
    input_path = Path(input_path).expanduser()
    output_path = Path(output_path).expanduser()

    if not 1 <= sample_rate <= 100:
        raise ValueError("sample_rate must be from 1 to 100")
    if not input_path.is_file():
        raise ValueError(f"input file does not exist: {input_path}")
    if input_path.resolve() == output_path.resolve():
        raise ValueError("input and output must be different files")

    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Write to a temporary file first, so a failed run never leaves a partial
    # trace at the output path.
    partial_path = output_path.with_name(output_path.name + ".partial")
    try:
        with (
            gzip.open(input_path, "rt", encoding="utf-8") as source,
            open(partial_path, "w", encoding="utf-8", newline="") as destination,
        ):
            stats = sample_requests(source, destination, sample_rate)

        partial_path.replace(output_path)
    finally:
        partial_path.unlink(missing_ok=True)

    return stats


def print_summary(stats):
    total = stats["total_requests"]
    sampled = stats["sampled_requests"]
    percentage = 100 * sampled / total if total else 0

    print(f"Trace format:               {stats['trace_format']}")
    print(f"Total original requests:    {total:,}")
    print(f"Sampled requests:           {sampled:,}")
    print(f"Requests retained:          {percentage:.2f}%")
    print(f"Unique sampled objects:     {stats['unique_objects']:,}")
    print(f"Total unique bytes:         {stats['unique_bytes']:,}")
    print(f"Recommended cache capacity: {stats['cache_capacity']:,} bytes")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Preprocess a Wikimedia Text or Upload trace."
    )
    parser.add_argument(
        "--input", required=True, help="path to the original .gz file"
    )
    parser.add_argument(
        "--output", required=True, help="path to the processed CSV"
    )
    parser.add_argument(
        "--sample-rate",
        type=sample_rate_type,
        default=5,
        help="percentage of object IDs to keep, 1-100 (default: 5)",
    )
    args = parser.parse_args(argv)

    try:
        stats = preprocess_trace(args.input, args.output, args.sample_rate)
    except (OSError, EOFError, zlib.error, ValueError) as error:
        # EOFError and zlib.error: truncated or corrupted gzip data.
        print(f"error: {error}", file=sys.stderr)
        return 1

    print_summary(stats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
