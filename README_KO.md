# Voice Assistant WebSocket 애플리케이션

웹 브라우저를 통해 자연스러운 음성 대화를 가능하게 하는 실시간 음성 어시스턴트입니다. 이 애플리케이션은 음성 인식, 언어 이해, 음성 합성을 위해 최첨단 AI 모델을 사용합니다.

## 기능

- **실시간 음성 대화**: 자연스럽게 말하고 음성 응답을 받을 수 있습니다
- **WebSocket 통신**: 낮은 지연시간의 양방향 스트리밍
- **고급 AI 통합**:
  - OpenAI Whisper를 이용한 speech-to-text
  - AWS Bedrock Claude를 이용한 tool 통합 기반의 지능적인 응답
  - OpenAI TTS를 이용한 자연스러운 음성
- **Kooala Platform 통합**: JWT 기반 인증 및 수면/건강 데이터 접근
- **Barge-in 지원**: 사용자가 말하여 어시스턴트 음성을 중단할 수 있습니다
- **세션 관리**: 대화 컨텍스트를 유지합니다
- **Rate Limiting**: 남용을 방지하면서 원활한 작동을 보장합니다
- **프로덕션 준비**: 상태 확인, 로깅 및 오류 처리를 포함합니다

## 필수 요구사항

- Python 3.12 이상
- OpenAI API key (Whisper STT 및 TTS용)
- AWS credentials with Bedrock access (Claude LLM용)
- Kooala platform에서 발급받은 JWT token (인증용, 선택사항)
- Redis (선택사항, 세션 지속성용)
- WebRTC 지원이 가능한 최신 웹 브라우저

## 빠른 시작

### 1. Repository 복제
```bash
git clone <repository-url>
cd llm_pipeline
```

### 2. uv 설치 (빠른 Python Package Manager)
```bash
# On macOS/Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# On Windows
powershell -c "irm https://astral.sh/uv/install.ps1 | iex"

# Or via pip
pip install uv
```

### 3. 의존성 설치
```bash
# uv가 자동으로 가상환경을 만들고 의존성을 설치합니다
uv sync
```

### 4. 환경 설정
```bash
# 예시 환경 파일 복사
cp .env.example .env

# .env를 편집하고 API 키를 추가하세요:
# - OPENAI_API_KEY=your-openai-api-key
# - AWS_ACCESS_KEY_ID=your-aws-access-key
# - AWS_SECRET_ACCESS_KEY=your-aws-secret-key
# - AWS_REGION=us-east-1 (또는 선호하는 region)

# 또는 미리 구성된 환경 파일은 tasoo에게 문의하세요
```

### 5. 애플리케이션 실행
```bash
# 개발 모드
uv run run.py

# 프로덕션 모드 (Gunicorn 사용)
uv run gunicorn --worker-class gthread --threads 10 --workers 1 --timeout 120 -b 0.0.0.0:5000 "app:create_app()"

# 애플리케이션은 http://localhost:5000에서 시작됩니다
```

## 사용법

1. HTTPS로 제공되는 URL에 애플리케이션을 연결합니다 (예: ngrok, cloudflare tunnel 등을 통해)
   2. 마이크 접근을 위해 HTTPS로 제공되어야 합니다
2. 프롬프트가 나타나면 마이크 접근을 허용하세요
3. "Start Recording"을 클릭하고 메시지를 말하세요
4. 어시스턴트가 음성을 처리하고 음성으로 응답합니다
5. 자연스럽게 대화를 계속하세요

## 프로젝트 구조

```
llm_pipeline/
├── app/                          # 애플리케이션 코드
│   ├── __init__.py               # Flask app factory & logging 설정
│   ├── audio_buffer.py           # 오디오 청크 관리 & 침묵 감지
│   ├── auth.py                   # Kooala platform용 JWT token 검증
│   ├── config.py                 # 구성 관리 (환경변수, 설정)
│   ├── kooala_service.py         # Kooala API 통합 (인증, 건강 데이터)
│   ├── llm_service.py            # AWS Bedrock Claude 통합 with tools
│   ├── main.py                   # HTTP routes (상태 확인, status)
│   ├── session_manager.py        # 사용자 세션 & 대화 추적
│   ├── speech_service.py         # OpenAI STT/TTS 통합
│   ├── voice_processor.py        # 음성 파이프라인 오케스트레이션 (STT→LLM→TTS)
│   └── websocket_handlers.py     # WebSocket 이벤트 핸들러 & rate limiting
├── static/                       # 프론트엔드 에셋
│   ├── css/
│   │   └── style.css             # 웹 인터페이스 스타일링
│   └── js/
│       ├── audio_buffer_manager.js   # 클라이언트 측 오디오 버퍼링
│       ├── socket.io.js              # Socket.IO 클라이언트 라이브러리
│       └── voice_client_streaming.js # 메인 WebSocket 클라이언트 & UI
├── templates/
│   └── index.html                # 웹 인터페이스 HTML
├── tests/                        # 테스트 스위트
│   ├── conftest.py              # 테스트 구성 & fixtures
│   ├── integration/             # 통합 테스트
│   └── unit/                    # 단위 테스트
├── .env.example                  # 환경변수 템플릿
├── pyproject.toml               # uv 프로젝트 구성
├── requirements.txt             # Python 의존성
├── uv.lock                      # 의존성 lock 파일
└── run.py                       # 개발 서버 진입점
```

## 구성

### 주요 환경 변수

| Variable | 설명 | 필수 | 기본값 |
|----------|------|------|--------|
| `OPENAI_API_KEY` | STT/TTS용 OpenAI API 키 | 예 | - |
| `AWS_ACCESS_KEY_ID` | Bedrock용 AWS access key | 예 | - |
| `AWS_SECRET_ACCESS_KEY` | AWS secret key | 예 | - |
| `AWS_REGION` | 일반 서비스용 AWS region | 아니오 | `ap-northeast-2` |
| `LLM_AWS_REGION` | Bedrock LLM용 AWS region | 아니오 | `us-east-1` |
| `BEDROCK_MODEL_ID` | Claude 모델 식별자 | 아니오 | `us.anthropic.claude-sonnet-4-20250514-v1:0` |
| `BEDROCK_MAX_TOKENS` | 최대 응답 토큰 수 | 아니오 | `1024` |
| `BEDROCK_TEMPERATURE` | LLM 창의성 (0.0-1.0) | 아니오 | `0.7` |
| `OPENAI_TTS_MODEL` | TTS 모델 (tts-1 또는 tts-1-hd) | 아니오 | `tts-1` |
| `OPENAI_TTS_VOICE` | TTS 음성 선택 | 아니오 | `alloy` |
| `OPENAI_WHISPER_MODEL` | STT 모델 | 아니오 | `whisper-1` |
| `REDIS_ENABLED` | 세션용 Redis 활성화 | 아니오 | `false` |
| `REDIS_URL` | Redis 연결 URL | 아니오 | `redis://localhost:6379` |
| `FLASK_ENV` | 환경 (development/production) | 아니오 | `development` |
| `KOOALA_ENABLED` | Kooala API 통합 활성화 | 아니오 | `false` |
| `KOOALA_API_URL` | Kooala API 베이스 URL | 아니오 | `https://kooala.tassoo.uk` |
| `CORS_ORIGINS` | 허용된 CORS origins | 아니오 | `*` |
| `SESSION_TIMEOUT` | 세션 만료 시간(초) | 아니오 | `3600` |
| `MAX_CONVERSATION_LENGTH` | 최대 대화 기록 수 | 아니오 | `20` |

### 오디오 처리 설정

- **Sample Rate**: 16,000 Hz (OpenAI Whisper 필수)
- **Silence Duration**: 1.5초 (처리 트리거, `SILENCE_DURATION`으로 구성 가능)
- **Silence Threshold**: 500 RMS threshold (`SILENCE_THRESHOLD`로 구성 가능)
- **Audio Chunk Size**: 4,096 bytes (`AUDIO_CHUNK_SIZE`로 구성 가능)
- **Rate Limiting**: 세션당 분당 1,800번의 오디오 제출

## Kooala Platform 통합

이 애플리케이션은 수면과 웰니스 관리를 위한 개인화된 음성 도우미를 제공하기 위해 Kooala 수면/건강 플랫폼과 통합됩니다.

### 주요 기능

- **JWT Authentication**: Kooala 플랫폼 토큰을 통한 안전한 사용자 인증
- **개인화된 응답**: 사용자의 수면 데이터, 목표 및 선호도에 접근
- **수면 분석**: AI가 수면 패턴을 분석하고 인사이트를 제공
- **Smart Alarms**: 수면 최적화된 기상 시간 구성 및 관리
- **건강 추적**: 포괄적인 수면/건강 지표와 통합

### 사용 가능한 AI Tools

Claude LLM은 다음 Kooala API 함수들에 접근할 수 있습니다:

- `get_user_profile`: 사용자 프로필 및 설문 데이터 가져오기
- `get_user_survey`: 사용자 설문 결과 및 선호도 가져오기
- `get_daily_sleep_data`: 특정 날짜의 수면 데이터 가져오기
- `get_monthly_sleep_data`: 월별 평균 수면 데이터 및 트렌드 가져오기
- `get_sound_recommendations`: 개인화된 사운드 추천 가져오기
- `get_hardware_settings`: Kooala 기기의 LED 색상 설정 가져오기
- `update_hardware_settings`: LED 색상 및 조명 제어 업데이트
- `disconnect_for_sleep`: 수면 모드를 위한 기기 연결 해제

### Kooala 통합 설정

1. **통합 활성화**
   ```bash
   # .env 파일에서
   KOOALA_ENABLED=true
   KOOALA_API_URL=https://kooala.tassoo.uk
   ```

2. **인증**
   - Kooala 플랫폼에서 JWT 토큰 획득
   - 클라이언트가 auth 파라미터에 토큰과 함께 연결: `?jwt=your-token-here`
   - 서버가 Kooala 인증 엔드포인트에 대해 토큰 검증

3. **사용법**
   - 사용자는 수면 패턴, 목표에 대해 질문하고 개인화된 조언을 받을 수 있습니다
   - AI 어시스턴트가 사용자의 수면 기록 및 선호도에 대한 컨텍스트를 가지고 있습니다
   - 대화에는 알람 설정 및 수면 분석 검토가 포함될 수 있습니다

### 프로덕션 배포

프로덕션의 경우 gthread worker class와 함께 Gunicorn을 사용하세요:
```bash
# 프로덕션 배포
uv run gunicorn --worker-class gthread --threads 10 --workers 1 --timeout 120 -b 0.0.0.0:5000 "app:create_app()"
```

**참고**: 
- 이 애플리케이션에서 더 나은 성능을 위해 `gthread` worker class를 사용하고 안정성 문제로 인해 eventlet을 제거했습니다.
- WebSocket 처리로 인해 하나의 worker (`--workers 1`)만 권장됩니다
- 향상된 안정성을 위해 eventlet 대신 threading을 사용합니다

## API 엔드포인트

### HTTP 엔드포인트
- `GET /` - 메인 애플리케이션 인터페이스
- `GET /health` - 상태 확인 엔드포인트
- `GET /config/status` - 구성 상태 (개발 전용)

### WebSocket 이벤트

#### Client → Server
- `connect`: 연결 설정
- `authorize`: 연결 후 JWT 토큰으로 인증
- `disconnect`: 연결 해제 시 정리
- `audio_stream`: 오디오 청크 스트림 (barge-in 감지용 `isFirstChunk` 플래그 포함)
- `stop_recording`: 남은 오디오 강제 처리
- `text_input`: 텍스트 직접 전송 (STT 우회)
- `get_conversation_history`: 채팅 기록 검색
- `clear_conversation`: 채팅 기록 지우기
- `restore_session`: 이전 세션 복원

#### Server → Client
- `connected`: 구성 및 사용자 데이터와 함께 연결 확인
- `auth_success`: JWT 인증 성공
- `auth_failed`: JWT 인증 실패
- `transcription`: STT 결과
- `assistant_response`: LLM 텍스트 응답
- `audio_response`: TTS 오디오 청크 (MP3 형식)
- `state_change`: 처리 상태 업데이트
- `error`: 오류 알림 및 파이프라인 오류
- `audio_received`: 오디오 청크 수신 확인
- `conversation_history`: 대화 메시지 배열
- `conversation_cleared`: 기록 지워짐 확인
- `session_restored`: 세션 복원 상태
- `recording_stopped`: 통계와 함께 녹음 중지 확인
- `server_disconnect`: 이유와 함께 서버 시작 연결 해제
- `ping_flush`: 연결 플러시 ping (내부용)

## 문제 해결

### 일반적인 문제

1. **"No audio data received"**
   - 마이크 권한 확인
   - 브라우저가 WebRTC를 지원하는지 확인
   - JavaScript 오류에 대한 콘솔 확인

2. **"Rate limit exceeded"**
   - 더 많은 오디오를 보내기 전에 잠시 대기
   - 기본값: 세션당 분당 1,800번의 오디오 제출

3. **연결 끊김**
   - 네트워크 안정성 확인
   - WebSocket 지원 확인
   - 오류에 대한 서버 로그 검토

4. **음성이 감지되지 않음**
   - 마이크에 가까이서 명확하게 말하세요
   - 오디오 레벨 확인
   - 구성에서 침묵 임계값 조정

### 로그

로그는 다음 위치에 기록됩니다:
- 콘솔 출력 (개발)
- `app_debug.log` 파일
- 구조화된 JSON 로그 (프로덕션)

## 보안 고려사항

- API 키는 절대 버전 관리에 커밋하지 마세요
- 민감한 구성에는 환경변수 (.env)를 사용하세요
- 프로덕션에서 CORS 제한 활성화
- 프로덕션 사용을 위한 적절한 인증 구현
- 정기적인 의존성 업데이트 권장