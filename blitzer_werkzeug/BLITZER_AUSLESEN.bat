@echo off
setlocal
cd /d "%~dp0"
echo === Feste Blitzer aus deinem ETS2 auslesen ===
echo Dauert beim ersten Mal lange. Fenster offen lassen.
echo.
where node >nul 2>&1
if errorlevel 1 (
  echo Node.js fehlt. Bitte "LTS" von https://nodejs.org installieren und neu starten.
  goto ende
)

set "SPIEL=C:\Program Files (x86)\Steam\steamapps\common\Euro Truck Simulator 2"
if not exist "%SPIEL%\base.scs" set "SPIEL=D:\SteamLibrary\steamapps\common\Euro Truck Simulator 2"
if not exist "%SPIEL%\base.scs" set "SPIEL=E:\SteamLibrary\steamapps\common\Euro Truck Simulator 2"
if exist "%SPIEL%\base.scs" goto gefunden
echo Spielordner nicht gefunden.
echo Steam - Rechtsklick auf ETS2 - Verwalten - Lokale Dateien durchsuchen,
echo dann den Pfad oben aus dem Fenster hier einfuegen (Rechtsklick) und Enter.
set /p "SPIEL=Pfad: "
set "SPIEL=%SPIEL:"=%"
if not exist "%SPIEL%\base.scs" (
  echo Dort liegt keine base.scs.
  goto ende
)
:gefunden
echo Spielordner: %SPIEL%

set "W=%LOCALAPPDATA%\BlitzerWerkzeug"
set "P=%W%\maps-43f52224cdd29d03eb09279df2983805c3981574\packages\clis\parser"
if exist "%W%\fertig.txt" goto auslesen
if not exist "%W%" mkdir "%W%"

echo.
echo [1/4] Werkzeug herunterladen ...
curl -L -f -o "%W%\maps.zip" https://github.com/truckermudgeon/maps/archive/43f52224cdd29d03eb09279df2983805c3981574.zip || goto netz
curl -L -f -o "%W%\deflate.zip" https://github.com/NVIDIA/libdeflate/archive/3bb5c6924b32a91e6e6a8f54ba00a21f037a8db5.zip || goto netz
tar -xf "%W%\maps.zip" -C "%W%" || goto netz
tar -xf "%W%\deflate.zip" -C "%W%" || goto netz
xcopy /e /i /q /y "%W%\libdeflate-3bb5c6924b32a91e6e6a8f54ba00a21f037a8db5" "%P%\gdeflate\libdeflate" >nul

echo [2/4] Bausteine installieren ...
pushd "%W%\maps-43f52224cdd29d03eb09279df2983805c3981574"
call npm install --ignore-scripts --include-workspace-root=false -w packages/clis/parser -w packages/libs/base -w packages/libs/map -w packages/libs/io
if errorlevel 1 (popd & goto netz)
popd

echo [3/4] Programmteil uebersetzen ...
pushd "%P%"
call npm run build
if errorlevel 1 (popd & goto buildtools)
popd
echo ok> "%W%\fertig.txt"

:auslesen
echo [4/4] Spieldateien lesen, das dauert einige Minuten ...
copy /y "%~dp0blitzer_export.ts" "%P%\blitzer_export.ts" >nul
pushd "%W%\maps-43f52224cdd29d03eb09279df2983805c3981574"
set "NODE_OPTIONS=--max-old-space-size=8192"
node "%~dp0anpassen.mjs"
if errorlevel 1 (popd & goto fehler)
call npx tsx packages/clis/parser/blitzer_export.ts "%SPIEL%" "%~dp0.."
if errorlevel 1 (popd & goto fehler)
popd
echo.
echo Jetzt MeinTruckNavi neu starten.
goto ende

:netz
echo.
echo Herunterladen oder Installieren hat nicht geklappt. Internet pruefen.
goto fehler
:buildtools
echo.
echo Wahrscheinlich fehlen die Microsoft C++ Build Tools:
echo https://visualstudio.microsoft.com/visual-cpp-build-tools/
echo Beim Installieren "Desktopentwicklung mit C++" anhaken, dann neu starten.
:fehler
echo Bitte ein Foto von diesem Fenster schicken.
:ende
echo.
pause
