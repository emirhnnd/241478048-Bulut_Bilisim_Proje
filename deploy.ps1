# Botu AWS'ye yukler ve Telegram webhook'unu ayarlar.
# Kullanim:  .\deploy.ps1 -AdminIds 9123389087
# Token ekranda gorunmeden sorulur; dosyaya veya koda yazilmaz.
param(
    [string]$AdminIds = "",
    [string]$AlertEmail = "",
    [string]$Region = "eu-north-1",
    [string]$StackName = "telegram-ders-botu"
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$secure = Read-Host "Telegram bot token'ini yapistir (ekranda gorunmez)" -AsSecureString
$token = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
    [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)).Trim()
if ($token -notmatch '^\d+:[A-Za-z0-9_-]{30,}$') { throw "Token bicimi hatali gorunuyor." }

# Telegram'in her istekte gonderecegi rastgele gizli baslik (her deploy'da yenilenir)
$bytes = New-Object byte[] 24
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$secret = ([Convert]::ToBase64String($bytes)) -replace '[+/=]', 'x'

Write-Host "`n[1/3] Gizli degerler SSM Parameter Store'a yaziliyor (SecureString)..." -ForegroundColor Cyan
aws ssm put-parameter --region $Region --name "/$StackName/token" --type SecureString --value $token --overwrite --output text --query Version | Out-Null
aws ssm put-parameter --region $Region --name "/$StackName/webhook-secret" --type SecureString --value $secret --overwrite --output text --query Version | Out-Null
if ($LASTEXITCODE -ne 0) { throw "SSM yazimi basarisiz." }

Write-Host "AWS'ye yukleniyor ($Region)..." -ForegroundColor Cyan
sam deploy --stack-name $StackName --region $Region --resolve-s3 `
    --capabilities CAPABILITY_IAM --no-confirm-changeset --no-fail-on-empty-changeset `
    --parameter-overrides "AdminIds=$AdminIds" "AlertEmail=$AlertEmail"
if ($LASTEXITCODE -ne 0) { throw "sam deploy basarisiz." }

$url = aws cloudformation describe-stacks --stack-name $StackName --region $Region `
    --query "Stacks[0].Outputs[?OutputKey=='WebhookUrl'].OutputValue" --output text
Write-Host "Webhook URL: $url"

Write-Host "`n[2/3] Telegram webhook ayarlaniyor..." -ForegroundColor Cyan
$api = "https://api.telegram.org/bot$token"
$r = Invoke-RestMethod -Method Post -Uri "$api/setWebhook" -ContentType "application/json" `
    -Body (@{ url = $url; secret_token = $secret; drop_pending_updates = $true } | ConvertTo-Json)
Write-Host "setWebhook: $($r.description)"

Write-Host "`n[3/3] Komut menusu ayarlaniyor..." -ForegroundColor Cyan
$cmds = @(
    @{ command = "yardim"; description = "Komut listesi" },
    @{ command = "duyuru"; description = "Son ders duyurulari" },
    @{ command = "sinav"; description = "Yaklasan sinavlar" },
    @{ command = "hava"; description = "Hava durumu: /hava Ankara" },
    @{ command = "not"; description = "Not ekle: /not metin" },
    @{ command = "notlar"; description = "Notlarimi listele" },
    @{ command = "hatirlat"; description = "Hatirlatici: /hatirlat 30 metin" },
    @{ command = "program"; description = "Haftalik ders programi" },
    @{ command = "bugun"; description = "Bugunku dersler" },
    @{ command = "abone"; description = "Sabah ozeti: /abone Samsun" },
    @{ command = "aboneiptal"; description = "Sabah ozetinden cik" },
    @{ command = "istatistik"; description = "Kullanim istatistikleri" }
)
$r = Invoke-RestMethod -Method Post -Uri "$api/setMyCommands" -ContentType "application/json; charset=utf-8" `
    -Body ([Text.Encoding]::UTF8.GetBytes((@{ commands = $cmds } | ConvertTo-Json -Depth 3)))
Write-Host "setMyCommands: $($r.ok)"

$token = $null; $secret = $null
Write-Host "`nBitti! Telegram'da @emir_bulut_ders_bot'a /yardim yaz." -ForegroundColor Green
