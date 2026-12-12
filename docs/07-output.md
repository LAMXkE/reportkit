# 07. 출력 포맷

같은 템플릿과 데이터로 HTML, PDF, DOCX, PPTX, XLSX, HWPX를 만듭니다. 페이지 선택, 반복, 언어 선택은 모든 포맷에서 공유합니다.

| 포맷 | 리포트 페이지의 출력 단위 | 차트 | 목차 |
|---|---|---|---|
| HTML | 화면 카드 | SVG | 페이지 순번과 앵커 링크 |
| PDF (ReportLab) | 한 쪽 이상 | PNG 220dpi | 실제 쪽 번호와 책갈피 |
| DOCX | Word 구역 | PNG 200dpi | Word 목차 필드 |
| PPTX | 슬라이드 한 장 이상 | 편집 가능한 PowerPoint 차트 | 실제 슬라이드 번호와 링크 |
| XLSX | 워크시트 | 편집 가능한 Excel 차트 | 워크시트 셀 링크 |
| HWPX | 한글 구역 | PNG | 책갈피 링크 |

## 페이지 경계와 차트 글자

- 여러 블록을 담은 파일을 `include`하면 로드할 때 개별 블록으로 펼쳐지므로 페이지 경계에서 나뉠 수 있습니다. 한 덩어리로 이어서 보여야 하는 블록은 `flex`로 묶으세요. PDF는 한 쪽에 들어가는 `flex` 묶음을 남은 공간이 부족할 때 다음 쪽으로 통째로 옮기고, PPTX는 슬라이드 한 장보다 큰 묶음만 자식 블록 단위로 나누며 경고를 남깁니다.
- XLSX는 이미지와 차트를 각각 한 행 안에 넣고, 캡션(`caption`)은 같은 행 아래쪽에 배치합니다. Excel의 행 높이 제한에 맞춰 큰 이미지는 축소되며, `flex` 묶음은 자식 블록을 위에서 아래로 펼쳐서 기록합니다.
- 차트 범례나 축 라벨이 잘리지 않도록 이미지 여백을 자동으로 확보합니다. PPTX·XLSX는 기본적으로 편집 가능한 네이티브 차트를 사용하지만, 범례나 범주가 잘릴 위험이 큰 차트는 이미지로 대체해 넣고 출력 미리보기와 CLI에 경고를 표시합니다. 이 경우 차트를 직접 편집할 수 없으며, XLSX에서 원본 데이터를 수정해도 이미지가 갱신되지 않습니다.
- 글꼴과 인쇄 앱에 따라 최종 쪽 나눔이 달라질 수 있습니다. [출력 미리보기](08-cli-api.md#출력-미리보기)에서 실제 결과를 확인하세요.

## 포맷 제한

```yaml
formats: [pdf, docx]          # report.yaml 최상위: 이 리포트가 허용하는 포맷
```

```yaml
- include: pages/summary_slide.yaml
  formats: [pptx]             # 페이지·블록: 이 포맷에서만 출력
```

- 허용하지 않는 포맷을 요청하면 `이 리포트는 pptx 출력을 허용하지 않습니다 (허용: pdf, docx)` 오류가 나고, 아무 파일도 만들지 않습니다.
- `-f all`은 허용된 포맷을 모두 만듭니다. Python에서도 `report.render(data, formats=report.allowed_formats)`로 같은 결과를 얻습니다.
- 포맷마다 문서를 따로 계산하므로 목차·쪽 번호도 포맷별로 정확합니다.

## HTML

- 이미지·차트·CSS가 모두 들어간 **파일 하나**입니다. 메일 첨부나 사내 포털 게시에 좋습니다.
- 화면에서는 용지 모양 카드로 보이고, 폭이 860px 이하(휴대폰)면 한 열로 바뀝니다.
- 화면용 파일입니다. 인쇄·배포용으로는 PDF를 쓰세요.

## PDF

두 가지 엔진이 있습니다.

| | `reportlab` (기본) | `chrome` |
|---|---|---|
| 필요한 것 | pip 패키지 + 한글 TTF 글꼴 | Chrome/Chromium + playwright |
| Linux 서버/컨테이너 | **적합** (가볍고 빠름) | 무거움 (브라우저 프로세스) |
| 목차 쪽 번호·책갈피 | O | X |
| 머리글/바닥글 배경 이미지, 페이지 배경 | O | 텍스트·로고·배경색만 |
| 모양 | 테마 기반 별도 구현 | HTML과 똑같음 |

```bash
reportkit render ... -f pdf                       # reportlab
reportkit render ... -f pdf --pdf-engine chrome   # chrome
REPORTKIT_PDF_ENGINE=chrome reportkit render ...  # 환경변수로 기본값 변경
```

```python
report.render(data, formats=["pdf"], options={"pdf_engine": "chrome"})
```

Chrome 엔진의 Chrome 위치는 `REPORTKIT_CHROME` 환경변수로 지정할 수 있습니다.

### 한글 글꼴

ReportLab은 **TrueType(.ttf) 글꼴만** PDF에 넣을 수 있습니다. Noto Sans CJK처럼 .otf/.ttc(CFF) 글꼴은 쓸 수 없습니다.

글꼴은 다음 순서로 찾습니다.

1. 테마 `fonts.pdf_regular` / `fonts.pdf_bold` (TTF 경로)
2. 환경변수 `REPORTKIT_PDF_FONT` / `REPORTKIT_PDF_FONT_BOLD`
3. `reportkit/fonts/*.ttf` (파일 이름에 bold가 있으면 굵은 글꼴)
4. 시스템 경로: 나눔고딕(`/usr/share/fonts/truetype/nanum/` 등), Noto Sans KR TTF, 맑은 고딕(`C:/Windows/Fonts/malgun.ttf`)
5. `fc-list`로 찾은 한글 .ttf

| 환경 | 할 일 |
|---|---|
| Windows | 없음 (맑은 고딕 자동 사용) |
| Ubuntu/Debian | `sudo apt install fonts-nanum` |
| RHEL/Rocky | `sudo dnf install google-nanum-fonts` 또는 TTF를 `reportkit/fonts/`에 복사 |
| Docker | 저장소의 `Dockerfile` 참고 |

하나도 찾지 못하면 내장 CID 글꼴로 만들고 경고를 출력합니다. 이 경우 글꼴이 PDF에 들어가지 않아 뷰어에 따라 한글이 깨질 수 있으니, 서버에는 반드시 TTF를 설치하세요.

## DOCX

- 페이지 제목은 Word **제목 1** 스타일이고, heading은 제목 2~4입니다. 탐색 창과 목차에 잡힙니다.
- 페이지마다 Word **구역**(section)이 나뉘어서, 페이지별 머리글/바닥글/배경이 다를 수 있습니다.
- 목차는 Word 목차 필드입니다. 쪽 번호는 Word가 파일을 열 때 갱신합니다(Word가 업데이트할지 물어봄). 비어 있으면 목차를 마우스 오른쪽 버튼으로 눌러 **필드 업데이트**를 선택하세요. LibreOffice에서는 **도구 → 업데이트 → 모두 업데이트**를 선택합니다.
- 글꼴은 테마 `fonts.office`(기본 맑은 고딕)로 지정됩니다. 그 글꼴이 없는 PC에서는 Word가 대체 글꼴을 씁니다.

## PPTX

- 슬라이드 크기는 `page_setup.slide`: `16:9`(기본), `4:3`, `paper`(용지와 같은 크기, 예: A4 세로)입니다.
- **같은 페이지 정의를 슬라이드에 맞게 자동으로 배치합니다.** 블록마다 필요한 높이를 계산하고, 차트·이미지처럼 늘어날 수 있는 블록이 남는 공간을 나눠 가집니다.
- 내용이 한 장에 안 들어가면 `제목 (계속)` 슬라이드가 자동으로 생깁니다. 선택한 언어가 `en` 또는 `en-US`처럼 영어이면 `(continued)`를 붙입니다. 긴 표는 행 단위로 나뉘고 머리글이 반복됩니다. 슬라이드 끝에 heading만 남지 않도록 다음 장으로 넘깁니다.
- 차트는 PowerPoint 네이티브 차트라서 **"데이터 편집"으로 값을 고칠 수 있습니다.** `compact_ko` 포맷은 Excel 서식으로 표현할 수 없어서 값을 억/만 단위로 나눠 넣고 단위를 서식에 붙입니다.
- 목차 슬라이드의 항목을 클릭하면 해당 슬라이드로 이동합니다(슬라이드 쇼 모드).

PPTX를 발표용으로 다듬으려면, 슬라이드용 페이지를 따로 만들고 `formats`로 나누는 방법이 좋습니다. 한 번 실행하면 포맷마다 맞는 페이지만 들어갑니다.

```yaml
pages:
  - include: pages/cover.yaml
  - include: pages/summary.yaml               # 문서용 (표·각주 많음)
    formats: [pdf, docx, html]
  - include: slides/summary.yaml              # 발표용 (KPI 3개 + 차트 1개)
    formats: [pptx]
  - include: pages/appendix.yaml
    formats: [pdf, docx]
```

```bash
reportkit render report.yaml -d data.json -f all
```

## XLSX · HWPX

```bash
reportkit render report.yaml -d data.json -f xlsx -f hwpx -o out
```

- **XLSX**는 페이지마다 워크시트를 하나씩 만들고 블록을 위에서 아래로 배치합니다.
  - 표, KPI 카드, 키-값(`kv`) 블록의 숫자는 숫자 셀로, 날짜 서식(`date`)을 지정한 ISO 날짜 문자열은 날짜 셀로 저장합니다. `compact_ko` 같은 축약 서식을 써도 셀에는 원래 숫자 값이 들어가므로 수식이나 집계에 바로 쓸 수 있습니다.
  - 차트는 `Chart Data` 워크시트의 값을 수정하면 자동으로 갱신됩니다.
  - 한 시트 안의 블록은 열 너비를 공유하며, 가로 `flex` 블록도 위에서 아래로 펼쳐서 기록합니다. 머리글·바닥글 텍스트는 인쇄 설정에 들어가고, 페이지 배경과 머리글·바닥글 이미지 장식은 생략됩니다. 표의 합계 셀에는 내보낼 시점에 계산된 숫자가 저장됩니다.
- **HWPX**는 한글에서 편집할 수 있는 문단과 표를 만듭니다.
  - 머리글·바닥글과 페이지 배경은 구역별로 적용합니다. 머리글·바닥글의 `items`에 있는 텍스트와 이미지는 한 문단에 순서대로 들어갑니다.
  - 차트는 PNG 이미지로 포함되며, 목차 항목은 내보낼 때 만든 책갈피로 이동합니다.
  - 파일 생성은 Windows와 Linux 모두에서 가능하고, 최종 쪽 나눔은 한글 버전과 설치된 글꼴에 따라 달라질 수 있습니다.

## 미리 보기 차이

LibreOffice로 DOCX/PPTX를 열면 Office와 조금 다르게 보일 수 있습니다(글꼴 대체, 목차 필드 미갱신, 가로 막대 차트 축 위치 등). 최종 확인은 Word/PowerPoint에서 하세요.
