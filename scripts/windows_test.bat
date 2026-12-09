@echo off
rem reportkit Windows 테스트: 가상환경 생성 -> 설치 -> pytest -> 샘플 4개 포맷 출력
rem 결과는 test_log.txt 에 저장된다. 프로젝트 폴더 어디서 실행해도 된다.
chcp 65001 >nul
setlocal
set PYTHONUTF8=1
cd /d "%~dp0.."
set LOG=%CD%\test_log.txt
echo [%date% %time%] reportkit Windows test > "%LOG%"

set PY=
py -3.12 --version >nul 2>&1 && set PY=py -3.12
if not defined PY ( py -3 --version >nul 2>&1 && set PY=py -3 )
if not defined PY ( python --version >nul 2>&1 && set PY=python )
if not defined PY (
  echo [FAIL] Python 을 찾지 못했습니다. >> "%LOG%"
  echo Python 을 찾지 못했습니다. test_log.txt 확인
  pause
  exit /b 1
)
echo [python] %PY% >> "%LOG%"
%PY% --version >> "%LOG%" 2>&1

if not exist .venv (
  echo [step] venv 생성 >> "%LOG%"
  %PY% -m venv .venv >> "%LOG%" 2>&1
)
call .venv\Scripts\activate.bat
echo [step] pip install >> "%LOG%"
python -m pip install -q --upgrade pip >> "%LOG%" 2>&1
python -m pip install -q -e ".[dev]" >> "%LOG%" 2>&1
if errorlevel 1 ( echo [FAIL] pip install >> "%LOG%" & goto done )
python -m pip list --format=freeze >> "%LOG%" 2>&1

echo [step] pytest >> "%LOG%"
python -m pytest -q -rs >> "%LOG%" 2>&1
echo [pytest exit] %errorlevel% >> "%LOG%"

echo [step] render >> "%LOG%"
reportkit render examples\monthly_sales\report.yaml -d examples\monthly_sales\data.json -f all -o out --on appendix >> "%LOG%" 2>&1
echo [render exit] %errorlevel% >> "%LOG%"
dir out >> "%LOG%" 2>&1

:done
echo [end %date% %time%] >> "%LOG%"
echo 완료: test_log.txt 를 확인하세요.
pause
