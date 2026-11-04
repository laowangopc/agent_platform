param(
    [ValidateSet('synthetic', 'live')][string]$Mode = 'synthetic',
    [ValidateSet('all', 'success', 'tool-error', 'unbound-tool')][string]$Scenario = 'all',
    [string]$ModelConfig = 'D:\CodexRuntime\yitong-universal-agent-platform\private\model-config.json'
)

$ErrorActionPreference = 'Stop'
$runtimeRoot = 'D:\CodexRuntime\yitong-universal-agent-platform'
$python = "$runtimeRoot\venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) {
    throw 'Run Setup-TestRuntime.ps1 from this project first.'
}
$previous = $env:PYTHONDONTWRITEBYTECODE
try {
    $env:PYTHONDONTWRITEBYTECODE = '1'
    if ($Mode -eq 'live') {
        & $python -B "$PSScriptRoot\tools\live_agent.py" --runtime-root $runtimeRoot --model-config $ModelConfig
    } else {
        & $python -B "$PSScriptRoot\tools\agent_smoke.py" --runtime-root $runtimeRoot --scenario $Scenario
    }
    if ($LASTEXITCODE -eq 2) { throw 'Model configuration is incomplete; no provider request was made. Configure the API address, model name and key file first.' }
    if ($LASTEXITCODE -ne 0) { throw 'Agent verification failed; the failure evidence has been retained.' }
} finally {
    $env:PYTHONDONTWRITEBYTECODE = $previous
}
