$ErrorActionPreference = 'Stop'
$desktopRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$desktopPython = Join-Path $desktopRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $desktopPython)) {
    throw 'Create desktop/.venv and install requirements.lock first.'
}
Push-Location $desktopRoot
try {
    $desktopVersion = & $desktopPython -c 'from auction_desktop import __version__; print(__version__)'
    if ($LASTEXITCODE -ne 0 -or $desktopVersion -notmatch '^\d+\.\d+\.\d+$') {
        throw 'Cannot determine the desktop application version.'
    }
    $distPath = Join-Path $desktopRoot ('dist\v' + $desktopVersion)
    $portablePath = Join-Path $distPath 'AuctionCrawler'
    # Remove only this application's generated analysis cache before packaging.
    $analysisPath = Join-Path $desktopRoot 'build\AuctionCrawler'
    if (Test-Path -LiteralPath $analysisPath) {
        $resolvedAnalysis = (Resolve-Path -LiteralPath $analysisPath).Path
        if (-not $resolvedAnalysis.StartsWith($desktopRoot + '\', [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Build cache is outside the desktop project.'
        }
        Remove-Item -LiteralPath $resolvedAnalysis -Recurse -Force
    }
    & $desktopPython -m PyInstaller --noconfirm --clean --distpath $distPath --workpath build packaging/AuctionCrawler.spec
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller build failed.' }
    Copy-Item -LiteralPath (Join-Path $desktopRoot 'PORTABLE.txt') -Destination (Join-Path $portablePath 'PORTABLE.txt') -Force
    Copy-Item -LiteralPath (Join-Path $desktopRoot 'THIRD_PARTY.md') -Destination (Join-Path $portablePath 'THIRD_PARTY.md') -Force
    Write-Host "Portable folder: $portablePath (copy the entire folder)."
}
finally { Pop-Location }
