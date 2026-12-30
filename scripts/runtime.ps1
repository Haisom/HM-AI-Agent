$ErrorActionPreference = 'Stop'
$root = Join-Path $PSScriptRoot '../.local'
New-Item -ItemType Directory -Force -Path $root | Out-Null
$archive = Join-Path $root 'runtime.zip'
$digest = '5d2b393f7e237489d20c6d9fc1f1eb200ee183cc8d2dc4aa83a1982b5f03065a'
if (!(Test-Path $archive)) {
    curl.exe -fsSL --retry 3 https://github.com/ggml-org/llama.cpp/releases/download/b13623/llama-b13623-bin-win-cpu-x64.zip -o "$archive.part"
    if ($LASTEXITCODE) { throw 'Runtime download failed' }
    Move-Item "$archive.part" $archive
}
if ((Get-FileHash $archive).Hash -ne $digest) { throw 'Invalid llama.cpp archive' }
Expand-Archive $archive (Join-Path $root runtime) -Force
