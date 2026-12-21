param(
    [string]$Version = "1.0.0",
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$AppDir = Split-Path -Parent $ScriptDir

Write-Host "Building SignAssist v$Version from $AppDir"

# Verify PyInstaller is available
$PyInstaller = Get-Command pyinstaller -ErrorAction SilentlyContinue
if (-not $PyInstaller) {
    throw "PyInstaller is not installed. Install build dependencies first: pip install -r signassist/packaging/requirements-build.txt"
}

Push-Location $AppDir
try {
    & pyinstaller --noconfirm --clean "packaging/signassist.spec"
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller build failed with exit code $LASTEXITCODE"
    }

    $DistDir = Join-Path $AppDir "dist\SignAssist"
    if (-not (Test-Path (Join-Path $DistDir "SignAssist.exe"))) {
        throw "Expected executable not found: $DistDir\SignAssist.exe"
    }

    # Safety check: ensure no .db, .pkl, private keys, or .env files leaked into dist (allow public certifi cacert.pem)
    $Leaked = Get-ChildItem -Path $DistDir -Recurse -File | Where-Object {
        ($_.Extension -in ".db", ".pkl", ".key" -or $_.Name -like ".env*" -or ($_.Extension -eq ".pem" -and $_.FullName -notlike "*\certifi\cacert.pem"))
    }
    if ($Leaked) {
        throw "Safety check failed: sensitive or user-data files found in dist: $($Leaked.FullName -join ', ')"
    }

    if (-not $SkipInstaller) {
        $Iscc = Get-Command iscc -ErrorAction SilentlyContinue
        if (-not $Iscc) {
            foreach ($Candidate in @(
                "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
                "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
                "C:\Program Files\Inno Setup 6\ISCC.exe"
            )) {
                if (Test-Path $Candidate) {
                    $Iscc = Get-Item $Candidate
                    break
                }
            }
        }
        if (-not $Iscc) {
            Write-Warning "Inno Setup 6 (ISCC.exe) not found. PyInstaller bundle built at $DistDir, skipping Setup EXE compilation."
            return
        }

        & $Iscc.FullName "/DMyAppVersion=$Version" "packaging\signassist.iss"
        if ($LASTEXITCODE -ne 0) {
            throw "Inno Setup compilation failed with exit code $LASTEXITCODE"
        }

        $SetupExe = Join-Path $AppDir "packaging\dist_installer\SignAssist-Setup-$Version.exe"
        if (Test-Path $SetupExe) {
            $Hash = (Get-FileHash -Path $SetupExe -Algorithm SHA256).Hash.ToLower()
            "$Hash  SignAssist-Setup-$Version.exe" | Set-Content -Path "$SetupExe.sha256" -Encoding ASCII
            Write-Host "Installer built: $SetupExe"
            Write-Host "SHA256: $Hash"
        }
    }
}
finally {
    Pop-Location
}
