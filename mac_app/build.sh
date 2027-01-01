#!/bin/bash
# 建立「戀愛家教.app」。這是測試版：只能在這台 Mac 使用，會直接執行本專案的程式。
set -e
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
APP="$ROOT/mac_app/戀愛家教.app"

# 沒有變更就保留現有版本：重建會讓使用者已開啟的「輔助使用」權限失效
NEWER="$(find "$ROOT/mac_app/Helper.swift" -newer "$APP/Contents/MacOS/LoveTutor" 2>/dev/null || true)"
if [ -x "$APP/Contents/MacOS/LoveTutor" ] && [ -z "$NEWER" ] && [ "$1" != "--force" ]; then
  echo "小幫手沒有變更，保留現有版本。要強制重建請加 --force。"
  exit 0
fi

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
swiftc -O "$ROOT/mac_app/Helper.swift" -o "$APP/Contents/MacOS/LoveTutor"

# 由首頁的圖示產生 App 圖示；做不出來也不影響功能
ICON="$(mktemp -d)"
if qlmanage -t -s 512 -o "$ICON" "$ROOT/line_export/static/icon.svg" >/dev/null 2>&1; then
  sips -s format icns "$ICON/icon.svg.png" --out "$APP/Contents/Resources/AppIcon.icns" >/dev/null 2>&1 || true
fi
rm -rf "$ICON"

"$ROOT/.venv/bin/python" - "$APP/Contents/Info.plist" "$ROOT" <<'PY'
import plistlib, sys
path, root = sys.argv[1:]
with open(path, "wb") as f:
    plistlib.dump({
        "CFBundleIdentifier": "local.lovetutor.helper",
        "CFBundleName": "戀愛家教",
        "CFBundleDisplayName": "戀愛家教",
        "CFBundleExecutable": "LoveTutor",
        "CFBundleIconFile": "AppIcon",
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "0.1",
        "CFBundleVersion": "1",
        "LSMinimumSystemVersion": "14.0",
        "NSDesktopFolderUsageDescription": "用來讀取放在桌面的戀愛家教資料，以及 LINE 儲存的聊天記錄。",
        "NSDocumentsFolderUsageDescription": "用來尋找 LINE 儲存的聊天記錄。",
        "NSDownloadsFolderUsageDescription": "用來尋找 LINE 儲存的聊天記錄。",
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
        "CFBundleURLTypes": [{"CFBundleURLName": "local.lovetutor.helper", "CFBundleURLSchemes": ["lovetutor"]}],
        "HelperPython": f"{root}/.venv/bin/python",
        "HelperScript": f"{root}/line_export/web.py",
    }, f)
PY
codesign --force --sign - "$APP"
echo "已建立：$APP"
echo "這是新的版本，macOS 會把它當成另一個程式。請執行以下指令清除舊權限，再重新允許："
echo "tccutil reset Accessibility local.lovetutor.helper"
