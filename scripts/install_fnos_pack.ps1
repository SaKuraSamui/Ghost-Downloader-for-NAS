param(
    [string]$FeaturesDir = "",
    [string]$ZipPath = "",
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"

$PackId = "fnos_pack"
$DownloadUrl = "https://github.com/SaKuraSamui/Ghost-Downloader-for-fnOS/releases/latest/download/fnos_pack.zip"

if ([string]::IsNullOrWhiteSpace($FeaturesDir)) {
    if ([string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
        throw "无法确定 LOCALAPPDATA 目录，请使用 -FeaturesDir 手动指定 features 路径。"
    }
    $FeaturesDir = Join-Path $env:LOCALAPPDATA "GhostDownloader\features"
}

$TargetDir = Join-Path $FeaturesDir $PackId

function Test-GdRunning {
    $procs = Get-Process -ErrorAction SilentlyContinue | Where-Object {
        $_.ProcessName -match "Ghost[-_ ]?Downloader"
    }
    return ($null -ne $procs -and @($procs).Count -gt 0)
}

if ($Uninstall) {
    if (Test-Path -LiteralPath $TargetDir) {
        Remove-Item -LiteralPath $TargetDir -Recurse -Force
        Write-Host "[OK] 已卸载 $PackId ($TargetDir)" -ForegroundColor Green
    } else {
        Write-Host "[INFO] 未检测到已安装的 $PackId ($TargetDir)" -ForegroundColor Yellow
    }
    if (Test-GdRunning) {
        Write-Host "[提示] 检测到 Ghost Downloader 3 正在运行，请重启 Ghost Downloader 3 生效。" -ForegroundColor Cyan
    } else {
        Write-Host "[完成] 卸载完成。" -ForegroundColor Green
    }
    return
}

$TempRoot = Join-Path ([IO.Path]::GetTempPath()) ("fnos_pack_" + [Guid]::NewGuid().ToString("N"))
$ExtractDir = Join-Path $TempRoot "extract"
$ZipFile = Join-Path $TempRoot "fnos_pack.zip"

try {
    New-Item -ItemType Directory -Path $ExtractDir -Force | Out-Null

    if (-not [string]::IsNullOrWhiteSpace($ZipPath)) {
        if (-not (Test-Path -LiteralPath $ZipPath)) {
            throw "指定的压缩包不存在: $ZipPath"
        }
        $ZipFile = (Resolve-Path -LiteralPath $ZipPath).Path
        Write-Host "[1/3] 使用本地压缩包: $ZipFile"
    } else {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        Write-Host "[1/3] 正在下载 fnos_pack.zip ..."
        Invoke-WebRequest -Uri $DownloadUrl -OutFile $ZipFile -UseBasicParsing
    }

    Write-Host "[2/3] 正在解压并校验功能包 ..."
    Expand-Archive -LiteralPath $ZipFile -DestinationPath $ExtractDir -Force

    $SourceDir = $ExtractDir
    if (-not (Test-Path -LiteralPath (Join-Path $SourceDir "manifest.toml"))) {
        $NestedDir = Join-Path $ExtractDir $PackId
        if (Test-Path -LiteralPath (Join-Path $NestedDir "manifest.toml")) {
            $SourceDir = $NestedDir
        } else {
            throw "功能包校验失败：未找到 manifest.toml"
        }
    }

    Write-Host "[3/3] 正在安装到 $TargetDir ..."
    New-Item -ItemType Directory -Path $FeaturesDir -Force | Out-Null

    $StageDir = Join-Path $FeaturesDir ($PackId + "_staging_" + [Guid]::NewGuid().ToString("N").Substring(0, 8))
    Copy-Item -LiteralPath $SourceDir -Destination $StageDir -Recurse -Force

    if (Test-Path -LiteralPath $TargetDir) {
        Remove-Item -LiteralPath $TargetDir -Recurse -Force
    }
    Move-Item -LiteralPath $StageDir -Destination $TargetDir

    Write-Host "[OK] $PackId 安装成功: $TargetDir" -ForegroundColor Green
    if (Test-GdRunning) {
        Write-Host "[提示] 检测到 Ghost Downloader 3 正在运行，请重启 Ghost Downloader 3 生效。" -ForegroundColor Cyan
    } else {
        Write-Host "[提示] 启动 Ghost Downloader 3 后即可在左侧栏看到「NAS 设置」。" -ForegroundColor Cyan
    }
} finally {
    if (Test-Path -LiteralPath $TempRoot) {
        Remove-Item -LiteralPath $TempRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}
