# About this build

This documentation was built on **2026-12-23 20:39 UTC** from commit 7d327e8 on branch main, for **foley 0.0.174** (from pyproject.toml).

#### NOTE
Nothing suggests a mismatch: the tree was clean at the commit above, and the documented version is the one on PyPI.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | 7d327e8920c6c66b73c35ac54e6353580f7a58e8 |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/reeleehq/foley        |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | reeleehq/foley                                                                |
| Run          | 51432465853                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | 7d327e8920c6c66b73c35ac54e6353580f7a58e8 (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.32  |
| Sphinx   | 9.1.1   |
| docutils | 0.22.4  |
| Python   | 3.12.16 |

## Configuration as resolved

|               |                                         |
|---------------|-----------------------------------------|
| theme         | auto (Sphinx theme pydata_sphinx_theme) |
| accent        | #7c397e                                 |
| api_generator | autosummary                             |
| ignore        | tests/, scrap/, examples/               |
| agent_outputs | true                                    |
| aggregates    | md                                      |
| ai_artifacts  | true                                    |

## Package on PyPI

Latest release: 0.0.174, the same as the documented version.

## Reproduce

```bash
git clone https://github.com/reeleehq/foley && cd foley
git checkout 7d327e8920c6c66b73c35ac54e6353580f7a58e8
pip install "epythet==0.2.32"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
