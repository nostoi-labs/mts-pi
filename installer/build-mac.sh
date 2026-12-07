#!/bin/bash
# Builds "MTS Pi Installer.app" in dist/ (not signed: signing and notarising are a separate step, with the developer's
# own Apple account).   uv venv .venv && uv pip install --python .venv/bin/python pywebview pyinstaller
set -eu
cd "$(dirname "$0")"
.venv/bin/pyinstaller --noconfirm --clean --windowed --name "MTS Pi Installer" \
    --osx-bundle-identifier org.nostoi.mtspi.installer \
    --icon art/icon.icns \
    --add-data "mtspi_installer/ui:ui" --collect-submodules mtspi_installer run.py
V=$(.venv/bin/python -c "import mtspi_installer; print(mtspi_installer.__version__)")
P="dist/MTS Pi Installer.app/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $V" "$P"
/usr/libexec/PlistBuddy -c "Add :CFBundleVersion string $V" "$P" 2>/dev/null || /usr/libexec/PlistBuddy -c "Set :CFBundleVersion $V" "$P"
/usr/libexec/PlistBuddy -c "Add :LSApplicationCategoryType string public.app-category.utilities" "$P" 2>/dev/null || true
codesign --force --deep -s - "dist/MTS Pi Installer.app" >/dev/null 2>&1     # the local signature again, after the change
echo "built: dist/MTS Pi Installer.app, version $V"
