# Rock Band DLC Manager

A desktop application for managing and curating Rock Band downloadable content (DLC) packages for PlayStation 3.

Rock Band DLC Manager is designed to give players greater control over their song libraries by allowing them to browse, filter, and rebuild DLC packages containing only the songs they want, while preserving original song metadata and assets.

## Project Status

**Active development — not yet ready for general use.**

The core DTA parsing, selective song curation, asset filtering, and native PS3 package extraction and generation capabilities have been implemented.

**First full playthrough on PS3** — Mastodon’s “Blood and Thunder” was the first song exported through the desktop app and played from start to finish in RB3DX on a physical PlayStation 3.

The validated extraction pipeline and native cryptographic acceleration are implemented. The optional CPython extension selects ARM64 hardware SHA-1, x86-64 AVX2, or portable scalar C at runtime, with an automatic Python fallback when the extension is unavailable. Bounded multicore extraction is enabled by default in Auto mode.

The full 23-package compatibility regression has passed on Apple Silicon (22 accepted song packages and one expected license-package rejection). The accepted inventory contains 2,101 songs and 58.38 GiB of verified payloads, extracted at an aggregate **1,497.63 MiB/s** with 48.66 MiB peak extraction RSS.

The validated builder passed **66 of 66 round trips** across those 22 collections. The desktop application can inspect one package at a time, select songs and export a verified debug package.

## Motivation

Rock Band DLC packages can contain dozens or even hundreds of songs. Managing these packages manually can be time-consuming, particularly when only a portion of the included songs is desired.

This project was created to simplify that process while preserving original song metadata and assets, reducing unnecessary storage usage, and providing a more personalized Rock Band experience.

It also serves as an exploration of Python desktop application development, legacy gaming file formats, binary package management, defensive software engineering, and software interoperability.

Could I have simply scrolled past six Toby Keith songs? Sure.

Instead, I built a cross-platform desktop application with native cryptographic acceleration, hardware-specific CPU optimizations, and over 1,500 automated tests.

Seemed reasonable.

## Features

### Implemented

#### Song Metadata

- DTA metadata parsing.
- Automatic UTF-8 and Windows-1252 encoding detection.
- Nested DTA structure handling.
- Original song definition preservation.
- Selective DTA generation.
- Original metadata encoding preservation.
- Structured song metadata extraction:
  - Internal song identifier
  - Song title
  - Artist
  - Release year
  - Genre
  - Album
  - DLC pack name
  - Song asset path

#### Package Curation

- Individual song selection through the core application services.
- Automated identification of retained and removed song assets.
- Selective removal of unwanted song directories.
- Protection of shared asset directories.
- Original and estimated curated package size calculations.
- Estimated storage savings calculations.
- Non-destructive package curation.
- Post-curation metadata and asset validation.

#### Native Package Management

- Native PS3 PKG extraction using the vendored PyKG engine.
- Template-based PKG generation.
- Original package content ID preservation.
- Package metadata and item flag preservation.
- Package digest verification.
- Successful installation of rebuilt packages on physical PlayStation 3 hardware.

#### Security and Validation

- Directory traversal protection.
- Absolute path rejection.
- Symbolic link checks during extraction.
- Exclusive file creation to prevent accidental overwrites.
- Windows reserved filename protection.
- Case-insensitive and Unicode-normalized duplicate path detection.
- File and directory collision detection.
- Restrictive DLC file extension and filename policies.
- Package item flag validation.
- Executable filename and item type rejection.
- Binary package header validation.
- Initial package resource consumption limits.

- Metadata packet, item table, and encrypted payload boundary validation.
- File signature, PARAM.SFO, content ID, DTA, and song asset validation.
- Source file identity checks before and after extraction.
- Isolated operation workspaces and automatic failure cleanup.
- Bounded streaming extraction and extracted file tree verification.

The builder compares curated files with the extraction, records their identities and SHA-256 hashes, and rechecks the selection before publishing the verified package.

#### Native Cryptographic Acceleration (C layer)

- Portable scalar C, ARM64 hardware SHA-1, and x86-64 AVX2 backends.
- Fused keystream generation and XOR.
- Runtime CPU and operating-system feature detection.
- Thread-safe, one-time backend selection with scalar fallback.
- Public C API for keystream generation, encryption/decryption, and backend identification.
- Production correctness, concurrency, sanitizer, and dispatch performance testing on macOS (Apple Silicon and Intel).
- Optional CPython extension using the stable ABI, with automatic Python fallback.
- Adaptive Low, Auto, and Max worker allocation.
- Bounded ordered parallel decryption, with sequential file reads and writes.
- Cooperative cancellation and worker shutdown before operation workspace cleanup.
- Real-package performance and full-inventory compatibility regression on Apple Silicon.

#### Desktop application

- Inspect a package in the background and display validation issues.
- Search and sort songs, then select individual songs or all visible results.

### Planned

- Comprehensive Linux and Windows native compatibility and distribution testing.
- Prebuilt native wheels and compiler-free installation for supported platforms.
- Detailed per-file progress reporting.
- Cross-platform application distribution.

## Proof of Concept

The core curation workflow was tested against a Rock Band DLC package containing 111 songs.

A curated package was created containing only six Avenged Sevenfold songs.

| Metric | Result |
|---|---:|
| Original song count | 111 |
| Retained songs | 6 |
| Removed songs | 105 |
| Removed song directories | 105 |
| Original extracted size | 3.78 GB |
| Estimated curated size | 272.69 MB |
| Estimated storage savings | 92.79% |

The retained songs were:

- Afterlife
- Bat Country
- Critical Acclaim
- Nightmare
- Scream
- Seize the Day

The curated content was successfully rebuilt into a PS3 PKG using PyKG and installed on physical PlayStation 3 hardware.

A separate Rock Band Blitz package was also extracted and rebuilt using the application's vendored native package engine. The resulting package passed digest verification and successfully installed on physical hardware.

### From the desktop to the PS3

For the first full gameplay test, I opened a DLC pack in Rock Band DLC Manager, selected only **“Blood and Thunder” by Mastodon**, and exported a single-song package. Import and export took about 20 seconds on my Mac.

I installed the package on my PS3, launched Rock Band 3 Deluxe (RB3DX), and played the song all the way through.

## Package Compatibility

The expanded inventory passed **93 of 93 automated round trips** across 31 song packages containing 2,983 songs. Each package was rebuilt with the first song, alternating songs, and all songs. The runner re-extracted each build and compared its files against the expected selection using SHA-256. One separate license-only package was rejected as expected.

The “Blood and Thunder” playthrough confirmed gameplay for that single-song export. The automated checks cover package contents across the larger collection.

### Original reference inventory

The original validation run covered 23 PS3 packages containing 20,342 package entries.

| Package collection | Content validation |
|---|---:|
| Rock Band 1 DLC | 10/10 |
| Rock Band 3 DLC | 5/5 |
| The Beatles: Rock Band content | 1/1 |
| Rock Band Blitz export | 1/1 |
| LEGO Rock Band export | 1/1 |
| Rock Band 2 export | 1/1 |
| Rock Band 4 disc and Rivals conversions | 2/2 |
| Rock Band VR exclusives conversion | 1/1 |
| Standalone Rock Band 1 export license | Unsupported |

All 23 packages passed initial binary header validation. Full inspection and extraction accepted 22 song collections containing 2,101 songs and 19,940 package entries. The accepted packages produced 15,672 files and 4,268 directories, totaling approximately 58.38 GiB of extracted data. The full-inventory Auto-mode native extraction benchmark reproduced these inventory counts and verified all 15,672 file payloads against the SHA-256 hashes of sequentially decrypted source data.

The standalone export license package was intentionally rejected because license and entitlement management falls outside the scope of this application.

Passing validation does not establish package authenticity, guarantee successful installation, or demonstrate compatibility with every Rock Band release or package format.

## Package Sources

The developer uses the [Rock Band community package spreadsheet](https://docs.google.com/spreadsheets/u/0/d/1-3lo2ASxM-3yVr_JH14F7-Lc1v2_FcS5Rv_yDCANEmk/htmlview) as an external reference for PKG test material.

This spreadsheet is not maintained by or integrated into Rock Band DLC Manager. The application does not download or distribute DLC. Inclusion of this reference does not establish package authenticity, safety, or entitlement. Users must ensure they are legally entitled to possess and use their content.

## Performance

### Verified package builds

On an Apple M5, the reference inventory completed in **11.94 minutes** with **53.42 MiB** peak process RSS. Aggregate throughput during the build stage was **273.92 MiB/s**. Each supported package was rebuilt three times and re-extracted for independent checks of the directory tree, file hashes, song order and metadata.

| Selection | Builds | Song entries | Files checked |
|---|---:|---:|---:|
| First song | 22 | 22 | 245 |
| Alternating songs starting with the second | 22 | 1,045 | 7,819 |
| All songs | 22 | 2,101 | 15,672 |

Both Rivals selections retaining Hour of Rats produced the expected warning about the extra chart. The license package was rejected as expected. Source hashes and workspace cleanup passed.

On the 111-song RB1 pack, all 16 timed outputs matched the single-worker reference byte for byte. Each mode ran four times with rotating run order. Build times include verification and exclude extraction, curation and the separate byte comparison.

| Mode | Writer workers | Median build | MiB/s |
|---|---:|---:|---:|
| Sequential | 1 | 27.920 s | 129.22 |
| Low | 2 | 16.873 s | 213.82 |
| Auto (default) | 7 | 13.494 s | 267.36 |
| Max | 9 | 13.527 s | 266.72 |

Auto and Max had overlapping timing ranges. Worker counts vary by machine and workload.

Run these checks from the repository root with the reference files available locally. The inventory script expects the exact 23 filenames listed in `scripts/check_inventory_curation.py`.

```bash
python -u scripts/benchmark_build_modes.py "/path/to/RB1DLCPACK01OF10.pkg" --repeats 4
python -u scripts/check_inventory_roundtrip.py "/path/to/reference-inventory"
```

### Validated package extraction

The following measurements were recorded on an Apple Silicon M5 with the ARM64 native backend, ten available logical CPUs, 256 KiB streaming chunks, and a 32 MiB payload budget.

#### Full-inventory benchmark (Auto mode)

| Metric | Result |
|---|---:|
| Packages examined | 23 |
| Accepted packages | 22 |
| Expected license-package rejections | 1 |
| Unexpected failures | 0 |
| Songs validated | 2,101 |
| Package entries in accepted inventory | 19,940 |
| Files independently hash-verified | 15,672 |
| Verified payloads | 62,687,020,738 bytes (58.38 GiB) |
| Aggregate extraction time | 39.918 s |
| Independent SHA-256 verification time | 172.477 s |
| Total benchmark elapsed time | 216.047 s |
| Aggregate extraction throughput | **1,497.63 MiB/s** |
| Peak extraction process RSS | **48.66 MiB** |
| Hash, source identity, or workspace cleanup failures | 0 |

The original full-inventory Python extraction baseline was 49.19 MiB/s. Native Auto-mode extraction is approximately **30.45 times faster** on this inventory, or **5.99 times** the original 250 MiB/s performance target. Every accepted package exceeded the target (1,145.99–1,774.25 MiB/s).

#### Single-package execution mode comparison

The 111-song Rock Band 1 DLC package (`RB1DLCPACK01OF10.pkg`, 3.52 GiB) was extracted three times per execution mode. Values below are aggregate throughput, mean extraction time, and maximum extraction RSS across the respective measurements.

| Mode | Worker ceiling | Mean extraction time | Aggregate throughput | Peak extraction RSS |
|---|---:|---:|---:|---:|
| Original Python (historical, one run) | 1 | 73.260 s | 49.24 MiB/s | 43.67 MiB |
| Serial native control | 1 | 8.645 s | 417.31 MiB/s | 36.12 MiB |
| Low | 2 | 4.677 s | 771.43 MiB/s | 36.53 MiB |
| Auto | 7 | 2.359 s | 1,529.27 MiB/s | 48.52 MiB |
| Max | 9 | 2.065 s | 1,747.19 MiB/s | 48.89 MiB |

Max mode achieves approximately **35.48 times** the original single-package extraction throughput. Auto achieves approximately 87.5% of Max throughput with a smaller worker allocation. The fastest individual Max-mode measurement extracted the package in 1.960 seconds (1,840.68 MiB/s).

The Rock Band Blitz export also passed all four execution modes:

| Mode | Extraction throughput |
|---|---:|
| Serial | 407.82 MiB/s |
| Low | 806.34 MiB/s |
| Auto | 1,370.24 MiB/s |
| Max | 1,481.83 MiB/s |

These figures represent end-to-end extraction, including package inspection, filesystem writes, extracted tree validation, and source identity checks. Independent per-file SHA-256 comparison, cleanup, and benchmark process startup are measured separately or excluded from the extraction timer. Each measurement uses a fresh process; OS caches are not flushed and writes are buffered. These measurements do not establish sustained physical SSD write speed. Hash comparisons against sequential source decryption are an independent check of extraction ordering and payload integrity, not an independent implementation of the cryptographic algorithm.

### Adaptive multicore extraction

The application supports three execution modes. Let `N` be the available logical CPU count. Worker ceilings are further limited by the number of chunks in a file and the payload budget.

| Mode | CPU allocation policy | Worker ceiling on a 10-CPU M5 |
|---|---|---:|
| Low | Quarter of available CPUs, rounded down | 2 |
| Auto (default) | Half when fewer than six CPUs are available, otherwise three quarters (rounded down) | 7 |
| Max | All but one available CPU | 9 |

All nonempty workloads receive at least one worker when the budget permits. Retail AES packages and the Python debug backend use one worker. Empty files require no crypto workers. Max mode does not guarantee exclusive CPU access or maximum throughput on every system.

The default chunk size is 256 KiB, with an estimated queued payload budget capped at 32 MiB. The bounded executor permits at most two pending tasks per worker and returns decrypted chunks in input order. The allocator accounts for encryption-block alignment overhead. This budget describes queued input/output payloads, not total process RSS or a hard limit on all allocations.

Only the consuming thread reads the package stream and writes files. Native cryptographic calls release the GIL; worker threads operate on independent byte buffers and absolute counter positions. A one-worker allocation runs directly on the consuming thread without a thread pool. The worker pool is scoped to a file. Cooperative cancellation stops further work at checkpoints and joins running workers before extraction cleanup; it does not forcibly interrupt active calls.

The default extraction API remains backward compatible:

```python
from pathlib import Path

from rbmanager.models.execution_mode import ExecutionMode
from rbmanager.services.package_extractor import PackageExtractor
from rbmanager.services.workspace_manager import WorkspaceManager

extractor = PackageExtractor(WorkspaceManager(Path("workspace")))
result = extractor.extract(Path("example.pkg"), mode=ExecutionMode.AUTO)
try:
    # Process result.destination before cleaning up.
    print(result.song_count)
finally:
    extractor.workspace_manager.cleanup(result.workspace)
```

Advanced callers can also specify `chunk_size`, `memory_budget`, and a `threading.Event` as `cancel_event`. Desktop controls for these settings remain planned.

### Reproducing the extraction benchmarks

Install the project with the optional native extension (see Development Setup), then run the comparison script against local PKG files:

```bash
python -u scripts/benchmark_parallel_extraction.py \
    "/path/to/package.pkg" --repeats 3
```

The script compares Serial (one-worker native control), Low, Auto, and Max. Use `--modes auto` to run only Auto, and `--chunk-kib` and `--memory-mib` to change the workload configuration. The script requires native acceleration unless `--allow-python` is explicitly provided.

To reproduce the original 23-package inventory regression:

```bash
python -u scripts/benchmark_parallel_extraction.py \
    "/path/to/package-directory" --full-inventory --modes auto
```

The full-inventory option requires the established 23-package collection and verifies the known acceptance and inventory totals. Other package directories can be benchmarked without `--full-inventory`. Each run independently checks payload hashes and cleans up its temporary extraction workspace. Package contents are not included with the repository.

The earlier sequential Python extraction benchmarks remain useful as historical baselines:

| Test package | Original extraction | Optimized Python extraction | Optimized throughput |
|---|---:|---:|---:|
| Rock Band Blitz export | 1.445 s | 1.010 s | 71.99 MiB/s |
| Rock Band 1 DLC (111 songs) | 73.260 s | 51.843 s | 69.59 MiB/s |

### Experimental native cryptography

Native C prototypes in `experiments/native/` investigate portable scalar SHA-1, ARM64 hardware compression and message scheduling, and fused keystream generation and XOR.

| Implementation | Throughput at 256 KiB |
|---|---:|
| Original Python | 51.91 MiB/s |
| Optimized Python | 73.02 MiB/s |
| CommonCrypto prototype | 93.76 MiB/s |
| Specialized scalar C | 108.56 MiB/s |
| ARM64 hardware compression | 230.71 MiB/s |
| Full ARM64 hardware acceleration | 450.29 MiB/s |
| ARM64 fused XOR | 460.38 MiB/s |

These are historical single-threaded synthetic benchmark results on Apple Silicon, not end-to-end extraction speeds. The fused prototype achieved 25.80 MiB peak process RSS and 0.45 MiB additional peak RSS at the default chunk size. Both standalone sanitizer runs (-O1 and -O3) completed 55,957 checks each with no reported ASan or UBSan violations.

### x86-64 AVX2 investigation

Experiments on a 2017 Intel MacBook Pro (Core i7-7820HQ, AVX2 without SHA-NI) validated an eight-lane SHA-1 implementation with a rolling message schedule and fused XOR.

| Implementation | Throughput at 256 KiB |
|---|---:|
| Optimized Python | 15.14 MiB/s |
| AVX2 fused XOR (memory benchmark) | 524.55 MiB/s |

The fused experimental backend achieved 20.26 MiB peak process RSS and 1.01 MiB additional peak RSS in the memory benchmark. Standalone correctness and ASan/UBSan tests passed 55,957 checks per execution. These results are from the experimental backend, not the promoted production AVX2 implementation. SHA-NI investigation is deferred.

### Production native cryptography and runtime dispatch

The production C layer resides in `native/`. It selects an available accelerated backend only when CPU and operating-system capabilities permit it, otherwise using portable scalar C. Selection is initialized once using platform synchronization primitives. ISA-specific compiler flags are isolated to the corresponding backend objects.

The public API supports keystream generation, fused cryptographic processing, exact in-place operation, and backend identification. Argument and counter overflow validation are performed before processing.

Steady-state dispatch benchmarks on Apple Silicon and a 2017 Intel MacBook Pro used a 32 MiB synthetic payload, nine alternating measurement rounds, and seven chunk sizes from 64 KiB to 8 MiB.

| Machine / backend | Direct (256 KiB) | Dispatched (256 KiB) | Measured overhead |
|---|---:|---:|---:|
| Apple Silicon / scalar | 109.46 MiB/s | 109.37 MiB/s | +0.08% |
| Apple Silicon / ARM64 | 473.04 MiB/s | 473.11 MiB/s | -0.02% |
| Intel / scalar | 52.06 MiB/s | 52.21 MiB/s | -0.28% |
| Intel / AVX2 | 518.32 MiB/s | 529.06 MiB/s | -2.03% |

On each machine, all 280 output hashes matched across 252 timed measurements and 28 warmups. Negative measured overhead reflects measurement variability, not an algorithmic speedup.

The dispatched ARM64 backend is approximately 6.48 times faster than the historical optimized Python synthetic benchmark (73.02 MiB/s). It exceeds the 250 MiB/s reference target and approaches the 500 MiB/s stretch target. The default chunk size remains 256 KiB.

These are single-threaded synthetic cryptographic results, not package extraction throughput. Production runtime dispatch was validated on both macOS architectures. Subsequent sustained threaded synthetic tests on the M5 reached 2,753.88 MiB/s with nine workers and 256 KiB chunks, with all tested output hashes matching.

The Python application now uses the optional native CPython extension by default. If the extension cannot be imported, it automatically falls back to the optimized Python backend. Full end-to-end native package validation on Linux and Windows, production wheel distribution, and SHA-NI investigation remain outstanding.

## Security Architecture

Rock Band DLC Manager treats external packages as untrusted input.

A structurally valid package is not necessarily safe, and a package containing recognizable DLC assets is not necessarily free of malicious content.

The application is being designed around multiple independent validation layers rather than relying exclusively on package checksums or file extensions.

### Package Processing Pipeline

The following represents the intended processing architecture. Some stages remain under development.

```text
PS3 PKG Input
      |
      v
Binary Structure Validation
      |
      v
Package Item Inspection
      |
      v
DLC Content Validation
      |
      v
Isolated Bounded Package Extraction
      |
      v
Extracted Content Validation
      |
      v
DTA Parsing and Song Selection
      |
      v
Non-Destructive Asset Curation
      |
      v
Pre-Repackaging Validation
      |
      v
Native PKG Generation
      |
      v
Package Integrity Verification
```

### Structural Validation

Structural validation is responsible for inspecting the binary package format before variable-length package contents are interpreted.

Initial protections include:

- Package magic and platform validation.
- Supported package release type validation.
- Declared and actual package size comparison.
- Metadata region boundary checks.
- Package data region boundary checks.
- Item table size validation.
- Resource consumption limits.

Initial application-level resource limits are:

| Resource | Limit |
|---|---:|
| Package size | 32 GiB |
| Package entries | 100,000 |
| Metadata packets | 256 |
| Metadata region | 1 MiB |

These limits are application security policies rather than official PlayStation 3 package format restrictions.

### Content Validation

The application uses a restrictive, deny-by-default content policy based on observed Rock Band DLC package structures.

Recognized content includes:

- Song metadata.
- Audio assets.
- MIDI and encrypted MIDI assets.
- Artwork and animation assets.
- Vocal and vocabulary assets.
- Song weight data.
- Expected package metadata.
- Recognized empty marker files.

Generic binary extensions are subject to additional filename and directory restrictions.

Unexpected executable filenames, unsupported item types, unsafe paths, and conflicting filesystem entries are rejected by the content validator.

### Filesystem Protection

Extraction and curation are designed to prevent package contents from modifying unrelated files or directories.

The application incorporates path validation, symbolic link checks, exclusive file creation, and non-destructive asset processing.

Validated extraction uses private operation workspaces, source identity checks, exclusive file creation, symbolic link and junction checks, and automatic cleanup on failure. Worker threads never own the source file stream or output paths. The executor shuts down before the extractor removes a failed operation's workspace. The extracted file tree is checked against inspected paths and sizes. These protections do not eliminate all filesystem race conditions or establish cryptographic authenticity.

### Security Limitations

Rock Band DLC Manager is not an antivirus application.

Package validation and digest verification cannot guarantee that a package is free of malware, malicious game assets, or previously unknown vulnerabilities.

Package digests provide integrity checks and should not be interpreted as proof of authenticity or trustworthiness.

Users should only process packages obtained from trusted sources. The application is not intended to execute extracted package contents.

## Technology Stack

| Technology | Purpose |
|---|---|
| Python | Core application logic |
| PySide6 / Qt | Desktop graphical interface |
| SQLite | Local song selections |
| PyKG | Native PS3 package extraction and generation |
| PyCryptodome (`pycryptodomex`) | Cryptographic package processing |
| C11 / CPython stable ABI | Optional native cryptographic extension and runtime dispatch |
| concurrent.futures | Bounded ordered multicore processing |
| Clang / sanitizers | Native development and regression testing |
| Pytest | Automated testing |
| pytest-cov | Test coverage reporting |
| Ruff | Code linting and formatting |
| Setuptools | Python project packaging |

### Native Package Engine

Early development utilized PkgLens for PS3 package inspection, extraction, and generation.

Although PkgLens successfully extracted package contents, rebuilt packages encountered installation compatibility issues on physical PlayStation 3 hardware during testing.

The project subsequently transitioned toward a native Python package engine based on PyKG.

The vendored PyKG engine provides direct access to package parsing, extraction, cryptographic processing, and template-based package generation without requiring an external package management executable for the native workflow.

The original PkgLens integration has been removed. No external PkgLens executable is required by the application. The extraction, curation and verified build services run locally.

## Architecture

The application follows a modular architecture that separates domain models, parsing, validation, package processing, and presentation.

```text
rock-band-dlc-manager/
├── src/
│   └── rbmanager/
│       ├── crypto/
│       ├── models/
│       │   ├── song.py
│       │   ├── dta_document.py
│       │   ├── package_item.py
│       │   ├── curation_plan.py
│       │   ├── execution_mode.py
│       │   ├── validation_issue.py
│       │   └── validation_result.py
│       ├── parsers/
│       │   └── dta.py
│       ├── services/
│       │   ├── bounded_executor.py
│       │   ├── curator.py
│       │   ├── dta_writer.py
│       │   ├── package_extractor.py
│       │   ├── package_payload_reader.py
│       │   ├── package_validator.py
│       │   ├── worker_allocator.py
│       │   └── package_structure_validator.py
│       ├── vendor/
│       │   └── pykg/
│       │       ├── engine.py
│       │       ├── LICENSE
│       │       └── README.md
│       ├── ui/
│       └── __main__.py
├── native/
│   ├── include/
│   ├── src/
│   │   ├── scalar.c
│   │   ├── arm64.c
│   │   ├── avx2.c
│   │   ├── cpu_features.c
│   │   ├── backend_selector.c
│   │   ├── dispatch.c
│   │   ├── crypto.c
│   │   └── python_module.c
│   └── tests/
├── experiments/
│   └── native/
├── scripts/
├── tests/
│   ├── fixtures/
│   ├── test_dta_parser.py
│   ├── test_dta_writer.py
│   ├── test_distribution_licenses.py
│   ├── test_pykg_security.py
│   ├── test_package_validator.py
│   └── test_package_structure_validator.py
├── pyproject.toml
├── setup.py
├── README.md
└── LICENSE
```

The tree is selective and omits some implemented modules and test files.

### Application Layers

- **Models:** Structured domain objects representing songs, packages, DTA documents, curation plans, and validation results.
- **Parsers:** DTA parsing, encoding detection, and metadata extraction.
- **Services:** Package management, song curation, metadata generation, and security validation.
- **Native:** C cryptographic backends, CPU feature detection, runtime dispatch, and native regression tests.
- **Crypto:** Python backend selection and adapters for the optional native extension and portable fallback.
- **Vendor:** Isolated third-party package processing functionality.
- **UI:** Desktop interface and user interactions.
- **Tests:** Automated regression tests for parsing, metadata preservation, package operations, and security policies.

Core application logic operates independently of the graphical interface, improving testability, maintainability, and extensibility.

## Development Setup

### Prerequisites

- Python 3.12 or newer
- Git
- A supported C compiler and Python development headers for building the optional native extension

The native PyKG engine is included in the repository. A separate PyKG installation is not required.

### Installation

Clone the repository and navigate to the project directory.

Create a virtual environment:

```bash
python3 -m venv .venv
```

Activate the virtual environment on macOS or Linux:

```bash
source .venv/bin/activate
```

On Windows:

```powershell
.venv\Scripts\Activate.ps1
```

Install the project and development dependencies:

```bash
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

The build attempts to compile the optional native extension. A native build is not required to use the Python fallback. On macOS and Linux, set `RB_DISABLE_NATIVE=1` before a clean installation to intentionally omit the extension. An existing built extension must also be absent to exercise the fallback. To build the extension in place for native development:

```bash
python setup.py build_ext --inplace
```

Check the selected backend:

```bash
python -c "from rbmanager.crypto import get_backend; b = get_backend(); print(b.name, b.is_native)"
```

Expected backend names are `arm64`, `avx2`, `scalar`, and `python`. Selection depends on CPU and operating-system capabilities and whether the optional extension can be loaded. Compiler-free native wheels and broader platform distribution remain planned.

### Running the Application

```bash
rbmanager
```

Alternatively:

```bash
python -m rbmanager
```

Choose **Open package** and select a PS3 DLC package. Inspection runs in the background without extracting files. A successful inspection starts with every song checked.

Search by title, artist, album, genre, year or identifier. Click a column heading to sort. Filter by artist and genre, or combine both with search. **Reset filters** restores the full list without changing selections. **Show IDs** reveals song identifiers. Use the checkboxes beside song titles to change individual selections. The **Select visible** checkbox selects or clears only matching rows. The status bar sums file sizes inside song folders and excludes package overhead and shared metadata. Sorting leaves the original song order intact for the selection.

Selections save automatically in `selections.sqlite3` in the application's local data directory. The app stores song identifiers under a key derived from the content ID, title ID, DTA path and ordered song metadata. Renaming or moving a package preserves its selection. Copies with identical key metadata share a selection. A curated subset gets its own selection. An empty selection stays empty. If the database cannot be read, the app shows a warning and starts with all songs checked.

To recover a selection made before this feature, open the original package and click **Use selection from package…**. Choose its curated copy. If the package identifiers, DTA path and song records match, the app replaces the original's checked songs with those in the copy and saves that selection. To select everything again, reset filters and check **Select visible**.

Use **Selected only** or **Excluded only** to review the selection. **Invert visible** affects only matching rows. Export includes all checked songs, including hidden rows, in source order. Estimated output subtracts excluded assets from the original size. Changes to metadata and alignment can affect the final size.

Choose **Settings** to save Low, Auto (default) or Max for extraction and building. Click **Export package** and choose a new .pkg filename. Existing files are never replaced. The verified builder supports debug templates. The application does not install packages.

The FAT32 size guard is on by default. Settings lets you disable it for other storage. The main window estimates remaining space per file and warns when less than 10% remains. Export checks the verified file against the 4,294,967,295-byte ceiling before publication. An oversized file is discarded. Reduce the selection and try again.

Export uses a temporary workspace beside the destination. Allow three times the original size plus 256 MiB free on a volume supporting hard links. For FAT or exFAT drives, export to a compatible local drive first. Cancellation is cooperative and can wait for a validation or curation stage to finish. Once the verified file is published, cancellation cannot undo the save.

### Browse a collection

Choose **Catalog → Scan folder** to inspect a folder and its subfolders without extracting packages. A successful scan replaces the previous folder index. **Rescan** refreshes that folder. Cancelled scans and scans with no supported packages leave the previous index in place. Expand **Scan report** to review warnings, rejected packages, metadata matches skipped during indexing, and inspection failures. Accepted and accepted-with-warning counts are separate. Rescan older catalogs once to populate the report. If every file is rejected, the report remains available in the open dialog while the saved catalog stays unchanged.

Choose **Export JSON** to save all scan results, including package paths relative to the scan folder, counts by issue code, and every error or warning returned by inspection. The report filter affects the display only. Review filenames and messages before sharing. Validation can stop at an earlier stage, so later checks may not have run.

Search by song, artist, album, genre, year, ID or package name. **Repeated IDs** shows identifiers appearing in multiple indexed packages. An ID match alone does not establish identical recordings. Check or clear individual songs independently in each package. A package with identical selection metadata to an earlier file appears only once. A curated subset with different song metadata is a separate entry and can increase the repeated ID count.

To review a repeated ID, click a row and choose **Compare versions…**. The dialog includes every indexed package containing that ID, even when filters hide rows. Check the versions to keep. Save updates only that ID in the affected package selections together. Cancel leaves all selections unchanged. Source packages and previous exports stay untouched.

The local SQLite database stores the last catalog including paths and song metadata. Open **Catalog** again to use the saved index. Select a row and click **Open selected package** to inspect the file again before exporting. Export works one package at a time. Rescan after moving files.

## Testing

Automated testing is a core component of the project's development process.

The test suite covers:

- DTA block extraction.
- Song metadata parsing.
- Character encoding detection.
- Selective DTA generation.
- Original song definition preservation.
- Distribution license notice and metadata verification.
- Unsafe extraction path rejection.
- Symbolic link rejection.
- Windows reserved filename protection.
- Unsupported package content rejection.
- Executable filename rejection.
- Duplicate package path detection.
- File and directory collision detection.
- Binary header validation.
- Initial resource limit enforcement.
- Metadata and encrypted item boundary validation.
- Package signatures, SFO, content ID, DTA, and asset references.
- Integrated inspection, source identity, workspace lifecycle, and extraction verification.
- Cryptographic known-answer vectors, counter boundaries, chunk independence, and retail AES regression tests.
- Native extension and Python fallback equivalence.
- Adaptive worker allocation and bounded executor ordering, backpressure, exceptions, and cancellation.
- Parallel payload and extraction equivalence, source mutation detection, and worker/workspace cleanup.

The desktop tests use Qt's offscreen platform by default. Install the project dependencies to include these tests. Run them separately with `python -m pytest tests/test_main_window.py -q`.

Native experimental and production C tests are separate from the Python suite. The full real-package inventory regression is also separate and uses local user-supplied packages.

Security tests use synthetic package headers and simulated package entries to evaluate malformed or prohibited input without requiring actual malicious software.

Copyrighted game assets and DLC packages are not included in the test suite or repository.

Run the automated test suite:

```bash
pytest
```

Run tests with coverage reporting:

```bash
pytest --cov=rbmanager --cov-report=term-missing
```

Run the package content validation tests:

```bash
pytest tests/test_package_validator.py -v
```

Run the binary structure validation tests:

```bash
pytest tests/test_package_structure_validator.py -v
```

Run the extraction security tests:

```bash
pytest tests/test_pykg_security.py -v
```

Run the multicore extraction regression tests:

```bash
pytest tests/test_worker_allocator.py tests/test_bounded_executor.py \
    tests/test_parallel_payload_reader.py tests/test_package_extractor.py \
    tests/test_package_extractor_parallel.py -q
```

### Native regression testing

Production scalar and ARM64 backends have passed the following tests through the public C API on Apple Silicon:

| Regression | Result |
|---|---:|
| Backend selector combinations | 16/16 |
| Forced-backend configurations | 8/8 |
| Public API correctness checks | 111,914 |
| Concurrent crypto operations (16 workers per backend) | 128,000 |
| ASan/UBSan executions (-O1 and -O3) | 8/8 |
| ASan/UBSan correctness checks | 223,828 |
| ASan/UBSan concurrent crypto operations | 256,000 |
| ThreadSanitizer executions (-O1 and -O3) | 4/4 |
| ThreadSanitizer concurrent crypto operations | 256,000 |

No sanitizer violations or data races were reported in these workloads. Correctness tests use CommonCrypto SHA-1 as an independent reference. Concurrency tests check simultaneous initialization, stable backend selection, keystream/XOR consistency, and round-trip and in-place processing. Passing these tests does not establish universal memory safety or thread safety.

The production AVX2 backend was also tested on a 2017 Intel MacBook Pro (Core i7-7820HQ), including CPU feature detection, backend selection, public API, 55,957 cryptographic correctness checks, and 64,000 concurrent cryptographic calls. Scalar controls passed the same correctness and concurrency regressions on that machine. These tests establish the observed macOS results, not universal cross-platform compatibility. A Linux x86-64 native extension build and targeted synthetic extraction smoke tests also succeeded during development; comprehensive Linux and Windows regression testing remains planned.

On Apple Silicon with Clang, run the production sanitizer regressions:

```bash
bash native/tests/run_dispatch_sanitizers.sh
bash native/tests/run_dispatch_tsan.sh
```

After building the scalar-only and ARM64-enabled release libraries in `native/build/`, run the dispatch benchmark:

```bash
python -u experiments/native/benchmark_dispatch.py
```

The native development scripts were exercised on macOS. The optional Python extension is implemented; cross-platform release build automation and native wheel distribution remain planned.

### Code Quality

Check for linting issues:

```bash
ruff check .
```

Check code formatting:

```bash
ruff format --check .
```

## Development Roadmap

### Phase 1 — Project Foundation

- [x] Project initialization
- [x] Modular application architecture
- [x] Python development environment
- [x] Automated testing infrastructure
- [x] MIT licensing and project documentation

### Phase 2 — Song Metadata

- [x] Song domain model
- [x] DTA block extraction
- [x] Automatic encoding detection
- [x] Song metadata parsing
- [x] Original song definition preservation
- [x] Selective DTA generation
- [x] Metadata encoding preservation

### Phase 3 — Package Curation

- [x] Initial PkgLens integration
- [x] Package extraction
- [x] Song asset directory identification
- [x] Selective package asset filtering
- [x] Package size estimation
- [x] Storage savings calculations
- [x] Non-destructive curation
- [x] Automated curation tests and 66 real-package round trips

### Phase 4 — Native Package Management

- [x] Evaluate alternative package engines
- [x] Vendor PyKG package engine
- [x] Remove GUI dependencies from vendored engine
- [x] Native package extraction
- [x] Template-based package generation
- [x] Package digest verification
- [x] Initial physical PlayStation 3 compatibility testing
- [x] Native package service integration
- [x] Native package service regression tests
- [x] Remove legacy PkgLens integration
- [x] Verify vendored third-party license inclusion in Python source and wheel distributions

### Phase 5 — Security and Validation

- [x] Extraction path protection
- [x] Exclusive file creation
- [x] Symbolic link checks
- [x] Windows reserved filename protection
- [x] DLC content allowlist
- [x] Package item flag validation
- [x] Executable filename rejection
- [x] Duplicate path detection
- [x] File and directory collision detection
- [x] Content validation regression tests
- [x] Initial binary header validation
- [x] Initial package resource limits
- [x] Binary header regression tests
- [x] Complete metadata packet validation
- [x] Header and footer boundary validation
- [x] Encrypted item offset and length validation
- [x] Extraction resource consumption limits
- [x] File signature inspection
- [x] DTA asset reference validation
- [x] Private extraction workspaces
- [x] Automatic failure cleanup
- [x] Pre-repackaging validation
- [x] Integrated inspection and validated extraction
- [x] End-to-end security integration through repackaging

### Performance and Native Acceleration

- [x] Full-inventory extraction baseline
- [x] Sequential Python cryptographic optimization
- [x] Optimized real-package extraction benchmarks
- [x] Portable scalar C prototype
- [x] ARM64 hardware SHA-1 and fused XOR prototype
- [x] Native memory benchmarks and standalone sanitizer tests
- [x] x86-64 AVX2 investigation and experimental validation
- [x] Production scalar, ARM64, and AVX2 C backend implementations
- [x] Runtime CPU feature detection and backend selection on Apple Silicon
- [x] Thread-safe public C API dispatch
- [x] Production scalar and ARM64 correctness, concurrency, ASan, UBSan, and TSan regression tests
- [x] Dispatch overhead benchmark on Apple Silicon
- [x] Production AVX2 runtime regression on Intel macOS
- [ ] Comprehensive Linux and Windows validation
- [ ] SHA-NI investigation (deferred)
- [x] CPython extension and Python fallback integration
- [ ] Cross-platform native wheels
- [x] Adaptive worker allocation (Low, Auto, Max)
- [x] Bounded executor and parallel payload decryption
- [x] Native parallel extraction integration and cooperative cancellation
- [x] Real-package throughput and memory benchmarks on Apple Silicon
- [x] Full 23-package compatibility regression on Apple Silicon

The extraction optimization milestone is complete. Further platform certification, release packaging, and optional future cryptographic optimizations remain separate from the completed extraction phase.

### Phase 6 — Desktop Application

- [x] Persistent package selections and recovery from curated copies
- [x] SQLite song catalog
- [x] Native PySide6 graphical interface
- [x] Single-package inspection and song selection
- [x] Search and sorting within an open package
- [x] Multi-package import workflow
- [x] Searchable song catalog
- [x] Song filtering and sorting
- [ ] Select by artist across the catalog
- [x] Package size and storage savings display
- [x] Package validation feedback
- [x] Package processing progress reporting
- [x] Curated package export workflow

### Phase 7 — Distribution

- [ ] Expanded package compatibility testing
- [ ] End-to-end application testing
- [ ] Cross-platform compatibility testing
- [ ] User documentation
- [ ] Standalone application distribution
- [ ] Verify bundled dependency notices in standalone application distributions
- [ ] Initial public release

## Design Principles

- **Non-destructive:** Original DLC packages remain untouched.
- **Metadata preservation:** Original song definitions are preserved rather than unnecessarily reconstructed.
- **Security by design:** External packages are treated as untrusted input.
- **Deny by default:** Unexpected package content is rejected rather than silently accepted.
- **Defense in depth:** Independent validation layers reduce reliance on any single security mechanism.
- **Data integrity:** Generated packages should be validated before installation.
- **Resource awareness:** Package processing should operate within reasonable memory and storage limits.
- **Modularity:** Core functionality remains independent of the graphical interface.
- **Testability:** Application components are designed with automated testing in mind.
- **Interoperability:** Generated packages should remain compatible with original hardware.
- **Privacy:** Song catalogs and package processing remain local to the user's computer.
- **Transparency:** Validation failures and unsupported content should be communicated clearly to the user.

## Third-Party Software

### PyKG

Rock Band DLC Manager includes a modified version of the package processing engine from [PyKG](https://github.com/AphelionWasTaken/PyKG).

- **Original author:** [Aphelion](https://github.com/AphelionWasTaken)
- **License:** MIT
- **Upstream commit:** `329b31128ebd02fc0803aff53c7640f27d11485b`

Modifications include:

- Removal of graphical interface dependencies.
- Integration into the application's Python package structure.
- Filesystem extraction hardening.
- Additional package header information for structural validation.
- Optimized Python debug keystream generation and native XOR via PyCryptodomex.

The upstream package construction and cryptographic algorithms are retained.

The original license and integration documentation are maintained in:

```text
src/rbmanager/vendor/pykg/
```

### Distribution license verification

PyKG's original MIT license, including its original copyright notice, is preserved unchanged in `src/rbmanager/vendor/pykg/LICENSE`, alongside the vendored engine and upstream attribution README. The application's own MIT license remains at the repository root.

Both license files are explicitly declared in the package's `license-files` metadata. The sdist includes the original files at their repository paths. Wheels include both licenses under their `.dist-info/licenses/` directory, with PyKG's original license and attribution also included alongside the installed vendored code.

The source distribution and wheels built from it (Linux x86-64 native and pure Python) have been inspected and have passed exact-byte license verification, metadata verification, vendored attribution checks, and legacy integration absence checks. The reproducible verification script is included in the repository.

From a clean checkout with development dependencies installed:

```bash
python -m build --outdir dist/native
RB_DISABLE_NATIVE=1 python -m build --outdir dist/python

python scripts/verify_distribution.py \
    dist/native/*.whl dist/native/*.tar.gz \
    dist/python/*.whl dist/python/*.tar.gz
```

On Windows, set and unset `RB_DISABLE_NATIVE` using the shell's environment-variable syntax. The native wheel must be built successfully to test native packaging; the optional build may otherwise produce a Python-only wheel.

This verification covers the application's own license and the vendored PyKG notices in Python distributions. External dependencies such as PySide6 and PyCryptodomex are installed separately and are not bundled in these artifacts. When standalone application bundles or installers are produced, the included third-party components and their required notices must be reviewed and verified separately.

### Historical PkgLens acknowledgment

[PkgLens](https://github.com/primetime43/PkgLens) was used during early development to explore PS3 package structures, inspect package metadata, extract package contents, and evaluate package generation compatibility. The integration has been removed; the project is credited here for its contribution to the initial investigation.

## License

Rock Band DLC Manager is released under the [MIT License](LICENSE).

Copyright © 2026 Ben Leeth.

This license applies to the application's original source code and documentation. Third-party software, game assets, and downloadable content remain subject to their respective licenses and copyrights.

Vendored third-party source code retains its original copyright notices and applicable license terms.

## Disclaimer

Rock Band DLC Manager is an independent, unofficial project and is not affiliated with, endorsed by, or sponsored by Harmonix, Epic Games, Sony Interactive Entertainment, or any associated rights holders.

This project does not distribute copyrighted music, game assets, DLC packages, or game entitlement license files.

The application is intended for the management and curation of content that users are legally entitled to possess and use. License and entitlement management is outside the scope of this project.

Users are responsible for ensuring they have the necessary rights to use and modify their content.

The application is provided without warranty. Users should maintain backups of original packages and exercise caution when processing or installing modified content.

Rock Band and PlayStation are trademarks of their respective owners.

## Acknowledgments

- [Aphelion](https://github.com/AphelionWasTaken) and the [PyKG](https://github.com/AphelionWasTaken/PyKG) project for native Python PS3 package processing functionality.
- [primetime43](https://github.com/primetime43) and the [PkgLens](https://github.com/primetime43/PkgLens) project for PS3 package management tooling and its contribution to early development and format investigation.
- The Rock Band community for its continued efforts to preserve and support legacy gaming experiences.
- The PlayStation 3 homebrew community for its continued research into legacy hardware and software interoperability.

## Author

**Ben Leeth**

Developed as an independent software engineering project combining an interest in music, gaming, software development, defensive engineering, and legacy hardware.
