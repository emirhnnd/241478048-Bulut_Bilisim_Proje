# Cold start / warm sure olcumu.
# Her bellek boyutu icin: yapilandirmayi degistir (yeni ortam -> zorunlu cold start),
# 1 soguk + N sicak cagri yap; bunu $Rounds kez tekrarla. Sonuc: bench/results.csv
# Telegram'a mesaj gitmez (app.py'deki "bench" modu).
param(
    [int[]]$Memories = @(128, 256, 512, 1024),
    [int]$Rounds = 5,
    [int]$Warm = 5,
    [string]$Region = "eu-north-1",
    [string]$StackName = "telegram-ders-botu"
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$fn = aws cloudformation describe-stack-resource --stack-name $StackName --region $Region `
    --logical-resource-id WebhookFunction --query StackResourceDetail.PhysicalResourceId --output text
$tmp = Join-Path $env:TEMP "bench-$([guid]::NewGuid()).json"
$payload = Join-Path $env:TEMP "bench-payload.json"
'{"bench": true, "text": "/sinav"}' | Set-Content -Encoding ascii $payload
$rows = @()

function Invoke-Once($label, $mem, $round) {
    $out = Join-Path $env:TEMP "bench-out.json"
    $meta = aws lambda invoke --function-name $fn --region $Region --cli-binary-format raw-in-base64-out `
        --payload "file://$payload" --log-type Tail $out | ConvertFrom-Json
    $log = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($meta.LogResult))
    $res = Get-Content $out -Raw | ConvertFrom-Json
    $init = if ($log -match 'Init Duration: ([\d.]+) ms') { [double]$Matches[1] } else { 0 }
    $dur = if ($log -match '\tDuration: ([\d.]+) ms') { [double]$Matches[1] } else { 0 }
    $billed = if ($log -match 'Billed Duration: (\d+) ms') { [int]$Matches[1] } else { 0 }
    [pscustomobject]@{ memory_mb = $mem; round = $round; kind = $label; cold_start = $res.cold_start
        handler_ms = $res.duration_ms; init_ms = $init; lambda_duration_ms = $dur; billed_ms = $billed
        total_ms = [math]::Round($init + $dur, 1) }
}

try {
    foreach ($mem in $Memories) {
        for ($r = 1; $r -le $Rounds; $r++) {
            # Ortam degiskenine nonce ekleyerek yeni calisma ortami zorla (soguk baslatma)
            $env_ = aws lambda get-function-configuration --function-name $fn --region $Region `
                --query Environment --output json | ConvertFrom-Json
            $env_.Variables | Add-Member -Force -NotePropertyName BENCH_NONCE -NotePropertyValue "$mem-$r-$(Get-Random)"
            $env_ | ConvertTo-Json -Depth 5 | Set-Content -Encoding ascii $tmp
            aws lambda update-function-configuration --function-name $fn --region $Region `
                --memory-size $mem --environment "file://$tmp" --output text --query LastUpdateStatus | Out-Null
            aws lambda wait function-updated-v2 --function-name $fn --region $Region
            Remove-Item $tmp -ErrorAction SilentlyContinue

            $row = Invoke-Once "cold" $mem $r; $rows += $row
            Write-Host ("{0,5} MB  tur {1}  cold  {2,8} ms" -f $mem, $r, $row.total_ms)
            for ($w = 1; $w -le $Warm; $w++) {
                $row = Invoke-Once "warm" $mem $r; $rows += $row
            }
        }
    }
} finally {
    Remove-Item $tmp, $payload -ErrorAction SilentlyContinue
    $rows | Export-Csv -NoTypeInformation -Encoding utf8 (Join-Path $PSScriptRoot "results.csv")
    Write-Host "Sonuclar: bench/results.csv ($($rows.Count) satir)"
}
