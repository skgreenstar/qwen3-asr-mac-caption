# macOS 앱 배포

## 로컬 빌드

```bash
uv sync --extra dev --extra speakers --extra packaging
./scripts/build_macos_app.sh
```

결과물은 `dist/Qwen Caption.app`과 `dist/Qwen-Caption-arm64.dmg`입니다. 모델 가중치는 포함하지 않으며 첫 실행 시 사용자 캐시에 자동 다운로드합니다.

현재 빌드는 Apple Silicon 및 macOS 15 이상을 대상으로 합니다. 생성된 앱에는 ad-hoc 서명만 적용되므로 다른 Mac에서는 우클릭 후 `열기`가 필요할 수 있습니다.

## 일반 배포용 서명과 공증

Apple Developer ID 인증서가 준비되면 ad-hoc 서명 대신 hardened runtime 서명을 적용하고 `notarytool`로 공증한 뒤 `stapler`로 티켓을 첨부해야 합니다.

```bash
codesign --force --deep --options runtime \
  --sign "Developer ID Application: YOUR NAME (TEAMID)" \
  "dist/Qwen Caption.app"

xcrun notarytool submit "dist/Qwen-Caption-arm64.dmg" \
  --keychain-profile "notary-profile" --wait

xcrun stapler staple "dist/Qwen-Caption-arm64.dmg"
```
