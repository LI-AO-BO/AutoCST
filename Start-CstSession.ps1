# Opt in to one local CST process. Never modify compatibility settings or select a PID by discovery order.
[CmdletBinding(DefaultParameterSetName='Inspect')]
param(
    [Parameter(ParameterSetName='Launch', Mandatory=$true)][switch]$New,
    [Parameter(ParameterSetName='Launch')][switch]$Visible,
    [Parameter(ParameterSetName='Inspect', Mandatory=$true)][ValidateRange(1,2147483647)][int]$CstPid,
    [Parameter(ParameterSetName='Inspect')][string]$CreationTime,
    [Parameter(ParameterSetName='Launch')][Parameter(ParameterSetName='Inspect')]
    [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_-]{0,47}$')][string]$Remember,
    [Parameter(ParameterSetName='Resume', Mandatory=$true)][string]$Resume,
    [Parameter(ParameterSetName='Preflight', Mandatory=$true)][switch]$Preflight,
    [ValidateRange(1,120)][int]$StartupSeconds = 45
)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run setup.ps1 first.' }
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($PSCmdlet.ParameterSetName -in @('Preflight','Resume')) {
        $options = if ($Preflight) { '--preflight' } else { "--resume=$Resume" }
        & $python -m autocst research session $options
        if ($LASTEXITCODE -ne 0) { throw 'CST check failed. No new application was launched.' }
        return
    }
    if ($New) {
        if ($Remember -and (Test-Path -LiteralPath (Join-Path $PSScriptRoot ".autocst\session-$Remember.json"))) {
            throw 'Name already used. Check the original session with -Resume, or select a new name.'
        }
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
            if ($Remember) {
                # Bind only after a successful handshake and the empty-window check for a new process.
                & $python -m autocst research session $CstPid --creation-time $CreationTime --remember $Remember
                if ($LASTEXITCODE -ne 0) { throw "Could not remember PID $CstPid. Its window was left open." }
                return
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
