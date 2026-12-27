"""Checks on src/datapreprocessing/preprocess_trace.py.

Every trace here is synthetic and lives in a temporary directory.
"""

import gzip

import pytest

from datapreprocessing import preprocess_trace as preprocessing

TEXT = "Wikimedia Text"
UPLOAD = "Wikimedia Upload"
HEADERS = {
    TEXT: "relative_unix\thashed_host_path_query\tresponse_size"
          "\ttime_firstbyte\n",
    UPLOAD: "relative_unix\thashed_path_query\timage_type\tresponse_size"
            "\ttime_firstbyte\n",
}
BOTH_FORMATS = pytest.mark.parametrize("trace_format", [TEXT, UPLOAD])

# (timestamp, object ID, size). At 5%, IDs with ID % 100 from 0 to 4 are kept.
REQUESTS = [
    (0, 104, 5000),
    (0, -96, 700),    # -96 % 100 is 4, so it is kept
    (1, 105, 9),      # 5: dropped
    (1, 104, 999),    # kept with the first size, 5000
    (2, -1, 5),       # 99: dropped
    (3, -100, 1000),
    (3, -96, 80),     # kept with the first size, 700
    (4, 203, 0),
]
EXPECTED_CSV = (
    "0,104,5000\n0,-96,700\n1,104,5000\n3,-100,1000\n3,-96,700\n4,203,0\n"
)
EXPECTED_STATS = {
    "total_requests": 8,
    "sampled_requests": 6,
    "unique_objects": 4,
    "unique_bytes": 6700,
    "cache_capacity": 67,
}


def rows(trace_format, requests=REQUESTS):
    # The image type is a number here, so using the wrong column would show.
    image_type = "77\t" if trace_format == UPLOAD else ""
    return "".join(
        f"{timestamp}\t{object_id}\t{image_type}{size}\t1.83E-4\n"
        for timestamp, object_id, size in requests
    )


@pytest.fixture
def paths(tmp_path):
    return tmp_path / "trace.gz", tmp_path / "new/folder/trace.csv"


def write_trace(path, text):
    with gzip.open(path, "wt", encoding="utf-8") as file:
        file.write(text)


def run_cli(paths, *arguments):
    source, output = paths
    return preprocessing.main(
        ["--input", str(source), "--output", str(output), *arguments]
    )


def assert_fails(paths, capsys, message):
    """The run fails with a clear error and leaves no output behind."""
    assert run_cli(paths) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert message in captured.err
    assert not paths[1].exists()
    assert not list(paths[1].parent.glob("*.partial"))


@BOTH_FORMATS
def test_both_formats_give_the_same_csv_and_statistics(paths, trace_format):
    write_trace(paths[0], HEADERS[trace_format] + rows(trace_format))
    stats = preprocessing.preprocess_trace(*paths)
    assert stats == {"trace_format": trace_format, **EXPECTED_STATS}
    assert paths[1].read_bytes() == EXPECTED_CSV.encode()


@BOTH_FORMATS
def test_the_summary_shows_the_format_and_statistics(
    paths, capsys, trace_format
):
    write_trace(paths[0], HEADERS[trace_format] + rows(trace_format))
    assert run_cli(paths) == 0
    assert capsys.readouterr().out == (
        f"Trace format:               {trace_format}\n"
        "Total original requests:    8\n"
        "Sampled requests:           6\n"
        "Requests retained:          75.00%\n"
        "Unique sampled objects:     4\n"
        "Total unique bytes:         6,700\n"
        "Recommended cache capacity: 67 bytes\n"
    )


@BOTH_FORMATS
def test_the_sample_rate_is_applied(paths, trace_format):
    write_trace(paths[0], HEADERS[trace_format] + rows(trace_format))
    assert run_cli(paths, "--sample-rate", "1") == 0
    assert paths[1].read_text() == "3,-100,1000\n"
    assert run_cli(paths, "--sample-rate", "100") == 0
    assert len(paths[1].read_text().splitlines()) == len(REQUESTS)


@pytest.mark.parametrize("image_type", ["jpeg", "", "-"])
def test_the_image_type_is_ignored(paths, image_type):
    write_trace(
        paths[0], HEADERS[UPLOAD] + f"7\t-96\t{image_type}\t300\t1.0E-4\n"
    )
    assert run_cli(paths) == 0
    assert paths[1].read_text() == "7,-96,300\n"


@pytest.mark.parametrize("header", [
    "",
    "a\tb\n",
    HEADERS[TEXT].replace("\t", ","),
    # The Text ID column with the Upload layout.
    HEADERS[UPLOAD].replace("hashed_path_query", "hashed_host_path_query"),
    # The right columns in another order.
    "relative_unix\thashed_path_query\tresponse_size\timage_type"
    "\ttime_firstbyte\n",
    # No header at all.
    rows(TEXT),
])
def test_unsupported_headers_are_rejected(paths, capsys, header):
    write_trace(paths[0], header + rows(TEXT))
    assert_fails(paths, capsys, "unsupported header")


@pytest.mark.parametrize("trace_format, row, message", [
    (TEXT, rows(UPLOAD, [(1, 100, 5)]), "line 3: expected 4 columns, found 5"),
    (UPLOAD, rows(TEXT, [(1, 100, 5)]), "line 3: expected 5 columns, found 4"),
    (TEXT, "1\t100\tbig\t1.0E-4\n", "line 3: invalid literal"),
    (UPLOAD, "1\t100\tjpeg\tbig\t1.0E-4\n", "line 3: invalid literal"),
    (TEXT, rows(TEXT, [(1, 100, -5)]), "line 3: negative response size"),
    (UPLOAD, rows(UPLOAD, [(1, 100, -5)]), "line 3: negative response size"),
])
def test_bad_rows_are_rejected(paths, capsys, trace_format, row, message):
    good = rows(trace_format, [(0, 100, 5)])
    write_trace(paths[0], HEADERS[trace_format] + good + row)
    assert_fails(paths, capsys, message)


def test_a_truncated_file_is_rejected(paths, capsys):
    write_trace(paths[0], HEADERS[UPLOAD] + rows(UPLOAD))
    paths[0].write_bytes(paths[0].read_bytes()[:-12])
    assert_fails(paths, capsys, "ended before")
