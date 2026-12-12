# Timestamp by EverForgeLabs

A small Windows app that stamps photos with a place, GPS coordinates and a date/time in the bottom-left corner, in the style of a GPS timestamp camera (gold text on a light see-through box). Works fully offline.

## Download

1. Go to https://github.com/EverForgeLabsHQ/EverForge-Community/releases/tag/timestamp-v1.0.0 and click **Timestamp.exe** under **Assets**.
2. If Windows shows "Windows protected your PC", click **More info**, then **Run anyway** (the app isn't code-signed).
3. Windows 10 or 11. No install and no internet needed.

## Use it

1. Put the photos for one site in a folder and name it with the place, GPS, date and start time, for example
   `Tulsa 36.153982,-95.992775 12-1-26 9am` (date and time are optional; use - instead of / because Windows does not allow / in names).
2. Drag the folder onto the app window (or onto `Timestamp.exe` itself), or click the box to choose a folder.
3. Check the place, GPS, date, first photo time and last photo time, then press **Stamp my photos**.
4. Stamped copies are saved on your Desktop in a folder named like `Tulsa - Timestamped`, which opens when done. Your originals are not changed.

Times go up in order through the work day, at least 2 minutes apart, in short bursts with longer breaks so they look like a real series. Portrait photos get the stamp sized like a portrait phone photo, landscape and square photos like a landscape one. The stamped files' date taken, file date and GPS info are set to match the stamp. iPhone `.heic` photos are supported and saved as `.jpg`.

If the folder name has no coordinates, the app uses GPS stored in the photos, then a place you've used before, and otherwise lets you type it.

## Build from source

On Windows with Python 3.10+ installed, run `build.bat`. The app is written to `dist\Timestamp.exe`.

The bundled fallback font is Liberation Sans (SIL Open Font License, see `fonts/`). On Windows the app uses Arial.

Copyright 2026 EverForgeLabs.
