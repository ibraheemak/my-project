# CDN trace datasets

This document describes the request traces used in this project: where they come
from, how they are split and preprocessed, and how to reproduce them. Terms such
as *byte capacity*, *unique bytes* and *evaluation* are defined in
[GLOSSARY.md](../GLOSSARY.md). The experimental rules are in
[docs/spec.md](../docs/spec.md).

Policy performance results are deliberately not reported here.

## 1. Sources

| Workload | Provider | Content | Source |
|---|---|---|---|
| Wikimedia Text | Wikimedia | Wikipedia pages, one cache server | [2019/text](https://analytics.wikimedia.org/published/datasets/caching/2019/text/) |
| Wikimedia Upload | Wikimedia | Media files, one cache server | [2019/upload](https://analytics.wikimedia.org/published/datasets/caching/2019/upload/) |
| Tencent Photo 1 | Tencent | Photos | [tencentPhoto1.sort.zst](https://cache-datasets.s3.amazonaws.com/cache_dataset_txt/2018_tencentPhoto/tencentPhoto1.sort.zst) |

Field descriptions come from the
[Wikimedia caching dataset page](https://wikitech.wikimedia.org/wiki/Analytics/Data_Lake/Traffic/Caching)
and the
[Tencent README](https://cache-datasets.s3.amazonaws.com/cache_dataset_txt/2018_tencentPhoto/tencentPhoto_README).
The Tencent trace was published with:

> Ke Zhou et al. *Demystifying Cache Policies for Photo Stores at Scale: A
> Tencent Case Study.* ICS 2018. DOI:
> [10.1145/3205289.3205299](https://doi.org/10.1145/3205289.3205299)

**Why these datasets.** They are public, come from production caches, and give
the three values the simulator needs for every request: time, object and size.
Together they allow two different questions about generalization.

**Provider and workload are different things.** A *provider* operates the
system; a *workload* is one kind of traffic on it. Text and Upload are two
workloads from one provider. Tencent is a second provider, so only Tencent
tests a policy on traffic from an independent source.



## 2. Experimental split

| Set | Traces | Folder | Purpose |
|---|---|---|---|
| Training | Wikimedia Text, days 00–06 | `data/train/` | Feedback during the policy search |
| Validation | Wikimedia Text, days 07–09 | `data/validation/` | Select the final policy after the search |
| Supplementary test | Wikimedia Text, days 10–13 | `data/test/` | Generalization to later days |
| Supplementary test | Wikimedia Upload, day 00 | `data/test/` | Generalization to another workload |
| **Official test** | **Tencent Photo 1** | `data/test/` | Generalization to an independent provider |

**Official and supplementary tests.** The specification requires a test set from
a source not used for training or validation. Only Tencent meets this
requirement, so only Tencent decides the success criteria. The Wikimedia tests
are reported separately and must not be averaged into the official result.

**Chronological separation.** Each Wikimedia file holds 24 hours of traffic. The
Text split keeps the days in order, so policies are developed on earlier days
and checked on later ones. The timestamps confirm that days 00–06 are
consecutive. For later days, the order is inferred from the file numbers.

**Preventing leakage.** The search uses training traces only. Validation is used
after the search ends, and each test trace once, after the final policy is
chosen. No decision may be revised because of a test result.



## 3. Dataset statistics

| Dataset | Traces | Sampled requests |
|---|---:|---:|
| Wikimedia Text, training | 7 | 4,054,575 |
| Wikimedia Text, validation | 3 | 1,742,929 |
| Wikimedia Text, supplementary test | 4 | 2,269,222 |
| Wikimedia Upload, supplementary test | 1 | 5,760,272 |
| Tencent Photo, official test | 1 | 1,001,846 |
| **Total** | **16** | **14,828,844** |

## 4. Preprocessing

Two scripts produce the same output format:

| Script | Input |
|---|---|
| [preprocess_trace.py](../src/datapreprocessing/preprocess_trace.py) | Wikimedia Text and Upload (gzip-compressed TSV) |
| [preprocess_tencent.py](../src/datapreprocessing/preprocess_tencent.py) | Tencent Photo (plain text, from a file or a pipe) |

### Rules shared by all datasets

| Decision | Reason | Limitation |
|---|---|---|
| Keep about 5% of **objects**, with all their requests | Sampling single requests would remove some repeats of an object, making it look less popular and its reuse distances wrong | The share of requests kept is not exactly 5%. A few popular or large objects can shift the results, and not every property of the original workload is preserved |
| Decide by object ID, not at random | The same input always gives the same sample | Assumes the hash values are evenly spread |
| Keep the original request order | Eviction decisions depend on order | Timestamps have a resolution of one second. Requests within a second keep their file order |
| Use each object's first observed size for all its requests in that trace | The simulator sees one constant size per object, without using future information | Real size changes are lost. Response size also stands in for object size |
| Read line by line | The original traces are too large to load whole | Memory still grows with the number of **sampled** objects |

Both scripts write to a temporary file and replace the output only on success. A
malformed row stops the run and reports its line number.

### Wikimedia

The format is detected from the header, and any other header is rejected:

| Format | Columns |
|---|---|
| Text | `relative_unix`, `hashed_host_path_query`, `response_size`, `time_firstbyte` |
| Upload | `relative_unix`, `hashed_path_query`, `image_type`, `response_size`, `time_firstbyte` |

- **Object ID:** the original signed integer, which is already a salted hash. It
  may be negative.
- **Sampling:** an object is kept if `object_id % 100 < 5`. Python's `%` never
  returns a negative result here; C and Java may.
- **Unused columns:** `image_type` and `time_firstbyte`.
- **Sizes:** negative sizes stop the run. Zero is accepted, but does not occur in
  the training traces.

### Tencent

- **Object ID:** one photo can be served in several versions, so an object is
  the combination `(photo_id, image_format, size_category)`. In the first
  1,000,000 requests, 28,609 of the 725,696 photo IDs appeared in more than one
  format, and 71,869 in more than one size category.
- **Sampling:** the combination is hashed with BLAKE2b, and kept if
  `hash % 100 < 5`. Python's built-in `hash()` is unsuitable because it changes
  between processes.
- **Numbering:** sampled objects are numbered 1, 2, 3, ... in order of first
  appearance. The numbers have no meaning outside their own trace.
- **Filtering:** image formats other than 0 (JPG) and 5 (WebP) are discarded, as
  the Tencent README instructs. So are sizes of zero or less, which cannot
  represent a cached object.
- **Timestamps:** `YYYYMMDDHHMMSS` is converted to seconds since the first
  original request. A decreasing timestamp stops the run.
- **Memory:** about 250 bytes per sampled object, measured on synthetic data.

## 5. CSV format

The files have no header row and three integer columns:

| Column | Name | Unit | Meaning |
|---:|---|---|---|
| 1 | `timestamp` | seconds | Wikimedia: since the start of the dataset, so day 01 begins at 86,400. Tencent: since the first request of the trace |
| 2 | `object_id` | none | Identifies an object within its trace |
| 3 | `object_size` | bytes | First observed response size of the object |

Illustrative example, not real data:

```csv
0,1,24560
0,2,66271
1,1,24560
```

Object 1 is requested at 0 and 1 seconds, and object 2 at 0 seconds.

## 6. Byte capacity

Each trace has its own byte capacity, 1% of its unique bytes after size
normalization:

```text
cache_size_bytes = floor(unique_normalized_bytes / 100)
```

| Training trace | Byte capacity |
|---|---:|
| Day 00 | 32,645,572 |
| Day 01 | 28,924,967 |
| Day 02 | 31,424,996 |
| Day 03 | 34,600,978 |
| Day 04 | 34,977,442 |
| Day 05 | 35,817,309 |
| Day 06 | 34,777,707 |

The preprocessing scripts print this value. It is stored explicitly in
[configs/ground.yaml](../configs/ground.yaml) and never recalculated during an
evaluation. Every trace starts with an empty cache, and LRU and the candidate
policy receive the same byte capacity on that trace.

The unique bytes are those of the *sampled* trace, so these capacities are far
smaller than 1% of the original traffic would require.

## 7. Sampling rate and runtime

The specification limits one evaluation over all training traces to 30 seconds.

**Measured:** one benchmark of the starting policy and LRU on all seven training
traces took **11.438 seconds**, about 38% of the limit.

**Decision:** 5% keeps about 4 million training requests and leaves roughly 18
seconds of margin. The margin matters because candidate policies run as Python
code for every request, and a more complex policy will take longer.

This is a single measurement of one policy on one machine. It does not guarantee
that later candidates finish in time, and other sampling rates were not
benchmarked.

## 8. The Tencent test trace

| Property | Value |
|---|---:|
| Original requests read (first part of the trace) | 20,000,000 |
| Valid requests | 19,908,491 (99.54%) |
| Positive response bytes kept by filtering | 100% (as reported, to two decimals) |
| Sampled requests | 1,001,846 |
| Unique sampled objects | 617,767 |
| Sampled objects with changing sizes | 848 (0.14%) |
| Unique bytes after normalization | 18,580,580,908 |
| Byte capacity | 185,805,809 |
| Duration | 3,864 seconds |

The original dataset is about 65 GiB. Only its first 20 million requests are
used, because of limited storage and processing time.

**Limitations.** The trace covers about 64 minutes. It does not represent the
whole Tencent dataset or a full daily cycle, and long-term reuse is not visible.
The official result therefore rests on one trace from one short period.

## 9. Reproduction

Requirements: `uv`, `curl`, and `zstd` for Tencent (on macOS:
`brew install zstd`). Run all commands from the repository root, in Bash or Zsh.
The Wikimedia downloads need about 3 GB.

### Download Wikimedia

The original files stay outside the repository:

```sh
RAW="$HOME/Downloads"
TEXT_URL="https://analytics.wikimedia.org/published/datasets/caching/2019/text"
UPLOAD_URL="https://analytics.wikimedia.org/published/datasets/caching/2019/upload"

for day in 00 01 02 03 04 05 06 07 08 09 10 11 12 13; do
  curl -fL "$TEXT_URL/cache-t-$day.gz" -o "$RAW/cache-t-$day.gz"
done

curl -fL "$UPLOAD_URL/cache-u-00.gz" -o "$RAW/cache-u-00.gz"
```

### Preprocess Wikimedia

```sh
RAW="$HOME/Downloads"

preprocess() {
  uv run --locked python src/datapreprocessing/preprocess_trace.py \
    --input "$1" --output "$2" --sample-rate 5
}

# Training
for day in 00 01 02 03 04 05 06; do
  preprocess "$RAW/cache-t-$day.gz" "data/train/wikimedia_text_$day.csv"
done

# Validation
for day in 07 08 09; do
  preprocess "$RAW/cache-t-$day.gz" "data/validation/wikimedia_text_$day.csv"
done

# Supplementary tests
for day in 10 11 12 13; do
  preprocess "$RAW/cache-t-$day.gz" "data/test/wikimedia_text_$day.csv"
done
preprocess "$RAW/cache-u-00.gz" "data/test/wikimedia_upload_00.csv"
```

### Stream and preprocess Tencent

Nothing but the final CSV is stored:

```sh
curl -fsSL \
"https://cache-datasets.s3.amazonaws.com/cache_dataset_txt/2018_tencentPhoto/tencentPhoto1.sort.zst" \
| zstd -dc \
| uv run --locked python src/datapreprocessing/preprocess_tencent.py \
    --input - \
    --output data/test/tencent_photo_01.csv \
    --sample-rate 5 \
    --max-requests 20000000
echo "curl, zstd, script: $pipestatus"   # in Bash: ${PIPESTATUS[*]}
```

The script stops reading at the request limit, which closes the pipe. An error
such as `curl: (23) Failure writing output` is then expected. **The last exit
code decides:** 0 means that all requested lines were read. If the download
fails early, the script exits with 1 and writes no output file.

Do not use `set -o pipefail`, which reports a successful run as failed, or
`curl --retry`, which could send the start of the file into the pipe again.

### Verify the CSV files

This checks the column count, time order, constant object sizes and positive
sizes, and recalculates the byte capacity:

```sh
verify() {
  awk -F, '
    NF != 3 || $3 <= 0        { bad++ }
    NR > 1 && $1 + 0 < last   { bad++ }
    ($2 in size) && size[$2] != $3 { bad++ }
    !($2 in size)             { size[$2] = $3; objects++; bytes += $3 }
                              { last = $1 + 0 }
    END { printf "%s: requests=%d objects=%d capacity=%d problems=%d\n",
          FILENAME, NR, objects, int(bytes / 100), bad }
  ' "$1"
}

for file in data/train/*.csv; do verify "$file"; done
```

Expect `problems=0`, capacities equal to section 6, and requests that add up to
4,054,575. Only the project owner should run `verify` on files in
`data/validation/` or `data/test/`, and never in an agent session.

### Check that held-out data is excluded from Git

```sh
# Prints the .gitignore rule that matches each path.
git check-ignore -v data/validation/example.csv data/test/example.csv

# Must print nothing: no file in these folders is tracked.
git ls-files data/validation data/test
```

## 10. Git and dataset isolation

| Data | Location | Git |
|---|---|---|
| Training CSV files | `data/train/` | Intended to be tracked (about 97 MB in total) |
| Validation and test CSV files | `data/validation/`, `data/test/` | Ignored through `.gitignore` during the search |
| Original compressed files | Outside the repository | Never added |

[configs/ground.yaml](../configs/ground.yaml) lists only the seven training
traces.

**Git exclusion is not isolation.** An ignored file can still be read by any
program on the computer. The specification requires the sandbox to deny the agent
access to `data/validation/` and `data/test/`, confirmed by a canary check
before the search. **This has not yet been verified.** The check should also
cover the folder with the original downloads, which contains the same validation
and test traffic.
