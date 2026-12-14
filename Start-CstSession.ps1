# Opt in to one local CST process. Never modify compatibility settings or select a PID by discovery order.
[CmdletBinding(DefaultParameterSetName='Inspect')]
param(
    [Parameter(ParameterSetName='Launch', Mandatory=$true)][switch]$New,
    [Parameter(ParameterSetName='Launch')][switch]$Visible,
    [Parameter(ParameterSetName='Inspect', Mandatory=$true)][ValidateRange(1,2147483647)][int]$CstPid,
    [Parameter(ParameterSetName='Inspect')][string]$CreationTime,
    [ValidateRange(1,120)][int]$StartupSeconds = 45
)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run setup.ps1 first.' }
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($New) {
        $root = & $python -c 'from autocst.config import find_cst; root=find_cst(); print(root) if root else exit(1)'
        if ($LASTEXITCODE -ne 0 -or -not $root) { throw 'CST Studio Suite 2025 was not found.' }
        $exe = Join-Path $root 'AMD64\CST DESIGN ENVIRONMENT_AMD64.exe'
        # The outer launcher may exit before a session exists. Bind the actual application.
        $windowStyle = if ($Visible) { 'Normal' } else { 'Hidden' }
        $process = Start-Process -FilePath $exe -WindowStyle $windowStyle -PassThru
        $CstPid = $process.Id
        Write-Verbose "Started CST PID $CstPid. Standard Windows consent may be required."
    } else {
        $process = Get-Process -Id $CstPid -ErrorAction Stop
    }
    if (-not $CreationTime) {
        if (-not $process.StartTime) { throw "Cannot determine process creation time for PID $CstPid." }
        $CreationTime = $process.StartTime.ToUniversalTime().ToFileTimeUtc().ToString()
    }
    $timer = [Diagnostics.Stopwatch]::StartNew()
    do {
        if ($process.HasExited) { throw "Selected CST PID $CstPid exited. No replacement was selected." }
        $receipt = & $python -m autocst research session $CstPid --creation-time $CreationTime
        if ($LASTEXITCODE -eq 0) {
            $session = $receipt | Out-String | ConvertFrom-Json
            if ($New -and -not $session.empty_session) {
                throw "New PID $CstPid already has open projects. No project was modified."
            }
            $receipt
            return
        }
        if (-not $New) { break }
        Start-Sleep -Seconds 1
    } while ($timer.Elapsed.TotalSeconds -lt $StartupSeconds)
    throw "CST PID $CstPid could not be verified. Check startup dialogs and retry -CstPid $CstPid. $receipt"
} finally {
    Pop-Location
}
