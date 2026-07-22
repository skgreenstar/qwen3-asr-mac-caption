# Qwen3-ASR 1.7B Mac 실시간 자막 PoC

Apple Silicon Mac에서 `Qwen/Qwen3-ASR-1.7B`를 MLX/Metal로 실행하는 정확도 우선 한국어 실시간 자막 프로젝트입니다. Silero VAD가 실제 발화만 ASR에 전달하고, 화면은 번호 없는 Partial/Final 이중 버퍼로 표시합니다. 종료 후에는 전체 문맥 재전사와 선택적 pyannote 화자 분리를 수행합니다.

---

## 📦 초간단 실행 (DMG 앱 배포판)

개발 환경 설정 없이 손쉽게 설치하여 앱을 사용하려면 빌드된 DMG 패키지를 사용하세요.

1. **설치 방법**: `dist/Qwen-Caption-arm64.dmg` 파일을 더블클릭하여 연 후, `Qwen Caption.app`을 `Applications(응용 프로그램)` 폴더로 끌어다 놓아 설치합니다.
2. **최초 실행**: macOS 보안 정책으로 인해 실행이 차단될 수 있습니다. 이 경우 응용 프로그램 폴더에서 앱을 **우클릭(또는 Control+클릭) 후 `열기`**를 선택하거나, `시스템 설정 → 개인정보 보호 및 보안`에서 차단된 앱의 **`확인 없이 열기`**를 클릭해 실행하세요.
3. **사용 설명서**: 상세한 사용 방법과 문제 해결 팁은 함께 제공되는 `dist/Qwen_Caption_User_Manual.pdf` 사용자 매뉴얼 파일에서 확인하실 수 있습니다.

> [!NOTE]
> 배포 앱은 macOS 15 이상을 대상으로 하며, 모델 가중치는 앱 최초 실행 시 자동으로 다운로드(약 3.4GB)됩니다. 직접 앱을 패키징하는 방법은 [`packaging/README.md`](packaging/README.md)를 참고하세요.

---

## 🛠️ 개발 환경 구축 및 빠른 시작

직접 소스 코드를 실행하거나 개발 환경을 구성하려면 아래 단계를 따르세요. 요구 사항은 Apple Silicon Mac, macOS 13 이상, `uv`, `ffmpeg`입니다.

```bash
cd qwen3-asr-mac-caption
uv sync --extra dev
uv run qwen-caption
```

첫 실행은 Hugging Face에서 약 3.4GB의 1.7B 가중치를 내려받습니다. macOS가 요청하면 터미널/실행 앱에 마이크 권한을 허용하세요. 종료는 `Ctrl+C`입니다. 전체 원문은 `transcripts/*.txt`, 문장별 결과와 실행 정보는 `transcripts/*.json`에 저장됩니다.

## 화면 자막 GUI (소스 실행)

명령어 없이 사용하려면 Finder에서 `Qwen Caption.command`를 더블클릭하세요. 처음 한 번 macOS가 실행을 막으면 파일을 우클릭한 뒤 `열기`를 선택하면 됩니다. 또는 터미널에서 아래처럼 실행할 수 있습니다.

```bash
uv run qwen-caption-gui
```

GUI는 두 개의 창으로 구성됩니다.

- **자막 창**: 화면 폭과 글자 크기에 맞춰 한국어 어절 단위로 줄을 정리하며, 마우스로 이동·크기 조절하고 휠로 이전 자막을 볼 수 있습니다.
- **설정 창**: 입력, 인식, 화면 탭에서 소스·주변 대화·화자 분리·글자 크기·테마를 고르고 시작/중지합니다.
- **품질 설정**: `빠른 자막`, `균형`, `최고 품질` 중에서 화면 지연과 정확도를 선택합니다.
- **사전 탭**: 여러 UTF-8 `.txt` 단어 사전을 등록해 동시에 적용합니다.
- **화면 테마**: `검정 배경 + 노란 글씨`, `투명 배경 + 검정 글씨`
- 설정은 macOS의 `~/Library/Application Support/Qwen Caption/settings.json`에 자동 저장됩니다.

마이크를 고르거나 30초만 테스트하려면:

```bash
uv run qwen-caption --list-devices
uv run qwen-caption --device 0 --duration 30
```

## 입력 소스

```bash
# 내장/외장 마이크
uv run qwen-caption --source mic

# Zoom, Webex, Google Meet, YouTube 등 Mac 내부 출력
uv run qwen-caption --source system

# Mac 내부 출력 + 내 마이크
uv run qwen-caption --source mixed --diarize --max-speakers 30
```

> [!IMPORTANT]
> **시스템 및 화면 오디오 녹음 권한 설정**
> `system`과 `mixed`는 Apple ScreenCaptureKit을 사용하며 BlackHole 같은 가상 오디오 드라이버가 필요하지 않습니다.
> 최초 실행 시 **`시스템 설정 → 개인정보 보호 및 보안 → 화면 및 시스템 오디오 녹음`**에서 실행 중인 터미널 또는 사용 중인 IDE(예: VSCode)의 권한을 켠 뒤, 해당 앱을 완전히 종료하고 다시 실행하세요.

`mixed`는 시스템 출력과 마이크를 각각 16kHz mono로 변환합니다. 시스템 재생 중에는 깨끗한 loopback을 우선하고, 재생이 조용할 때는 마이크로 자동 전환해 노트북 스피커의 같은 소리가 두 번 섞이는 현상을 막습니다. 동시에 말하는 양쪽을 모두 보존해야 하는 중요한 회의에서는 여전히 이어폰/헤드폰을 권장합니다.

작고 먼 주변 대화까지 수집하려면 마이크 전용 `ambient` 설정을 사용하세요. Silero가 침묵을 찾을 때마다 발화 전체(최대 12초)를 한 번에 전사해, 서로 다른 화자의 문맥이 짧은 스트리밍 청크에서 섞이는 현상을 줄입니다. 조용한 음성을 더 보존하는 대신 자막은 발화가 끝난 뒤 나오므로 지연이 늘어납니다.

```bash
uv run qwen-caption --source mic --speech-profile ambient --save-audio
```

같은 설정을 프리셋으로 선택할 수도 있습니다.

```bash
# 가까운 주 발화자 중심
uv run qwen-caption --source mic --speech-profile primary

# 작고 먼 주변 대화: 침묵마다 발화 전체를 정확도 우선 전사
uv run qwen-caption --source mic --speech-profile ambient --save-audio

# 시스템 재생 시 시스템 채널 우선, 조용할 때 마이크로 자동 전환
uv run qwen-caption --source mixed --mixed-mode auto

# 이어폰 사용 시 두 채널을 그대로 합산
uv run qwen-caption --source mixed --mixed-mode sum
```

기술·의료·상담 용어는 공백으로 구분해 문맥 힌트로 넣는 편이 좋습니다.

```bash
uv run qwen-caption \
  --context "Qwen3-ASR MLX Kubernetes RAG GraphRAG" \
  --max-line-chars 60
```

용어가 많으면 UTF-8 텍스트 파일을 `--context-file terms.txt`로 전달할 수 있습니다.

여러 분야 사전도 동시에 전달할 수 있습니다.

```bash
uv run qwen-caption \
  --context-file databricks.txt \
  --context-file meeting-terms.txt \
  --context-file names.txt
```

## 자동 화자 분리

화자 분리는 실시간 자막과 분리된 종료 후 2차 패스입니다. 단순 음역대가 아니라 음색·포먼트·발화 특성을 표현한 speaker embedding을 군집화합니다. 인원수를 모르면 자동 추정하며 기본 탐색 범위는 1~20명입니다.

```bash
uv sync --extra speakers

# 최초 한 번: Hugging Face에서 pyannote Community-1 약관 동의 후 토큰 설정
export HF_TOKEN="hf_..."

# 1~20명 자동 추정
uv run qwen-caption --diarize

# 대규모 회의
uv run qwen-caption --diarize --max-speakers 50

# 정확한 인원수를 아는 경우
uv run qwen-caption --diarize --num-speakers 12
```

> [!NOTE]
> **pyannote 화자 분리 이용 시**
> 화자 분리를 위해 pyannote 모델을 사용할 때는 최초 1회 Hugging Face에서 해당 모델 이용 약관에 동의하고 토큰(HF_TOKEN)을 환경 변수로 설정해주어야 올바르게 동작합니다.

결과는 일반 원문 `.txt`, 구조화 결과 `.json`, 화자별 회의록 `.speakers.txt`로 저장됩니다. 화자 수가 많아질수록 겹쳐 말하기, 먼 거리, 짧은 맞장구 때문에 동일 화자가 둘로 갈라지거나 서로 합쳐질 가능성은 커집니다.

## 정확도 우선 기본값

- **모델**: 원본 FP16 `Qwen/Qwen3-ASR-1.7B` (양자화하지 않음)
- **언어**: `Korean` 강제 지정
- **VAD**: Silero VAD, 기본 speech probability 0.5
- **입력/청크**: 16kHz mono, 2초
- **컨텍스트**: 최근 30초로 제한
- **경계**: 에너지 기반 저음량 지점
- **종료 처리**: accuracy 모드의 tail refinement
- **문장 분할**: 안정화된 prefix + 문장 부호/한국어 종결어미 + 침묵 경계
- **화면**: 번호 없는 연속 Final 본문과 수정 가능한 Partial 꼬리

2초는 정확도와 지연의 균형값입니다. 더 즉각적인 화면이 필요하면 `--chunk-sec 1.5`, 문맥이 중요한 회의라면 기본값을 유지하세요. 1초 미만 청크는 정확도 저하와 호출 오버헤드가 커질 수 있어 이 PoC는 최소 0.5초로 제한합니다.

## 성능 측정

```bash
uv run python scripts/benchmark_file.py sample.wav --language Korean
```

출력의 `rtf`가 1보다 작으면 파일 길이보다 빠르게 처리한 것입니다. 실시간 자막에서는 모델 추론뿐 아니라 2초 청크가 모일 때까지의 대기 시간이 추가됩니다.

## 출력 구조

- 문장별 JSON의 `emitted_at_sec`는 자막이 확정되어 출력된 시각이며 단어 정렬 타임스탬프가 아닙니다.
- 화자 라벨은 익명 `화자 1`, `화자 2`입니다. 실제 이름을 지속적으로 기억하려면 별도의 등록 음성/voiceprint 저장소가 필요합니다.
- pyannote 화자 분리는 실시간이 아니라 녹음 종료 후 수행됩니다.
- 실제 한국어 정확도 평가는 회의/상담 음성 및 정답 전사로 CER/WER 테스트 세트를 별도 구성해야 합니다.
