# Third-party license inventory

This inventory was read from the installed distributions' `License-Expression`, `License`, and license classifiers on 2026-12-31. Versions exactly match the committed lockfiles. It is a provenance record, not legal advice.

Packages are **not vendored** in this source candidate. Their copyright and license texts remain in their respective package distributions. Anyone redistributing packages, a virtual environment, or a container must also include the applicable third-party notices and license texts. The optional `python:3.12-slim` base image and Docker/Node.js tooling retain their own licenses.

## Runtime lockfile: 13 packages

| Package | Version | License metadata |
|---|---|---|
| `annotated-doc` | `0.0.7` | MIT |
| `annotated-types` | `0.9.0` | MIT |
| `anyio` | `4.17.0` | MIT |
| `click` | `8.5.1` | BSD-3-Clause |
| `fastapi` | `0.135.1` | MIT |
| `h11` | `0.16.0` | MIT |
| `idna` | `3.22` | BSD-3-Clause |
| `pydantic` | `2.12.5` | MIT |
| `pydantic_core` | `2.41.5` | MIT |
| `starlette` | `1.11.2` | BSD-3-Clause |
| `typing-inspection` | `0.4.5` | MIT |
| `typing_extensions` | `4.16.0` | PSF-2.0 |
| `uvicorn` | `0.41.0` | BSD-3-Clause |

## Additional development-lockfile packages: 40

The development lockfile contains these 40 packages plus the 13 runtime packages above.

| Package | Version | License metadata |
|---|---|---|
| `ast_serialize` | `0.13.1` | MIT |
| `boolean.py` | `5.0` | BSD-2-Clause |
| `CacheControl` | `0.15.0` | Apache-2.0 |
| `certifi` | `2026.11.20` | MPL-2.0 |
| `charset-normalizer` | `3.5.3` | MIT |
| `cyclonedx-python-lib` | `11.14.0` | Apache-2.0 |
| `defusedxml` | `0.7.1` | PSFL |
| `filelock` | `4.7.0` | MIT |
| `greenlet` | `3.5.6` | MIT AND PSF-2.0 |
| `httpcore` | `1.0.9` | BSD-3-Clause |
| `httpx` | `0.28.0` | BSD-3-Clause |
| `iniconfig` | `2.3.1` | MIT |
| `librt` | `0.17.0` | MIT |
| `license-expression` | `30.4.4` | Apache-2.0 |
| `markdown-it-py` | `4.4.0` | MIT |
| `mdurl` | `0.1.2` | MIT |
| `msgpack` | `1.2.4` | Apache-2.0 |
| `mypy` | `2.5.0` | MIT |
| `mypy_extensions` | `1.2.0` | MIT |
| `packageurl-python` | `0.17.6` | MIT |
| `packaging` | `26.4` | Apache-2.0 OR BSD-2-Clause |
| `pathspec` | `1.1.1` | MPL-2.0 |
| `pip-requirements-parser` | `32.0.1` | MIT |
| `pip_api` | `0.0.35` | Apache-2.0 |
| `pip_audit` | `2.10.0` | Apache-2.0 |
| `platformdirs` | `4.16.0` | MIT |
| `playwright` | `1.58.0` | Apache-2.0 |
| `pluggy` | `1.7.0` | MIT |
| `py-serializable` | `2.2.0` | Apache-2.0 |
| `pyee` | `13.0.1` | MIT |
| `Pygments` | `2.21.1` | BSD-2-Clause |
| `pyparsing` | `3.3.4` | MIT |
| `pytest` | `9.0.3` | MIT |
| `requests` | `2.34.2` | Apache-2.0 |
| `rich` | `15.0.0` | MIT |
| `ruff` | `0.15.2` | MIT |
| `sortedcontainers` | `2.4.0` | Apache-2.0 |
| `tomli` | `2.5.0` | MIT |
| `tomli_w` | `1.2.0` | MIT |
| `urllib3` | `2.8.1` | MIT |

## Review result

- No runtime package metadata identifies a copyleft license. MPL-2.0 `certifi` and `pathspec` appear only in the development/audit dependency tree.
- MIT, BSD, Apache-2.0, PSF, and MPL notices must be preserved when the corresponding software is redistributed.
- The candidate's original code, documentation, synthetic content, and SVG artwork use the accompanying MIT `LICENSE`; third-party software is not relicensed by that file.
- Historical source files and prototype images are not included. See `NOTICE.md` for clean-room provenance.
