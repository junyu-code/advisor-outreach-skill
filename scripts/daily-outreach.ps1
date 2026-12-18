param(
    [string]$TargetDate = (Get-Date -Format "yyyy-MM-dd"),
    [switch]$AllEligible
)

$ErrorActionPreference = "Stop"

$SkillDir = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$DraftScript = Join-Path $SkillDir "scripts\generate_daily_drafts.py"
$ConfigPath = Join-Path $SkillDir "references\daily-outreach-config.json"

Set-Location $SkillDir

# 总开关关闭时跳过整条流程，避免误生成草稿。
$Config = Get-Content -LiteralPath $ConfigPath -Encoding UTF8 -Raw | ConvertFrom-Json
$OutreachEnabled = [System.Convert]::ToBoolean($Config.settings.outreach_enabled)
if (-not $OutreachEnabled) {
    Write-Host "Outreach automation is OFF: no drafts were generated." -ForegroundColor Yellow
    Write-Host "To enable it again, run: .\scripts\set-outreach-switch.ps1 -On" -ForegroundColor Cyan
    exit 0
}

$DraftArgs = @("--date", $TargetDate)
if ($AllEligible) {
    $DraftArgs += "--all-eligible"
}
python $DraftScript @DraftArgs
if ($LASTEXITCODE -ne 0) {
    throw "Draft generation failed."
}

Write-Host ""
Write-Host "Draft generation finished. Review drafts under:" -ForegroundColor Cyan
Write-Host (Join-Path $SkillDir "drafts")
Write-Host "No email was sent." -ForegroundColor Yellow
