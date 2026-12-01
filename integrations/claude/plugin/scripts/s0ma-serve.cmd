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
rem On Windows `s0ma-launch uninstall` cannot delete the Python it runs on, so it
rem leaves that Python in s0ma's python folder with launcher\remove-python
rem beside it. These lines delete it, at a moment no Python of this file's own
rem runs. They are the same in both batch files, and a test holds them so.
rem They start no program but uv, by its full path, and otherwise use only
rem cmd.exe's own commands, so nothing in the current folder or on the PATH
rem can change what they delete. Delayed expansion is off, so a ! in a path
rem stays as it is.
rem s0ma's folder is worked out as in the block above: S0MA_HOME when it is
rem set and not blank, otherwise USERPROFILE\.s0ma. Every double quote is
rem taken out of it, and then one trailing backslash, unless it is the top of
rem a disk. The Python is looked for in its python folder only, never where
rem UV_PYTHON_INSTALL_DIR points.
rem Nothing is deleted unless launcher\remove-python is there, none of s0ma's
rem folder, its launcher folder and its python folder is a link or a junction,
rem and the launcher's finish-removal exits 0. It is told that folder in
rem S0MA_FINISH_FOLDER and says no unless it takes the same folder as s0ma's
rem and cmd.exe reads it as the launcher does: no percent sign in it or in
rem s0ma's folder, since cmd.exe would expand one in the loops below, no
rem double quote, no last part that ends in . or a space, and no backslash
rem left at the end.
rem It runs offline, and every word it says is thrown away. Just before it
rem says yes it writes launcher\remove-python-names, the names of the entries
rem uv made in the python folder, and no other name is used. A name is used
rem only when it has nothing but letters, digits and . _ + - in it, is not .
rem or .., and names an entry directly inside the python folder. These lines
rem mark each name that passes with a variable whose name starts s0ma.ok., so
rem nothing is deleted when one of those came in from outside. Whether an
rem entry is a link, a folder or a file is read from the entry when it is
rem deleted, and every del takes hidden and system files too.
rem Real folders go first. A listed .removing entry that is a link or a file
rem goes before them, so it cannot stop a rename. Each real folder gets
rem .removing added to its name, so one still in use stays whole for the next
rem start, and then goes with rd /s /q. launcher\remove-python is looked for
rem again before each rename, since install and update take it away as soon
rem as they take the update lock. If any real folder on the list is still
rem there afterwards, or launcher\remove-python is gone, nothing else is
rem touched. Otherwise links and junctions go next, with a plain rd or del
rem that never touches what they point to, and then plain files.
rem Last go launcher\remove-python once nothing on the list is left and the
rem list is still there, so a run never takes it away after another run took
rem the list, then the list itself, and the python folder, the launcher folder
rem and s0ma's folder, each only when it is empty.
setlocal EnableExtensions DisableDelayedExpansion
set "DIRCMD="
set "s0ma_root="
if defined S0MA_HOME set "s0ma_root=%S0MA_HOME: =%"
if defined s0ma_root set "s0ma_root=%S0MA_HOME%"
if not defined s0ma_root if defined USERPROFILE set "s0ma_root=%USERPROFILE%\.s0ma"
if defined s0ma_root set "s0ma_root=%s0ma_root:"=%"
set "s0ma_cut="
if defined s0ma_root if "%s0ma_root:~-1%"=="\" set "s0ma_cut=1"
if defined s0ma_cut if "%s0ma_root:~1%"==":\" set "s0ma_cut="
if defined s0ma_cut set "s0ma_root=%s0ma_root:~0,-1%"
set "s0ma_py=%s0ma_root%\python"
set "s0ma_note=%s0ma_root%\launcher\remove-python"
set "s0ma_names=%s0ma_root%\launcher\remove-python-names"
set "s0ma_chars=ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._+-"
set "s0ma_ask="
if defined s0ma_root if exist "%s0ma_note%" set "s0ma_ask=1"
if defined s0ma_ask for %%G in ("%s0ma_root%" "%s0ma_root%\launcher" "%s0ma_py%") do for /f "delims=l" %%K in ("x%%~aG") do if not "%%K"=="x%%~aG" set "s0ma_ask="
set "s0ma_yes="
if defined s0ma_ask set "S0MA_FINISH_FOLDER=%s0ma_root%"
if defined s0ma_ask if defined uv if exist "%launcher%" "%uv%" run --frozen --offline --no-python-downloads --quiet --script "%launcher%" finish-removal <nul >nul 2>&1 && set "s0ma_yes=1"
set "S0MA_FINISH_FOLDER="
if defined s0ma_yes for %%G in ("%s0ma_root%" "%s0ma_root%\launcher" "%s0ma_py%") do for /f "delims=l" %%K in ("x%%~aG") do if not "%%K"=="x%%~aG" set "s0ma_yes="
set "s0ma_go=%s0ma_yes%"
if defined s0ma_go if not exist "%s0ma_names%" set "s0ma_go="
if defined s0ma_go if exist "%s0ma_names%\" set "s0ma_go="
if defined s0ma_go set s0ma.ok. >nul 2>&1 && set "s0ma_go="
if defined s0ma_go for /f "usebackq eol=| delims=" %%E in ("%s0ma_names%") do for /f "eol=| tokens=1* delims=%s0ma_chars%" %%U in ("#%%E") do if "%%U"=="#" if "%%V"=="" if not "%%E"=="." if not "%%E"==".." for %%G in ("%s0ma_py%\%%E") do if "%%~nxG"=="%%E" set "s0ma.ok.%%E=1"
if defined s0ma_go if not exist "%s0ma_note%" set "s0ma_go="
if defined s0ma_go for /f "usebackq eol=| delims=" %%E in ("%s0ma_names%") do if defined s0ma.ok.%%E if "%%~xE"==".removing" for %%G in ("%s0ma_py%\%%E") do for /f "delims=l" %%L in ("x%%~aG") do if "%%L"=="x%%~aG" for /f "delims=d" %%H in ("x%%~aG") do if "%%H"=="x" if not "%%~aG"=="" rd /s /q "%s0ma_py%\%%E" >nul 2>&1
if defined s0ma_go for /f "usebackq eol=| delims=" %%E in ("%s0ma_names%") do if defined s0ma.ok.%%E if "%%~xE"==".removing" for %%G in ("%s0ma_py%\%%E") do for /f "delims=l" %%L in ("x%%~aG") do if not "%%L"=="x%%~aG" for /f "delims=d" %%H in ("x%%~aG") do if "%%H"=="x" (rd "%s0ma_py%\%%E" >nul 2>&1) else (del /a "%s0ma_py%\%%E" <nul >nul 2>&1)
if defined s0ma_go for /f "usebackq eol=| delims=" %%E in ("%s0ma_names%") do if defined s0ma.ok.%%E if "%%~xE"==".removing" for %%G in ("%s0ma_py%\%%E") do for /f "delims=l" %%L in ("x%%~aG") do if "%%L"=="x%%~aG" for /f "delims=d" %%H in ("x%%~aG") do if not "%%H"=="x" del /f /a "%s0ma_py%\%%E" <nul >nul 2>&1
if defined s0ma_go for /f "usebackq eol=| delims=" %%E in ("%s0ma_names%") do if defined s0ma.ok.%%E if not "%%~xE"==".removing" for %%G in ("%s0ma_py%\%%E") do for /f "delims=l" %%L in ("x%%~aG") do if "%%L"=="x%%~aG" for /f "delims=d" %%H in ("x%%~aG") do if "%%H"=="x" if not "%%~aG"=="" if exist "%s0ma_note%" ren "%s0ma_py%\%%E" "%%E.removing" >nul 2>&1 && rd /s /q "%s0ma_py%\%%E.removing" >nul 2>&1
set "s0ma_held="
if defined s0ma_go for /f "usebackq eol=| delims=" %%E in ("%s0ma_names%") do if defined s0ma.ok.%%E for %%G in ("%s0ma_py%\%%E" "%s0ma_py%\%%E.removing") do for /f "delims=l" %%L in ("x%%~aG") do if "%%L"=="x%%~aG" for /f "delims=d" %%H in ("x%%~aG") do if "%%H"=="x" if not "%%~aG"=="" set "s0ma_held=1"
if defined s0ma_held set "s0ma_go="
if defined s0ma_go if not exist "%s0ma_note%" set "s0ma_go="
if defined s0ma_go for /f "usebackq eol=| delims=" %%E in ("%s0ma_names%") do if defined s0ma.ok.%%E for %%G in ("%s0ma_py%\%%E") do for /f "delims=l" %%L in ("x%%~aG") do if not "%%L"=="x%%~aG" for /f "delims=d" %%H in ("x%%~aG") do if "%%H"=="x" (rd "%s0ma_py%\%%E" >nul 2>&1) else (del /a "%s0ma_py%\%%E" <nul >nul 2>&1)
if defined s0ma_go for /f "usebackq eol=| delims=" %%E in ("%s0ma_names%") do if defined s0ma.ok.%%E for %%G in ("%s0ma_py%\%%E") do for /f "delims=l" %%L in ("x%%~aG") do if "%%L"=="x%%~aG" for /f "delims=d" %%H in ("x%%~aG") do if not "%%H"=="x" del /f /a "%s0ma_py%\%%E" <nul >nul 2>&1
set "s0ma_left="
if defined s0ma_go if not exist "%s0ma_names%" set "s0ma_left=1"
if defined s0ma_go for /f "usebackq eol=| delims=" %%E in ("%s0ma_names%") do if defined s0ma.ok.%%E if exist "%s0ma_py%\%%E" set "s0ma_left=1"
if defined s0ma_go for /f "usebackq eol=| delims=" %%E in ("%s0ma_names%") do if defined s0ma.ok.%%E for %%G in ("%s0ma_py%\%%E") do if not "%%~aG"=="" set "s0ma_left=1"
if defined s0ma_go if not defined s0ma_left if not exist "%s0ma_note%\" del /f /a "%s0ma_note%" <nul >nul 2>&1
if defined s0ma_yes if not exist "%s0ma_names%\" del /f /a "%s0ma_names%" <nul >nul 2>&1
if defined s0ma_go rd "%s0ma_py%" >nul 2>&1
if defined s0ma_go rd "%s0ma_root%\launcher" >nul 2>&1
if defined s0ma_go rd "%s0ma_root%" >nul 2>&1
endlocal
rem END finish removal

rem Hand over only when nothing would have to be fetched first.
set "ready="
if defined uv if exist "%launcher%" "%uv%" python find --offline --no-python-downloads ">=3.11,<3.14" >nul 2>&1 && set "ready=1"
if defined ready "%uv%" run --frozen --offline --no-python-downloads --quiet --script "%launcher%" serve
if defined ready exit /b %ERRORLEVEL%

"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0s0ma-stand-in.ps1"
exit /b %ERRORLEVEL%
