@echo off
rem ------------------------------------------------------------------------------
rem     webquiz.bat : Find and launch the WebQuiz Python executable
rem ------------------------------------------------------------------------------
rem     Copyright (C) Andrew Mathas, University of Sydney
rem
rem     Distributed under the terms of the GNU General Public License (GPL)
rem     version 3 or later: https://www.gnu.org/licenses/gpl-3.0.html
rem
rem     This file is part of the WebQuiz system.
rem
rem     Andrew.Mathas@sydney.edu.au
rem ------------------------------------------------------------------------------

rem WebQuiz batch file to find and launch python executable

rem Set TEXMF to root TeX directory and look for webquiz.py in scripts/webquiz
setlocal enableextensions
for /F "tokens=*" %%i in ('kpsewhich -var-value TEXMFMAIN') do (SET TEXMF=%%i)

rem First look for webquiz.py in the current directory
set WebQuiz="webquiz.py"
if not exist %WebQuiz% (
    if exist "%TEXMF%/scripts/webquiz/webquiz.py" (
      set WebQuiz="%TEXMF%/scripts/webquiz/webquiz.py"
    )
)
rem
rem exit with an error if webquiz.py has not been found
if not exist %WebQuiz% (
  echo WebQuiz executable not found. Please check that WebQuiz is properly installed>&2
  exit /b 1
)

rem check for the python interpreter in the PATH
for %%I in (python.exe) do set "PYTHONEXE=%%~$PATH:I"
if not defined PYTHONEXE (
  echo %~nx0: Python interpreter not installed or not on the PATH>&2
  exit /b 1
)

rem launch webquiz
"%PYTHONEXE%" %WebQuiz% %*
