@ECHO OFF

REM UTILITY WINDOWS CMD SCRIPT TO RUN THE pwscrapper.main
REM EDIT --carriers and --categories AS NECESSARY
REM NEED TO SET THE GEMINI_API_KEY OR OPENAI_API_KEY ENVIRONMENT VARIABLE
REM GEMINI TAKES PRECEDENCE OVER OPENAI IF BOTH ARE SET
SET SCRIPT_DIR=%~dp0

SET BACKEND_DIR=%SCRIPT_DIR%\backend\v1
SET CI_TOPSITES_XLSX=%BACKEND_DIR%\topsites.xlsx
SET CI_CITIES_CONFIG=%BACKEND_DIR%\src\cities.json
SET CI_CARRIERS_CONFIG=%BACKEND_DIR%\src\carriers.json
SET PYTHONPATH=%BACKEND_DIR%\src
SET CI_LOG_DIR=%SCRIPT_DIR%\logs\
SET CI_OUTPUT_FOLDER=%SCRIPT_DIR%\scrappeddata\
SET CI_ENV_WINDOWS_FILE=.env_windows

python -m cicore.v1.loader --loglevel INFO --categories devicesandpromotions --devicefilters "iphone,17,pro,max|galaxy,s25,ultra"
REM python -m cicore.v1.loader --loglevel INFO --categories devicesandpromotions --imagebased --devicefilters "iphone,17,pro,max|galaxy,s25,ultra"

REM python -m cicore.v1.loader --loglevel INFO --categories plans
REM python -m cicore.v1.loader --loglevel INFO --categories plans,devicesandpromotions
