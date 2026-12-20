@echo off
rem ---------------------------------------------------------------------------
rem  Start Yuri's Revenge through Ares/Syringe with the ymfix mouse-click fixer.
rem
rem  Why: cnc-ddraw stretches the 800x600 game surface to the whole screen, but
rem  the game's menu controls are real Win32 windows that stay in an 800x600
rem  layout space in the top-left corner, so clicks on the visible buttons never
rem  reach them. ymfix translates your real clicks from the visible position into
rem  the game's own coordinates and delivers them to the correct control. It also
rem  removes the leftover 800x600 block that used to cover the top-left corner.
rem  Docs: docs\13-<chinese name>.md
rem
rem  A minimised ymfix console window stays open while you play:
rem    - restore it to see the live log
rem    - do NOT close it while playing. Closing it stops the click translation and
rem      the menus stop responding; to recover, close the game and run this file
rem      again (ymfix alone can be restarted with: ymfix.ps1 -Action watch).
rem  ymfix exits by itself, and undoes its changes, as soon as the game closes.
rem
rem  ASCII only on purpose: cmd.exe mangles UTF-8 batch files.
rem ---------------------------------------------------------------------------
setlocal
set HERE=%~dp0
set GAME_DIR=%HERE%..\rad2
set GAME=%GAME_DIR%\gamemd.exe
set SYRINGE=%GAME_DIR%\Syringe.exe

if not exist "%GAME%" goto nogame
if not exist "%SYRINGE%" goto noares

echo Starting the ymfix mouse-click fixer ...
start "ymfix mouse fix" /min powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%ymfix.ps1" -Action watch
timeout /t 2 /nobreak >nul

echo Starting the game ...
pushd "%GAME_DIR%"
start "" "Syringe.exe" "gamemd.exe"
popd

echo.
echo Ready. Click the buttons where you SEE them.
echo Keep the minimised ymfix window open while playing - it closes itself
echo when the game exits.
timeout /t 5 /nobreak >nul
exit /b 0

:nogame
echo [ERROR] Game not found: %GAME%
pause
exit /b 1

:noares
echo [ERROR] Ares injector not found: %SYRINGE%
echo Run scripts\deploy.ps1 before starting the game.
pause
exit /b 1
