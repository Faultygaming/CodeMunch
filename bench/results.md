# codemunch benchmark - results

Repo: `codemunch`
Index: 1 files indexed, 28 skipped, 1125 ms

**Headline:** median savings = **80.2%** (mean 73.3%, p95 99.9%)
Pass criterion: median >= 85%. Result: FAIL

| id | tool | bytes_returned | bytes_baseline | savings | ms |
|---|---|--:|--:|--:|--:|
| sym-1 | search_symbols | 5007 | 35724 | 86.0% | 0 |
| sym-2 | search_symbols | 3742 | 28895 | 87.0% | 0 |
| sym-3 | search_symbols | 2449 | 11018 | 77.8% | 0 |
| sym-4 | search_symbols | 9878 | 20783 | 52.5% | 0 |
| sym-5 | search_symbols | 1760 | 30047 | 94.1% | 0 |
| sym-6 | search_symbols | 1324 | 16252 | 91.9% | 16 |
| src-1 | get_symbol_source | 5545 | 5490 | -1.0% | 0 |
| src-2 | get_symbol_source | 8634 | 8247 | -4.7% | 0 |
| fout-1 | get_file_outline | 2282 | 8374 | 72.7% | 0 |
| fout-2 | get_file_outline | 2343 | 5490 | 57.3% | 16 |
| fout-3 | get_file_outline | 2679 | 8247 | 67.5% | 0 |
| fout-4 | get_file_outline | 3701 | 10135 | 63.5% | 0 |
| fout-5 | get_file_outline | 437 | 1450 | 69.9% | 0 |
| rout-1 | get_repo_outline | 841 | 768992 | 99.9% | 0 |
| rout-2 | get_repo_outline | 825 | 768992 | 99.9% | 0 |
| rout-3 | get_repo_outline | 796 | 768992 | 99.9% | 0 |
| ref-1 | find_references | 2225 | 30566 | 92.7% | 14 |
| ref-2 | find_references | 2476 | 28895 | 91.4% | 0 |
| ref-3 | find_references | 2184 | 11018 | 80.2% | 16 |
| ctx-1 | get_context_bundle | 6630 | 37883 | 82.5% | 16 |
| ctx-2 | get_context_bundle | 9372 | 42237 | 77.8% | 0 |

## Honesty note
This measures **bytes returned by the tool** vs **bytes you would have read with full-file access** to answer the same query. It does NOT measure end-to-end Claude tokens, which include system prompt overhead, tool-call framing, and any subsequent file reads the model still does. Token estimate `bytes/4` is a rough heuristic; real tokens differ.