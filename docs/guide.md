# From a part number to a KiCad library

[Home](../README.md) · [简体中文](guide.zh-CN.md)

The screenshots use a demo library. For a first run, open **Settings**, choose an empty **Library root path**, set **KiCad library name** to `Demo` and **KiCad path variable** to `DEMO_ROOT`. Click **OK**. For an existing library, match its name and path variable.

New installations use the **KiCad Library** folder in your system Documents directory, library name `MyLibrary` and variable `KLM_ROOT`. Saved settings take precedence. If you used an earlier default without saving it, select the original folder, library name and variable in **Settings** before importing.

## 1. Import a part by LCSC number

![EasyEDA search result for C16581 with symbol and footprint previews](images/easyeda.png)

1. Open **EasyEDA**, enter `C16581` in **LCSC number** and click **Search**.
2. Compare the part number and package with the datasheet. The left preview shows the symbol. The right shows the footprint, including center pad 9.
3. Select **Symbol**, **Footprint** and, if available, **3D model (STEP)**. Click **Import**.

For an existing part, leave file options unchecked to update information only. Review any replacement prompt before confirming.

## 2. Find missing CAD files by model

![Library gaps lists the missing footprint and STEP for AMS1117-3.3](images/search.png)

Open **Find CAD**. Select a row in **Library gaps** to fill the search box. Here, `AMS1117-3.3` needs a footprint and STEP. Choose one route.

- **Search JLCPCB** shows results in the app. Double-click a result to stage its EasyEDA files.
- **SnapEDA** and **Ultra Librarian** open the search in your browser. No API key is needed. The site may require sign-in. Download a KiCad ZIP or STEP and drag it into the dialog.
- **Add files** accepts ZIP, `.kicad_sym`, `.kicad_mod`, `.step` and `.stp`. Use **Saved ZIPs** for archives in the library’s `source/` folder. Make cloud files available offline first.

**Match missing parts online** sends the scoped LCSC numbers or part numbers to JLCPCB/EasyEDA after confirmation. With no LCSC number, automatic matching requires a unique exact MPN.

## 3. Review before adding

![Import review keeps the existing symbol and previews the proposed four-pad footprint](images/review.png)

The selected row keeps the existing symbol. **New files** lists only the footprint and STEP. Check **Target MPN**, then use the right panel to inspect each candidate. Drag a STEP preview to rotate it.

Use **Set target** only for a verified alias. Skip ambiguous matches and compare pin numbers with pad positions, even when the counts agree. Click **Add selected** to write the checked rows.

## 4. Fill gaps by LCSC number in bulk

![Batch Update lists category, footprint and STEP additions for the selected regulator](images/batch.png)

This is an alternative to steps 2–3 for parts with LCSC numbers.

1. Open **Batch Update** for the library, or select rows and right-click **Batch Update Selected**.
2. Choose the fields and files to check. Click **Preview changes** to query the catalog without writing files. Rows without a number are skipped.
3. Read **Additions** and **Status**. In the example, the regulator can also gain a category. Clear unwanted rows and click **Add selected**. **Stop** leaves completed additions in place.

## 5. Use the files in KiCad

- In **Configure Paths**, point `DEMO_ROOT` to the library root. Register `Demo.pretty` in the footprint library table and `Demo.kicad_sym` in the symbol library table when present.
- New symbols from **Find CAD** and **Batch Update** are appended to `Demo.kicad_sym`. Existing symbol definitions are preserved, with a backup under `backups/` before a change. Register only the primary symbol library in KiCad.
- Check the footprint reference, STEP link, origin and orientation in KiCad. Adding a file does not change an existing reference.

## Upgrade an existing library

Click **Merge symbols** to consolidate symbols from older incremental libraries. The operation backs up the primary library and inputs, stops on conflicting definitions and archives the merged inputs as `.kicad_sym.merged`. Running it again makes no changes. Reload the library in KiCad after merging.

The status bar reports component, symbol, footprint and model counts separately. Components with only a footprint or model do not appear in KiCad’s symbol chooser.
