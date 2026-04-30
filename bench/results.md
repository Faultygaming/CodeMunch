# codemunch benchmark - results

Repo: `C:\VSCode\codextrader`
Index: 0 files indexed, 319 skipped, 561 ms

**Headline:** median savings = **97.8%** (mean 84.1%, p95 99.7%)
Pass criterion: median >= 85%. Result: PASS

| id | tool | bytes_returned | bytes_baseline | savings | ms |
|---|---|--:|--:|--:|--:|
| sym-1 | search_symbols | 425 | 13413 | 96.8% | 16 |
| sym-2 | search_symbols | 7103 | 372458 | 98.1% | 0 |
| sym-3 | search_symbols | 1555 | 683883 | 99.8% | 0 |
| sym-4 | search_symbols | 15476 | 944963 | 98.4% | 0 |
| sym-5 | search_symbols | 8290 | 1098353 | 99.2% | 16 |
| sym-6 | search_symbols | 15607 | 1481720 | 98.9% | 0 |
| sym-7 | search_symbols | 560 | 270140 | 99.8% | 16 |
| sym-8 | search_symbols | 20270 | 1880814 | 98.9% | 0 |
| src-1 | get_symbol_source | 1317 | 2923 | 54.9% | 14 |
| src-2 | get_symbol_source | 3195 | 34064 | 90.6% | 0 |
| src-3 | get_symbol_source | 21529 | 22913 | 6.0% | 0 |
| fout-1 | get_file_outline | 8812 | 215308 | 95.9% | 0 |
| fout-2 | get_file_outline | 12675 | 34064 | 62.8% | 0 |
| fout-3 | get_file_outline | 5613 | 17557 | 68.0% | 0 |
| fout-4 | get_file_outline | 2616 | 3694 | 29.2% | 0 |
| fout-5 | get_file_outline | 1687 | 5937 | 71.6% | 0 |
| rout-1 | get_repo_outline | 8163 | 3142583 | 99.7% | 0 |
| rout-2 | get_repo_outline | 8213 | 3142583 | 99.7% | 0 |
| rout-3 | get_repo_outline | 8233 | 3142583 | 99.7% | 0 |
| ref-1 | find_references | 12298 | 944963 | 98.7% | 47 |
| ref-2 | find_references | 24549 | 1098353 | 97.8% | 30 |
| ref-3 | find_references | 6256 | 288995 | 97.8% | 46 |
| ref-4 | find_references | 407 | 13413 | 97.0% | 46 |
| ctx-1 | get_context_bundle | 1576 | 13413 | 88.3% | 47 |
| ctx-2 | get_context_bundle | 22583 | 50053 | 54.9% | 14 |

## Honesty note
This measures **bytes returned by the tool** vs **bytes you would have read with full-file access** to answer the same query. It does NOT measure end-to-end Claude tokens, which include system prompt overhead, tool-call framing, and any subsequent file reads the model still does. Token estimate `bytes/4` is a rough heuristic; real tokens differ.