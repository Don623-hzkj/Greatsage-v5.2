#!/usr/bin/env bash
# 构建 GreatSage.app（需要 macOS Command Line Tools 的 swiftc）
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$HERE")"
SRC="$HERE/GreatSageApp/Sources"
BUILD="$HERE/build"
APP="$ROOT/GreatSage.app"
mkdir -p "$BUILD" "$APP/Contents/MacOS" "$APP/Contents/Resources"

echo "[build] swiftc ..."
swiftc -swift-version 5 -parse-as-library -O -o "$BUILD/GreatSage" "$SRC"/*.swift

echo "[build] icon ..."
python3 "$HERE/make_icon.py" "$BUILD/AppIcon.iconset" 2>/dev/null || true
if [ -d "$BUILD/AppIcon.iconset" ]; then
  iconutil -c icns "$BUILD/AppIcon.iconset" -o "$APP/Contents/Resources/AppIcon.icns"
fi

cp "$BUILD/GreatSage" "$APP/Contents/MacOS/GreatSage"
cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Great Sage</string>
  <key>CFBundleDisplayName</key><string>Great Sage</string>
  <key>CFBundleExecutable</key><string>GreatSage</string>
  <key>CFBundleIdentifier</key><string>org.greatsage.app</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.2.0</string>
  <key>CFBundleVersion</key><string>2</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.education</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSPrincipalClass</key><string>NSApplication</string>
</dict>
</plist>
PLIST

codesign --force --deep --sign - "$APP" >/dev/null 2>&1 || true
touch "$APP"
echo "[build] done -> $APP"
