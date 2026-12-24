# Windows 客户端构建脚本（在 Windows 10/11 上运行）
#
#   powershell -ExecutionPolicy Bypass -File .\build_windows.ps1 -Version 1.0.63
#
# 产物：
#   dist\BidRedact\BidRedact.exe                       可执行目录
#   dist\BidRedact-Setup-<版本>.exe                    Inno Setup 安装包
#
# 依赖：Python 3.12（64 位）、Inno Setup 6（ISCC.exe 在 PATH 或默认安装目录）
param(
  [string]$Version = "",
  [switch]$SkipDeps
)

$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
Set-Location -LiteralPath $PSScriptRoot

if (-not $Version) {
  $match = Select-String -Path "webapp.py" -Pattern 'APP_VERSION\s*=\s*"([^"]+)"' | Select-Object -First 1
  if ($match) { $Version = $match.Matches[0].Groups[1].Value }
}
if (-not $Version) { throw "无法确定版本号，请用 -Version 指定，例如 -Version 1.0.63" }

if (-not (Test-Path ".venv-build")) {
  Write-Host "==> 创建构建虚拟环境 .venv-build"
  python -m venv .venv-build
}

$python = ".\.venv-build\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "未找到 $python，请确认 Python 3.12 已安装" }

if (-not $SkipDeps) {
  Write-Host "==> 安装构建依赖"
  & $python -m pip install -U pip wheel
  & $python -m pip install -r requirements.txt -r requirements-build.txt
  & $python -m pip install pillow
}

if (-not (Test-Path "icon.ico")) {
  if (Test-Path "icon.icns") {
    Write-Host "==> 由 icon.icns 生成 icon.ico"
    & $python -c "from PIL import Image; Image.open('icon.icns').convert('RGBA').save('icon.ico', sizes=[(16,16),(24,24),(32,32),(48,48),(64,64),(128,128),(256,256)])"
  } else {
    throw "缺少 icon.ico / icon.icns，无法设置应用图标"
  }
}

Write-Host "==> 版本号 $Version，开始 PyInstaller 打包"
& $python -m PyInstaller --noconfirm --clean bidredact-windows.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败" }
if (-not (Test-Path "dist\BidRedact\BidRedact.exe")) {
  throw "打包未生成 dist\BidRedact\BidRedact.exe"
}

$iscc = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
if (-not $iscc) {
  foreach ($candidate in @(
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
  )) {
    if (Test-Path $candidate) { $iscc = $candidate; break }
  }
}
if (-not $iscc) { throw "未找到 ISCC.exe，请安装 Inno Setup 6 后重试" }

$isccArgs = @("/DMyAppVersion=$Version")
$langFile = Join-Path (Split-Path $iscc) "Languages\ChineseSimplified.isl"
if (Test-Path $langFile) {
  $isccArgs += "/DChineseLang=$langFile"
} else {
  Write-Host "==> 未安装简体中文语言包，安装向导使用英文界面"
}
$isccArgs += ".\windows\BidRedact.iss"

Write-Host "==> 编译安装包"
& $iscc @isccArgs
if ($LASTEXITCODE -ne 0) { throw "Inno Setup 编译失败" }

$installer = "dist\BidRedact-Setup-$Version.exe"
if (-not (Test-Path $installer)) { throw "安装包未生成：$installer" }
$sizeMb = [math]::Round((Get-Item $installer).Length / 1MB, 1)
Write-Host ""
Write-Host "构建完成：$installer（约 $sizeMb MB）"
Write-Host "上传发版：python tools\release_worker.py --platform windows"
