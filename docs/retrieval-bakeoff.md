# Retrieval Bake-off

## Objective

Compare keyword retrieval and whole-file retrieval on the project's glossary to determine the simplest sufficient retrieval method.

## Corpus

GLOSSARY.md — 119 words.

## Method

The following commands were executed:

```bash
grep -in "BMR" GLOSSARY.md
grep -in "cache efficiency" GLOSSARY.md
cat GLOSSARY.md
grep -in "BMR" GLOSSARY.md | wc -w
grep -in "cache efficiency" GLOSSARY.md | wc -w
wc -w GLOSSARY.md
```

## Results

| Method | Query | Words retrieved | Result |
|---|---|---:|---|
| grep | BMR | 44 | Partial information |
| grep | cache efficiency | 0 | No information |
| Whole file | Entire glossary | 119 | Complete information |

## Observations

Keyword retrieval reduced the retrieved context by approximately 63% when searching for BMR. However, it missed the actual BMR definition because the definition did not contain the search term.

Searching for cache efficiency returned no results, demonstrating the limitation of exact keyword matching.

Whole-file retrieval provided all glossary definitions and ambiguity rules.

## Decision

Use whole-file retrieval for the glossary because it is small and its complete context is useful.

Use grep as an initial retrieval method for larger repository files, followed by reading relevant sections when necessary.

BM25 and RAG are not currently justified by the size of the corpus.

## Limitations

Word count was used as a proxy for context size rather than exact token count. The experiment evaluated one document and two search terms, not the entire repository.