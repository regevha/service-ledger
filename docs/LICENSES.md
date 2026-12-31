# ServiceLedger: licences and permission to use

Review of the whole repository, written 2026-12-14 at the owner's request ("I would like this check regarding permission to use and licensing on all parts of the service ledger application, not just what was added right now"; "if there is a licensing issue, it should be documented clearly"). It replaces the report-photos write-up (`docs/features/report-photos/LICENSES.md`), whose findings are folded in below.

This is a record of the licences as their files and package metadata state them, checked on the branch `docs-licence-review` (base: commit `2561c03`). It is not legal advice. The commands are under "How to repeat this check" at the end.

"Shipped product" means what users get: the server image built from `backend/Dockerfile` (API, worker, built frontend) and the web app that image serves to browsers. "Tests and dev tooling" means everything that only runs on developer machines or in CI.

## Summary

**The shipped product has no licence that forbids its use, its commercial use or its internal deployment.** Every component that ships is under a permissive licence (MIT, BSD, Apache 2.0, ISC, PSF, OFL for the fonts) or a weak copyleft one (LGPL, MPL) used unmodified and dynamically linked. Nothing in the shipped product is under GPL, AGPL, SSPL, a non-commercial licence or an unknown licence.

What still needs doing:

1. **Notices missing from the built web app (shipped product, small fix).** The licences of React, the IBM Plex fonts and, once the browser face check is switched on, the onnxruntime WebAssembly file ask that their copyright and licence text travel with every copy. The built app sends those files to every browser but carries no notices file for React or the fonts, and the onnxruntime third-party notices (issue #495) are still missing.
2. **Vendor documents in the public repository (not shipped; owner to decide).** Two folders hold third-party vendor documents and a run record that were not opened for this review under the privacy rule. No permission or licence for publishing them is recorded in the repository, and the repository is public.
3. **Test faces: a question mark (tests only).** The synthetic faces in the face-check test photos are published under MIT by the dataset author, but the model that generated them carries a non-commercial licence.
4. **Copyleft parts of the server image (no issue while the image stays in-house).** The server image contains LGPL libraries (psycopg2, FFmpeg inside OpenCV, a few system libraries) and the GPL programs of the Debian base image. Their conditions apply only when the image itself is handed to someone else, which the internal Azure deployment does not do.

Items 2 to 4 do not affect running the app. Item 1 is a missing file, not a restriction.

## Problems found

| # | What it is | What the licence restricts or asks | Shipped product or tests only | Suggested fix |
|---|---|---|---|---|
| 1 | The built web app (`frontend/dist`, served by the API) contains React, react-dom and scheduler (MIT) and 78 IBM Plex font files (SIL Open Font License 1.1). The minifier strips the licence comments: the built JavaScript has no `@license` or copyright line. The font files carry the copyright line and a link to the OFL in their metadata, but not the licence text. | MIT: keep the copyright and permission notice "in all copies or substantial portions". OFL 1.1: each copy of the fonts must contain the copyright notice and the licence, as a text file or readable metadata. Neither restricts use. | **Shipped.** Whether serving a web app to colleagues' browsers counts as giving out copies is not settled by the files; the safe reading is that it does. | Add one `THIRD-PARTY-NOTICES.txt` to the built app with the MIT notices of the runtime npm packages and the OFL text of IBM Plex (from `node_modules/@fontsource/*/LICENSE`). A file in `frontend/public/` is copied into `dist/` as is; a short script can regenerate it from `package-lock.json`. |
| 1b | onnxruntime third-party notices (issue #495, carried over from the report-photos write-up). The WebAssembly file of `onnxruntime-web` 1.31.1 contains code from other projects, listed in `ThirdPartyNotices.txt` of the onnxruntime repository at tag `v1.31.1`. The npm package does not include that file. | Those licences ask that their notices travel with the code. | **Shipped once the browser face check is switched on.** Today `frontend/src/photoFaces.ts` is not imported by any screen, so a build of this branch contains neither onnxruntime nor its WebAssembly file (checked: no `onnxruntime` or `ort-wasm` in the built bundle). The face model and its two licence files in `public/face-detector/` already ship. | Add `ThirdPartyNotices.txt` from tag `v1.31.1` beside the model in `frontend/public/face-detector/` (or fold it into the notices file of item 1) before the browser check goes live. |
| 2 | `docs/live-runs/` (1 file, Markdown) and `frontend/tests/e2e/fixtures/` (4 files: 3 PDF, 1 Python) are in the public repository and in its history. The project rules describe the PDFs as vendor documents. They were **not opened, listed or read** for this review, under the privacy rule. | Unknown from the repository: neither folder has a licence or permission file. A vendor's service documents are normally the vendor's copyright, and publishing copies in a public repository is redistribution, which needs the copyright holder's permission. The privacy rule also exists because they may hold customer or contract details. | **Tests and docs only.** Neither folder reaches the server image (`.dockerignore` excludes `docs` and everything in `frontend/` except `dist`) or the built app. But GitHub serves them to anyone. | The owner should either record the vendor's permission to publish them, or move them out of the public repository (a private repository, private storage that CI reads with a secret) and remove them from the git history. The same decision applies to the run record in `docs/live-runs/`. |
| 3 | Five test photos with synthetic faces in `backend/tests/fixtures/photo_faces/`. | The faces come from the SFHQ dataset, whose author publishes the images under MIT. They were generated with StyleGAN2, trained on the FFHQ photo set; StyleGAN2's own licence (NVIDIA Source Code License-NC) allows non-commercial use only. It covers the generator's code and model; whether it reaches images someone else made with it is not settled by the files. | **Tests only.** Kept out of the server image by `.dockerignore`, never in the built app. The public repository serves them. | Accept as is, or replace the five photos with faces from a source under a plainly permissive licence (`build_fixtures.py` rebuilds the scenes from any face images). |
| 4 | Copyleft libraries inside the server image: `psycopg2-binary` (LGPL 3.0 or later, with an OpenSSL exception) and the libraries its wheel bundles (libpq, OpenSSL, Kerberos, OpenLDAP, Cyrus SASL, keyutils, libxcrypt); FFmpeg (LGPL 2.1 or later) inside `opencv-python-headless`; libgfortran and libquadmath inside numpy and OpenCV; the Chromium build that Playwright downloads; the Debian packages of `python:3.11-slim` and those `playwright install --with-deps` adds (some GPL). | LGPL: when giving the program to others, include the licence text, keep the library replaceable (true for these dynamically loaded libraries) and offer the library's source. GPL programs in the base image: offer their source when distributing the image. libgfortran is GPL with the GCC Runtime Library Exception, which allows use in any program. None of this restricts running the image yourself. | **Shipped, but no obligation today:** the image is built in the project's own Azure registry and runs only there (internal deployment). | Nothing now. If the image is ever delivered to a customer or published, ship the licence texts (they are already inside the wheels and in Debian's `/usr/share/doc/*/copyright`) and a written offer of source for the LGPL and GPL parts. |
| 5 | Unused template files `frontend/src/assets/react.svg`, `vite.svg`, `hero.png`, left from the Vite project template. | The template is MIT. The React and Vite logos are trademarks of their owners; nothing here uses them as the app's own mark. | **Neither.** No file references them and the build leaves them out (checked). | Delete them in a later clean-up. |

Not a problem, but worth knowing about the repository's own licence: see "1. The repository's own licence".

## 1. The repository's own licence

| Item | Finding |
|---|---|
| `LICENSE` | All rights reserved (the owner's decision). It grants no licence to use, copy, modify, distribute or sell the code without the copyright holder's written permission, and says that viewing the source on GitHub grants no such right. No SPDX identifier is needed for "all rights reserved". |
| What it means for the public repository | Anyone can read the code; nobody may use, copy or deploy it without permission. One limit set by GitHub, not by `LICENSE`: GitHub's Terms of Service give every GitHub user the right to view a public repository and to fork it within GitHub. That right comes with making the repository public and `LICENSE` cannot take it away. If even that is unwanted, the repository has to be private. |
| `package.json` | `"private": true` (never published to npm), no `license` field. Consistent with all rights reserved. |
| Third-party code copied into the source | None found. No vendored libraries, no copied icon sets (the 15 inline SVG icons in `frontend/src` are drawn in the app's own code; no Lucide, Heroicons, Material or similar names or licence headers), no licence headers from other projects in `backend/app` or `frontend/src`. |

## 2. Backend Python packages

`backend/requirements.txt` pulls in 56 installed packages (21 pinned there, the rest transitive). The server image installs all of them, including the test tools pytest, pytest-cov, pytest-xdist and pytest-randomly, because they are listed in the same file. CI adds ruff and mypy, which bring 4 more packages.

**Packages that need attention: none block use.** The ones that are not plainly permissive:

| Package | Version | Licence | Ships | What it asks | Issue |
|---|---|---|---|---|---|
| `psycopg2-binary` | 2.9.13 | LGPL 3.0 or later, with an OpenSSL linking exception | server image | See problem 4. The wheel bundles libpq (PostgreSQL licence, permissive), OpenSSL 3 (Apache 2.0), Kerberos (MIT), OpenLDAP (OpenLDAP Public License), Cyrus SASL (BSD-style), keyutils and libxcrypt (LGPL), PCRE (BSD), libselinux (public domain). | Problem 4: none while in-house. |
| `certifi` | 2026.11.20 | MPL 2.0 | server image | File-level copyleft: changes to its own files must be published under MPL. Used unchanged. | None. |
| `opencv-python-headless` | 5.1.0.95 | Apache 2.0 | server image | Keep the licence and NOTICE. The wheel bundles FFmpeg (LGPL 2.1 or later; the bundled libavcodec states "LGPL version 2.1 or later", so it was not built with GPL parts), libvpx (BSD), libaom (BSD 2-clause plus the AOMedia patent licence), dav1d (BSD 2-clause), OpenBLAS (BSD), libpng, libgfortran and libquadmath (GCC runtime). All licence texts are in the wheel's `LICENSE-3RD-PARTY.txt`. | Problem 4: none while in-house. |
| `numpy` | 2.4.6 | BSD 3-clause AND 0BSD AND MIT AND Zlib AND CC0 | server image | Keep the licence texts. Bundles OpenBLAS (BSD), libgfortran (GPL with the GCC Runtime Library Exception) and libquadmath (LGPL 2.1). | None. |
| `pillow` | 13.0.0 | MIT-CMU | server image | Keep the licence. Bundles FreeType (FreeType License, asks for a credit line in documentation when distributing), HarfBuzz (MIT), libjpeg-turbo (IJG and BSD), libtiff, libwebp, libavif, OpenJPEG, Little CMS, zlib, zstd, brotli, xz, libxcb and libXau: all permissive. The GPL `libimagequant` named in Pillow's SBOM is optional and **not** built into this wheel (`PIL.features.check('libimagequant')` is False). FriBiDi (LGPL) is not bundled; Pillow loads it from the system only if present. | None. |
| `pypdfium2` | 5.14.0 | BSD 3-clause and Apache 2.0, plus PDFium's dependencies | server image | Bundles PDFium with abseil, AGG, fast_float, FreeType, ICU, Little CMS, libjpeg-turbo, OpenJPEG, libpng, simdutf, zlib: all permissive; texts in the wheel's `licenses/` folder. | None. |
| `playwright` | 1.65.0 | Apache 2.0 | server image | The wheel bundles a Node.js driver (Node.js licence: MIT, with its own `ThirdPartyNotices.txt`). The Dockerfile then downloads Chromium (BSD 3-clause plus many third-party licences, including LGPL FFmpeg) and its system libraries. The Chromium build was not installed locally, so its notices were not read here. | Problem 4: none while in-house. |
| `reportlab` | 5.1.0 | BSD (ReportLab's own BSD-style licence) | server image | Keep the licence. | None. |
| `greenlet` | 3.5.6 | MIT AND PSF 2.0 | server image | Keep the licences. | None. |
| `pathspec` | 1.1.1 | MPL 2.0 | dev only (mypy) | Used unchanged. | None. |
| `ruff` | 0.17.4 | MIT | dev only | Bundles two Rust crates under MPL 2.0 (`colored`, `option-ext`), unchanged. | None. |

<details>
<summary>All 56 packages the server image installs, by licence</summary>

- **MIT (26):** alembic, annotated-doc, annotated-types, anyio, charset-normalizer, docstring-parser, execnet, fastapi, h11, httptools, iniconfig, jiter, mako, pluggy, pydantic, pydantic-core, pydantic-settings, pytest, pytest-cov, pytest-randomly, pytest-xdist, pyyaml, sqlalchemy, truststore, typing-inspection, watchfiles. The Rust parts inside pydantic-core and watchfiles are MIT, Apache 2.0, ISC, Zlib, CC0, Unicode 3.0 or Unlicense (from their SBOMs).
- **BSD 3-clause (12):** click, httpcore, httpcore2, httpx, httpx2, idna, markupsafe, pypdf, python-dotenv, starlette, uvicorn, websockets.
- **Apache 2.0 (6):** anthropic, coverage, opencv-python-headless, opentelemetry-api, playwright, python-multipart.
- **BSD 2-clause (1):** pygments.
- **BSD, ReportLab's text (1):** reportlab.
- **BSD 3-clause and Apache 2.0 with dependency licences (1):** pypdfium2.
- **BSD 3-clause AND 0BSD AND MIT AND Zlib AND CC0 (1):** numpy.
- **MIT-CMU (1):** pillow.
- **MIT AND PSF 2.0 (1):** greenlet.
- **MIT OR Apache 2.0 (2):** sniffio, uvloop.
- **Apache 2.0 OR BSD 2-clause (1):** packaging.
- **PSF 2.0 (1):** typing-extensions.
- **MPL 2.0 (1):** certifi.
- **LGPL 3.0 or later with exceptions (1):** psycopg2-binary.

Dev only (CI lint and type check, not in the image): ast-serialize, librt, mypy, mypy-extensions, ruff (MIT); pathspec (MPL 2.0). The team-check workflows also install `pyyaml` 6.0.2 (MIT) on the runner. The base image adds pip (MIT) and CPython itself (PSF 2.0).

No package reports an unknown, custom-only, GPL, AGPL, SSPL or non-commercial licence.
</details>

## 3. Frontend npm packages

`frontend/package-lock.json` lists 276 packages: 23 in the runtime tree of `dependencies` and 253 dev-only. Of the dev-only ones, 59 are optional platform binaries that are not installed on Linux.

**Runtime (what can ship in the built app): no licence issue; notices missing (problem 1).**

| Package | Version | Licence | In today's build | Note |
|---|---|---|---|---|
| `react`, `react-dom`, `scheduler` | 19.3.1, 19.3.1, 0.28.0 | MIT | yes | Problem 1: notices. |
| `@fontsource/ibm-plex-sans`, `@fontsource/ibm-plex-mono` | 5.3.0 | SIL Open Font License 1.1 (fonts: IBM Corp.) | yes (78 woff and woff2 files) | OFL allows use, embedding, commercial use and redistribution with software; the fonts may not be sold on their own. Problem 1: licence text. |
| `onnxruntime-web`, `onnxruntime-common` | 1.31.1 | MIT | not yet (see problem 1b) | Third-party notices: problem 1b, issue #495. |
| `protobufjs` and 9 `@protobufjs/*` packages, `long`, `flatbuffers`, `guid-typescript`, `platform` | various | BSD 3-clause, Apache 2.0, ISC, MIT | not today | Dependencies of onnxruntime-web; whether a build includes them once the face check is wired in depends on the bundler. All permissive. |
| `@types/node`, `undici-types` | 26.6.6, 8.9.0 | MIT | no | Type definitions only (pulled in by protobufjs); never in a bundle. |

**Dev-only tooling: no issue for the product.** Nothing here ships in the built app. The ones that are not plainly permissive:

| Package | Licence | What it asks | Issue |
|---|---|---|---|
| `axe-core`, `@axe-core/playwright` 4.14.0 (accessibility checks in Playwright tests) | MPL 2.0 | Changes to its own files must be published under MPL. Used unchanged, in tests only. | None. |
| `lightningcss` 1.33.0 and its platform binaries (CSS processing inside Vite) | MPL 2.0 | Same; used unchanged. The CSS it outputs is the app's own. | None. |
| `caniuse-lite` (browser data used by browserslist at build time) | CC BY 4.0 | Attribution when the data is redistributed. It is not redistributed. | None. |
| `glob`, `minimatch`, `minipass`, `lru-cache`, `path-scurry`, `package-json-from-dist`, `rimraf`, `spawn-wrap` | Blue Oak Model License 1.0 | Permissive (like MIT). | None. |
| `type-fest` 0.8.1 | MIT OR CC0 1.0 | Permissive. | None. |
| `openapi-typescript` 7.13.0 (run on demand by `npm run codegen` through `npx`) | not in the lockfile, so not checked here | Generator only; its output is the app's own types. | None known. |

<details>
<summary>All dev-only npm packages, by licence (names from the lockfile)</summary>

- **MIT (160 entries):** @babel/code-frame, @babel/compat-data, @babel/core, @babel/generator, @babel/helper-compilation-targets, @babel/helper-globals, @babel/helper-module-imports, @babel/helper-module-transforms, @babel/helper-string-parser, @babel/helper-validator-identifier, @babel/helper-validator-option, @babel/helpers, @babel/parser, @babel/template, @babel/traverse, @babel/types, @istanbuljs/schema, @jridgewell/gen-mapping, @jridgewell/remapping, @jridgewell/resolve-uri, @jridgewell/sourcemap-codec, @jridgewell/trace-mapping, @oxc-project/types, @oxlint/binding-* (19 platforms), @rolldown/binding-* (15 platforms), @rolldown/pluginutils, @types/babel__generator, @types/chai, @types/deep-eql, @types/estree, @types/react, @types/react-dom, @vitejs/plugin-react, @vitest/mocker, @vitest/spy, acorn, acorn-jsx, aggregate-error, ansi-regex, ansi-styles, append-transform, archy, argparse, assertion-error, balanced-match, brace-expansion, browserslist, caching-transform, camelcase, chai, clean-stack, color-convert, color-name, commondir, convert-source-map, cross-spawn, csstype, debug, decamelize, default-require-extensions, emoji-regex, es-module-lexer, es6-error, escalade, estree-walker, fdir, find-cache-dir, find-up, fromentries, fsevents, gensync, get-package-type, has-flag, hasha, html-escaper, imurmurhash, indent-string, is-fullwidth-code-point, is-stream, is-typedarray, is-windows, js-tokens, js-yaml, jsesc, json5, locate-path, lodash.flattendeep, magic-string, make-dir, ms, nanoid, node-preload, node-releases, obug, oxlint, p-limit, p-locate, p-map, p-try, path-exists, path-key, picomatch, pkg-dir, postcss, process-on-spawn, require-directory, resolve-from, rolldown, shebang-command, shebang-regex, std-env, string-width, strip-ansi, strip-bom, supports-color, tinybench, tinyexec, tinyglobby, typedarray-to-buffer, update-browserslist-db, vite, vite-plugin-istanbul, vitest, why-is-node-running, wrap-ansi, yargs.
- **ISC (29 entries):** @istanbuljs/load-nyc-config, cliui, electron-to-chromium, foreground-child, get-caller-file, graceful-fs, isexe, istanbul-lib-processinfo, lru-cache (older copy), nyc, package-hash, picocolors, release-zalgo, require-main-filename, semver, set-blocking, signal-exit, test-exclude, which, which-module, write-file-atomic, y18n, yallist, yargs-parser.
- **Apache 2.0 (28 entries):** @playwright/test, @typescript/typescript-* (20 platforms), baseline-browser-mapping, detect-libc, eslint-visitor-keys, expect-type, playwright, playwright-core, typescript.
- **BSD 3-clause (10 entries):** istanbul-lib-coverage, istanbul-lib-hook, istanbul-lib-instrument, istanbul-lib-report, istanbul-lib-source-maps, istanbul-reports, source-map, source-map-js, sprintf-js.
- **BSD 2-clause (2):** espree, esprima.
- **Blue Oak 1.0.0 (8), MPL 2.0 (14), CC BY 4.0 (1), MIT OR CC0 (1):** in the table above.

No package reports an unknown, GPL, LGPL, AGPL, SSPL or non-commercial licence.
</details>

## 4. Models and assets that ship

| File or set | Where | Licence | What it asks | Issue |
|---|---|---|---|---|
| YuNet face model `face_detection_yunet_2023mar.onnx` (OpenCV model zoo) | `backend/app/assets/face-detector/` (server image) and `frontend/public/face-detector/` (sent to browsers) | MIT | Keep the copyright and licence text with every copy. | None: `LICENSE` and `LICENSE-yunet.txt` sit beside both copies. The upstream copyright line's contact address is left out, as this repository keeps no personal e-mail addresses; the copyright holders' names are kept. |
| `LICENSE-onnxruntime.txt` | `frontend/public/face-detector/` | MIT text of onnxruntime | | None; see problem 1b for the third-party notices. |
| `favicon.svg` | `frontend/public/` | The app's own drawing (a page outline on a coloured square; no third-party source named) | | None. |
| IBM Plex Sans and Mono (via `@fontsource` CSS imported in `frontend/src/index.css`) | built app, `assets/` | OFL 1.1 | See section 3. | Problem 1 (licence text). |
| Fonts in the server image: `fonts-noto-core`, `fonts-dejavu-core` (Debian packages, for the HTML-to-PDF copy) | server image | Noto: OFL 1.1; DejaVu: Bitstream Vera licence and public domain | Free to use and redistribute; texts in `/usr/share/doc/`. | None. |
| ReportLab's bundled fonts | server image (inside the wheel) | ReportLab and Bitstream Vera licences | Free to use. | None. |
| `frontend/src/assets/react.svg`, `vite.svg`, `hero.png` | source only, unused | MIT template; logos are trademarks | | Problem 5 (clean-up). |
| CSS | `frontend/src/*.css`, `docs/design-system/components.css` | The app's own; no embedded fonts, icon fonts or data URLs | | None. |

## 5. Test and demo fixtures, seed data

| Item | Where | Licence or source | Issue |
|---|---|---|---|
| Face-check test photos (5 JPEG) | `backend/tests/fixtures/photo_faces/` | Faces: SFHQ dataset, MIT (licence text in `LICENSES.md` there); scenes drawn by `build_fixtures.py` | Problem 3 (question mark, tests only). |
| StyleGAN teaser image (CC BY-NC 4.0) | used once in a scratch folder while building the browser detector (SL-162) | non-commercial | None: nothing from it was committed. |
| Handmade test PDFs and images | generated at test time by `backend/tests/pdf_handmade.py` and tests that draw with Pillow or ReportLab | the project's own | None. |
| Visual-test baselines (7 PNG) | `frontend/tests/e2e/visual.spec.ts-snapshots/` | screenshots of the app itself (its own UI with IBM Plex, OFL) | None. |
| Seed and demo data | `backend/app/seed_*.py` | the project's own (the privacy rule requires invented names and serial numbers; the demo values were not checked one by one here) | None. The report templates list field names and name vendor instrument models (for example BD, Cytek and Beckman Coulter models) to say which form a template matches. That is naming the products, not copying the documents; the trademarks stay their owners'. |
| Vendor documents and run record | `docs/live-runs/` (1 file), `frontend/tests/e2e/fixtures/` (4 files) | not opened (privacy rule) | Problem 2. |
| Prompt-evaluation example | `backend/scripts/prompt_eval_example.json` | the project's own | None. |
| HTML mockups and specs | `docs/*.html`, `docs/mockups/` | the project's own; they load IBM Plex from Google Fonts when opened in a browser | None. Not part of the app. |

## 6. Images, CI, deploy tooling and outside services

**Docker images**

| Image | Used for | Licence | Issue |
|---|---|---|---|
| `python:3.12-slim` (`backend/Dockerfile`, `BASE_IMAGE` build argument) | base of the server image | Debian packages under their own licences (GPL, LGPL, BSD, MIT and others), CPython under PSF 2.0, Docker Official Image files under MIT | Problem 4: none while in-house. |
| Packages added by `playwright install --with-deps chromium`, `libatomic1`, the two font packages | server image | Debian licences as above | Problem 4. |
| `postgres:16` | CI service container only | PostgreSQL licence (permissive) | None. |

**GitHub Actions:** only GitHub's own actions are used: `actions/checkout`, `actions/setup-python`, `actions/setup-node`, `actions/cache` (and `cache/restore`), `actions/upload-artifact`, `actions/download-artifact`, all MIT. No third-party actions. Runners: `ubuntu-latest` (GitHub-hosted). Dependabot is GitHub's service. **Issue: none.**

**Deploy tooling (`deploy/`):** shell scripts and one Python script of the project's own, calling the Azure CLI (`az`, MIT) and `openssl`; `deploy/azure/_common.sh` calls the free public service `api.ipify.org` to find the operator's IP address. **Issue: none.**

**Outside services** (terms of service, not licences; each needs its own account and acceptance of the provider's terms by the account owner):

| Service | How the app uses it | Terms to keep in mind |
|---|---|---|
| Claude API (Anthropic SDK `anthropic` 2.6.0, Apache 2.0) | reading service reports; off by default (`USE_LIVE_CLAUDE=false`, stub mode) | Anthropic's commercial terms for the API account that owns the key; usage is paid. The SDK's licence places no limit on the app. |
| Microsoft Azure (Container Apps and jobs, Container Registry, PostgreSQL flexible server, Key Vault, Files and Storage) | hosting | Microsoft's online subscription and product terms for the subscription. |
| Google Gmail API (scope `gmail.modify`) | e-mail intake (`backend/app/services/gmail_api.py`, `deploy/azure/enroll_gmail_oauth.py`) | Google APIs Terms of Service and the Google API Services User Data Policy. `gmail.modify` is a restricted scope: fine for an internal OAuth app on the organisation's own mailbox; an OAuth app opened to outside users would need Google's verification and security assessment. |
| Microsoft Entra ID | planned per-user sign-in | Microsoft's terms for the tenant. |
| Google Fonts | only when someone opens the HTML mockups in `docs/` | Fonts are OFL; Google Fonts API terms. Not used by the app. |

## How to repeat this check

Run from the repository root, with `backend/.venv` and `frontend/node_modules` installed. Commands used on 2026-12-14 (Python 3.11.18, Node 22.23.5; the venv paths below now say 3.12):

```sh
# Python: licence fields of every installed package (License-Expression, License, classifiers)
backend/.venv/bin/python -I -c "
import importlib.metadata as m
for d in sorted(m.distributions(), key=lambda d: d.metadata['Name'].lower()):
    md = d.metadata
    cls = [c.split('::')[-1].strip() for c in (md.get_all('Classifier') or []) if c.startswith('License ::')]
    print(md['Name'], md['Version'], md.get('License-Expression') or (md.get('License') or '').split(chr(10))[0], cls, sep=' | ')"

# Python: which of them requirements.txt pulls in (walk Requires-Dist from each line of
# backend/requirements.txt with packaging.requirements.Requirement; the rest is dev-only)

# Python: native libraries bundled in wheels, and their SBOMs and licence files
ls -d backend/.venv/lib/python3.12/site-packages/*.libs
ls backend/.venv/lib/python3.12/site-packages/*.dist-info/sboms
grep -ao 'LGPL version [0-9.]* or later' backend/.venv/lib/python3.12/site-packages/opencv_python_headless.libs/libavcodec*
backend/.venv/bin/python -I -c "from PIL import features; print(features.check('libimagequant'))"

# npm: runtime versus dev from the lockfile's "dev"/"devOptional" flags, licence from each
# installed node_modules/<name>/package.json (falling back to the lockfile)
node -e "const l=require('./frontend/package-lock.json'); for (const [p,i] of Object.entries(l.packages)) if (p) console.log(p.replace(/^.*node_modules\//,''), i.version, i.dev||i.devOptional?'dev':'runtime', i.license)"

# What the built app actually contains (built outside the repository, nothing written to frontend/dist)
(cd frontend && npx --no-install vite build --outDir /tmp/lic/dist --emptyOutDir)
find /tmp/lic/dist -type f | sed 's/.*\.//' | sort | uniq -c
grep -c 'onnxruntime\|ort-wasm' /tmp/lic/dist/assets/index-*.js
grep -ao '@license[^*]\{0,80\}' /tmp/lic/dist/assets/*.js

# Docker images, CI actions, outside services
grep -n FROM backend/Dockerfile; cat .dockerignore
grep -rh 'uses:' .github/workflows/*.yml | sort | uniq -c
grep -rhoE 'https://[a-z0-9.-]+\.(com|net|org|io)' backend/app deploy frontend/src | sort -u

# The two private folders: count and file types only, never names or contents
find docs/live-runs -type f | wc -l; find docs/live-runs -type f | sed 's/.*\.//' | sort | uniq -c
find frontend/tests/e2e/fixtures -type f | wc -l; find frontend/tests/e2e/fixtures -type f | sed 's/.*\.//' | sort | uniq -c
```

Dependabot updates packages every week, so repeat the Python and npm steps after a dependency update that adds a package, and before the server image is ever handed to anyone outside the organisation.
