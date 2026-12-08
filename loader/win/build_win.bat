@echo off
setlocal enabledelayedexpansion
set "ROOT=%~dp0..\.."
set "WINDIR=%~dp0"
set "DIST=%ROOT%\dist"
if not exist "%DIST%" mkdir "%DIST%"

where cl >nul 2>&1
if errorlevel 1 (
    set "VCVARS=C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
    if not exist "!VCVARS!" set "VCVARS=C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
    if not exist "!VCVARS!" set "VCVARS=C:\Program Files\Microsoft Visual Studio\2022\Enterprise\VC\Auxiliary\Build\vcvars64.bat"
    if not exist "!VCVARS!" (
        echo [ERROR] MSVC vcvars64.bat not found.
        exit /b 1
    )
    call "!VCVARS!" >nul
)

pushd "%WINDIR%"
ml64 /nologo /c /Fo"%DIST%\hid_stubs.obj" hid_stubs.asm
if errorlevel 1 exit /b 1

cl /nologo /LD /O2 /MT /W4 /WX /I..\include ^
    /Fo"%DIST%\hid_proxy.obj" hid_proxy.c "%DIST%\hid_stubs.obj" ^
    /link /DEF:hid.def /OUT:"%DIST%\hid.dll" /IMPLIB:"%DIST%\hid_proxy.lib"
if errorlevel 1 exit /b 1

del /q "%DIST%\hid_stubs.obj" "%DIST%\hid_proxy.obj" "%DIST%\hid_proxy.lib" "%DIST%\hid_proxy.exp" 2>nul

echo === Verifying DLL dependencies ===
dumpbin /nologo /dependents "%DIST%\hid.dll"
popd
exit /b 0
