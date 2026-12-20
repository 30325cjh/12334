# APK Screen Translator (Windows)

Windows desktop helper for installing an APK on an Android device/emulator, translating visible game/UI text with Gemini, and keeping a **local test note** for selected numbers.

## Safety / scope
- The number panel only records a displayed number and a proposed test value locally. It does **not** write to game memory, modify game files, intercept processes, or change in-game currency/state.
- Translation works from screenshots captured through ADB. It does not inspect app internals.

## Requirements
- Windows 10/11
- Python 3.10+
- Android Platform Tools (ADB) installed and available on PATH
- Tesseract OCR installed; set `TESSERACT_CMD` environment variable if it is not on PATH
- ADB-enabled Android device or emulator (USB debugging enabled)
- Gemini API key (optional; translation is disabled until configured)

## Run
```powershell
py -m pip install -r requirements.txt
py main.py
```

Connect a device, accept its USB debugging prompt, then drag an APK onto the app or use **APK 선택**. Press **설치** to install it and **화면 캡처** to read the current screen. Set the Gemini key in the app's settings field; it is stored only in the current process and is not written to disk.

Click a detected OCR item to select it. If it is numeric, enter a proposed value and save it to the local test panel. This is a note only and never changes the running game.

## Build EXE
The GitHub Actions workflow builds a Windows executable with PyInstaller and uploads it as an artifact.
