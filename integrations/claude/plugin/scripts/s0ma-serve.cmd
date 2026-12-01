@echo off
rem s0ma-serve.cmd - start the s0ma MCP server for Claude Code on Windows.
rem
rem The plugin's .mcp.json names scripts/s0ma-serve as the server's command, and
rem on Windows Claude Code runs this file of the same name through cmd.exe. It
rem does what the POSIX script does: find uv; if uv has a Python s0ma supports
rem (3.11 to 3.13) without downloading one, hand over to the launcher's
rem `serve`; otherwise start the stand-in server, s0ma-stand-in.ps1, in Windows
rem PowerShell, so the server never shows as failed on a machine with no uv.
rem
rem Nothing here installs anything, downloads anything, or opens a connection,
rem and nothing but protocol goes to stdout. The one thing it may delete is the
rem Python a removal of s0ma left behind, in the block marked below, before
rem anything else starts on it.
rem
rem No labels and no goto: cmd.exe reads a file with LF endings, the only
rem endings this repository commits, reliably as long as it has neither.

setlocal

set "launcher=%~dp0..\launcher\s0ma_launch.py"

rem Find uv the way the launcher does: whatever the PATH offers first, then the
rem places uv's own installers put it on Windows. The list between the two
rem markers is the launcher's uv_candidates for Windows; a test fails if the two
rem drift apart.
set "uv="
for %%I in (uv.exe) do set "uv=%%~$PATH:I"
rem BEGIN uv places
if not defined uv if defined USERPROFILE if exist "%USERPROFILE%\.local\bin\uv.exe" set "uv=%USERPROFILE%\.local\bin\uv.exe"
if not defined uv if defined LOCALAPPDATA if exist "%LOCALAPPDATA%\uv\bin\uv.exe" set "uv=%LOCALAPPDATA%\uv\bin\uv.exe"
if not defined uv if defined USERPROFILE if exist "%USERPROFILE%\.cargo\bin\uv.exe" set "uv=%USERPROFILE%\.cargo\bin\uv.exe"
if not defined uv if defined ProgramFiles if exist "%ProgramFiles%\uv\uv.exe" set "uv=%ProgramFiles%\uv\uv.exe"
rem END uv places

rem Keep the Pythons uv downloads for s0ma under s0ma's home, the folder the
rem launcher's s0ma_home names: S0MA_HOME when it is set and not blank,
rem otherwise USERPROFILE\.s0ma. A UV_PYTHON_INSTALL_DIR set by the person is
rem left alone. The lines between the two markers are the same in every batch
rem file that runs uv; a test holds them to the launcher.
rem BEGIN s0ma home
set "s0ma_dir="
if defined S0MA_HOME set "s0ma_dir=%S0MA_HOME: =%"
if not defined UV_PYTHON_INSTALL_DIR if defined s0ma_dir set "UV_PYTHON_INSTALL_DIR=%S0MA_HOME%\python"
if not defined UV_PYTHON_INSTALL_DIR if defined USERPROFILE set "UV_PYTHON_INSTALL_DIR=%USERPROFILE%\.s0ma\python"
rem END s0ma home

rem BEGIN finish removal
rem On Windows `s0ma-launch remove` cannot delete the Python it runs on, so it
rem leaves that Python in s0ma's python folder with launcher\remove-python
rem beside it. These lines delete it, at a moment no Python of this file's own
rem runs. They are the same in both batch files, and a test holds them so.
rem s0ma's folder is worked out as in the block above: S0MA_HOME when it is
rem set and not blank, otherwise USERPROFILE\.s0ma. The Python is looked for
rem in its python folder only, never where UV_PYTHON_INSTALL_DIR points.
rem Nothing is deleted unless launcher\remove-python is there, none of s0ma's
rem folder, its launcher folder and its python folder is a link or a junction,
rem and the launcher's finish-removal, run offline with every word it says
rem thrown away, exits 0. Then, inside the python folder and nowhere else,
rem only entries whose names uv makes go. The names below are fewer than the
rem launcher accepts, never more. A link or a junction goes with a plain rd or
rem del, which never touches what it points to. A real folder first gets
rem .removing added to its name, so one still in use stays whole for the next
rem start.
rem Last go the python folder, launcher\remove-python once no such entry is
rem left, the launcher folder and s0ma's folder, each only when it is empty.
set "s0ma_d=[0123456789]"
set "s0ma_minor=%s0ma_d%%s0ma_d%*\.%s0ma_d%%s0ma_d%*"
set "s0ma_patch=%s0ma_minor%\.%s0ma_d%%s0ma_d%*"
set "s0ma_rest=[0123456789abcdefghijklmnopqrstuvwxyz+]*-windows-[0123456789abcdefghijklmnopqrstuvwxyz_][0123456789abcdefghijklmnopqrstuvwxyz_]*-none"
set "s0ma_uv=/c:"\.gitignore" /c:"\.lock" /c:"\.temp""
set "s0ma_uv=%s0ma_uv% /c:"cpython-%s0ma_minor%%s0ma_rest%" /c:"cpython-%s0ma_patch%%s0ma_rest%""
set "s0ma_uv=%s0ma_uv% /c:"pypy-%s0ma_minor%%s0ma_rest%" /c:"pypy-%s0ma_patch%%s0ma_rest%""
set "s0ma_uv=%s0ma_uv% /c:"graalpy-%s0ma_minor%%s0ma_rest%" /c:"graalpy-%s0ma_patch%%s0ma_rest%""
set "s0ma_gone=/c:"\.gitignore\.removing" /c:"\.lock\.removing" /c:"\.temp\.removing""
set "s0ma_gone=%s0ma_gone% /c:"cpython-%s0ma_minor%%s0ma_rest%\.removing" /c:"cpython-%s0ma_patch%%s0ma_rest%\.removing""
set "s0ma_gone=%s0ma_gone% /c:"pypy-%s0ma_minor%%s0ma_rest%\.removing" /c:"pypy-%s0ma_patch%%s0ma_rest%\.removing""
set "s0ma_gone=%s0ma_gone% /c:"graalpy-%s0ma_minor%%s0ma_rest%\.removing" /c:"graalpy-%s0ma_patch%%s0ma_rest%\.removing""
set "s0ma_root="
if defined S0MA_HOME set "s0ma_root=%S0MA_HOME: =%"
if defined s0ma_root set "s0ma_root=%S0MA_HOME%"
if not defined s0ma_root if defined USERPROFILE set "s0ma_root=%USERPROFILE%\.s0ma"
set "s0ma_py=%s0ma_root%\python"
set "s0ma_finish="
if defined s0ma_root if exist "%s0ma_root%\launcher\remove-python" set "s0ma_finish=1"
if defined s0ma_finish for %%F in ("%s0ma_root%" "%s0ma_root%\launcher" "%s0ma_py%") do for /f "delims=l" %%A in ("x%%~aF") do if not "%%A"=="x%%~aF" set "s0ma_finish="
set "s0ma_go="
if defined s0ma_finish if defined uv if exist "%launcher%" "%uv%" run --frozen --offline --no-python-downloads --quiet --script "%launcher%" finish-removal <nul >nul 2>&1 && set "s0ma_go=1"
if defined s0ma_go for %%F in ("%s0ma_root%" "%s0ma_root%\launcher" "%s0ma_py%") do for /f "delims=l" %%A in ("x%%~aF") do if not "%%A"=="x%%~aF" set "s0ma_go="
if defined s0ma_go for /f "delims=" %%E in ('dir /b /a:dl "%s0ma_py%" 2^>nul ^| findstr /r /x %s0ma_uv% %s0ma_gone%') do rd "%s0ma_py%\%%E" >nul 2>&1
if defined s0ma_go for /f "delims=" %%E in ('dir /b /a:l-d "%s0ma_py%" 2^>nul ^| findstr /r /x %s0ma_uv% %s0ma_gone%') do del "%s0ma_py%\%%E" <nul >nul 2>&1
if defined s0ma_go for /f "delims=" %%E in ('dir /b /a:-d-l "%s0ma_py%" 2^>nul ^| findstr /r /x %s0ma_uv% %s0ma_gone%') do del /f "%s0ma_py%\%%E" <nul >nul 2>&1
if defined s0ma_go for /f "delims=" %%E in ('dir /b /a:d-l "%s0ma_py%" 2^>nul ^| findstr /r /x %s0ma_gone%') do rd /s /q "%s0ma_py%\%%E" >nul 2>&1
if defined s0ma_go for /f "delims=" %%E in ('dir /b /a:d-l "%s0ma_py%" 2^>nul ^| findstr /r /x %s0ma_uv%') do ren "%s0ma_py%\%%E" "%%E.removing" >nul 2>&1 && rd /s /q "%s0ma_py%\%%E.removing" >nul 2>&1
if defined s0ma_go rd "%s0ma_py%" >nul 2>&1
set "s0ma_left="
if defined s0ma_go for /f "delims=" %%E in ('dir /b /a "%s0ma_py%" 2^>nul ^| findstr /r /x %s0ma_uv% %s0ma_gone%') do set "s0ma_left=1"
if defined s0ma_go if not defined s0ma_left if not exist "%s0ma_root%\launcher\remove-python\" del "%s0ma_root%\launcher\remove-python" <nul >nul 2>&1
if defined s0ma_go rd "%s0ma_root%\launcher" >nul 2>&1
if defined s0ma_go rd "%s0ma_root%" >nul 2>&1
for %%V in (s0ma_d s0ma_minor s0ma_patch s0ma_rest s0ma_uv s0ma_gone s0ma_root s0ma_py s0ma_finish s0ma_go s0ma_left) do set "%%V="
rem END finish removal

rem Hand over only when nothing would have to be fetched first.
set "ready="
if defined uv if exist "%launcher%" "%uv%" python find --offline --no-python-downloads ">=3.11,<3.14" >nul 2>&1 && set "ready=1"
if defined ready "%uv%" run --frozen --offline --no-python-downloads --quiet --script "%launcher%" serve
if defined ready exit /b %ERRORLEVEL%

"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0s0ma-stand-in.ps1"
exit /b %ERRORLEVEL%
