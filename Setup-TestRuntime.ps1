param([string]$Python = '3.12', [switch]$DirectNetwork)

$ErrorActionPreference = 'Stop'
$projectRoot = $PSScriptRoot
$runtimeRoot = 'D:\CodexRuntime\yitong-universal-agent-platform'
$cacheRoot = 'D:\CodexRuntime\_shared-cache\uv'

foreach ($path in @($projectRoot, $runtimeRoot, $cacheRoot)) {
    $current = [System.IO.Path]::GetFullPath($path)
    while ($current) {
        if (Test-Path -LiteralPath $current) {
            $item = Get-Item -LiteralPath $current -Force
            if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
                throw "Refusing a linked project, runtime or cache path: $current"
            }
        }
        $parent = Split-Path -Path $current -Parent
        if ($parent -eq $current) { break }
        $current = $parent
    }
}

$uv = (Get-Command uv -ErrorAction Stop).Source
New-Item -ItemType Directory -Path "$runtimeRoot\evidence", "$runtimeRoot\tmp", "$runtimeRoot\private" -Force | Out-Null
$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
& icacls "$runtimeRoot\private" /inheritance:r /grant:r "*$($currentUser):(OI)(CI)F" '*S-1-5-18:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Unable to protect the model configuration directory.' }
if (-not (Test-Path -LiteralPath "$runtimeRoot\private\model-config.json")) {
    Copy-Item -LiteralPath "$projectRoot\examples\generic-test-agent\model-config.example.json" -Destination "$runtimeRoot\private\model-config.json"
}
$stamp = [DateTimeOffset]::Now.ToString('yyyyMMddTHHmmssfffzzz').Replace(':', '')
$log = "$runtimeRoot\evidence\setup-$stamp.log"
$variables = @('UV_PROJECT_ENVIRONMENT', 'UV_CACHE_DIR', 'UV_LINK_MODE', 'PYTHONDONTWRITEBYTECODE', 'TEMP', 'TMP', 'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY')
$saved = @{}
foreach ($name in $variables) { $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }
try {
    $env:UV_PROJECT_ENVIRONMENT = "$runtimeRoot\venv"
    $env:UV_CACHE_DIR = $cacheRoot
    $env:UV_LINK_MODE = 'copy'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $env:TEMP = "$runtimeRoot\tmp"
    $env:TMP = "$runtimeRoot\tmp"
    if ($DirectNetwork) {
        foreach ($name in @('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY')) {
            [Environment]::SetEnvironmentVariable($name, $null, 'Process')
        }
    }
    & $uv sync --project "$projectRoot\platform\worker" --locked --no-install-project --python $Python --link-mode copy *> $log
    if ($LASTEXITCODE -ne 0) {
        Get-Content -LiteralPath $log -Encoding UTF8 | Select-Object -Last 35
        throw "Locked dependency installation failed. Evidence: $log"
    }
    & "$runtimeRoot\venv\Scripts\python.exe" -B "$projectRoot\tools\verify_source.py" --runtime-root $runtimeRoot
    if ($LASTEXITCODE -ne 0) { throw 'Imported source verification failed; see the retained report.' }
    Write-Output "Test runtime ready: $runtimeRoot\venv"
    Write-Output "Installation evidence: $log"
} finally {
    foreach ($name in $variables) { [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process') }
}
