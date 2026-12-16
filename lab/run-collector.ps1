# PA-IE3300-01 için PortAtlas collector'ını çalıştırır.
#   .\lab\run-collector.ps1            -> bir kez oku ve PortAtlas'a gönder
#   .\lab\run-collector.ps1 -DryRun    -> göndermeden anlık görüntüyü yazdır
# SNMPv3 anahtarları PA_IE3300_AUTH_KEY / PA_IE3300_PRIV_KEY ortam değişkenlerinden okunur; yoksa gizli olarak sorulur.
param([switch]$DryRun)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

function Get-Secret([string]$name, [string]$label) {
    $value = [Environment]::GetEnvironmentVariable($name)
    if (-not $value) {
        $secure = Read-Host "$label (switch'te 'snmp-server user portatlas-ro' için verdiğiniz anahtar)" -AsSecureString
        $value = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
    }
    [Environment]::SetEnvironmentVariable($name, $value, "Process")
}

Get-Secret "PA_IE3300_AUTH_KEY" "SNMPv3 auth anahtarı"
Get-Secret "PA_IE3300_PRIV_KEY" "SNMPv3 priv anahtarı"
$env:PORTATLAS_COLLECTOR_TOKEN = (Get-Content "$root\lab\collector-token.txt" -Raw).Trim()

$pyArgs = @("-m", "collector.portatlas_collector", "--config", "lab\collector.ie3300.json")
if ($DryRun) { $pyArgs += "--dry-run" }
& "$root\.venv\Scripts\python.exe" @args
exit $LASTEXITCODE
