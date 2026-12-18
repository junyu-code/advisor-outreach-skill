param(
    [switch]$On,
    [switch]$Off
)

$ErrorActionPreference = "Stop"

if ($On -and $Off) {
    throw "Do not use -On and -Off at the same time."
}

if (-not $On -and -not $Off) {
    throw "Please specify -On or -Off. Example: .\set-outreach-switch.ps1 -Off"
}

$SkillDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$ConfigPath = Join-Path $SkillDir "references\daily-outreach-config.json"

$Config = Get-Content -LiteralPath $ConfigPath -Encoding UTF8 -Raw | ConvertFrom-Json

$Enabled = [bool]$On

if ($Config.settings.PSObject.Properties.Name -contains "outreach_enabled") {
    $Config.settings.outreach_enabled = $Enabled
} else {
    $Config.settings | Add-Member -MemberType NoteProperty -Name outreach_enabled -Value $Enabled
}

$Json = $Config | ConvertTo-Json -Depth 100
[System.IO.File]::WriteAllText($ConfigPath, $Json, [System.Text.UTF8Encoding]::new($false))

if ($Enabled) {
    Write-Host "Outreach automation is ON. daily-outreach.ps1 will write Daily tasks and generate drafts." -ForegroundColor Green
} else {
    Write-Host "Outreach automation is OFF. daily-outreach.ps1 will not write Daily tasks or generate drafts." -ForegroundColor Yellow
}
