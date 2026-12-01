$ErrorActionPreference = "Stop"

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "Downloader - Build with Nuitka" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

# -------------------------------------------------------
# Usa venv_build (limpa, so libs do server) para garantir
# que pyarrow/lxml/xlsxwriter nao entrem no exe.
# A venv normal (venv) continua intacta para desenvolvimento.
# -------------------------------------------------------

# Criar venv_build se nao existir
if (-not (Test-Path ".\venv_build\Scripts\python.exe")) {
    Write-Host "`nCreating clean build venv (venv_build)..." -ForegroundColor Yellow
    python -m venv venv_build
    Write-Host "venv_build created" -ForegroundColor Green
}

Write-Host "`nActivating build venv..." -ForegroundColor Yellow
& .\venv_build\Scripts\Activate.ps1

# Instala apenas as libs que o server_downloader.py usa diretamente
Write-Host "`nInstalling minimal server dependencies into venv_build..." -ForegroundColor Yellow
python -m pip install --upgrade pip --quiet
python -m pip install --upgrade -r requirements_build.txt
# Biblioteca do ENM (Ericsson): nao esta no PyPI. Sem ela o dump nao roda no exe.
$enmWheel = "C:\Tools\enm_client_scripting-1.22.2-py2.py3-none-any.whl"
if (-not (Test-Path $enmWheel)) {
    Write-Host "ERROR: $enmWheel not found (ENM scripting library for the dump)." -ForegroundColor Red
    exit 1
}
python -m pip install --upgrade $enmWheel
python -m pip install --upgrade nuitka zstandard ordered-set

# Clean previous builds
Write-Host "`nCleaning previous builds..." -ForegroundColor Yellow
# Kill any running Downloader.exe before trying to delete
$ErrorActionPreference = "Continue"
taskkill /f /im Downloader.exe 2>$null | Out-Null
Start-Sleep -Seconds 1
$ErrorActionPreference = "Stop"
if (Test-Path ".\dist_nuitka") {
    cmd /c "rmdir /s /q .\dist_nuitka 2>nul || taskkill /f /im python.exe 2>nul & rmdir /s /q .\dist_nuitka"
    Write-Host "Removed ./dist_nuitka" -ForegroundColor Green
}
if (Test-Path ".\launcher.py") {
    Remove-Item ".\launcher.py" -Force -ErrorAction SilentlyContinue
    Write-Host "Removed ./launcher.py" -ForegroundColor Green
}

# Ensure placeholder dirs exist
foreach ($dir in @("arquivos", "cellref", "data")) {
    if (-not (Test-Path ".\$dir")) {
        New-Item -ItemType Directory -Path ".\$dir" | Out-Null
    }
    if (-not (Test-Path ".\$dir\.gitkeep")) {
        "" | Out-File -FilePath ".\$dir\.gitkeep" -Encoding ASCII
    }
}

# Create launcher script (write as ASCII to avoid BOM issues)
Write-Host "`nCreating launcher script..." -ForegroundColor Yellow
$launcher = @"
import os
import sys
import webbrowser
import time
import traceback
from threading import Thread

def open_browser():
    time.sleep(3)
    try:
        webbrowser.open('http://127.0.0.1:8765')
    except Exception as e:
        print(f"Could not open browser: {e}")

if __name__ == "__main__":
    # "Downloader.exe [-u] script.py args" = the server asking the exe to run a
    # script with its embedded Python (no Python needed on the machine).
    from worker_mode import maybe_run_worker
    maybe_run_worker()

    app_dir = os.path.dirname(os.path.abspath(__file__))
    if app_dir not in sys.path:
        sys.path.insert(0, app_dir)

    try:
        # Direct import so Nuitka can trace the dependency
        from server_downloader import app as flask_app

        browser_thread = Thread(target=open_browser, daemon=True)
        browser_thread.start()

        print("Starting Downloader server on http://127.0.0.1:8765 ...")
        flask_app.run(host='127.0.0.1', port=8765, threaded=True)
    except KeyboardInterrupt:
        print("\nServer stopped.")
        sys.exit(0)
    except Exception as e:
        # Write error to file next to exe for debugging
        err_path = os.path.join(app_dir, "downloader_error.log")
        with open(err_path, "w", encoding="utf-8") as f:
            traceback.print_exc(file=f)
        sys.exit(1)
"@
# Use .NET to write without BOM
[System.IO.File]::WriteAllText(
    (Join-Path $PWD "launcher.py"),
    $launcher,
    [System.Text.UTF8Encoding]::new($false)
)
Write-Host "Launcher script created" -ForegroundColor Green

# Verify launcher.py can be imported
Write-Host "`nVerifying launcher imports..." -ForegroundColor Yellow
python -c "from server_downloader import app; print('server_downloader imported OK')"
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: Cannot import server_downloader. Check that all dependencies are installed." -ForegroundColor Red
    exit 1
}
Write-Host "Import verification passed" -ForegroundColor Green

# Every library the scripts use must import in venv_build, or the exe misses it
# and the step fails only on the user's machine (worker_imports.py has the list).
python -c "import worker_imports; print('worker libraries imported OK')"
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: a library used by the scripts is missing in venv_build (see worker_imports.py)." -ForegroundColor Red
    exit 1
}

# Run Nuitka compilation
Write-Host "`nStarting Nuitka compilation..." -ForegroundColor Yellow
Write-Host "This may take 10-20 minutes depending on your system..." -ForegroundColor Cyan

# NOTAS SOBRE OS FLAGS ABAIXO (nao remover sem ler o CLAUDE.md):
#
# --nofollow-import-to=pandas.tests / numpy.tests / pydoc / doctest / unittest
#   CRITICO: --follow-import-to=pandas puxa pandas.tests por transitividade,
#   inflando o launcher.dll de ~50MB para 139MB (exe de 28MB para 46MB+).
#   Esses flags bloqueiam isso. Sem eles, o exe dobra de tamanho.
#   Sintoma do problema: warning "Undesirable import of 'pydoc' in pandas.tests.series.test_api"
#   pydoc NAO e mais excluido (2026-11-19): pyarrow.compute importa pydoc (vendored/docscrape)
#   e o exe com pyarrow quebrava no import do pandas. pydoc e pequeno; o que inflava era pandas.tests.
#
# venv_build (usada acima em vez da venv de dev):
#   so o que esta em requirements_build.txt. Desde 2026-11-19 o exe roda tambem
#   os scripts (worker_mode.py), entao pyarrow/lxml/xlsxwriter/haversine/
#   enmscripting/requests entram de proposito: e o preco de nao precisar de
#   Python na maquina. Nada alem disso (a venv de dev tem mais coisas).
#
# numpy 2.x (NAO pinnar numpy<2.0):
#   numpy 1.26 tem OpenBLAS de 37MB; numpy 2.0 tem 32MB. 2.x e menor.
#
# --lto=yes NAO usar no Windows/MSVC:
#   Com cl.exe, LTO otimiza velocidade, nao tamanho. Aumenta o exe.

python -m nuitka `
    --onefile `
    --standalone `
    --windows-console-mode=disable `
    --assume-yes-for-downloads `
    --follow-import-to=flask `
    --follow-import-to=werkzeug `
    --follow-import-to=jinja2 `
    --follow-import-to=click `
    --follow-import-to=itsdangerous `
    --follow-import-to=markupsafe `
    --follow-import-to=pandas `
    --follow-import-to=openpyxl `
    --follow-import-to=server_downloader `
    --nofollow-import-to=pandas.tests `
    --nofollow-import-to=pandas.io.tests `
    --nofollow-import-to=numpy.testing `
    --nofollow-import-to=numpy.tests `
    --nofollow-import-to=numpy.distutils `
    --nofollow-import-to=doctest `
    --nofollow-import-to=unittest `
    --nofollow-import-to=pyarrow.tests `
    --nofollow-import-to=lxml.html.tests `
    --include-module=worker_mode `
    --include-module=worker_imports `
    --include-package=lxml `
    --include-package=pyarrow `
    --include-package=xlsxwriter `
    --include-package=haversine `
    --include-package=requests `
    --include-package=enmscripting `
    --include-package=flask `
    --include-package=werkzeug `
    --include-package=jinja2 `
    --include-package=click `
    --include-package=itsdangerous `
    --include-package=markupsafe `
    --include-package=pandas `
    --include-package=openpyxl `
    --include-data-dir=web-tool=web-tool `
    --include-data-dir=bundled_scripts=bundled_scripts `
    --include-data-files=bundled_scripts/audits/*.py=bundled_scripts/audits/ `
    --include-data-files=bundled_sources.py=bundled_sources.py `
    --include-data-files=operator_profiles.py=operator_profiles.py `
    --include-data-files=dump_multiple_enms.py=dump_multiple_enms.py `
    --include-data-files=xml_to_txt.py=xml_to_txt.py `
    --include-data-files=weekly_workflow.py=weekly_workflow.py `
    --include-data-files=cellref_workflow.py=cellref_workflow.py `
    --include-data-files=audit_workflow.py=audit_workflow.py `
    --include-data-files=audit_exports.py=audit_exports.py `
    --include-data-files=direct_workflow.py=direct_workflow.py `
    --include-data-files=post_process_4_camilo.py=post_process_4_camilo.py `
    --include-data-files=post_process_5_tdd.py=post_process_5_tdd.py `
    --include-data-files=post_process_6_5g.py=post_process_6_5g.py `
    --include-data-files=regras_claro.py=regras_claro.py `
    --include-data-files=enm_dump_claro.py=enm_dump_claro.py `
    --include-data-files=pos_processamento_claro.py=pos_processamento_claro.py `
    --include-data-files=cadastro_claro.py=cadastro_claro.py `
    --include-data-files=relatorios_mos_claro.py=relatorios_mos_claro.py `
    --output-dir=dist_nuitka `
    --output-filename=Downloader.exe `
    launcher.py

# Check if build was successful
if ($LASTEXITCODE -eq 0) {
    Write-Host "`n========================================" -ForegroundColor Green
    Write-Host "BUILD SUCCESSFUL!" -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Green

    $exeSize = (Get-Item ".\dist_nuitka\Downloader.exe").Length / 1MB
    Write-Host ("`nExecutable size: {0:N1} MB" -f $exeSize) -ForegroundColor Cyan
    Write-Host "  .\dist_nuitka\Downloader.exe" -ForegroundColor Yellow

    Write-Host "`nThe application will:" -ForegroundColor Green
    Write-Host "  - Start the Flask server on http://127.0.0.1:8765" -ForegroundColor White
    Write-Host "  - Automatically open in your default browser" -ForegroundColor White
    Write-Host "`nNOTE: Console window is hidden (--windows-console-mode=disable)." -ForegroundColor Yellow
    Write-Host "Startup errors are written to downloader_error.log next to the exe." -ForegroundColor Yellow

    Write-Host "`nStandalone: the scripts (dump, XML -> TXT, MOs, cellref, audits) run with the" -ForegroundColor Cyan
    Write-Host "Python embedded in the .exe (worker_mode.py). No Python is needed on the machine." -ForegroundColor Cyan

    # Create desktop shortcut
    Write-Host "`nCreating desktop shortcut..." -ForegroundColor Yellow
    $targetPath = (Resolve-Path ".\dist_nuitka\Downloader.exe").Path
    $shortcutPath = "$env:USERPROFILE\Desktop\Downloader.lnk"
    try {
        $shell = New-Object -COM WScript.Shell
        $shortcut = $shell.CreateShortcut($shortcutPath)
        $shortcut.TargetPath = $targetPath
        $shortcut.WorkingDirectory = (Resolve-Path ".\dist_nuitka").Path
        $shortcut.Description = "Downloader - ENM Web Tool"
        $shortcut.Save()
        Write-Host "Desktop shortcut created: Downloader.lnk" -ForegroundColor Green
    } catch {
        Write-Host "Could not create desktop shortcut: $_" -ForegroundColor Yellow
    }

    # Create Start Menu shortcut
    Write-Host "`nCreating Start Menu shortcut..." -ForegroundColor Yellow
    try {
        $startMenuPath = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Downloader.lnk"
        $shell2 = New-Object -COM WScript.Shell
        $startShortcut = $shell2.CreateShortcut($startMenuPath)
        $startShortcut.TargetPath = $targetPath
        $startShortcut.WorkingDirectory = (Resolve-Path ".\dist_nuitka").Path
        $startShortcut.Description = "Downloader - ENM Web Tool"
        $startShortcut.Save()
        Write-Host "Start Menu shortcut created: Downloader (searchable via Windows Search)" -ForegroundColor Green
    } catch {
        Write-Host "Could not create Start Menu shortcut: $_" -ForegroundColor Yellow
    }

    # Clean up launcher script
    Write-Host "`nCleaning up temporary files..." -ForegroundColor Yellow
    Remove-Item ".\launcher.py" -Force -ErrorAction SilentlyContinue
    Write-Host "Temporary files removed" -ForegroundColor Green
} else {
    Write-Host "`n========================================" -ForegroundColor Red
    Write-Host "BUILD FAILED" -ForegroundColor Red
    Write-Host "========================================" -ForegroundColor Red
    Write-Host "`nPlease check the error messages above." -ForegroundColor Yellow
    exit 1
}

Write-Host "`n========================================" -ForegroundColor Cyan
Write-Host "Build process completed!" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
