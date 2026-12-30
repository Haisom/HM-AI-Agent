param([ValidateSet('1.5','3','7')][string[]]$Sizes = @('1.5','3','7'))
$ErrorActionPreference = 'Stop'
$root = Join-Path $PSScriptRoot '../.local'
New-Item -ItemType Directory -Force -Path $root | Out-Null
$pins = @{
    '1.5' = @('f86cb2c1fa58255f8052cc32aeede1b7482d4361','cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046')
    '3' = @('f74adce6aa16316c625447af059dbebe4983757c','724fb256bec1ff062b2f65e4569e871ad2e95ab2a3989723d1769c54294730b7')
    '7' = @('13fb94bfda8c8cf22497dc57b78f391a9acb426a','509287f78cb4d4cf6b3843734733b914b2c158e43e22a7f4bf5e963800894d3c')
}
foreach ($b in $Sizes) {
    $revision, $digest = $pins[$b]
    $repo = "Qwen/Qwen2.5-Coder-${b}B-Instruct-GGUF"
    $name = "qwen2.5-coder-${b}b-instruct-q4_k_m.gguf"
    $path = Join-Path $root "$b.gguf"
    if (Test-Path $path) {
        if ((Get-FileHash $path).Hash -ne $digest) { throw "Invalid $path" }
        continue
    }
    $part = Join-Path $root "$b.part"
    if (!(Test-Path $part) -or (Get-FileHash $part).Hash -ne $digest) {
        curl.exe -fsSL --retry 4 -C - "https://huggingface.co/$repo/resolve/$revision/$name" -o $part
        if ($LASTEXITCODE -or (Get-FileHash $part).Hash -ne $digest) {
            throw "Check download $part before retrying"
        }
    }
    Move-Item $part $path
}
