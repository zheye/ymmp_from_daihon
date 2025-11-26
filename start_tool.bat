@echo off
cd /d %~dp0

:: もしCOEIROINKやVOICEVOXも一緒に起動したいならここにパスを書く
:: start "" "C:\Path\To\VOICEVOX.exe"

echo アプリを起動しています...
streamlit run app.py
pause