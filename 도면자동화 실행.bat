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

rem ---- 압축을 풀지 않고 실행했는지 확인 ----
if not exist "requirements.txt" (
  echo.
  echo [오류] 프로그램 파일을 찾을 수 없습니다.
  echo  ZIP 파일 안에서 바로 실행하지 말고, 오른쪽 클릭 - "압축 풀기"를 한 뒤
  echo  풀린 폴더에서 다시 실행하세요.
  echo.
  pause
  exit /b 1
)

rem ---- 처음 실행 시 전용 환경(.venv) 만들기 ----
if exist ".venv" if not exist ".venv\Scripts\python.exe" rmdir /s /q ".venv"
if not exist ".venv\Scripts\python.exe" (
  echo 처음 실행: 프로그램 환경을 준비합니다. 몇 분 걸릴 수 있습니다...
  %PY% -m venv .venv
  if errorlevel 1 (
    set "STEP=1단계: 프로그램 환경 .venv 만들기"
    if exist ".venv" rmdir /s /q ".venv"
    goto fail
  )
)
set "VPY=.venv\Scripts\python.exe"

rem ---- 필요한 패키지 설치 (requirements.txt가 바뀌었을 때만) ----
fc /b requirements.txt ".venv\installed-requirements.txt" >nul 2>nul
if errorlevel 1 (
  echo 필요한 패키지를 설치합니다... ^(진행 기록: 설치기록.txt^)
  "%VPY%" -m pip install --upgrade pip > "설치기록.txt" 2>&1
  "%VPY%" -m pip install --prefer-binary --timeout 60 -r requirements.txt >> "설치기록.txt" 2>&1
  if errorlevel 1 (
    set "STEP=2단계: 패키지 내려받기·설치"
    goto fail
  )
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
echo [오류] 설치 중 문제가 생겼습니다 - %STEP%
%PY% --version
if exist "설치기록.txt" (
  echo.
  echo ---- 설치기록.txt 마지막 부분 ----
  powershell -NoProfile -Command "Get-Content -Path '설치기록.txt' -Tail 15"
  echo ----------------------------------
)
echo.
echo  확인할 것:
echo   - 인터넷 연결 ^(회사망은 보안 프로그램·프록시 때문에 막힐 수 있음^)
echo   - 폴더 경로가 OneDrive·바탕화면 동기화 폴더면 C:\도면자동화 같은 곳으로 옮겨서 실행
echo   - Python 버전은 3.10~3.12 권장
echo  계속 실패하면 이 창과 설치기록.txt를 캡처해서 알려주세요.
pause
exit /b 1
