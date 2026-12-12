# 11. 문제 해결

## 오류 메시지

| 메시지 | 원인 | 해결 |
|---|---|---|
| `템플릿 검증 실패 ... Extra inputs are not permitted` | 모르는 키 (오타) | 메시지에 나온 경로의 키 이름 확인. 에디터에 스키마를 연결하면 미리 잡힘 ([01](01-getting-started.md#에디터-설정-자동완성--오류-표시)) |
| `템플릿 검증 실패 ... Input tag 'xxx' found using 'type'` | 없는 블록 종류 | [04. 블록](04-blocks.md) 목록 확인 |
| `YAML 문법 오류` | 들여쓰기, 따옴표 | `{{`로 시작하는 값은 따옴표로 감싸기: `value: "{{ x }}"` |
| `파일 없음: .../pages/x.yaml` | include 경로 | include 경로는 그 include를 적은 파일 기준 |
| `include 순환 참조` | A가 B를, B가 A를 include | 구조 정리 |
| `페이지 id 중복` | 같은 id가 두 번 | include할 때 `id:`로 덮어쓰기 |
| `pages 오버라이드에 없는 페이지 id` | `--on/--off`나 `_report.pages`의 오타 | 메시지에 나온 "있는 id" 목록 참고 |
| `없는 프로필` | `--profile` 오타 | `profiles` 확인 |
| `없는 언어` | `--lang`에 등록되지 않은 언어 코드 지정 | `translations` 또는 `report.lang` 확인 |
| `이 리포트는 pptx 출력을 허용하지 않습니다` | 템플릿 `formats`에 없는 포맷 요청 | `formats`에 추가하거나 다른 포맷 요청 |
| `[page 'x' block #2 (chart)] 'montly' 값이 데이터에 없습니다` | strict 모드에서 데이터 키 오타 | 위치(페이지, 블록 번호) 확인. 선택 데이터는 `is defined` 사용 |
| `표현식 오류 '...'` | Jinja 문법 오류 | 괄호, 따옴표, 필터 이름 확인 |
| `pie/donut 차트는 series 가 1개여야 함` | 원형·도넛 차트에 `series`를 여러 개 지정 | `series`를 하나만 남기기 |
| `알 수 없는 format 'xxx'` | 포맷 오타 | [05. 숫자 포맷](05-data.md#숫자-포맷) |
| `width 는 0 초과 1 이하여야 함` | `width: 2` 등 | 비율로 (`1/2`) |
| `SVG 이미지는 지원하지 않습니다` | `image` 블록이나 로고에 SVG 파일 지정 | PNG 또는 JPEG로 변환해서 넣기 |
| `이미지 파일 없음` (경고) | 경로 | 이미지 경로는 `report.yaml` 폴더 기준 |
| `링크 대상이 출력되지 않습니다` (경고) | `#페이지-id` 대상이 조건·프로필로 빠짐 | 페이지 on/off 설정이나 링크 대상 ID 확인 |
| `chart: 데이터가 비어 있음` (경고) | `data`가 가리키는 값이 없음 | 키 이름 확인, `--strict`로 실행해 위치 찾기 |

## PDF

**한글이 깨지거나 네모로 나옴 / "한글 TTF 글꼴을 찾지 못해" 경고**

- Linux: `sudo apt install fonts-nanum` (RHEL: `dnf install google-nanum-fonts`)
- 또는 TTF 파일을 `reportkit/fonts/`에 넣거나 `REPORTKIT_PDF_FONT=/path/NanumGothic.ttf`를 지정
- Noto Sans CJK(.otf/.ttc)는 기본 엔진(ReportLab)에서 쓸 수 없습니다. TTF가 필요합니다.

**Chrome 엔진: "PDF 출력에 Chrome/Chromium 이 필요합니다"**

`python -m pip install -e ".[chrome]"` 실행 후 `python -m playwright install chromium`을 실행하거나, `REPORTKIT_CHROME`에 기존 Chrome 실행 파일 경로를 지정하세요. Linux 서버에서는 기본 엔진(`reportlab`)을 권장합니다.

**표가 쪽 중간에서 잘림**

정상입니다. 긴 표는 다음 쪽으로 이어지고 머리글이 반복됩니다. 제목이 있는 12행 미만의 표는 제목과 함께 통째로 다음 쪽으로 넘어갑니다.

## DOCX

**목차에 쪽 번호가 없음**

Word에서 열면 필드를 업데이트할지 묻습니다. "예"를 누르세요. 놓쳤다면 목차를 마우스 오른쪽 버튼으로 눌러 **필드 업데이트 → 전체 목차 업데이트**를 선택합니다.

**"이 문서에는 다른 파일을 참조하는 필드가 있습니다"라는 질문**

목차 자동 갱신 설정 때문에 나오는 질문입니다. 안전하므로 "예"를 누르면 됩니다.

**배경 이미지를 바꾸고 싶음**

Word에서 머리글 영역을 더블클릭하면 배경 그림을 선택할 수 있습니다(텍스트 뒤에 배치되어 있음).

## PPTX

**슬라이드가 가로로 나옴**

기본값이 16:9입니다. A4 세로 슬라이드가 필요하면 `page_setup.slide: paper`를 쓰세요.

**`(계속)` 슬라이드가 생김**

한 장에 들어가지 않는 내용이 있어서 자동으로 나뉜 것입니다. 블록을 줄이거나, 표에 `max_rows`를 두거나, 슬라이드용 페이지를 따로 만드세요([09](09-recipes.md#슬라이드용-페이지-따로-두기)).

**LibreOffice에서 가로 막대 차트 축이 위에 보임**

LibreOffice 표시 차이입니다. PowerPoint에서는 아래에 나옵니다.

## Windows

**콘솔에 한글이 깨짐**

```powershell
$env:PYTHONUTF8 = "1"
chcp 65001
```

`scripts\windows_test.bat`는 이 설정을 포함하고 있습니다.

**경로에 한글이 있어도 되나요?**

됩니다. 템플릿·데이터·출력 경로 모두 한글을 지원합니다.

## 기타

**어떤 페이지가 왜 안 나오는지 모르겠음**

```bash
reportkit pages report.yaml -d data.json [같은 옵션]
```

꺼진 페이지(`○`)라면 `enabled`, 프로필, `--off`, `_report.pages`, `when`을 이 순서로 확인하세요. 특정 포맷에서만 빠진다면 `-f <포맷>`을 붙여 보고 페이지·블록의 `formats`를 확인하세요.

**값이 비어서 나옴**

`--strict`로 실행하면 어떤 키가 없는지 위치와 함께 알려 줍니다.
