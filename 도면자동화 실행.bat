@echo off
chcp 65001 >nul
title 도면자동화
cd /d "%~dp0"

rem ---- Python 찾기 ----
set "PY="
python --version >nul 2>nul && set "PY=python"
if not defined PY (
  py -3 --version >nul 2>nul && set "PY=py -3"
)
if not defined PY (
  echo.
  echo [오류] Python이 설치되어 있지 않습니다.
  echo  https://www.python.org/downloads/ 에서 Python 3.10 이상을 설치하세요.
  echo  설치 화면에서 "Add Python to PATH"를 꼭 체크하세요.
  echo.
  pause
  exit /b 1
)

rem ---- 처음 실행 시 전용 환경(.venv) 만들기 ----
if not exist ".venv\Scripts\python.exe" (
  echo 처음 실행: 프로그램 환경을 준비합니다. 몇 분 걸릴 수 있습니다...
  %PY% -m venv .venv
  if errorlevel 1 goto fail
)
set "VPY=.venv\Scripts\python.exe"

rem ---- 필요한 패키지 설치 (requirements.txt가 바뀌었을 때만) ----
fc /b requirements.txt ".venv\installed-requirements.txt" >nul 2>nul
if errorlevel 1 (
  echo 필요한 패키지를 설치합니다...
  "%VPY%" -m pip install --upgrade pip >nul
  "%VPY%" -m pip install -r requirements.txt
  if errorlevel 1 goto fail
  copy /y requirements.txt ".venv\installed-requirements.txt" >nul
)

rem ---- 서버 실행 + 브라우저 열기 ----
set "PORT=8000"
echo.
echo  도면자동화 대시보드: http://127.0.0.1:%PORT%
echo  이 창을 닫으면 프로그램이 종료됩니다.
echo.
start "" /min cmd /c "timeout /t 4 /nobreak >nul && start http://127.0.0.1:%PORT%"
"%VPY%" -m drawmatch serve --port %PORT%
echo.
echo 서버가 종료되었습니다. (8000번 포트를 다른 프로그램이 쓰고 있으면 실행되지 않습니다)
pause
exit /b 0

:fail
echo.
echo [오류] 설치 중 문제가 생겼습니다. 인터넷 연결을 확인하고 다시 실행하세요.
echo  계속 실패하면 위에 표시된 메시지를 캡처해서 알려주세요.
pause
exit /b 1
