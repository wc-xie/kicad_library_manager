# KiCad Library Manager

**English** · [简体中文](README.zh-CN.md)　|　[Download](https://github.com/wc-xie/kicad_library_manager/releases/latest) · [Visual guide](docs/guide.md)

A desktop app for managing KiCad symbols, footprints and STEP models. Find missing files, review matches and add the parts you need.

![Demo library with a voltage regulator missing its footprint and 3D model](docs/images/library.png)

The selected **AMS1117-3.3** has a symbol. The two crosses mark a missing footprint and 3D model.

## Choose a workflow

| You have | Open | What you can do |
| --- | --- | --- |
| An LCSC number | **EasyEDA** | Preview a part and import selected assets with [easyeda2kicad](https://github.com/uPesy/easyeda2kicad.py). |
| A manufacturer part number (MPN) | **Find CAD** | Search JLCPCB in the app or open SnapEDA and Ultra Librarian in a browser. Review downloaded files before adding them. |
| A library with gaps | **Batch Update** | Preview missing fields, categories and CAD files for parts with LCSC numbers. |
| A collection to organize | **Library** | Filter by category, assign groups and track parts by project. |

New symbols enter the primary library with a backup. **Merge symbols** consolidates older incremental libraries. **Find CAD** and **Batch Update** keep existing definitions and only add missing resources. The single-part **EasyEDA** workflow can update existing data after confirmation.

## Get started

1. Download the [latest release](https://github.com/wc-xie/kicad_library_manager/releases/latest) for **macOS Apple Silicon** or **Windows x64**. Extract the ZIP. On macOS, move the app to Applications. On Windows, keep the folder intact and run `KiCad Library Manager.exe`.
2. Open **Settings** and select a library folder. Use an empty folder to try the app.
3. Follow the [illustrated walkthrough](docs/guide.md) to import a part and connect the library to KiCad.

[Run from source, test and build](docs/development.md)
