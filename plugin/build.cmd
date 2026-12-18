@echo off
rem Build a Win32 ASI. Set GTA_SA_DIR to also install it into ModLoader.
setlocal EnableExtensions
if not defined PLUGIN_SDK_DIR set "PLUGIN_SDK_DIR=%~dp0..\plugin-sdk"
for %%I in ("%PLUGIN_SDK_DIR%") do set "SDK=%%~fI"
if not exist "%SDK%\output\lib\Plugin.lib" (
  echo Missing "%SDK%\output\lib\Plugin.lib". Build plugin-sdk for Release Win32 first.
  exit /b 1
)
set "OUTDIR="
if defined GTA_SA_DIR for %%I in ("%GTA_SA_DIR%") do set "OUTDIR=%%~fI\modloader\gsm-sa"

if /i "%VSCMD_ARG_TGT_ARCH%" neq "x86" (
  call :setup_msvc
  if errorlevel 1 exit /b 1
)
pushd "%~dp0" || exit /b 1
call :build
set "BUILD_RESULT=%ERRORLEVEL%"
popd
exit /b %BUILD_RESULT%

:setup_msvc
if defined VCVARS goto load_vcvars
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" goto load_vcvars
for /f "delims=" %%I in ('"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath') do set "VCVARS=%%I\VC\Auxiliary\Build\vcvars32.bat"
:load_vcvars
if not exist "%VCVARS%" (
  echo MSVC x86 tools were not found. Install Desktop development with C++ or set VCVARS to vcvars32.bat.
  exit /b 1
)
call "%VCVARS%" >nul
exit /b %ERRORLEVEL%

:build
if not exist build mkdir build || exit /b 1
set INCLUDES=/I"%SDK%\plugin_sa" /I"%SDK%\plugin_sa\game_sa" /I"%SDK%\plugin_sa\game_sa\enums" /I"%SDK%\plugin_sa\game_sa\rw" /I"%SDK%\shared" /I"%SDK%\shared\game" /I"third_party"
set DEFINES=/D_CRT_NON_CONFORMING_SWPRINTFS /D_CRT_SECURE_NO_WARNINGS /DGTASA /DPLUGIN_SGV_10US /DRW /DNOMINMAX /DWIN32_LEAN_AND_MEAN

cl /nologo /W3 /O2 /GL /MT /EHsc /sdl- /std:c++latest /utf-8 /MP %DEFINES% %INCLUDES% src\*.cpp /Fo:build\ /LD ^
   /link /LTCG /MACHINE:X86 /SUBSYSTEM:WINDOWS /OPT:REF /OPT:ICF ^
   /LIBPATH:"%SDK%\output\lib" Plugin.lib user32.lib ws2_32.lib ole32.lib shell32.lib ^
   /OUT:build\gsm-sa.asi /IMPLIB:build\gsm-sa.lib
if errorlevel 1 exit /b 1

echo Built "%CD%\build\gsm-sa.asi"
if not defined OUTDIR exit /b 0
if not exist "%OUTDIR%" mkdir "%OUTDIR%" || exit /b 1
copy /Y build\gsm-sa.asi "%OUTDIR%\gsm-sa.asi" >nul || exit /b 1
if not exist "%OUTDIR%\gsm-sa.ini" (
  copy /Y gsm-sa.ini "%OUTDIR%\gsm-sa.ini" >nul || exit /b 1
)
if exist ..\companion\_extracted\ring.wav (
  if not exist "%OUTDIR%\ring.wav" (
    copy /Y ..\companion\_extracted\ring.wav "%OUTDIR%\ring.wav" >nul || exit /b 1
  )
)
echo Installed "%OUTDIR%\gsm-sa.asi"
exit /b 0
