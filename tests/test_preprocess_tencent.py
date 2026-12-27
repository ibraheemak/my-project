"""Checks on src/datapreprocessing/preprocess_tencent.py.

Every trace here is synthetic and lives in a temporary directory.
"""

import os
import subprocess
import sys

import pytest

from datapreprocessing import preprocess_tencent as tencent

START = "20160201164604"
A = "00d5ad99b04d0865c7db2ae4a2f634d6c7a7933d"
B = "11d5ad99b04d0865c7db2ae4a2f634d6c7a7933d"


def row(photo=A, image_format="5", category="m", size=100, time=START):
    return f"{time} {photo} {image_format} {category} {size} 1 PC 2\n"


@pytest.fixture
def paths(tmp_path):
    return tmp_path / "trace.txt", tmp_path / "new/folder/trace.csv"


def process(paths, rows, sample_rate=100, max_requests=None):
    """Process the rows. Return the statistics and the CSV rows."""
    source, output = paths
    source.write_text("".join(rows))
    stats = tencent.preprocess_tencent(
        source, output, sample_rate, max_requests or len(rows)
    )
    csv = [
        tuple(int(value) for value in line.split(","))
        for line in output.read_text().splitlines()
    ]
    return stats, csv


def command(output, *arguments):
    return [
        sys.executable, tencent.__file__,
        "--input", "-", "--output", str(output), *arguments,
    ]


def assert_no_output(output):
    assert not output.exists()
    assert not list(output.parent.glob("*.partial"))


# Object identity and sizes


def test_an_object_is_a_photo_in_one_format_and_size_category(paths):
    _, csv = process(paths, [
        row(),
        row(image_format="0"),  # same photo, other format
        row(category="b"),      # same photo, other size category
        row(photo=B),
        row(category="b"),
        row(),
        row(image_format="0"),
    ])
    assert [object_id for _, object_id, _ in csv] == [1, 2, 3, 4, 3, 1, 2]


def test_the_first_size_is_used_for_later_requests(paths):
    stats, csv = process(paths, [
        row(size=100), row(photo=B, size=70), row(size=999), row(size=5),
        row(photo=B, size=70),
    ])
    assert csv == [(0, 1, 100), (0, 2, 70), (0, 1, 100), (0, 1, 100),
                   (0, 2, 70)]
    # The size is not part of the identity, and one object counts once.
    assert stats["unique_objects"] == 2
    assert stats["changed_objects"] == 1
    assert stats["unique_bytes"] == 170


# Sampling


def test_the_sampling_hash_never_changes():
    # Fixed expectations: another hash would select another trace.
    kept = [n for n in range(100) if tencent.is_sampled(f"{n:040x} 5 m", 5)]
    assert kept == [60, 89]


def test_sampling_keeps_every_request_of_a_selected_object(paths):
    photos = [f"{number:040x}" for number in range(300)]
    stats, csv = process(paths, [row(p) for p in photos] * 3, sample_rate=20)

    kept = [p for p in photos if tencent.is_sampled(f"{p} 5 m", 20)]
    assert 0 < len(kept) < len(photos)
    # Sampling comes first, so the IDs have no gaps.
    assert [i for _, i, _ in csv] == list(range(1, len(kept) + 1)) * 3
    assert stats["unique_objects"] == len(kept)
    assert stats["valid_requests"] == 900


def test_every_process_gives_the_same_output(tmp_path):
    rows = "".join(row(f"{n % 200:040x}", size=n + 1) for n in range(1000))
    outputs = []
    for seed in ("1", "2"):
        output = tmp_path / f"{seed}.csv"
        subprocess.run(
            command(output, "--sample-rate", "20", "--max-requests", "1000"),
            input=rows, text=True, check=True, stdout=subprocess.DEVNULL,
            env={**os.environ, "PYTHONHASHSEED": seed},
        )
        outputs.append(output.read_bytes())
    assert outputs[0] == outputs[1] != b""


# Filtering and statistics


def test_filtering_and_sampling_statistics(paths, capsys):
    source, output = paths
    source.write_text("".join([
        row(size=1000),
        row(size=300, image_format="3"),
        row(size=0),
        row(size=-7),
        row(size=0, image_format="x"),  # breaks both rules, counted once
        row(size=500, photo=B),
        row(size=1200, time="20160201164704"),
        row(size=40, image_format="3", time="20160201164714"),
    ]))
    assert tencent.main([
        "--input", str(source), "--output", str(output),
        "--sample-rate", "100", "--max-requests", "8",
    ]) == 0
    assert output.read_bytes() == b"0,1,1000\n0,2,500\n60,1,1000\n"
    assert capsys.readouterr().out == """\
Filtering (does not depend on the sample rate)
  Total original requests:         8
  Invalid image format requests:   3
  Nonpositive size requests:       2
  Valid requests:                  3
  Requests retained:               37.50%
  Total positive response bytes:   3,040
  Valid response bytes:            2,700
  Response traffic retained:       88.82%
  Trace duration:                  70 seconds
Sampling
  Sampled requests:                3
  Original requests sampled:       37.50%
  Unique sampled objects:          2
  Objects with changing sizes:     1 (50.00%)
  Total normalized unique bytes:   1,500
  Recommended cache capacity:      15 bytes
"""


def test_the_capacity_is_rounded_down(paths):
    stats, _ = process(paths, [row(size=199)])
    assert stats["cache_capacity"] == 1


def test_filtering_statistics_do_not_depend_on_the_sample_rate(paths):
    rows = [row(f"{n:040x}", size=n, image_format=str(n % 6))
            for n in range(300)]
    names = (
        "total_requests", "invalid_format_requests",
        "nonpositive_size_requests", "valid_requests", "positive_bytes",
        "valid_bytes", "duration_seconds",
    )
    low, _ = process(paths, rows, sample_rate=1)
    high, _ = process(paths, rows, sample_rate=100)
    assert [low[name] for name in names] == [high[name] for name in names]
    assert low["sampled_requests"] < high["sampled_requests"]


# Timestamps and order


@pytest.mark.parametrize("first, second, elapsed", [
    ("20160201164604", "20160201164604", 0),
    ("20160201164659", "20160201164700", 1),
    ("20160201165959", "20160201170000", 1),
    ("20160201235959", "20160202000000", 1),
    ("20160131235959", "20160201000000", 1),
    ("20160228235959", "20160301000000", 86401),  # 2016 has a 29 February
    ("20161231235959", "20170101000001", 2),
])
def test_time_boundaries(paths, first, second, elapsed):
    stats, csv = process(paths, [row(time=first), row(time=second)])
    assert [time for time, _, _ in csv] == [0, elapsed]
    assert stats["duration_seconds"] == elapsed


def test_time_starts_at_the_first_original_request(paths):
    # The first request is discarded, but still sets time zero.
    _, csv = process(paths, [
        row(image_format="9"), row(time="20160201164609"),
    ])
    assert csv == [(5, 1, 100)]


def test_request_order_is_preserved(paths):
    sizes = [30, 10, 20]
    _, csv = process(paths, [row(f"{s:040x}", size=s) for s in sizes])
    assert [size for _, _, size in csv] == sizes


# Malformed input


@pytest.mark.parametrize("bad, message", [
    ("\n", "expected 8 columns, found 0"),
    (row().replace(" PC", ""), "expected 8 columns, found 7"),
    (row().replace(" PC", " PC x"), "expected 8 columns, found 9"),
    (row(time="2016020116460"), "invalid timestamp"),
    (row(time="20160231000000"), "invalid timestamp"),
    (row(time="2016020116460x"), "invalid timestamp"),
    (row(time="20160201164603"), "earlier than the previous"),
    (row(size="big"), "invalid literal"),
    (row(category="z"), "unknown size category 'z'"),
])
def test_malformed_records_stop_the_run(paths, bad, message):
    with pytest.raises(ValueError, match=f"line 2: .*{message}"):
        process(paths, [row(), bad, row()])
    assert_no_output(paths[1])


# The request limit and incomplete input


def test_the_limit_counts_requests_before_filtering(paths):
    stats, csv = process(
        # The line after the limit is malformed, but never processed.
        paths, [row(image_format="9"), row(size=0), row(), "bad\n"],
        max_requests=3,
    )
    assert stats["total_requests"] == 3
    assert csv == [(0, 1, 100)]


def test_an_endless_pipe_stops_at_the_limit(tmp_path):
    output = tmp_path / "trace.csv"
    with subprocess.Popen(
        ["yes", row().strip()],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    ) as producer:
        result = subprocess.run(
            command(output, "--sample-rate", "100", "--max-requests", "1000"),
            stdin=producer.stdout, capture_output=True, text=True, timeout=30,
        )
    assert result.returncode == 0
    assert result.stderr == ""
    assert output.read_text() == "0,1,100\n" * 1000


@pytest.mark.parametrize("received", [
    "",
    row(),
    row() + row()[:30],  # cut off in the middle of a line
])
def test_a_cut_off_pipe_leaves_no_output(tmp_path, received):
    output = tmp_path / "trace.csv"
    result = subprocess.run(
        command(output, "--max-requests", "3"),
        input=received, capture_output=True, text=True,
    )
    assert result.returncode == 1
    assert result.stdout == ""
    assert "input ended after" in result.stderr or "line 2" in result.stderr
    assert_no_output(output)


def test_a_failed_run_keeps_the_previous_output(paths):
    process(paths, [row()])
    with pytest.raises(ValueError, match="input ended after 1 of 2"):
        process(paths, [row()], max_requests=2)
    assert paths[1].read_text() == "0,1,100\n"


@pytest.mark.parametrize("arguments, message", [
    (("--sample-rate", "0"), "--sample-rate must be from 1 to 100"),
    (("--sample-rate", "101"), "--sample-rate must be from 1 to 100"),
    (("--max-requests", "0"), "--max-requests must be at least 1"),
    ((), "No such file"),
])
def test_bad_arguments_are_rejected(paths, capsys, arguments, message):
    source, output = paths
    assert tencent.main([
        "--input", str(source), "--output", str(output), *arguments,
    ]) == 1
    assert message in capsys.readouterr().err
    assert not output.parent.exists()
