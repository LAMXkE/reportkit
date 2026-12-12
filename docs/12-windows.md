# Windows에서 ReportKit 실행

1. 릴리즈의 `ReportKit-<버전>-windows-x64.zip`을 압축 해제합니다.
2. 압축을 푼 폴더에서 **ReportKit.exe**를 실행합니다.
3. **템플릿 열기…**에서 기존 `report.yaml`을 선택하거나 **새 보고서…**에서 저장할 폴더를 선택합니다.
4. 편집한 템플릿은 **YAML 저장**으로 저장합니다. **내보내기**에서는 HTML, PDF, DOCX, PPTX, XLSX, HWPX 또는 전체 형식 ZIP을 고를 수 있습니다.

쪽 나눔과 배치는 **출력 미리보기**에서 확인하세요. HTML과 PDF는 생성한 파일을 직접 표시합니다. DOCX·PPTX·XLSX는 설치된 Word·PowerPoint·Excel 또는 PATH에 등록된 LibreOffice로 인쇄 결과를 만듭니다. HWPX는 HWPX를 지원하는 한글이 필요하며 파일 접근 확인을 요청할 수 있습니다. 변환 앱 없이도 원본은 내려받을 수 있습니다.

Windows x64용 포터블 배포판입니다. Python 설치 없이 실행할 수 있습니다. 편집기는 Microsoft Edge나 Chrome의 앱 창을 사용하며, 두 프로그램이 없으면 기본 브라우저를 엽니다. 다른 폴더로 옮길 때는 압축을 푼 폴더 전체를 옮기세요. PDF는 기본 ReportLab 엔진으로 생성됩니다.

템플릿 옆에 `data.json`이 있으면 자동으로 읽습니다. 다른 JSON을 쓰려면 시작 화면의 **데이터 JSON 선택…**을 사용하세요.

같은 폴더에 있는 **reportkit-cli.exe**는 명령줄용입니다.

```powershell
.\reportkit-cli.exe render C:\Reports\report.yaml -d C:\Reports\data.json -f pdf,pptx -o C:\Reports\out
```

## 소스에서 Windows ZIP 빌드

Windows x64에서 Python 3.12를 사용합니다.

```powershell
python -m pip install ".[windows-build]"
python scripts/build_windows.py
```

빌드는 실행 파일로 새 템플릿을 만들고 샘플을 6개 형식으로 출력한 뒤, `dist`에 ZIP과 SHA-256 체크섬을 저장합니다.
