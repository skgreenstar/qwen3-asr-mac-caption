#!/bin/zsh

set -euo pipefail

ROOT="${0:A:h:h}"
cd "$ROOT"

if [[ "$(uname -m)" != "arm64" ]]; then
  echo "Apple Silicon Mac에서만 빌드할 수 있습니다." >&2
  exit 2
fi

swiftc native/system_audio_capture.swift \
  -O \
  -module-cache-path .build/module-cache \
  -target arm64-apple-macosx15.0 \
  -framework ScreenCaptureKit \
  -framework AVFoundation \
  -framework CoreMedia \
  -o .build/qwen-system-audio-capture

.venv/bin/pyinstaller --noconfirm --clean packaging/QwenCaption.spec
codesign --force --deep --sign - "dist/Qwen Caption.app"

echo "PDF 사용자 매뉴얼 생성 중..."
.venv/bin/python scripts/make_pdf_manual.py

echo "DMG 패키징 준비 중..."
DMG_STAGE="dist/dmg_stage"
rm -rf "$DMG_STAGE"
mkdir -p "$DMG_STAGE"
cp -R "dist/Qwen Caption.app" "$DMG_STAGE/"

if [[ -f "dist/Qwen_Caption_User_Manual.pdf" ]]; then
  cp "dist/Qwen_Caption_User_Manual.pdf" "$DMG_STAGE/Qwen_Caption_사용설명서.pdf"
fi

cat << 'EOF' > "$DMG_STAGE/첫_실행_가이드.txt"
[ Qwen Caption 최초 실행 가이드 ]

본 프로그램은 Apple 개발자 등록을 거치지 않은 테스트용 앱이므로, 
인터넷에서 다운로드 후 최초 실행 시 macOS 보안 정책에 의해 차단될 수 있습니다.

아래 방법 중 하나를 사용하여 실행해 주세요.

방법 1. 시스템 설정에서 허용 (마우스 클릭)
1. 'Qwen Caption.app'을 옆의 'Applications' 바로가기 폴더로 드래그하여 복사합니다.
2. 응용 프로그램 폴더에서 앱을 실행한 후, 경고 팝업이 뜨면 [확인]을 누릅니다.
3. Mac의 [시스템 설정] -> [개인정보 보호 및 보안]으로 이동합니다.
4. 아래로 스크롤하여 [보안] 항목에서 "Qwen Caption의 사용이 차단되었습니다" 옆의 [확인 없이 열기]를 클릭합니다.
5. 사용자 암호를 입력하고 실행합니다. (최초 1회만 필요)

방법 2. 터미널 명령어로 격리 해제 (더 빠름)
1. 앱을 'Applications' 폴더로 복사합니다.
2. 터미널(Terminal.app)을 열고 아래 명령어를 실행합니다:
   xattr -cr "/Applications/Qwen Caption.app"
EOF

ln -s /Applications "$DMG_STAGE/Applications"

hdiutil create \
  -volname "Qwen Caption" \
  -srcfolder "$DMG_STAGE" \
  -ov \
  -format UDZO \
  "dist/Qwen-Caption-arm64.dmg"

rm -rf "$DMG_STAGE"
shasum -a 256 "dist/Qwen-Caption-arm64.dmg" > "dist/Qwen-Caption-arm64.dmg.sha256"

echo "완료: dist/Qwen Caption.app"
echo "완료: dist/Qwen-Caption-arm64.dmg"
