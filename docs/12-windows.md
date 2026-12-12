# 12. Windows 배포판

Windows x64용 포터블 배포판으로, Python 설치 없이 바로 실행할 수 있습니다. 다른 폴더로 옮길 때는 압축을 푼 폴더 전체를 함께 옮기세요.

## 실행하기

1. 릴리즈의 `ReportKit-<버전>-windows-x64.zip`을 압축 해제합니다.
2. 압축을 푼 폴더에서 **ReportKit.exe**를 실행합니다.
3. 시작 화면에서 **템플릿 열기…**로 기존 `report.yaml`을 열거나, **새 보고서…**로 새 템플릿을 저장할 폴더를 선택합니다.
   - 템플릿 옆에 `data.json`이 있으면 자동으로 읽습니다. 다른 파일을 쓰려면 시작 화면의 **데이터 JSON 선택…**을 사용하세요(**기본 데이터**를 누르면 다시 기본 동작으로 돌아갑니다).
4. 편집을 마치면 새 보고서는 **YAML 저장**, 기존 템플릿은 **YAML 사본 저장**으로 저장합니다. **내보내기**에서 HTML, PDF, DOCX, PPTX, XLSX, HWPX 또는 전체 형식 ZIP을 다운로드할 수 있습니다.

편집기는 Microsoft Edge나 Chrome의 앱 창으로 열리며, 두 브라우저가 없으면 기본 브라우저로 열립니다. PDF는 기본 ReportLab 엔진으로 생성됩니다.

## 출력 미리보기

쪽 나눔과 배치는 편집기 상단의 **출력 미리보기**에서 확인하세요.

- **HTML · PDF**: 생성한 파일을 직접 표시합니다.
- **DOCX · PPTX · XLSX**: 설치된 Word · PowerPoint · Excel 또는 PATH에 등록된 LibreOffice로 PDF 변환 결과를 표시합니다.
- **HWPX**: HWPX를 지원하는 한글이 필요하며, 변환 시 한글에서 임시 파일 접근 확인을 요청할 수 있습니다.

변환 앱이 없어도 **원본 다운로드**로 생성된 파일을 바로 저장할 수 있습니다.

## 명령줄에서 실행하기 (CLI)

같은 폴더에 있는 **reportkit-cli.exe**로 명령줄에서도 실행할 수 있습니다.

```powershell
.\reportkit-cli.exe render C:\Reports\report.yaml -d C:\Reports\data.json -f pdf,pptx -o C:\Reports\out
```

## 소스에서 Windows ZIP 빌드

Windows x64에서 Python 3.12를 사용합니다.

```powershell
python -m pip install ".[windows-build]"
python scripts/build_windows.py
```

빌드는 실행 파일로 새 템플릿을 만들고 샘플을 6개 형식으로 출력해 검증한 뒤, `dist`에 ZIP과 SHA-256 체크섬을 저장합니다.
