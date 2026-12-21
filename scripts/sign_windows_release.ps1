param(
    [Parameter(Mandatory=$true)][string]$ReleaseDirectory,
    [Parameter(Mandatory=$true)][string]$ProtectedKeyFile
)
# A publisher must provision the wrapped Windows CNG key separately. Never put
# developer key material, the source project or runtime logs in a public bundle.
$ErrorActionPreference='Stop'
$folder=(Resolve-Path -LiteralPath $ReleaseDirectory).Path
$file=(Resolve-Path -LiteralPath $ProtectedKeyFile).Path
$out=Join-Path $folder 'latest.json'
if(Test-Path -LiteralPath $out){throw 'Refusing to replace an existing manifest.'}
if($file.StartsWith($folder+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Release and key locations must be separate.'}
$payload=[IO.File]::ReadAllBytes((Join-Path $folder 'payload.json'))
$body=[Text.Encoding]::UTF8.GetString($payload)|ConvertFrom-Json
if($body.schema -ne 'board-shell/windows-1' -or $body.version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+$'){throw 'Unsupported release payload.'}
$package=Get-Item -LiteralPath (Join-Path $folder ("BoardShellCheck-"+$body.version+".zip"))
if(($package.Length -ne $body.size) -or ((Get-FileHash -Algorithm SHA256 -LiteralPath $package.FullName).Hash -ne $body.sha256)){throw 'Package mismatch.'}
$blob=$null
$key=$null
$signer=$null
try{
    $blob=[Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($file),$null,[Security.Cryptography.DataProtectionScope]::CurrentUser)
    $key=[Security.Cryptography.CngKey]::Import($blob,[Security.Cryptography.CngKeyBlobFormat]::GenericPrivateBlob)
    $signer=[Security.Cryptography.RSACng]::new($key)
    $pub=[Convert]::ToBase64String($signer.Key.Export([Security.Cryptography.CngKeyBlobFormat]::GenericPublicBlob))
    $code=[IO.File]::ReadAllText((Join-Path $PSScriptRoot '..\src\board_shell\update_signature.py'))
    if(-not $code.Contains('PUBLIC = "'+$pub+'"')){throw 'The signing key does not match the public key in the program.'}
    $sig=$signer.SignData($payload,[Security.Cryptography.HashAlgorithmName]::SHA256,[Security.Cryptography.RSASignaturePadding]::Pkcs1)
    $result=[ordered]@{body=[Convert]::ToBase64String($payload);signature=[Convert]::ToBase64String($sig)}
    [IO.File]::WriteAllText($out,($result|ConvertTo-Json -Compress),[Text.Encoding]::ASCII)
    Write-Output ('Signed '+$package.Name)
}finally{
    if($signer){$signer.Dispose()}
    if($key){$key.Dispose()}
    if($blob){[Array]::Clear($blob,0,$blob.Length)}
}
