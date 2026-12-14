# Rock Band DLC Manager

A desktop application for managing and curating Rock Band downloadable content (DLC) packages for PlayStation 3.

Rock Band DLC Manager is designed to give players greater control over their song libraries by allowing them to browse, filter, and rebuild DLC packages containing only the songs they want.

## Project Status

**Early development — not yet ready for general use.**

The core DTA parser has been implemented and successfully validated against a real-world DLC package containing 111 songs. Package management, the desktop interface, and additional functionality are currently in development.

## Motivation

Rock Band DLC packages can contain dozens or even hundreds of songs. Managing these packages manually can be time-consuming, particularly when only a portion of the included songs is desired.

This project was created to simplify that process while preserving original song metadata and assets, reducing unnecessary storage usage, and providing a more personalized Rock Band experience.

It also serves as an exploration of Python desktop application development, legacy gaming file formats, binary package management, and software interoperability.

## Features

### Implemented

- DTA metadata parsing.
- Automatic UTF-8 and Windows-1252 encoding detection.
- Nested DTA structure handling.
- Original song definition preservation.
- Structured song metadata extraction:
  - Internal song identifier
  - Song title
  - Artist
  - Release year
  - Genre
  - Album
  - DLC pack name
  - Song asset path

### Planned

- Native desktop graphical interface.
- PS3 PKG import and extraction.
- Searchable and sortable song catalog.
- Filtering by artist, title, genre, and release year.
- Individual song and artist selection.
- Estimated package size calculations.
- Selective DTA generation.
- Automated song asset filtering.
- Custom PKG generation.
- Package integrity verification.
- Persistent local song catalog.
- Cross-platform application distribution.

## Technology Stack

| Technology | Purpose |
|---|---|
| Python | Core application logic |
| PySide6 / Qt | Desktop graphical interface |
| SQLite | Local data persistence |
| PkgLens | PS3 package management |
| Pytest | Automated testing |
| Ruff | Code linting and formatting |
| Setuptools | Python project packaging |

## Architecture

The application follows a modular architecture that separates core functionality from the presentation layer.

- **Models:** Structured domain objects representing songs and metadata.
- **Parsers:** DTA parsing, encoding detection, and metadata extraction.
- **Services:** Package management and application-level operations.
- **UI:** Desktop interface and user interactions.

Core application logic is designed to operate independently of the graphical interface, improving testability, maintainability, and extensibility.

## Development Setup

### Prerequisites

- Python 3.12 or newer
- Git
- [PkgLens](https://github.com/primetime43/PkgLens) for package-related functionality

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

### Running the Application

```bash
rbmanager
```

Alternatively:

```bash
python -m rbmanager
```

The current application entry point is a development placeholder.

## Testing

Run the automated test suite:

```bash
pytest
```

Run tests with coverage reporting:

```bash
pytest --cov=rbmanager --cov-report=term-missing
```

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

- [x] Project initialization
- [x] Application architecture
- [x] Song domain model
- [x] DTA block extraction
- [x] Automatic encoding detection
- [x] Song metadata parsing
- [ ] Selective DTA generation
- [ ] PkgLens integration
- [ ] Package asset filtering
- [ ] Package generation and verification
- [ ] SQLite song catalog
- [ ] Desktop graphical interface
- [ ] PlayStation 3 compatibility testing
- [ ] Standalone application distribution

## Design Principles

- **Non-destructive:** Original DLC packages remain untouched.
- **Metadata preservation:** Original song definitions are preserved rather than unnecessarily reconstructed.
- **Data integrity:** Generated packages should be validated before installation.
- **Modularity:** Core functionality remains independent of the graphical interface.
- **Testability:** Application components are designed with automated testing in mind.
- **Privacy:** Song catalogs and package processing remain local to the user's computer.

## License

Rock Band DLC Manager is released under the [MIT License](LICENSE).

Copyright © 2026 Ben Leeth.

This license applies to the application's original source code and documentation. Third-party software, game assets, and downloadable content remain subject to their respective licenses and copyrights.

## Disclaimer

Rock Band DLC Manager is an independent, unofficial project and is not affiliated with, endorsed by, or sponsored by Harmonix, Epic Games, Sony Interactive Entertainment, or any associated rights holders.

This project does not distribute copyrighted music, game assets, DLC packages, or license files. Users are responsible for ensuring they have the necessary rights to use and modify their content.

Rock Band and PlayStation are trademarks of their respective owners.

## Acknowledgments

- The [PkgLens](https://github.com/primetime43/PkgLens) project for PS3 package management tooling.
- The Rock Band community for its continued efforts to preserve and support legacy gaming experiences.

## Author

**Ben Leeth**

Developed as an independent software engineering project combining an interest in music, gaming, software development, and legacy hardware.
