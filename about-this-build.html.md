# About this build

This documentation was built on **2026-12-18 10:04 UTC** from commit caf7a1a on branch main, for **foley 0.0.173** (from pyproject.toml).

#### WARNING
The documentation and the package may be misaligned:

- The documented version (0.0.173) is behind the latest release on PyPI (0.0.174): `pip install foley` gives newer code than these docs describe.

## Source

|                     |                                          |
|---------------------|------------------------------------------|
| Commit              | caf7a1a3e8a915ac74c570a7f077b3297537363e |
| Branch              | main                                     |
| Tags at this commit | none                                     |
| Working tree        | clean                                    |
| Remote              | https://github.com/reeleehq/foley        |

## Continuous integration

|              |                                                                               |
|--------------|-------------------------------------------------------------------------------|
| Repository   | reeleehq/foley                                                                |
| Run          | 50271727302                                                                   |
| Ref          | refs/heads/main                                                               |
| Event commit | caf7a1a3e8a915ac74c570a7f077b3297537363e (in the history of the built commit) |

## Tools

|          |         |
|----------|---------|
| epythet  | 0.2.26  |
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

Latest release: 0.0.174, newer than the documented version (0.0.173).

## Reproduce

```bash
git clone https://github.com/reeleehq/foley && cd foley
git checkout caf7a1a3e8a915ac74c570a7f077b3297537363e
pip install "epythet==0.2.26"
epythet quickstart . --ignore tests/ scrap/ examples/
```

The same data, for machines: build_info.json (schema version 1).
